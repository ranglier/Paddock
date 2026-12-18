"""Routes HTTP des illustrations (docs/fr/images.md). Toutes sous /api/, donc derrière la session :

- GET  /api/art/{kind}/{id}/{variant}  image WebP (kind : uma, support_card ; variant : thumb, full), servie du cache
                                       ou téléchargée une fois ; 400 paramètre invalide, 404 identifiant inconnu du
                                       référentiel ou image absente de la source, 503 récupération impossible
                                       maintenant (message, Retry-After s'il est connu) ;
- GET  /api/admin/art                  état du cache et de la source (administrateurs) ;
- PUT  /api/admin/art                  {enabled} : interrupteur de l'instance (administrateurs) ;
- POST /api/admin/art/reset            {missing?} : oublie les échecs (et les absences) (administrateurs).

Le téléchargement se fait dans un fil à part, hors de la boucle d'événements et des fils réservés à SQLite.
"""

from __future__ import annotations

import asyncio
import functools
import math
import weakref
from datetime import datetime, timezone
from typing import Any

import anyio
import anyio.to_thread
from pydantic import BaseModel
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from paddock.art import images
from paddock.core import auth
from paddock.core.web import parse, settings

# Fils de travail des images : à part de ceux de SQLite et du pool commun d'anyio.
ART_THREADS = 6
CACHE_OK = "private, max-age=604800"
CACHE_MISSING = "private, max-age=3600"
_limiters: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def _limiter() -> anyio.CapacityLimiter:
    loop = asyncio.get_running_loop()
    limiter = _limiters.get(loop)
    if limiter is None:
        limiter = _limiters[loop] = anyio.CapacityLimiter(ART_THREADS)
    return limiter


async def _offload(fn, *args, **kwargs):
    return await anyio.to_thread.run_sync(functools.partial(fn, *args, **kwargs), limiter=_limiter())


def _error(status: int, detail: str, cache: str, retry_until: datetime | None = None) -> Response:
    headers = {"Cache-Control": cache}
    if retry_until is not None:
        seconds = math.ceil((retry_until - datetime.now(timezone.utc)).total_seconds())
        headers["Retry-After"] = str(max(1, seconds))
    return JSONResponse({"detail": detail}, status_code=status, headers=headers)


def _load(db_path, data_dir, kind: str, ref_id: int, variant: str) -> tuple[images.Served, bytes]:
    served = images.get_image(db_path, data_dir, kind, ref_id, variant)
    return served, served.path.read_bytes()


async def image(request: Request) -> Response:
    try:
        kind, ref_id, variant = images.check_params(request.path_params["kind"], request.path_params["id"],
                                                    request.path_params["variant"])
    except images.BadRequest as exc:
        raise HTTPException(400, str(exc)) from None
    cfg = settings(request)
    try:
        served, body = await _offload(_load, cfg.db_path, cfg.data_dir, kind, ref_id, variant)
    except images.UnknownId as exc:
        return _error(404, str(exc), CACHE_MISSING)
    except images.Missing:
        return _error(404, "Illustration absente de la source", CACHE_MISSING)
    except images.Unavailable as exc:
        return _error(503, f"Illustration indisponible : {exc}", "no-store", exc.retry_until)
    headers = {"Cache-Control": CACHE_OK, "ETag": served.etag, "X-Content-Type-Options": "nosniff",
               "X-Paddock-Art": "thumb" if served.fallback else variant}
    if served.etag in (request.headers.get("if-none-match") or ""):
        return Response(status_code=304, headers=headers)
    return Response(body, media_type="image/webp", headers=headers)


class Switch(BaseModel):
    enabled: bool


class ResetBody(BaseModel):
    missing: bool = False


def _state(request: Request) -> dict[str, Any]:
    cfg = settings(request)
    return images.state(cfg.db_path, cfg.data_dir)


async def admin_state(request: Request) -> Response:
    auth.require_admin(request)
    return JSONResponse(await _offload(_state, request))


async def admin_switch(request: Request) -> Response:
    auth.require_admin(request)
    data = await parse(request, Switch)
    await _offload(images.set_enabled, settings(request).db_path, data.enabled)
    return JSONResponse(await _offload(_state, request))


async def admin_reset(request: Request) -> Response:
    auth.require_admin(request)
    data = await parse(request, ResetBody)
    await _offload(images.reset, settings(request).db_path, data.missing)
    return JSONResponse(await _offload(_state, request))


routes = [
    Route("/api/art/{kind:str}/{id:str}/{variant:str}", image, methods=["GET"]),
    Route("/api/admin/art", admin_state, methods=["GET"]),
    Route("/api/admin/art", admin_switch, methods=["PUT"]),
    Route("/api/admin/art/reset", admin_reset, methods=["POST"]),
]
