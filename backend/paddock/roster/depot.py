"""Lien de dépôt à usage unique demandé par Claude (outil request_upload, migration 010).

Repris de Maze (backend/maze/uploads.py et mcp_upload.py, migration 035, même auteur, MIT) et adapté : Claude ne
peut pas transmettre à Paddock les fichiers d'export joints à la conversation. request_upload crée un ticket et
renvoie l'adresse /depot/<jeton> ; le joueur y dépose ses fichiers (page HTML servie par le serveur, sans
dépendance), qui sont importés dans le compte du jeton du connecteur, comme par POST /api/roster/upload (origine
manual, même règle pour master.mdb). Claude rappelle ensuite l'outil avec le ticket pour connaître le résultat.

Le lien vaut accès, sans session : il est aléatoire (32 octets), gardé haché, valable 10 minutes, à usage unique,
et ne permet que le dépôt dans le compte qui l'a demandé. Un compte désactivé rend ses liens inutilisables.
"""

from __future__ import annotations

import json
import logging
import re
import secrets
import sqlite3
import time
from datetime import UTC, datetime
from html import escape
from typing import Any

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route

from paddock.core import accounts, db, limits
from paddock.core.connector import digest
from paddock.core.web import in_tx, settings
from paddock.ref import pipeline

TICKET_SECONDS = 600
KEEP_SECONDS = 86400
NOT_FOUND = "Lien de dépôt introuvable."
EXPIRED = "Ce lien de dépôt a expiré : demandez-en un nouveau à Claude."
USED = "Ce lien de dépôt a déjà servi : demandez-en un nouveau à Claude."
BUSY = "Un dépôt est déjà en cours sur ce lien."

limits.ROUTE_LIMITS.append((re.compile(r"/depot/[A-Za-z0-9_-]{1,100}(/preview)?"), 64 * limits.MIB))


TOKEN_IN_PATH = re.compile(r"/depot/(?!depot\.js\b)[^/?#\s]+")


class AccessLogFilter(logging.Filter):
    """Masque le jeton du lien de dépôt dans le journal d'accès d'uvicorn (le lien vaut accès pendant 10 minutes)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) >= 3 and isinstance(record.args[2], str):
            path = record.args[2]
            if "/depot/" in path:
                record.args = (*record.args[:2], TOKEN_IN_PATH.sub("/depot/<jeton>", path), *record.args[3:])
        return True


if not any(isinstance(f, AccessLogFilter) for f in logging.getLogger("uvicorn.access").filters):
    logging.getLogger("uvicorn.access").addFilter(AccessLogFilter())


def expire_tickets(conn: sqlite3.Connection, account_id: int) -> None:
    """Perte d'accès du compte (mot de passe changé, désactivation, suppression) : ses liens en attente meurent."""
    conn.execute("UPDATE upload_tickets SET state = 'expired' WHERE account_id = ? AND state = 'pending'",
                 (account_id,))


accounts.ACCESS_LOST_HOOKS.append(expire_tickets)


def iso(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def state_of(row: Any, now: float | None = None) -> str:
    """État effectif : un ticket en attente dont l'échéance est passée est expiré (sans attendre la purge)."""
    if row["state"] == "pending" and row["expires_at"] < (now if now is not None else time.time()):
        return "expired"
    return row["state"]


def purge(conn: sqlite3.Connection, now: int) -> None:
    conn.execute("UPDATE upload_tickets SET state = 'expired' WHERE state = 'pending' AND expires_at < ?", (now,))
    conn.execute("DELETE FROM upload_tickets WHERE expires_at < ?", (now - KEEP_SECONDS,))


def create_ticket(conn: sqlite3.Connection, account_id: int) -> dict[str, Any]:
    """Nouveau ticket : {id, token, expires_at (epoch)}. Le jeton n'est renvoyé qu'ici."""
    now = int(time.time())
    purge(conn, now)
    token = secrets.token_urlsafe(32)
    ticket_id = db.insert(conn, "upload_tickets", {"account_id": account_id, "token_hash": digest(token),
                                                   "expires_at": now + TICKET_SECONDS})
    return {"id": ticket_id, "token": token, "expires_at": now + TICKET_SECONDS}


def ticket_status(conn: sqlite3.Connection, account_id: int, ticket_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM upload_tickets WHERE id = ? AND account_id = ?",
                       (ticket_id, account_id)).fetchone()
    if row is None:
        raise LookupError("Ticket introuvable (supprimé un jour après son échéance, ou d'un autre compte)")
    state = state_of(row)
    out: dict[str, Any] = {"ticket": row["id"], "state": state, "expires_at": iso(row["expires_at"])}
    if state in ("pending", "processing"):
        out["next"] = ("Le joueur n'a pas encore déposé ses fichiers : attendre qu'il le dise, puis interroger à "
                       "nouveau ce ticket.")
    elif state == "expired":
        out["next"] = "Lien expiré sans dépôt : en demander un nouveau (request_upload) si le joueur le souhaite."
    else:
        out["used_at"] = row["used_at"]
        out["result"] = json.loads(row["result"] or "{}")
        out["next"] = "Fichiers importés : résumé dans result ; roster_status donne l'état à jour du roster."
    return out


# --- Page de dépôt ----------------------------------------------------------------------------------------------

def _load(conn: sqlite3.Connection, token: str) -> tuple[Any, dict[str, Any]]:
    """(ticket, compte actif) de ce jeton ; 404 sinon (rien n'est révélé)."""
    row = conn.execute("SELECT * FROM upload_tickets WHERE token_hash = ?", (digest(token),)).fetchone()
    user = None if row is None else db.row_to_dict(
        conn.execute("SELECT * FROM users WHERE id = ? AND active = 1", (row["account_id"],)).fetchone())
    if row is None or user is None:
        raise HTTPException(404, NOT_FOUND)
    return row, user


def _check_pending(row: Any) -> None:
    state = state_of(row)
    if state == "used":
        raise HTTPException(409, USED)
    if state == "processing":
        raise HTTPException(409, BUSY)
    if state == "expired":
        raise HTTPException(410, EXPIRED)


PAGE = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer"><title>Paddock : dépôt de fichiers</title>
<style>body{{font-family:system-ui,sans-serif;max-width:40rem;margin:2rem auto;padding:0 1rem;line-height:1.5}}
button{{margin:.5rem .5rem 0 0;padding:.5rem 1rem}}pre{{white-space:pre-wrap;background:#f4f4f4;padding:.75rem}}
.error{{color:#a00}}</style></head>
<body><h1>Paddock : dépôt de fichiers</h1>{body}</body></html>
"""
FORM = """<p>Compte : <strong>{account}</strong>. Lien valable jusqu'à {expires} (heure UTC), une seule fois.</p>
<form id="depot" data-path="{path}">
<p><label>Fichiers d'export d'umadump (card_data.json, support_card_data.json, trained_chara_data.json){master}<br>
<input type="file" name="files" multiple required></label></p>
<button type="button" id="preview">Aperçu</button><button type="submit" id="send">Importer</button>
</form>
<pre id="out" aria-live="polite"></pre>
<script src="/depot/depot.js"></script>"""

SCRIPT = """'use strict';
(function () {
  var form = document.getElementById('depot');
  var out = document.getElementById('out');
  function family(name, part) {
    if (!part) { return ''; }
    var line = name + ' : ' + (part.new || []).length + ' nouveau(x), ' +
      (part.changed || []).length + ' modifié(s)';
    if (part.removed) { line += ', ' + part.removed.length + ' retiré(s)'; }
    if (part.left) { line += ', ' + part.left.length + ' sorti(s) du jeu'; }
    return line + '\\n';
  }
  function show(data, done) {
    var text = done ? 'Import terminé. Vous pouvez fermer cette page et le dire à Claude.\\n'
                    : 'Aperçu (rien n\\'est encore importé) :\\n';
    text += family('Umas', data.umas) + family('Cartes support', data.supports) + family('Vétérans', data.veterans);
    if (data.reference) {
      var ref = data.reference;
      var labels = {will_import: 'sera importé', imported: (ref.import && ref.import.changed === false)
        ? 'importé (référentiel inchangé)' : 'importé'};
      text += 'master.mdb : ' + (ref.status === 'refused' ? ref.reason : (labels[ref.status] || ref.status)) + '\\n';
    }
    out.className = '';
    out.textContent = text;
  }
  function send(preview) {
    var input = form.querySelector('input[type=file]');
    if (!input.files.length) { out.className = 'error'; out.textContent = 'Choisissez au moins un fichier.'; return; }
    var body = new FormData();
    for (var i = 0; i < input.files.length; i++) { body.append('files', input.files[i], input.files[i].name); }
    out.className = ''; out.textContent = 'Envoi en cours…';
    fetch(form.dataset.path + (preview ? '/preview' : ''), {method: 'POST', body: body, credentials: 'omit'})
      .then(function (r) { return r.json().then(function (d) { return {ok: r.ok, data: d}; }); })
      .then(function (r) {
        if (!r.ok) { out.className = 'error'; out.textContent = r.data.detail || 'Envoi refusé.'; return; }
        show(r.data, !preview);
        if (!preview) { form.querySelectorAll('button, input').forEach(function (e) { e.disabled = true; }); }
      })
      .catch(function () { out.className = 'error'; out.textContent = 'Paddock injoignable.'; });
  }
  document.getElementById('preview').addEventListener('click', function () { send(true); });
  form.addEventListener('submit', function (event) { event.preventDefault(); send(false); });
})();
"""

# Ni cache ni Referer : l'adresse de la page porte le jeton.
NO_STORE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def _page(body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(PAGE.format(body=body), status_code=status, headers=NO_STORE)


async def script(request: Request) -> Response:
    return Response(SCRIPT, media_type="text/javascript; charset=utf-8")


async def page(request: Request) -> Response:
    token = request.path_params["token"]
    try:
        row, user = await in_tx(request, lambda conn: _load(conn, token), write=False)
        _check_pending(row)
    except HTTPException as exc:
        return _page(f'<p class="error">{escape(str(exc.detail))}</p>', exc.status_code)
    master = (", et master.mdb (référentiel, envoi d'un administrateur)" if pipeline.may_upload(
        user["role"] == "admin") else "")
    return _page(FORM.format(account=escape(user["display_name"] or user["username"]),
                             expires=iso(row["expires_at"])[11:16], path=f"/depot/{escape(token)}",
                             master=escape(master)))


async def _deposit(request: Request, preview: bool) -> Response:
    from paddock.roster import api   # api importe ce module pour publier ses routes
    token = request.path_params["token"]
    cfg = settings(request)

    def check(conn: sqlite3.Connection) -> dict[str, Any]:
        row, user = _load(conn, token)
        _check_pending(row)
        return user
    user = await in_tx(request, check, write=False)
    received = await api.read_files(request, cfg.data_dir, keep_master=api.may_send_master(user))
    if preview:
        try:
            out = await db.run_db(api.process, cfg.db_path, cfg.data_dir, user, received, "manual", True)
        finally:
            received.discard()
        return JSONResponse(out, headers=NO_STORE)

    def claim(conn: sqlite3.Connection) -> int:
        row, _ = _load(conn, token)
        if row["state"] != "pending":   # échéance vérifiée au début : un envoi commencé à temps aboutit
            _check_pending(row)
        conn.execute("UPDATE upload_tickets SET state = 'processing' WHERE id = ?", (row["id"],))
        return row["id"]
    try:
        ticket_id = await in_tx(request, claim, write=True)
    except BaseException:
        received.discard()
        raise

    def finish(state: str, result: dict[str, Any] | None) -> None:
        with db.transaction(cfg.db_path) as conn:
            conn.execute("UPDATE upload_tickets SET state = ?, result = ?, used_at = CASE WHEN ? = 'used' "
                         "THEN strftime('%Y-%m-%dT%H:%M:%SZ', 'now') END WHERE id = ?",
                         (state, json.dumps(result, ensure_ascii=False, default=str) if result else None, state,
                          ticket_id))
    try:
        out = await db.run_db(api.process, cfg.db_path, cfg.data_dir, user, received, "manual", False)
    except BaseException:
        received.discard()
        await db.run_db(finish, "pending", None)
        raise
    await db.run_db(finish, "used", out)
    return JSONResponse(out, headers=NO_STORE)


async def deposit_preview(request: Request) -> Response:
    return await _deposit(request, preview=True)


async def deposit(request: Request) -> Response:
    return await _deposit(request, preview=False)


routes = [
    Route("/depot/depot.js", script),
    Route("/depot/{token:str}", page),
    Route("/depot/{token:str}/preview", deposit_preview, methods=["POST"]),
    Route("/depot/{token:str}", deposit, methods=["POST"]),
]
