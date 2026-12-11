"""Connecteur Claude : réglage de l'instance, client OAuth de chaque compte, jetons, journal (migration 003).

Repris de Maze (backend/maze/connector.py) : voir PROVENANCE.md. Différences voulues (cadrage, section 8) : le
connecteur est ouvert à tout compte actif ; chaque compte crée son propre client OAuth, autorise Claude pour lui-même
et peut révoquer ses jetons ; Claude n'agit que sur les données du compte du jeton (aucune notion de « tout voir »).
L'administrateur active ou coupe le connecteur pour l'instance et peut révoquer les jetons de n'importe quel compte.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import sqlite3
import time
from typing import Any

from pydantic import BaseModel, ConfigDict
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from . import accounts, auth, db
from .web import parse_body, settings, threaded, tx

log = logging.getLogger("paddock.connector")

ACCESS_SECONDS = 3600              # jeton d'accès : 1 h, renouvelé par Claude avec le jeton de rafraîchissement
REFRESH_SECONDS = 60 * 86400       # jeton de rafraîchissement : 60 jours, remplacé à chaque usage
KEEP_LOG = 2000                    # lignes du journal conservées
SCOPE = "paddock"

# Adresses de retour acceptées après l'autorisation : claude.ai, plus les adresses locales de Claude Code
# (application native, RFC 8252 : port libre sur l'interface de bouclage).
CLAUDE_CALLBACKS = ("https://claude.ai/api/mcp/auth_callback", "https://claude.com/api/mcp/auth_callback")
LOOPBACK = re.compile(r"http://(localhost|127\.0\.0\.1|\[::1\])(:\d{1,5})?/[\w./-]*")

# Codes d'autorisation en attente d'échange (oauth.py) : {empreinte : détails}. En mémoire (un seul processus) ; un
# redémarrage entre l'autorisation et l'échange oblige seulement à recommencer.
PENDING_CODES: dict[str, dict[str, Any]] = {}


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def public_base(request: Request) -> str:
    """Adresse publique de Paddock, sans barre finale (émetteur OAuth, adresse du serveur MCP)."""
    return settings(request).public_url or f"{request.url.scheme}://{request.url.netloc}"


def redirect_allowed(uri: str) -> bool:
    return uri in CLAUDE_CALLBACKS or bool(LOOPBACK.fullmatch(uri))


def is_enabled(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT enabled FROM mcp_settings WHERE id = 1").fetchone()
    return bool(row and row[0])


# --- Clients OAuth ------------------------------------------------------------------------------------

def new_client(conn: sqlite3.Connection, account_id: int) -> tuple[str, str]:
    """Nouveaux identifiant et secret du client OAuth du compte ; l'ancien client et ses jetons sont supprimés."""
    client_id = f"paddock-{secrets.token_hex(8)}"
    secret = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM mcp_clients WHERE account_id = ?", (account_id,))   # jetons : ON DELETE CASCADE
    db.insert(conn, "mcp_clients", {"account_id": account_id, "client_id": client_id, "secret_hash": digest(secret)})
    forget_codes(account_id)
    return client_id, secret


def find_client(conn: sqlite3.Connection, client_id: str, secret: str | None = None) -> dict[str, Any] | None:
    """Client OAuth de cet identifiant (et de ce secret, quand il est fourni : point de jeton), ou None."""
    row = db.row_to_dict(conn.execute("SELECT * FROM mcp_clients WHERE client_id = ?", (client_id or "",)).fetchone())
    if row is None:
        return None
    if secret is not None and not hmac.compare_digest(row["secret_hash"].encode(), digest(secret).encode()):
        return None
    return row


def valid_account(conn: sqlite3.Connection, user_id: int, session_key: str) -> dict[str, Any] | None:
    """Compte toujours actif, dont la clé de session n'a pas changé depuis l'autorisation."""
    user = db.row_to_dict(conn.execute("SELECT * FROM users WHERE id = ? AND active = 1", (user_id,)).fetchone())
    if user is None or not user["session_key"] or not hmac.compare_digest(user["session_key"].encode(),
                                                                          session_key.encode()):
        return None
    return user


# --- Jetons ------------------------------------------------------------------------------------

def issue_tokens(conn: sqlite3.Connection, user: dict[str, Any], client_row: int,
                 authorized_at: str | None = None) -> dict[str, Any]:
    access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    now = int(time.time())
    row = {"account_id": user["id"], "client_id": client_row, "session_key": user["session_key"],
           "access_hash": digest(access), "refresh_hash": digest(refresh),
           "access_expires_at": now + ACCESS_SECONDS, "refresh_expires_at": now + REFRESH_SECONDS}
    if authorized_at:
        row["authorized_at"] = authorized_at
    db.insert(conn, "mcp_tokens", row)
    conn.execute("DELETE FROM mcp_tokens WHERE refresh_expires_at < ?", (now,))
    return {"access_token": access, "token_type": "Bearer", "expires_in": ACCESS_SECONDS,
            "refresh_token": refresh, "scope": SCOPE}


def refresh_tokens(conn: sqlite3.Connection, refresh: str, client_row: int) -> dict[str, Any] | None:
    """Échange un jeton de rafraîchissement de ce client contre une nouvelle paire (l'ancienne est supprimée et son
    empreinte gardée, migration 012). Un jeton déjà consommé qui revient a été copié : tous les jetons de ce client
    pour ce compte sont révoqués (revue de sécurité, A5)."""
    hashed = digest(refresh)
    now = int(time.time())
    conn.execute("DELETE FROM mcp_refresh_consumed WHERE expires_at < ?", (now,))
    row = conn.execute("SELECT * FROM mcp_tokens WHERE refresh_hash = ? AND client_id = ?",
                       (hashed, client_row)).fetchone()
    if row is None:
        replay = conn.execute("SELECT account_id FROM mcp_refresh_consumed WHERE refresh_hash = ? AND client_id = ?",
                              (hashed, client_row)).fetchone()
        if replay is not None:
            log.warning("Connecteur : jeton de rafraîchissement rejoué, jetons du client révoqués (compte %s)",
                        replay["account_id"])
            conn.execute("DELETE FROM mcp_tokens WHERE account_id = ? AND client_id = ?",
                         (replay["account_id"], client_row))
        return None
    conn.execute("DELETE FROM mcp_tokens WHERE id = ?", (row["id"],))
    conn.execute("INSERT OR IGNORE INTO mcp_refresh_consumed (refresh_hash, account_id, client_id, expires_at) "
                 "VALUES (?, ?, ?, ?)", (hashed, row["account_id"], client_row, row["refresh_expires_at"]))
    if row["refresh_expires_at"] < time.time():
        return None
    user = valid_account(conn, row["account_id"], row["session_key"])
    if user is None:
        return None
    return issue_tokens(conn, user, client_row, row["authorized_at"])


def authenticate(conn: sqlite3.Connection, access: str) -> dict[str, Any] | None:
    """Compte au nom duquel agit le porteur de ce jeton d'accès, ou None. Seule source du compte servi."""
    row = conn.execute("SELECT * FROM mcp_tokens WHERE access_hash = ?", (digest(access),)).fetchone()
    if row is None or row["access_expires_at"] < time.time():
        return None
    return valid_account(conn, row["account_id"], row["session_key"])


def touch_token(conn: sqlite3.Connection, access: str) -> None:
    conn.execute("UPDATE mcp_tokens SET last_used_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE access_hash = ?",
                 (digest(access),))


def forget_codes(account_id: int) -> None:
    for key in [k for k, v in PENDING_CODES.items() if v["account_id"] == account_id]:
        PENDING_CODES.pop(key, None)


def revoke(conn: sqlite3.Connection, account_id: int) -> int:
    """Révoque tous les jetons du compte (et ses codes en attente) ; son client OAuth reste valable."""
    forget_codes(account_id)
    return conn.execute("DELETE FROM mcp_tokens WHERE account_id = ?", (account_id,)).rowcount


accounts.ACCESS_LOST_HOOKS.append(revoke)


# --- Journal -------------------------------------------------------------------------------------

def log_action(conn: sqlite3.Connection, account_id: int | None, tool: str, target: str, ok: bool,
               detail: str = "") -> None:
    db.insert(conn, "mcp_log", {"account_id": account_id, "tool": tool[:60], "target": target[:200], "ok": int(ok),
                                "detail": detail[:500]})
    conn.execute("DELETE FROM mcp_log WHERE id <= (SELECT MAX(id) FROM mcp_log) - ?", (KEEP_LOG,))


def _log(conn: sqlite3.Connection, account_id: int | None, limit: int) -> list[dict[str, Any]]:
    """Journal d'un compte (cible et détail compris), ou de tous les comptes pour l'administrateur (account_id None) :
    compte, outil, réussite et date seulement, la cible (requête de recherche, identifiant) et le message d'erreur
    restant au compte concerné (revue de sécurité, A3)."""
    where, params = ("WHERE l.account_id = ?", [account_id]) if account_id is not None else ("", [])
    private = "l.target, l.detail, " if account_id is not None else ""
    rows = db.rows_to_dicts(conn.execute(
        f"""SELECT l.id, l.at, l.tool, {private}l.ok, u.username
              FROM mcp_log l LEFT JOIN users u ON u.id = l.account_id {where}
             ORDER BY l.id DESC LIMIT ?""", [*params, limit]).fetchall())
    for row in rows:
        row["ok"] = bool(row["ok"])
    return rows


def _tokens(conn: sqlite3.Connection, account_id: int | None) -> list[dict[str, Any]]:
    where, params = ("AND t.account_id = ?", [account_id]) if account_id is not None else ("", [])
    return db.rows_to_dicts(conn.execute(
        f"""SELECT t.id, t.account_id, u.username, t.authorized_at, t.last_used_at
              FROM mcp_tokens t JOIN users u ON u.id = t.account_id
             WHERE t.refresh_expires_at >= ? {where} ORDER BY t.id DESC""", [int(time.time()), *params]).fetchall())


# --- Routes du compte ------------------------------------------------------------------------------

def _own_state(request: Request, conn: sqlite3.Connection, user: dict[str, Any]) -> dict[str, Any]:
    client = conn.execute("SELECT client_id, created_at FROM mcp_clients WHERE account_id = ?",
                          (user["id"],)).fetchone()
    return {
        "enabled": is_enabled(conn),
        "mcp_url": f"{public_base(request)}/mcp",
        "callbacks": list(CLAUDE_CALLBACKS),
        "client_id": client["client_id"] if client else None,
        "client_created_at": client["created_at"] if client else None,
        "tokens": _tokens(conn, user["id"]),
        "log": _log(conn, user["id"], 50),
    }


@threaded
def get_own(request: Request) -> Response:
    user = auth.current_user(request)
    with tx(request) as conn:
        return JSONResponse(_own_state(request, conn, user))


@threaded
def create_credentials(request: Request) -> Response:
    """Identifiant et secret du client OAuth du compte, à saisir dans claude.ai. Le secret n'est montré qu'ici ; en
    générer de nouveaux déconnecte Claude pour ce compte."""
    user = auth.current_user(request)
    with tx(request) as conn:
        client_id, secret = new_client(conn, user["id"])
        out = _own_state(request, conn, user)
    return JSONResponse({**out, "client_secret": secret}, status_code=201)


@threaded
def revoke_own(request: Request) -> Response:
    user = auth.current_user(request)
    with tx(request) as conn:
        revoke(conn, user["id"])
        return JSONResponse(_own_state(request, conn, user))


# --- Routes de l'administration --------------------------------------------------------------------

class ConnectorUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class RevokeAccount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: int


def _admin_state(request: Request, conn: sqlite3.Connection) -> dict[str, Any]:
    return {"enabled": is_enabled(conn), "mcp_url": f"{public_base(request)}/mcp", "tokens": _tokens(conn, None),
            "log": _log(conn, None, 100)}


@threaded
def get_admin(request: Request) -> Response:
    auth.require_admin(request)
    with tx(request) as conn:
        return JSONResponse(_admin_state(request, conn))


@threaded
def update_admin(request: Request) -> Response:
    auth.require_admin(request)
    data = parse_body(request, ConnectorUpdate)
    with tx(request) as conn:
        conn.execute("UPDATE mcp_settings SET enabled = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') "
                     "WHERE id = 1", (int(data.enabled),))
        return JSONResponse(_admin_state(request, conn))


@threaded
def revoke_account(request: Request) -> Response:
    auth.require_admin(request)
    data = parse_body(request, RevokeAccount)
    with tx(request) as conn:
        revoke(conn, data.account_id)
        return JSONResponse(_admin_state(request, conn))


routes = [
    Route("/api/connector", get_own),
    Route("/api/connector/credentials", create_credentials, methods=["POST"]),
    Route("/api/connector/revoke", revoke_own, methods=["POST"]),
    Route("/api/admin/connector", get_admin),
    Route("/api/admin/connector", update_admin, methods=["PUT"]),
    Route("/api/admin/connector/revoke", revoke_account, methods=["POST"]),
]
