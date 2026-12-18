"""Outil parent_search : recherche de parents (héritage) sur uma.moe, à la demande.

Lecture seule pour la base, mais appelle le réseau : chaque appel compte dans les plafonds de l'instance (horaire
codé en dur, par 24 h et par minute réglés dans Administration > Réglages). Clé et activation : configuration du
serveur, sinon Administration > Réglages (paddock.settings.store).
Les filtres trainer_id et trainer_name ne sont pas proposés : l'identifiant du compte du joueur n'est jamais envoyé.
L'identifiant de joueur des prêteurs trouvés est renvoyé (c'est le but de la recherche) mais pas stocké.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from paddock.core.toolkit import Tool, ToolContext, ToolError, register_guide_section, register_tool, require_account
from paddock.core.vocab import STATUSES
from paddock.settings import store
from paddock.umamoe import client as umamoe, cm_data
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
    # Renvoyés d'après le code du service, absents du schéma OpenAPI (non documentés) ; souvent vides.
    "main_win_saddles", "left_win_saddles", "right_win_saddles",
)
AFFINITY_NOTE = ("affinity : affinité du trio (uma affinity_with.trainee_card_id, vétéran affinity_with.parent_id, "
                 "parent partagé du résultat), calculée sans autre appel ; victoires lues dans des champs non "
                 "documentés et souvent vides (inconnues) : fourchette dans ce cas (min, max, rank_certain).")
SUPPORT_FIELDS = ("support_card_id", "limit_break_count", "experience")
NOT_CONFIGURED = ("Recherche de parents non configurée : clé d'API uma.moe absente ou mal formée. Un administrateur "
                  "la saisit dans Paddock, Administration > Réglages (section uma.moe).")
DISABLED = ("Recherche de parents coupée par un administrateur : à régler dans Paddock, Administration > Réglages "
            "(section uma.moe).")
SOURCE_STATUS = "guide"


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
    properties["affinity_with"] = {
        "type": "object", "additionalProperties": False, "required": ["trainee_card_id", "parent_id"],
        "description": "facultatif : affinité de chaque résultat avec cette uma et ce parent possédé (sans appel "
                       "supplémentaire)",
        "properties": {"trainee_card_id": {"type": "integer"}, "parent_id": {"type": "integer",
                                                                             "description": "vétéran du compte"}}}
    properties["limit"] = {"type": "integer", "minimum": 1, "maximum": MAX_RESULTS,
                           "description": f"résultats par page, {DEFAULT_RESULTS} par défaut"}
    return {"type": "object", "properties": properties, "additionalProperties": False}


def usage_guard(db_path: Path, values: dict[str, Any] | None = None) -> umamoe.UsageGuard:
    """Plafonds réglés dans l'administration (bornés par les maxima durs du client)."""
    values = values or store.resolve(Path(db_path).parent)
    return umamoe.UsageGuard(Path(db_path), values["umamoe_max_per_day"]["value"],
                             values["umamoe_max_per_minute"]["value"])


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


def _affinity_with(ctx: ToolContext, value: Any) -> tuple[int, int] | None:
    """(carte de l'uma, vétéran possédé) validés avant tout appel."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - {"trainee_card_id", "parent_id"}:
        raise ToolError("affinity_with : objet {trainee_card_id, parent_id} attendu")
    try:
        card, parent = int(value["trainee_card_id"]), int(value["parent_id"])
    except (KeyError, TypeError, ValueError):
        raise ToolError("affinity_with : trainee_card_id et parent_id entiers obligatoires") from None
    if ctx.account_id is None or ctx.conn.execute(
            "SELECT 1 FROM roster_veterans WHERE account_id = ? AND trained_chara_id = ?",
            (ctx.account_id, parent)).fetchone() is None:
        raise ToolError(f"affinity_with.parent_id : vétéran {parent} introuvable dans ce compte")
    return card, parent


def _affinity(ctx: ToolContext, record: Any, trio: tuple[int, int], requested_at: str) -> dict[str, Any]:
    from paddock.calc import borrowed
    resolved = borrowed.from_search_record(ctx.conn, record, requested_at)
    if isinstance(resolved, str):
        return borrowed.unavailable([resolved])
    assert ctx.account_id is not None
    return borrowed.trio_with(ctx.conn, ctx.account_id, trio[0], trio[1], *resolved)


def parent_search(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    refused = sorted(set(args) & (EXCLUDED - {"limit"}))
    if refused:
        raise ToolError(f"Filtre non proposé par Paddock : {', '.join(refused)}")
    args = dict(args)
    trio = _affinity_with(ctx, args.pop("affinity_with", None))
    db_path = Path(ctx.db_path) if ctx.db_path else store.data_dir_of(ctx.conn) / "paddock.db"
    values = store.resolve(db_path.parent)
    if not values["umamoe_search_enabled"]["value"]:
        raise ToolError(DISABLED)
    key = store.read_secret(db_path.parent, "umamoe_api_key")
    if not key:
        raise ToolError(NOT_CONFIGURED)
    guard = usage_guard(db_path, values)
    try:
        api = umamoe.UmamoeClient(key, TRANSPORT, umamoe.QUOTA, account_id=ctx.account_id, guard=guard)
    except ValueError:
        raise ToolError(NOT_CONFIGURED) from None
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
    extra: dict[str, Any] = {}
    if trio is not None:
        for item, record in zip(items, records, strict=False):
            item["affinity"] = _affinity(ctx, record, trio, http.iso(requested_at))
        extra["affinity_note"] = AFFINITY_NOTE
    return {
        "configured": True,
        "requested_at": http.iso(requested_at),
        "source": {
            "service": "uma.moe (données communautaires, à citer)",
            "site": umamoe.BASE_URL,
            "url": umamoe.UmamoeClient.url(umamoe.SEARCH_ROUTE, pairs),
            "requested_at": http.iso(requested_at),
            "status": SOURCE_STATUS,
            "status_label": STATUSES[SOURCE_STATUS],
        },
        "total": data.get("total"),
        "page": data.get("page"),
        "total_pages": data.get("total_pages"),
        "items": items,
        "truncated": len(records) > len(items),
        "quota": {"max_per_hour": umamoe.MAX_CALLS_PER_HOUR,
                  "max_per_account_per_hour": umamoe.MAX_CALLS_PER_ACCOUNT_PER_HOUR,
                  "remaining": umamoe.QUOTA.remaining(datetime.now(timezone.utc), ctx.account_id),
                  "max_per_day": guard.per_day, "max_per_minute": guard.per_minute,
                  "remaining_today": guard.usage(datetime.now(timezone.utc))["remaining_today"]},
        "note": "trainer_id : identifiant de joueur du prêteur sur uma.moe, à saisir dans le jeu pour l'ajouter. "
                "Une seule page par appel : une autre page (page) se demande explicitement.",
        **extra,
    }


PARENT_SEARCH = register_tool(Tool(
    name="parent_search",
    description="Recherche de parents prêtés (héritage) sur uma.moe, serveur Global, à la demande. Filtres de "
                "l'API de uma.moe (identifiants de personnages, sparks, étoiles…). Appelle le réseau : plafonds "
                "stricts de l'instance (par heure, par 24 h, par minute ; un appel à la fois), au plus "
                f"{MAX_RESULTS} résultats et une seule page par appel. Renvoie l'adresse de la source à citer, la "
                "date de la requête et le statut « guide » (données communautaires, non vérifiées). Clé et "
                "activation : Administration > Réglages de Paddock.",
    input_schema=_schema(),
    handler=parent_search,
))


def cm_data_tool(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account = require_account(ctx)
    db_path = Path(ctx.db_path) if ctx.db_path else store.data_dir_of(ctx.conn) / "paddock.db"
    return cm_data.consult(db_path, account, args, is_admin=ctx.is_admin)


CM_DATA = register_tool(Tool(
    name="cm_data",
    description="CM Data de uma.moe (serveur Global) : méta mesurée d'un Champions Meeting par simulation d'équipes "
                "relevées en Room Matches. Sans argument : liste des snapshots publiés (CM, piste, date de capture, "
                "échantillon). Avec snapshot_id (ou cm_id : snapshot le plus récent de ce CM) : par style et par uma "
                "× style, part du terrain, part des victoires, taux de victoire et intervalles à 95 %, dans l'ordre "
                "de la source ; filtres style et card_id. Cache commun à l'instance (12 h pour le dernier snapshot "
                "d'un CM, 30 jours pour un snapshot remplacé) ; refresh: true force un appel. Chaque appel réel "
                "compte dans les plafonds uma.moe de l'instance. Statut « guide » ; données simulées, pas des "
                "résultats de CM. diagnostic: true (administrateurs) : un appel qui rend seulement la forme reçue.",
    input_schema={
        "type": "object", "additionalProperties": False,
        "properties": {
            "snapshot_id": {"type": "string", "description": "identifiant donné par la liste (cmNN-AAAA-MM-JJ)"},
            "cm_id": {"type": "string", "description": "identifiant de CM donné par la liste (cmNN) : son snapshot "
                                                       "le plus récent"},
            "style": {"type": "integer", "minimum": 1, "maximum": 6,
                      "description": "filtre des umas : 1 front, 2 pace, 3 late, 4 end, 5 runaway, 6 debuffer"},
            "card_id": {"type": "integer", "minimum": 1, "description": "filtre des umas : carte (référentiel)"},
            "offset": {"type": "integer", "minimum": 0},
            "limit": {"type": "integer", "minimum": 1, "maximum": cm_data.UMAS_MAX,
                      "description": f"liste : {cm_data.LIST_DEFAULT} par défaut ; umas du détail : "
                                     f"{cm_data.UMAS_DEFAULT} par défaut"},
            "refresh": {"type": "boolean", "description": "ignorer le cache (un appel compté dans les plafonds)"},
            "diagnostic": {"type": "boolean", "description": "administrateurs : un appel, forme seule (manifest, "
                                                             "ou résumé avec snapshot_id)"},
        },
    },
    handler=cm_data_tool,
    outbound=True,
))

register_guide_section("CM Data de uma.moe (cm_data)", (
    "cm_data sans argument liste les snapshots (un par jour de capture et par CM) et, dans cms, le plus récent de "
    "chaque CM. Le détail se demande avec snapshot_id, ou cm_id pour le plus récent d'un CM. styles : un par style "
    "d'analyse de uma.moe (1 front, 2 pace, 3 late, 4 end, 5 runaway, 6 debuffer). umas : paires uma × style, "
    "paginées (offset, limit), filtrables par style ou card_id. field_share : part du terrain simulé ; win_share : "
    "part des victoires ; win_rate : taux de l'uma (neutre 11,1 %) ; team_win_rate : taux de l'équipe (neutre "
    "33,3 %) ; *_ci : intervalle de Wilson à 95 %. Données simulées sur des équipes relevées en Room Matches, sans "
    "ligue : statut « guide », à citer avec l'adresse et la date de source. Lire warnings (réponse vide ou "
    "incohérente : possible leurre). Ne pas demander refresh sans raison : chaque appel réel compte dans les "
    "plafonds de l'instance."))
