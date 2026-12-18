"""Serveur MCP de Paddock (connecteur Claude) : POST /mcp, transport « Streamable HTTP » sans état, JSON-RPC 2.0.

Repris de Maze (transport de backend/maze/mcp.py) : voir PROVENANCE.md. Chaque requête porte un jeton OAuth
(oauth.py) ; le compte servi vient uniquement de ce jeton. Outils publiés :
- génériques : overview, search, list, get, construits sur les registres de core/toolkit.py (KINDS) ;
- propres aux domaines : chaque Tool de toolkit.TOOLS ;
- ping : outil de test, renvoie le compte du jeton.
Le socle ouvre la transaction : lecture seule pour les outils génériques et les Tool write=False, écriture sinon.
Il remplit le contexte (compte, rôle, chemin de la base) et applique admin_only : un outil réservé n'est publié
qu'aux administrateurs et refusé aux autres comptes. Le pont HTTP (bridge.py) suit les mêmes règles.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from . import connector, db, guide, toolkit
from .toolkit import ToolContext, ToolError
from .web import in_tx, settings

log = logging.getLogger("paddock.mcp")

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MAX_BATCH = 20
# Au-delà, résultat refusé avec un message plutôt qu'un échec du client (les clients MCP plafonnent un résultat).
RESULT_MAX = 80_000
SEARCH_MAX = 50
SUSPENDED = "L'accès de Claude à Paddock est suspendu sur cette instance. Un administrateur peut le réactiver."
READ_ONLY = "Outil en lecture seule : écriture refusée."
ADMIN_ONLY = "Outil réservé à un administrateur de l'instance."
INTERNAL = "Erreur interne de Paddock (voir le journal du serveur)."


@dataclass(frozen=True)
class Generic:
    """Outil publié par le socle. handler(ctx, args, user) ; write=False : transaction en lecture seule."""
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[ToolContext, dict[str, Any], dict[str, Any]], dict[str, Any]]
    write: bool = False


# --- Outils génériques ----------------------------------------------------------------------------

def _kind(args: dict[str, Any]) -> toolkit.Kind:
    name = args.get("kind")
    kind = toolkit.KINDS.get(name) if isinstance(name, str) else None
    if kind is None:
        known = ", ".join(sorted(toolkit.KINDS)) or "aucune"
        raise ToolError(f"kind inconnu : {name!r} (familles disponibles : {known})")
    return kind


def _offset(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        raise ToolError("offset doit être un entier positif") from None


def visible_tools(is_admin: bool) -> list[toolkit.Tool]:
    """Outils de domaine visibles d'un compte (admin_only : administrateurs seulement), par nom."""
    return [t for _, t in sorted(toolkit.TOOLS.items()) if is_admin or not t.admin_only]


def freshness_of(ctx: ToolContext, kind: toolkit.Kind) -> dict[str, Any] | None:
    if kind.freshness is None:
        return None
    try:
        return kind.freshness(ctx)
    except Exception:  # noqa: BLE001 - une fraîcheur illisible ne doit pas priver Claude du reste
        log.exception("Fraîcheur du kind %s", kind.name)
        return None


def status_blocks(ctx: ToolContext) -> dict[str, Any]:
    """Blocs d'état des domaines (toolkit.OVERVIEW) ; None pour un bloc en erreur."""
    out: dict[str, Any] = {}
    for name, fn in sorted(toolkit.OVERVIEW.items()):
        try:
            out[name] = fn(ctx)
        except Exception:  # noqa: BLE001
            log.exception("Bloc d'état %s de overview", name)
            out[name] = None
    return out


def _overview(ctx: ToolContext, args: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    kinds = {}
    for kind in sorted(toolkit.KINDS.values(), key=lambda k: k.name):
        try:
            total = kind.list(ctx, {}, 0, 1).get("total")
        except ToolError:
            total = None
        entry = {"scope": kind.scope, "description": kind.description, "filters": kind.filters, "total": total,
                 "sorts": [s.key for s in kind.sorts]}
        fresh = freshness_of(ctx, kind)
        if fresh is not None:
            entry["freshness"] = fresh
        kinds[kind.name] = entry
    return {"account": {"id": user["id"], "username": user["username"], "display_name": user["display_name"]},
            "kinds": kinds, "tools": [t.name for t in visible_tools(ctx.is_admin)],
            "status": status_blocks(ctx),
            "guide": f"Règles et détail des familles : ressource {guide.GUIDE_URI}"}


def _search(ctx: ToolContext, args: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    query = args.get("query")
    if not isinstance(query, str) or not query.strip():
        raise ToolError("query est obligatoire")
    wanted = args.get("kinds")
    if wanted is not None and (not isinstance(wanted, list) or not all(isinstance(k, str) for k in wanted)):
        raise ToolError("kinds doit être une liste de noms de familles")
    limit = min(toolkit.clamp_limit(args.get("limit", toolkit.DEFAULT_LIMIT)), SEARCH_MAX)
    kinds = [toolkit.KINDS[k] for k in (wanted or sorted(toolkit.KINDS)) if k in toolkit.KINDS]
    per_kind: list[tuple[str, list[dict[str, Any]]]] = []
    for kind in kinds:
        if kind.search is None:
            continue
        per_kind.append((kind.name, toolkit.search_items(kind.search(ctx, query.strip(), limit))))
    results, counts = merge_search(per_kind, limit)
    return {"results": results, "searched": [name for name, _ in per_kind], "found": counts,
            "truncated": sum(counts.values()) > len(results)}


def merge_search(per_kind: list[tuple[str, list[dict[str, Any]]]], limit: int) -> tuple[list[dict[str, Any]], dict]:
    """Résultats pris tour à tour dans chaque kind (aucun ne prend toute la place), et nombre trouvé par kind
    (borné par la limite demandée à chaque kind)."""
    out: list[dict[str, Any]] = []
    depth = 0
    while len(out) < limit and any(depth < len(items) for _, items in per_kind):
        for _, items in per_kind:
            if depth < len(items) and len(out) < limit:
                out.append(items[depth])
        depth += 1
    return out, {name: len(items) for name, items in per_kind}


def _list(ctx: ToolContext, args: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    kind = _kind(args)
    filters = args.get("filters") or {}
    if not isinstance(filters, dict):
        raise ToolError("filters doit être un objet")
    unknown = sorted(set(filters) - set(kind.filters))
    if unknown:
        known = ", ".join(sorted(kind.filters)) or "aucun"
        raise ToolError(f"Filtre(s) inconnu(s) pour {kind.name} : {', '.join(unknown)} (filtres : {known})")
    choice = toolkit.resolve_sort(kind, args.get("sort"), args.get("direction"))
    offset, limit = _offset(args.get("offset")), toolkit.clamp_limit(args.get("limit", toolkit.DEFAULT_LIMIT))
    out = kind.list(ctx, filters, offset, limit, sort=choice) if choice else kind.list(ctx, filters, offset, limit)
    return {"kind": kind.name, "offset": offset, "limit": limit, **out, "sort": toolkit.sort_summary(choice)}


def _get(ctx: ToolContext, args: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    kind = _kind(args)
    if args.get("id") in (None, ""):
        raise ToolError("id est obligatoire")
    return kind.get(ctx, args["id"])


def _ping(ctx: ToolContext, args: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    return {"account": user["username"], "display_name": user["display_name"]}


_KIND_ARG = {"type": "string", "description": "famille de données (voir overview)"}
GENERICS: dict[str, Generic] = {g.name: g for g in (
    Generic("overview", "État du compte connecté : familles de données disponibles, volumes, outils propres.",
            {"type": "object", "properties": {}}, _overview),
    Generic("search", "Recherche plein texte dans les familles de données (toutes, ou celles de kinds). Résultats "
            "pris tour à tour dans chaque famille ; found : nombre trouvé par famille (borné par limit), pour "
            "relancer avec kinds.",
            {"type": "object", "properties": {
                "query": {"type": "string"},
                "kinds": {"type": "array", "items": {"type": "string"}},
                "limit": {"type": "integer", "minimum": 1, "maximum": SEARCH_MAX}},
             "required": ["query"]}, _search),
    Generic("list", "Liste paginée d'une famille de données, avec ses filtres et un tri facultatif (clés de tri "
            "de la famille : overview ou le guide ; sans tri, ordre par défaut de la famille). Le tri porte sur toute "
            "la liste filtrée, avant la pagination ; égalités départagées par identifiant ; valeurs absentes en "
            "dernier.",
            {"type": "object", "properties": {
                "kind": _KIND_ARG,
                "filters": {"type": "object"},
                "sort": {"type": "string", "description": "clé de tri de la famille (sorts dans overview)"},
                "direction": {"type": "string", "enum": list(toolkit.SORT_DIRECTIONS),
                              "description": "sens : asc ou desc ; par défaut celui de la clé"},
                "offset": {"type": "integer", "minimum": 0},
                "limit": {"type": "integer", "minimum": 1, "maximum": toolkit.MAX_LIMIT}},
             "required": ["kind"]}, _list),
    Generic("get", "Un objet complet d'une famille de données, par son identifiant.",
            {"type": "object", "properties": {"kind": _KIND_ARG, "id": {"type": ["string", "integer"]}},
             "required": ["kind", "id"]}, _get),
    Generic("ping", "Outil de test : renvoie le compte Paddock connecté.",
            {"type": "object", "properties": {}}, _ping),
)}


def check_registries() -> None:
    """Au démarrage : un outil d'un domaine ne peut pas porter le nom d'un outil du socle."""
    clash = sorted(set(GENERICS) & set(toolkit.TOOLS))
    if clash:
        raise RuntimeError(f"Outil(s) de domaine au nom réservé par le socle : {', '.join(clash)}")


def is_admin(user: dict[str, Any]) -> bool:
    return user.get("role") == "admin"


def _published(user: dict[str, Any]) -> list[dict[str, Any]]:
    tools = [*GENERICS.values(), *(t for t in visible_tools(is_admin(user)) if t.name not in GENERICS)]
    return [{"name": t.name, "description": t.description, "inputSchema": t.input_schema,
             "annotations": {"readOnlyHint": not t.write}} for t in tools]


# --- Appel d'un outil -------------------------------------------------------------------------------

def _text_result(data: Any, is_error: bool = False) -> dict[str, Any]:
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, default=str)
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _target(args: dict[str, Any]) -> str:
    parts = [f"{k}={args[k]}" for k in ("kind", "id", "query") if isinstance(args.get(k), (str, int))]
    return " ".join(parts)[:200]


def context(conn: sqlite3.Connection, user: dict[str, Any], path, base_url: str | None = None) -> ToolContext:
    """Contexte d'un appel au nom d'un compte (connecteur ou pont HTTP)."""
    return ToolContext(conn=conn, account_id=user["id"], db_path=path, is_admin=is_admin(user), base_url=base_url)


def holds_write_lock(tool: Generic | toolkit.Tool) -> bool:
    """Transaction du socle en écriture : outil write=True, sauf outil outbound (il écrit par ses propres
    transactions, voir toolkit.Tool)."""
    return tool.write and not getattr(tool, "outbound", False)


def check_admin(user: dict[str, Any], tool: Generic | toolkit.Tool) -> None:
    if getattr(tool, "admin_only", False) and not is_admin(user):
        raise ToolError(ADMIN_ONLY)


def _run(path, user: dict[str, Any], tool: Generic | toolkit.Tool, args: dict[str, Any],
         base_url: str | None = None) -> dict[str, Any]:
    """Appelle l'outil et sérialise son résultat avant la fin de la transaction : un résultat trop volumineux lève
    ToolError, ce qui annule l'écriture d'un outil write=True au lieu de la valider puis d'annoncer un échec (revue
    de sécurité, A7)."""
    check_admin(user, tool)
    with db.transaction(path, write=holds_write_lock(tool)) as conn:
        if not connector.is_enabled(conn):
            raise ToolError(SUSPENDED)
        ctx = context(conn, user, path, base_url)
        result = tool.handler(ctx, args, user) if isinstance(tool, Generic) else tool.handler(ctx, args)
        out = _text_result(result)
        size = len(out["content"][0]["text"])
        if size > RESULT_MAX:
            written = " ; rien n'a été écrit" if holds_write_lock(tool) else ""
            raise ToolError(f"Résultat trop volumineux ({size} caractères){written} : préciser la demande "
                            "(filtres, pagination).")
        return out


async def _call_tool(request: Request, user: dict[str, Any], name: str, args: dict[str, Any]) -> dict[str, Any]:
    tool = GENERICS.get(name) or toolkit.TOOLS.get(name)
    path = settings(request).db_path
    try:
        out = await db.run_db(_run, path, user, tool, args, connector.public_base(request),
                              write=holds_write_lock(tool))
        ok, detail = True, ""
    except ToolError as exc:
        out, ok, detail = _text_result(str(exc), True), False, str(exc)
    except sqlite3.OperationalError as exc:
        if "readonly" in str(exc) or "query_only" in str(exc):
            log.warning("Outil MCP %s : écriture tentée dans une transaction en lecture seule", name)
            out, ok, detail = _text_result(READ_ONLY, True), False, READ_ONLY
        elif db.is_busy(exc):
            out, ok, detail = _text_result(db.BUSY_MESSAGE, True), False, db.BUSY_MESSAGE
        else:
            log.exception("Outil MCP %s", name)
            out, ok, detail = _text_result(INTERNAL, True), False, "Erreur interne"
    except Exception:  # noqa: BLE001 - une panne d'un outil ne doit pas couper la connexion de Claude
        log.exception("Outil MCP %s", name)
        out, ok, detail = _text_result(INTERNAL, True), False, "Erreur interne"

    def journal() -> None:
        with db.transaction(path, timeout=db.LOOP_TIMEOUT * 4) as conn:
            connector.log_action(conn, user["id"], name, _target(args), ok, detail)
    try:
        await db.run_db(journal)
    except sqlite3.OperationalError as exc:
        if not db.is_busy(exc):
            raise
        log.warning("Journal du connecteur : base occupée, appel %s non journalisé", name)
    return out


# --- Protocole ---------------------------------------------------------------------------------

def _rpc_error(rid: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def _ok(rid: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": rid, "result": result}


async def _handle(request: Request, user: dict[str, Any], message: Any) -> dict[str, Any] | None:
    if isinstance(message, dict) and "method" not in message and ("result" in message or "error" in message):
        return None   # réponse du client (ce serveur n'envoie aucune requête) : 202 sans corps
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return _rpc_error(message.get("id") if isinstance(message, dict) else None, -32600, "Requête invalide")
    rid, method = message.get("id"), message["method"]
    params = message.get("params") or {}
    if "id" not in message:   # notification : pas de réponse
        return None
    if not isinstance(params, dict):
        return _rpc_error(rid, -32602, "Paramètres invalides")
    if method == "initialize":
        asked = params.get("protocolVersion")
        return _ok(rid, {
            "protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
            "capabilities": {"tools": {"listChanged": False}, "resources": {"subscribe": False,
                                                                            "listChanged": False}},
            "serverInfo": {"name": "paddock", "title": "Paddock", "version": settings(request).version},
            "instructions": guide.INSTRUCTIONS,
        })
    if method == "ping":
        return _ok(rid, {})
    if method == "tools/list":
        return _ok(rid, {"tools": _published(user)})
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        if not isinstance(name, str) or (name not in GENERICS and name not in toolkit.TOOLS):
            return _rpc_error(rid, -32602, f"Outil inconnu : {name}")
        if not isinstance(args, dict):
            return _rpc_error(rid, -32602, "Arguments invalides")
        return _ok(rid, await _call_tool(request, user, name, args))
    if method == "resources/list":
        return _ok(rid, {"resources": [{"uri": guide.GUIDE_URI, "name": "guide", "title": "Guide du connecteur",
                                        "mimeType": "text/markdown"}]})
    if method == "resources/templates/list":
        return _ok(rid, {"resourceTemplates": []})
    if method == "resources/read":
        if params.get("uri") != guide.GUIDE_URI:
            return _rpc_error(rid, -32002, "Ressource inconnue")
        return _ok(rid, {"contents": [{"uri": guide.GUIDE_URI, "mimeType": "text/markdown",
                                       "text": guide.guide_text()}]})
    return _rpc_error(rid, -32601, f"Méthode inconnue : {method}")


def _unauthorized(request: Request, error: str | None) -> Response:
    base = connector.public_base(request)
    challenge = f'Bearer realm="Paddock", resource_metadata="{base}/.well-known/oauth-protected-resource/mcp"'
    if error:
        challenge += f', error="{error}"'
    return JSONResponse({"detail": "Authentification requise"}, status_code=401,
                        headers={"WWW-Authenticate": challenge})


async def endpoint(request: Request) -> Response:
    if request.method != "POST":
        return Response(status_code=405, headers={"Allow": "POST"})   # ni flux SSE ni session côté serveur
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        return _unauthorized(request, None)
    access = header[7:].strip()
    user = await in_tx(request, lambda conn: connector.authenticate(conn, access), write=False)
    if user is None:
        return _unauthorized(request, "invalid_token")
    path = settings(request).db_path

    def touch() -> None:
        with db.transaction(path, timeout=db.LOOP_TIMEOUT) as conn:
            connector.touch_token(conn, access)
    try:
        await db.run_db(touch)
    except sqlite3.OperationalError as exc:
        if not db.is_busy(exc):
            raise

    try:
        message = json.loads(await request.body())
    except (ValueError, UnicodeDecodeError, RecursionError):
        return JSONResponse(_rpc_error(None, -32700, "JSON invalide"), status_code=400)
    if isinstance(message, list):   # lot (versions 2025-03-26 et antérieures)
        if not message or len(message) > MAX_BATCH:
            return JSONResponse(_rpc_error(None, -32600, f"Lot vide ou trop grand ({MAX_BATCH} messages au plus)"),
                                status_code=400)
        replies = [r for r in [await _handle(request, user, m) for m in message] if r is not None]
        return JSONResponse(replies) if replies else Response(status_code=202)
    reply = await _handle(request, user, message)
    return JSONResponse(reply) if reply is not None else Response(status_code=202)


routes = [Route("/mcp", endpoint, methods=["GET", "POST", "DELETE"])]
