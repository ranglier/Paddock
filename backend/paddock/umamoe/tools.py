"""Outil parent_search : recherche de parents (héritage) sur uma.moe, à la demande.

Lecture seule pour la base, mais appelle le réseau : chaque appel compte dans le plafond horaire de l'instance.
Les filtres trainer_id et trainer_name ne sont pas proposés : l'identifiant du compte du joueur n'est jamais envoyé.
L'identifiant de joueur des prêteurs trouvés est renvoyé (c'est le but de la recherche) mais pas stocké.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from paddock.core import db
from paddock.core.toolkit import Tool, ToolContext, ToolError, register_tool
from paddock.umamoe import client as umamoe
from paddock.watch import http

log = logging.getLogger("paddock.umamoe")

TRANSPORT: http.Transport = http.urllib_transport
MAX_RESULTS = 20
DEFAULT_RESULTS = 10
EXCLUDED = {"trainer_id", "trainer_name", "limit"}
LIST_ITEMS_MAX = 30
INHERITANCE_FIELDS = (
    "inheritance_id", "main_parent_id", "parent_left_id", "parent_right_id", "parent_rank", "parent_rarity",
    "blue_sparks", "pink_sparks", "green_sparks", "white_sparks", "win_count", "white_count", "main_blue_factors",
    "main_pink_factors", "main_green_factors", "main_white_factors", "main_white_count", "affinity_score",
)
SUPPORT_FIELDS = ("support_card_id", "limit_break_count", "experience")
NOT_CONFIGURED = ("Recherche de parents non configurée : l'administrateur du serveur doit fournir la clé API uma.moe "
                  "(PADDOCK_UMAMOE_API_KEY_FILE ou PADDOCK_UMAMOE_API_KEY).")


def _schema() -> dict[str, Any]:
    properties: dict[str, Any] = {}
    for name, kind in umamoe.SEARCH_PARAMS.items():
        if name in EXCLUDED:
            continue
        if isinstance(kind, tuple):
            properties[name] = {"type": "string", "enum": list(kind)}
        elif kind.endswith("[]"):
            item = "integer" if kind == "int[]" else "string"
            properties[name] = {"type": "array", "items": {"type": item}, "maxItems": umamoe.LIST_MAX}
        else:
            properties[name] = {"type": {"int": "integer", "bool": "boolean", "str": "string"}[kind]}
    properties["limit"] = {"type": "integer", "minimum": 1, "maximum": MAX_RESULTS,
                           "description": f"résultats par page, {DEFAULT_RESULTS} par défaut"}
    return {"type": "object", "properties": properties, "additionalProperties": False}


def _journal_for(path: Path | None) -> umamoe.Journal:
    """Journal des appels dans une connexion à part (ctx.db_path) : l'outil tourne dans une transaction en lecture
    seule."""

    def journal(service: str, route: str, status: int | None, duration_ms: int, error: str | None) -> None:
        if not path:
            return
        try:
            with db.transaction(path) as write_conn:
                http.log_call(write_conn, service, route, status, duration_ms, datetime.now(timezone.utc), error)
        except sqlite3.Error:
            log.warning("Journal des appels sortants indisponible")

    return journal


def _shorten(value: Any) -> Any:
    return value[:LIST_ITEMS_MAX] if isinstance(value, list) else value


def _item(record: dict[str, Any]) -> dict[str, Any]:
    inheritance = record.get("inheritance") if isinstance(record.get("inheritance"), dict) else None
    support = record.get("support_card") if isinstance(record.get("support_card"), dict) else None
    return {
        "trainer_id": record.get("account_id"),
        "trainer_name": record.get("trainer_name"),
        "follower_num": record.get("follower_num"),
        "last_updated": record.get("last_updated"),
        "inheritance": {k: _shorten(inheritance.get(k)) for k in INHERITANCE_FIELDS} if inheritance else None,
        "support_card": {k: support.get(k) for k in SUPPORT_FIELDS} if support else None,
    }


def parent_search(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    refused = sorted(set(args) & (EXCLUDED - {"limit"}))
    if refused:
        raise ToolError(f"Filtre non proposé par Paddock : {', '.join(refused)}")
    key = umamoe.load_api_key()
    if not key:
        return {"configured": False, "message": NOT_CONFIGURED}
    try:
        api = umamoe.UmamoeClient(key, TRANSPORT, umamoe.QUOTA, journal=_journal_for(ctx.db_path),
                                  account_id=ctx.account_id)
    except ValueError:
        return {"configured": False, "message": "Clé API uma.moe mal formée dans la configuration du serveur."}
    try:
        limit = max(1, min(MAX_RESULTS, int(args.get("limit") or DEFAULT_RESULTS)))
    except (TypeError, ValueError):
        raise ToolError("limit : entier attendu") from None
    params = {k: v for k, v in args.items() if k != "limit"}
    params["limit"] = limit
    requested_at = datetime.now(timezone.utc)
    try:
        pairs = umamoe._encode(params, umamoe.SEARCH_PARAMS)
        data = api.search(params)
    except umamoe.UmamoeError as exc:
        raise ToolError(str(exc)) from None
    records = [r for r in data.get("items", []) if isinstance(r, dict)]
    items = [_item(r) for r in records[:limit]]
    return {
        "configured": True,
        "requested_at": http.iso(requested_at),
        "source": {
            "service": "uma.moe (données communautaires, à citer)",
            "site": umamoe.BASE_URL,
            "url": umamoe.UmamoeClient.url(umamoe.SEARCH_ROUTE, pairs),
        },
        "total": data.get("total"),
        "page": data.get("page"),
        "total_pages": data.get("total_pages"),
        "items": items,
        "truncated": len(records) > len(items),
        "quota": {"max_per_hour": umamoe.MAX_CALLS_PER_HOUR,
                  "max_per_account_per_hour": umamoe.MAX_CALLS_PER_ACCOUNT_PER_HOUR,
                  "remaining": umamoe.QUOTA.remaining(datetime.now(timezone.utc), ctx.account_id)},
        "note": "trainer_id : identifiant de joueur du prêteur sur uma.moe, à saisir dans le jeu pour l'ajouter.",
    }


PARENT_SEARCH = register_tool(Tool(
    name="parent_search",
    description="Recherche de parents prêtés (héritage) sur uma.moe, serveur Global, à la demande. Filtres de "
                "l'API de uma.moe (identifiants de personnages, sparks, étoiles…). Appelle le réseau : plafond de "
                f"{umamoe.MAX_CALLS_PER_HOUR} requêtes par heure pour l'instance, au plus {MAX_RESULTS} résultats "
                "par appel. Renvoie l'adresse de la source à citer et la date de la requête.",
    input_schema=_schema(),
    handler=parent_search,
))
