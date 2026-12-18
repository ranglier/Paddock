"""Application ASGI : assemble le socle (comptes, connecteur), les domaines et l'interface.

Point d'entrée : `uvicorn paddock.app:app_factory --factory`. Reprise de Maze (backend/maze/app.py) : voir
core/PROVENANCE.md.
"""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import importlib
import importlib.util
import logging
import os
import pkgutil
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.routing import BaseRoute, Mount, Route
from starlette.staticfiles import StaticFiles

import paddock
from paddock.core import accounts, bridge, connector, db, limits, mcp, middleware, oauth, throttle, updater
from paddock.core.config import Settings, check_server, load_settings
from paddock.art import images as art_images
from paddock.core.web import RequestValidationError
from paddock.knowledge import fetch as doc_fetch
from paddock.ref import pipeline
from paddock.watch import versions

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("paddock")

# Un seul serveur par dossier de données : verrou fcntl.flock tenu tant que le serveur tourne (libéré par le système
# même après un arrêt brutal). Les commandes (create-admin, backup) ne le prennent pas.
LOCK_FILE = ".paddock.lock"
# Routes appelées sans cookie, par des serveurs qui n'envoient pas d'en-tête Origin (contrôle de l'origine exempté).
NO_COOKIE_PATHS = {"/mcp", "/oauth/token"}


class DataDirLocked(RuntimeError):
    """Un autre serveur Paddock utilise déjà ce dossier de données."""


def lock_data_dir(data_dir: Path) -> IO[str]:
    path = data_dir / LOCK_FILE
    handle = path.open("a+", encoding="utf-8")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        raise DataDirLocked(f"Un autre serveur Paddock utilise déjà le dossier de données {data_dir} : un seul "
                            "serveur par dossier (pas de --workers 2, pas de second conteneur sur le même volume).") \
            from None
    handle.seek(0)
    handle.truncate()
    handle.write(f"{os.getpid()}\n")
    handle.flush()
    return handle


@dataclass
class Domains:
    routes: list[BaseRoute] = field(default_factory=list)
    bearer_paths: set[str] = field(default_factory=set)


def load_domains() -> Domains:
    """Importe les modules des domaines (paddock/<domaine>/tools.py : déclarations auprès de core.toolkit ;
    paddock/<domaine>/api.py : liste `routes` de routes HTTP, protégées par la session sous /api/, et ensemble
    facultatif BEARER_PATHS de routes qui acceptent aussi le jeton propre du domaine). Un module absent est ignoré ;
    une erreur d'import empêche le démarrage."""
    found = Domains()
    for info in pkgutil.iter_modules(paddock.__path__):
        if not info.ispkg or info.name == "core":
            continue
        for part in ("tools", "api"):
            name = f"paddock.{info.name}.{part}"
            if importlib.util.find_spec(name) is None:
                continue
            module = importlib.import_module(name)
            if part == "api":
                found.routes.extend(getattr(module, "routes", []))
                found.bearer_paths |= set(getattr(module, "BEARER_PATHS", ()))
    return found


def create_app(cfg: Settings | None = None) -> Starlette:
    cfg = cfg or load_settings()
    check_server(cfg)
    lock = lock_data_dir(cfg.data_dir)
    try:
        db.migrate(cfg.db_path)
        throttle.load_known(cfg.db_path)
        removed = pipeline.clean_leftovers(cfg.data_dir)
        if removed:
            log.warning("Référentiel : %s fichier(s) reçu(s) incomplet(s) retiré(s) (arrêt pendant un envoi)", removed)
        domains = load_domains()
        mcp.check_registries()
        return _build_app(cfg, lock, domains)
    except BaseException:
        lock.close()
        raise


async def health(request: Request) -> Response:
    return JSONResponse({"status": "ok"})


def _build_app(cfg: Settings, lock: IO[str], domains: Domains) -> Starlette:
    index_file = cfg.static_dir / "index.html"

    async def spa(request: Request) -> Response:
        path = request.path_params.get("path", "")
        if path.startswith("api/"):
            raise HTTPException(404, "Route inconnue")
        candidate = (cfg.static_dir / path).resolve()
        if path and cfg.static_dir in candidate.parents and candidate.is_file():
            return FileResponse(candidate)
        if index_file.is_file():
            return FileResponse(index_file, headers={"Cache-Control": "no-cache"})
        return HTMLResponse("<p>Interface non construite : lancez la construction du frontend.</p>", 503)

    routes: list[BaseRoute] = [
        Route("/api/health", health),
        *accounts.routes,
        *connector.routes,
        *updater.routes,
        *bridge.routes,
        *domains.routes,
        *oauth.routes,
        *mcp.routes,
    ]
    assets_dir = cfg.static_dir / "assets"
    if assets_dir.is_dir():
        routes.append(Mount("/assets", StaticFiles(directory=assets_dir), name="assets"))
    routes.append(Route("/{path:path}", spa))

    async def http_error(request: Request, exc: HTTPException) -> Response:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)

    async def validation_error(request: Request, exc: RequestValidationError) -> Response:
        return JSONResponse({"detail": "Données invalides", "errors": exc.errors}, status_code=422)

    async def database_error(request: Request, exc: sqlite3.OperationalError) -> Response:
        if db.is_busy(exc):
            log.warning("%s %s : base occupée (%s)", request.method, request.url.path, exc)
            return JSONResponse({"detail": db.BUSY_MESSAGE}, status_code=503, headers={"Retry-After": "2"})
        raise exc

    async def overflow_error(request: Request, exc: OverflowError) -> Response:
        return JSONResponse({"detail": "Nombre hors limites"}, status_code=400)

    middleware_stack = [
        Middleware(middleware.SecurityHeadersMiddleware),
        Middleware(middleware.ProxyCheckMiddleware),
        Middleware(limits.BodyLimitMiddleware),
        Middleware(middleware.OriginCheckMiddleware, public_url=cfg.public_url, exempt_paths=NO_COOKIE_PATHS,
                   bearer_paths=domains.bearer_paths),
        Middleware(SessionMiddleware, secret_key=cfg.secret_key, session_cookie="paddock_session",
                   max_age=cfg.session_days * 86400, same_site="lax", https_only=cfg.cookie_secure),
        Middleware(middleware.AuthMiddleware, db_path=cfg.db_path, public_paths=accounts.PUBLIC_PATHS,
                   bearer_paths=domains.bearer_paths),
    ]

    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette):
        # Veille des versions du jeu (watch/versions.py) : relit son réglage à chaque réveil (Administration >
        # Réglages, ou PADDOCK_WATCH_ENABLED qui prime) ; coupée, elle ne fait aucun appel.
        # Documents de référence (knowledge/fetch.py) : ne vérifie que les sources déclarées et activées.
        # Illustrations (art/images.py) : préchargement lent, sans effet avec PADDOCK_ART_PRELOAD=false.
        tasks = {
            "paddock-veille": asyncio.create_task(versions.run_forever(cfg.db_path), name="paddock-veille"),
            "paddock-documents": asyncio.create_task(doc_fetch.run_forever(cfg.db_path), name="paddock-documents"),
            "paddock-images": asyncio.create_task(art_images.run_preload(cfg.db_path, cfg.data_dir),
                                                  name="paddock-images"),
        }
        app.state.background_tasks = tasks
        try:
            yield
        finally:
            for task in tasks.values():
                task.cancel()
            for task in tasks.values():
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            lock.close()

    app = Starlette(
        routes=routes,
        middleware=middleware_stack,
        exception_handlers={HTTPException: http_error, RequestValidationError: validation_error,
                            OverflowError: overflow_error, sqlite3.OperationalError: database_error},
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.untrusted_proxy = None
    app.state.data_lock = lock
    log.info("Paddock prêt : données dans %s", cfg.data_dir)
    return app


def app_factory() -> Starlette:
    """Point d'entrée uvicorn : `uvicorn paddock.app:app_factory --factory`."""
    return create_app()
