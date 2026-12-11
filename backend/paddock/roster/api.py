"""Routes HTTP du roster : envoi des fichiers d'export (et de master.mdb), jeton d'envoi du compte.

- POST /api/roster/preview : aperçu des différences, rien n'est écrit ;
- POST /api/roster/upload  : import ; master.mdb joint est remis à la chaîne du référentiel (ref/pipeline.py) ;
- GET, POST, DELETE /api/roster/token : état, création (montré une fois), révocation du jeton d'envoi du compte.

preview et upload : multipart/form-data, une partie « files » par fichier (card_data.json, support_card_data.json,
trained_chara_data.json, master.mdb). Authentification : la session (interface, en-tête Origin exigé) ou le jeton
d'envoi du compte en Authorization: Bearer (script de synchronisation ; la session est alors ignorée). Le jeton
d'envoi ne donne accès à rien d'autre. Contrat complet : docs/fr/roster.md.
"""

from __future__ import annotations

import re
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from paddock.core import auth, db, limits
from paddock.core.web import in_tx, settings, threaded, tx
from paddock.ref import pipeline
from paddock.roster import depot, parser, tokens, upload
from paddock.watch import http as watch_http

UPLOAD_LIMIT = 64 * limits.MIB
ALLOWED_FILES = (parser.CARD_FILE, parser.SUPPORT_FILE, parser.TRAINED_FILE, upload.MASTER_FILE)
PREVIEW_PATH = "/api/roster/preview"
UPLOAD_PATH = "/api/roster/upload"
BEARER_PATHS = {PREVIEW_PATH, UPLOAD_PATH}
# Transport des notifications après un import du référentiel (remplacé par les tests).
NOTIFY_TRANSPORT: watch_http.Transport = watch_http.urllib_transport

limits.ROUTE_LIMITS.append((re.compile(re.escape(PREVIEW_PATH) + "|" + re.escape(UPLOAD_PATH)), UPLOAD_LIMIT))


@dataclass
class Received:
    """Fichiers d'un envoi : exports en mémoire, master.mdb dans un fichier temporaire du dossier de données.
    master_ignored : master.mdb joint par un compte qui ne peut pas l'importer ; ni écrit sur disque ni ouvert."""
    exports: dict[str, bytes] = field(default_factory=dict)
    master: Path | None = None
    master_ignored: bool = False

    def discard(self) -> None:
        if self.master is not None:
            self.master.unlink(missing_ok=True)
            self.master = None


async def read_files(request: Request, data_dir: Path, keep_master: bool = True) -> Received:
    """Lit le multipart (champ files répété). 400 si un nom est inconnu, répété, ou si aucun fichier n'est joint.
    keep_master False (compte qui ne peut pas envoyer master.mdb) : master.mdb est noté mais ni écrit ni ouvert."""
    received = Received()
    form = await request.form(max_files=len(ALLOWED_FILES), max_fields=len(ALLOWED_FILES))
    try:
        for key, value in form.multi_items():
            if key != "files" or not isinstance(value, UploadFile):
                raise HTTPException(400, "Champ inattendu : seuls des fichiers « files » sont acceptés")
            name = value.filename or ""
            if name not in ALLOWED_FILES:
                raise HTTPException(400, f"Fichier refusé : {name[:80]!r} (attendus : {', '.join(ALLOWED_FILES)})")
            if name in received.exports or (name == upload.MASTER_FILE and (received.master is not None
                                                                          or received.master_ignored)):
                raise HTTPException(400, f"Fichier envoyé deux fois : {name}")
            if name == upload.MASTER_FILE and not keep_master:
                received.master_ignored = True
            elif name == upload.MASTER_FILE:
                received.master = await run_in_threadpool(_spool_master, value, data_dir)
            else:
                content = await value.read(upload.MAX_JSON_BYTES + 1)
                if len(content) > upload.MAX_JSON_BYTES:
                    raise HTTPException(413, f"{name} : fichier trop gros")
                received.exports[name] = content
    except BaseException:
        received.discard()
        raise
    finally:
        await form.close()
    if not received.exports and received.master is None and not received.master_ignored:
        received.discard()
        raise HTTPException(400, "Aucun fichier reçu (champ « files »)")
    return received


def _spool_master(value: UploadFile, data_dir: Path) -> Path:
    folder = pipeline.reference_dir(data_dir)
    handle = tempfile.NamedTemporaryFile(dir=folder, prefix="master.", suffix=".part", delete=False)
    try:
        with handle:
            value.file.seek(0)
            shutil.copyfileobj(value.file, handle, 1 << 20)
    except BaseException:
        Path(handle.name).unlink(missing_ok=True)
        raise
    return Path(handle.name)


async def authenticate(request: Request) -> tuple[dict[str, Any], str]:
    """(compte, origine de l'import) : jeton d'envoi si un en-tête Bearer est présent (session ignorée), session
    sinon. 401 si le jeton est absent, inconnu ou révoqué."""
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        token = header[7:].strip()

        def check(conn: sqlite3.Connection) -> dict[str, Any] | None:
            user = tokens.authenticate(conn, token)
            if user is not None:
                tokens.touch(conn, user["id"])
            return user
        user = await in_tx(request, check, write=True)
        if user is None:
            raise HTTPException(401, "Jeton d'envoi absent, invalide ou révoqué",
                                headers={"WWW-Authenticate": 'Bearer realm="Paddock"'})
        return user, "sync"
    return auth.current_user(request), "manual"


def may_send_master(user: dict[str, Any]) -> bool:
    return pipeline.may_upload(user["role"] == "admin")


def reference_block(user: dict[str, Any], received: Received, will_import: bool = False) -> dict[str, Any] | None:
    if received.master is None and not received.master_ignored:
        return None
    if received.master_ignored or not may_send_master(user):
        return {"status": "refused", "reason": pipeline.REFUSED}
    return {"status": "will_import"} if will_import else None


def process(db_path: Path, data_dir: Path, user: dict[str, Any], received: Received, origin: str,
            preview: bool) -> dict[str, Any]:
    """Traitement d'un envoi, dans un fil de travail. Exports d'abord (rien n'est écrit si un fichier est mal formé),
    puis master.mdb s'il est permis. Voie commune à /api/roster/* et à la page de dépôt (depot.py)."""
    try:
        if received.master is not None:
            try:
                pipeline.check_master(received.master)
            except pipeline.MasterError as exc:
                raise HTTPException(400, str(exc)) from None
        out: dict[str, Any] = {}
        if received.exports:
            try:
                with db.transaction(db_path, write=not preview) as conn:
                    if preview:
                        out = upload.preview_upload(conn, user["id"], received.exports)
                    else:
                        out = upload.receive_upload(conn, user["id"], received.exports, origin)
            except parser.ParseError as exc:
                raise HTTPException(400, str(exc)) from None
        out["not_handled"] = []
        block = reference_block(user, received, will_import=preview)
        if block is None and received.master is not None and not preview:
            try:
                block = pipeline.install_master(db_path, data_dir, received.master, move=True,
                                                notify_transport=NOTIFY_TRANSPORT)
            except pipeline.MasterError as exc:
                raise HTTPException(400, str(exc)) from None
            received.master = None
        out["reference"] = block
        return out
    finally:
        received.discard()


async def _send(request: Request, preview: bool) -> Response:
    user, origin = await authenticate(request)
    cfg = settings(request)
    received = await read_files(request, cfg.data_dir, keep_master=may_send_master(user))
    try:
        out = await db.run_db(process, cfg.db_path, cfg.data_dir, user, received, origin, preview)
    finally:
        received.discard()
    return JSONResponse(out)


async def preview_route(request: Request) -> Response:
    return await _send(request, preview=True)


async def upload_route(request: Request) -> Response:
    return await _send(request, preview=False)


@threaded
def token_state(request: Request) -> Response:
    user = auth.current_user(request)
    with tx(request) as conn:
        return JSONResponse(tokens.state(conn, user["id"]))


@threaded
def token_create(request: Request) -> Response:
    user = auth.current_user(request)
    with tx(request) as conn:
        token = tokens.create(conn, user["id"])
        state = tokens.state(conn, user["id"])
    return JSONResponse({**state, "token": token,
                         "note": "Jeton affiché une seule fois : le saisir dans le script de synchronisation "
                                 "(-SaveToken). Il ne sert qu'à l'envoi des fichiers du roster."},
                        status_code=201, headers={"Cache-Control": "no-store"})


@threaded
def token_revoke(request: Request) -> Response:
    user = auth.current_user(request)
    with tx(request) as conn:
        revoked = tokens.revoke(conn, user["id"])
    return JSONResponse({"revoked": revoked})


routes = [
    Route(PREVIEW_PATH, preview_route, methods=["POST"]),
    Route(UPLOAD_PATH, upload_route, methods=["POST"]),
    Route("/api/roster/token", token_state),
    Route("/api/roster/token", token_create, methods=["POST"]),
    Route("/api/roster/token", token_revoke, methods=["DELETE"]),
    *depot.routes,
]
