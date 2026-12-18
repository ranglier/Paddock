"""Pont HTTP générique entre l'interface et les registres de core/toolkit.py (kinds et outils des domaines).

Routes (toutes sous /api/, donc protégées par la session ; le compte servi est celui de la session) :
- GET  /api/k/{kind}?offset=&limit=&sort=&direction=&<filtres>   Kind.list ; {"items", "total", "sort", ...}
- GET  /api/k/{kind}/{id}                       Kind.get
- GET  /api/search?q=&kinds=a,b&limit=          Kind.search des kinds demandés (tous par défaut) ; {"items": [...]}
- POST /api/t/{tool}  (arguments en JSON)       Tool.handler ; réponse = résultat de l'outil
- GET  /api/registry                            kinds (nom, portée, description, filtres, tris), outils visibles
- GET  /api/overview                            même contenu que l'outil overview du connecteur

Mêmes règles que le connecteur (mcp.py) : transaction en lecture seule sauf outil write=True, admin_only appliqué,
compte jamais pris dans un paramètre. Le contrôle de l'origine des POST est fait par le middleware. L'interrupteur
du connecteur ne s'applique pas ici (il coupe Claude, pas l'interface) et les appels ne vont pas au journal du
connecteur. Erreurs : {"detail": "message en français"} avec 400 (ToolError, paramètre invalide), 403 (outil
réservé), 404 (kind ou outil inconnu, toolkit.NotFound), 409 (toolkit.Conflict : révision périmée).
"""

from __future__ import annotations

import logging
import sqlite3
from typing import Any

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from . import auth, connector, db, mcp, toolkit
from .toolkit import ToolError
from .web import loads, settings, threaded

log = logging.getLogger("paddock.bridge")

PAGE_PARAMS = ("offset", "limit", "sort", "direction")


def _kind(name: str) -> toolkit.Kind:
    kind = toolkit.KINDS.get(name)
    if kind is None:
        raise HTTPException(404, f"Famille de données inconnue : {name}")
    return kind


def _run(request: Request, work, write: bool = False) -> Any:
    """work(ctx, user) dans une transaction ; NotFound -> 404, Conflict -> 409, autre ToolError -> 400, écriture
    interdite -> 500 explicite."""
    user = auth.current_user(request)
    path = settings(request).db_path
    try:
        with db.transaction(path, write=write) as conn:
            return work(mcp.context(conn, user, path, connector.public_base(request)), user)
    except toolkit.NotFound as exc:
        raise HTTPException(404, str(exc)) from None
    except toolkit.Conflict as exc:
        raise HTTPException(409, str(exc)) from None
    except ToolError as exc:
        raise HTTPException(400, str(exc)) from None
    except sqlite3.OperationalError as exc:
        if "readonly" in str(exc) or "query_only" in str(exc):
            log.warning("Pont HTTP %s : écriture tentée dans une transaction en lecture seule", request.url.path)
            raise HTTPException(500, mcp.READ_ONLY) from None
        raise


def _int_param(request: Request, name: str, default: int) -> int:
    raw = request.query_params.get(name)
    if raw in (None, ""):
        return default
    try:
        return int(raw)
    except ValueError:
        raise HTTPException(400, f"{name} doit être un entier") from None


@threaded
def kind_list(request: Request) -> Response:
    kind = _kind(request.path_params["kind"])
    filters = {k: v for k, v in request.query_params.items() if k not in PAGE_PARAMS}
    offset = max(0, _int_param(request, "offset", 0))
    limit = toolkit.clamp_limit(_int_param(request, "limit", toolkit.DEFAULT_LIMIT))
    args = {"kind": kind.name, "filters": filters, "offset": offset, "limit": limit,
            "sort": request.query_params.get("sort"), "direction": request.query_params.get("direction")}
    return JSONResponse(_run(request, lambda ctx, user: mcp.GENERICS["list"].handler(ctx, args, user)))


@threaded
def kind_get(request: Request) -> Response:
    kind = _kind(request.path_params["kind"])
    ident = request.path_params["id"]
    return JSONResponse(_run(request, lambda ctx, user: kind.get(ctx, ident)))


@threaded
def search(request: Request) -> Response:
    args: dict[str, Any] = {"query": request.query_params.get("q", ""),
                            "limit": _int_param(request, "limit", toolkit.DEFAULT_LIMIT)}
    wanted = request.query_params.get("kinds")
    if wanted:
        args["kinds"] = [k.strip() for k in wanted.split(",") if k.strip()]
    out = _run(request, lambda ctx, user: mcp.GENERICS["search"].handler(ctx, args, user))
    return JSONResponse({"items": out["results"], "searched": out["searched"], "found": out["found"],
                         "truncated": out["truncated"]})


@threaded
def call_tool(request: Request) -> Response:
    name = request.path_params["tool"]
    tool = toolkit.TOOLS.get(name)
    if tool is None:
        raise HTTPException(404, f"Outil inconnu : {name}")
    user = auth.current_user(request)
    if tool.admin_only and not mcp.is_admin(user):
        raise HTTPException(403, mcp.ADMIN_ONLY)
    args = loads(request.state.body)
    if not isinstance(args, dict):
        raise HTTPException(400, "Les arguments doivent former un objet JSON")
    return JSONResponse(_run(request, lambda ctx, _user: tool.handler(ctx, args), write=mcp.holds_write_lock(tool)))


async def registry(request: Request) -> Response:
    user = auth.current_user(request)
    kinds = [{"name": k.name, "scope": k.scope, "description": k.description, "filters": k.filters,
              "sorts": toolkit.describe_sorts(k)}
             for k in sorted(toolkit.KINDS.values(), key=lambda k: k.name)]
    tools = [{"name": t.name, "description": t.description, "input_schema": t.input_schema, "write": t.write,
              "admin_only": t.admin_only} for t in mcp.visible_tools(mcp.is_admin(user))]
    return JSONResponse({"kinds": kinds, "tools": tools})


@threaded
def overview(request: Request) -> Response:
    return JSONResponse(_run(request, lambda ctx, user: mcp.GENERICS["overview"].handler(ctx, {}, user)))


routes = [
    Route("/api/k/{kind:str}", kind_list),
    Route("/api/k/{kind:str}/{id:str}", kind_get),
    Route("/api/search", search),
    Route("/api/t/{tool:str}", call_tool, methods=["POST"]),
    Route("/api/registry", registry),
    Route("/api/overview", overview),
]
