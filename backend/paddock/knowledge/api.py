"""Routes HTTP des textes de référence, réservées aux administrateurs (session, en-tête Origin contrôlé par le
middleware pour toute requête modifiante) :

- GET    /api/admin/docs                    : sources, documents importés, hôtes autorisés ;
- POST   /api/admin/docs/sources            : déclare une source {title, url, interval_days?, check?} et la vérifie
                                              aussitôt (check vaut vrai par défaut) ;
- PATCH  /api/admin/docs/sources/{id}       : {enabled?, interval_days?} ;
- DELETE /api/admin/docs/sources/{id}       : retire la source (les sections déjà importées restent) ;
- POST   /api/admin/docs/sources/{id}/check : vérification immédiate ;
- POST   /api/admin/docs/check              : vérification immédiate de toutes les sources activées ;
- POST   /api/admin/docs/upload             : envoi d'un fichier texte (multipart : title, version, date?, file),
                                              pour un document sans adresse publique.

Les vérifications (appel réseau) et les imports se font hors de la boucle d'événements.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime, timezone
from typing import Any

import anyio.to_thread
from pydantic import BaseModel, Field
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from paddock.core import auth, db, limits
from paddock.core.web import parse, path_id, settings
from paddock.knowledge import fetch, sources

UPLOAD_PATH = "/api/admin/docs/upload"
VERSION_MAX = 64
HIDDEN = ("content_sha256", "fetch_url")

limits.ROUTE_LIMITS.append((re.compile(re.escape(UPLOAD_PATH)), fetch.MAX_DOC_BYTES + 64 * limits.KIB))


class SourceCreate(BaseModel):
    title: str = Field(min_length=1, max_length=sources.TITLE_MAX)
    url: str = Field(min_length=1, max_length=fetch.MAX_URL)
    interval_days: int | None = None
    enabled: bool = True
    check: bool = True


class SourceUpdate(BaseModel):
    enabled: bool | None = None
    interval_days: int | None = None


def _out(source: dict[str, Any] | None) -> dict[str, Any] | None:
    return None if source is None else {k: v for k, v in source.items() if k not in HIDDEN}


def _state(db_path) -> dict[str, Any]:
    from paddock.knowledge.tools import documents
    with db.transaction(db_path, write=False) as conn:
        return {"sources": [_out(s) for s in sources.list_sources(conn)], "documents": documents(conn),
                "allowed_hosts": sorted(fetch.allowed_hosts()), "max_bytes": fetch.MAX_DOC_BYTES,
                "min_interval_days": sources.MIN_INTERVAL_DAYS, "default_interval_days": sources.DEFAULT_INTERVAL_DAYS}


def _source(db_path, source_id: int) -> dict[str, Any] | None:
    with db.transaction(db_path, write=False) as conn:
        return _out(sources.get_source(conn, source_id))


async def _offload(fn, *args, **kwargs):
    """Travail long (appel réseau, import) dans un fil, hors de la boucle d'événements."""
    return await anyio.to_thread.run_sync(lambda: fn(*args, **kwargs))


async def overview(request: Request) -> Response:
    auth.require_admin(request)
    return JSONResponse(await _offload(_state, settings(request).db_path))


async def create(request: Request) -> Response:
    user = auth.require_admin(request)
    data = await parse(request, SourceCreate)
    db_path = settings(request).db_path

    def work() -> dict[str, Any]:
        with db.transaction(db_path) as conn:
            source = sources.create_source(conn, data.title, data.url, interval_days=data.interval_days,
                                           enabled=data.enabled, created_by=user["id"])
        check = fetch.check_source(db_path, source["id"], manual=True) if data.check else None
        return {"source": _source(db_path, source["id"]), "check": check}
    try:
        out = await _offload(work)
    except sources.SourceExists as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    return JSONResponse(out, status_code=201)


async def update(request: Request) -> Response:
    auth.require_admin(request)
    data = await parse(request, SourceUpdate)
    source_id = path_id(request)
    db_path = settings(request).db_path

    def work() -> dict[str, Any]:
        with db.transaction(db_path) as conn:
            return _out(sources.update_source(conn, source_id, enabled=data.enabled, interval_days=data.interval_days))
    try:
        return JSONResponse(await _offload(work))
    except LookupError:
        raise HTTPException(404, "Source introuvable") from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


async def delete(request: Request) -> Response:
    auth.require_admin(request)
    source_id = path_id(request)
    db_path = settings(request).db_path

    def work() -> bool:
        with db.transaction(db_path) as conn:
            return sources.delete_source(conn, source_id)
    if not await _offload(work):
        raise HTTPException(404, "Source introuvable")
    return JSONResponse({"deleted": True, "note": "Les sections déjà importées restent consultables."})


async def check(request: Request) -> Response:
    auth.require_admin(request)
    source_id = path_id(request)
    db_path = settings(request).db_path
    try:
        result = await _offload(fetch.check_source, db_path, source_id, manual=True)
    except LookupError:
        raise HTTPException(404, "Source introuvable") from None
    return JSONResponse({"check": result, "source": await _offload(_source, db_path, source_id)})


async def check_all(request: Request) -> Response:
    auth.require_admin(request)
    db_path = settings(request).db_path
    results = await _offload(fetch.check_all, db_path)
    return JSONResponse({"results": results, **(await _offload(_state, db_path))})


def _field(form, name: str, required: bool = True, size: int = sources.TITLE_MAX) -> str | None:
    value = form.get(name)
    if value is not None and not isinstance(value, str):
        raise HTTPException(400, f"Champ « {name} » : texte attendu")
    text = " ".join((value or "").split())
    if required and not text:
        raise HTTPException(400, f"Champ « {name} » obligatoire")
    if len(text) > size:
        raise HTTPException(400, f"Champ « {name} » trop long ({size} caractères au plus)")
    return text or None


def decode_upload(content: bytes) -> str:
    """Texte d'un fichier envoyé : UTF-8 (marque d'ordre d'octets permise), sans octet nul, non vide."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(400, "Fichier refusé : texte UTF-8 attendu") from None
    if "\x00" in text:
        raise HTTPException(400, "Fichier refusé : contenu binaire (octet nul)")
    if not text.strip():
        raise HTTPException(400, "Fichier vide")
    return text


async def upload(request: Request) -> Response:
    auth.require_admin(request)
    form = await request.form(max_files=1, max_fields=4)
    try:
        title = _field(form, "title")
        version = _field(form, "version", size=VERSION_MAX)
        day = _field(form, "date", required=False, size=10)
        if day is not None:
            try:
                day = date.fromisoformat(day).isoformat()
            except ValueError:
                raise HTTPException(400, "Champ « date » : AAAA-MM-JJ") from None
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise HTTPException(400, "Fichier manquant (champ « file »)")
        content = await file.read(fetch.MAX_DOC_BYTES + 1)
        if len(content) > fetch.MAX_DOC_BYTES:
            raise HTTPException(413, f"Fichier trop gros ({fetch.MAX_DOC_BYTES // (1024 * 1024)} Mio au plus)")
    finally:
        await form.close()
    db_path = settings(request).db_path

    def work() -> dict[str, Any]:
        text = decode_upload(content)
        with db.transaction(db_path) as conn:
            result = fetch.import_text(conn, text, title=title, version=version, source_date=day,
                                       now=datetime.now(timezone.utc))
        if result["alert_id"] is not None:
            conn = db.connect(db_path)
            try:
                fetch.notify_changes(conn)
            finally:
                conn.close()
        return {"title": title, "version": version, **result}
    try:
        return JSONResponse(await _offload(work))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except sqlite3.IntegrityError:
        raise HTTPException(400, "Import impossible : document incohérent") from None


routes = [
    Route("/api/admin/docs", overview),
    Route("/api/admin/docs/sources", create, methods=["POST"]),
    Route("/api/admin/docs/sources/{id:int}", update, methods=["PATCH"]),
    Route("/api/admin/docs/sources/{id:int}", delete, methods=["DELETE"]),
    Route("/api/admin/docs/sources/{id:int}/check", check, methods=["POST"]),
    Route("/api/admin/docs/check", check_all, methods=["POST"]),
    Route(UPLOAD_PATH, upload, methods=["POST"]),
]
