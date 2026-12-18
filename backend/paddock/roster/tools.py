"""Déclaration des kinds et outils du roster auprès du connecteur (voir core/toolkit.py).

Portée « account » : le compte vient toujours du contexte (require_account), jamais d'un argument.
"""

from __future__ import annotations

from typing import Any

from paddock.core.toolkit import Kind, Sort, SortChoice, Tool, ToolContext, ToolError, clamp_limit, register_kind, \
    register_tool, require_account
from paddock.roster import depot, names, queries


def _list(kind: str, fn):
    def handler(ctx: ToolContext, filters: dict[str, Any], offset: int, limit: int,
                sort: SortChoice | None = None) -> dict[str, Any]:
        result = fn(ctx.conn, require_account(ctx), filters or {}, max(0, int(offset or 0)), clamp_limit(limit),
                    sort)
        return names.page(ctx.conn, kind, result)
    return handler


def _get(kind: str, fn):
    def handler(ctx: ToolContext, ident: Any) -> dict[str, Any]:
        return names.one(ctx.conn, kind, fn(ctx.conn, require_account(ctx), ident))
    return handler


def _freshness(family: str):
    def handler(ctx: ToolContext) -> dict[str, Any]:
        return queries.freshness(ctx.conn, require_account(ctx), family)
    return handler


def _search(fn):
    def handler(ctx: ToolContext, query: str, limit: int) -> list[dict[str, Any]]:
        return fn(ctx.conn, require_account(ctx), str(query or ""), clamp_limit(limit))
    return handler


NAME_HELP = "nom contient (carte, tenue ou personnage ; référentiel importé requis)"
APTITUDE_HELP = "aptitude minimale, lettre G à S ou nombre 1 à 8 (7 = A, 8 = S) ; A par défaut"

NAME_SORT = Sort("name", "Nom (personnage, puis tenue)")
APTITUDE_LABELS = {"turf": "Gazon", "dirt": "Terre", "short": "Sprint", "mile": "Mile", "middle": "Medium",
                   "long": "Long", "front": "Front", "pace": "Pace", "late": "Late", "end": "End"}
STAT_LABELS = {"speed": "Speed", "stamina": "Stamina", "power": "Power", "guts": "Guts", "wiz": "Wit"}

register_kind(Kind(
    name="owned_uma", scope="account",
    description="Umas possédées par le compte : carte (card_id du jeu, avec nom, tenue et personnage), étoiles "
                "(rarity), niveau d'éveil (talent_level), date d'obtention. id = card_id.",
    list=_list("owned_uma", queries.list_umas), get=_get("owned_uma", queries.get_uma),
    search=_search(queries.search_umas),
    filters={"card_id": "identifiant de carte d'uma", "name": NAME_HELP,
             "min_rarity": "étoiles minimales (1 à 5)", "min_talent_level": "niveau d'éveil minimal (1 à 5)"},
    freshness=_freshness("umas"),
    sorts=(NAME_SORT, Sort("rarity", "Étoiles", "desc"), Sort("talent_level", "Niveau d'éveil", "desc"),
           Sort("obtained_at", "Date d'obtention", "desc")),
))

register_kind(Kind(
    name="owned_support", scope="account",
    description="Cartes support possédées : niveau, niveau maximal, limit breaks (0 à 4), expérience. "
                "id = support_card_id.",
    list=_list("owned_support", queries.list_supports),
    get=_get("owned_support", queries.get_support), search=_search(queries.search_supports),
    filters={"support_card_id": "identifiant de carte support", "name": NAME_HELP,
             "min_limit_break": "nombre minimal de limit breaks (0 à 4)",
             "hint_skill_id": "donne ce skill en indice (référentiel importé requis)",
             "rarity": "rareté de la carte (1, 2, 3)",
             "type": "type d'entraînement : speed, stamina, power, guts, wit ou command_id",
             "min_level": "niveau minimal de la carte", "max_level": "niveau maximal de la carte (borne haute)",
             "at_max_level": "yes : carte à son niveau maximal actuel (level = max_level) ; no : pas encore"},
    freshness=_freshness("supports"),
    sorts=(NAME_SORT, Sort("rarity", "Rareté", "desc"), Sort("type", "Type (Speed à Wit)"),
           Sort("limit_break", "Limit breaks", "desc"), Sort("level", "Niveau", "desc"),
           Sort("obtained_at", "Date d'obtention", "desc")),
))

register_kind(Kind(
    name="veteran", scope="account",
    description="Vétérans (umas entraînées) du compte : stats, aptitudes, score, scénario, skills, facteurs, "
                "lignée de six ancêtres avec leurs facteurs et victoires, deck de la run, annotation. "
                "id = trained_chara_id. Un vétéran sorti du jeu reste visible avec status=left.",
    list=_list("veteran", queries.list_veterans), get=_get("veteran", queries.get_veteran),
    search=_search(queries.search_veterans),
    filters={
        "status": "in_game (défaut), left (sorti du jeu) ou all",
        "card_id": "identifiant de carte d'uma",
        "name": NAME_HELP,
        "min_score": "score d'évaluation minimal (rank_score)",
        "distance": "short, mile, middle ou long", "distance_min": APTITUDE_HELP,
        "style": "front, pace, late ou end", "style_min": APTITUDE_HELP,
        "ground": "turf ou dirt", "ground_min": APTITUDE_HELP,
        "tag": "keep_parent, candidate ou reserve",
        "skill_id": "possède ce skill",
        "factor_id": "porte ce facteur en propre (hors ancêtres)",
    },
    freshness=_freshness("veterans"),
    sorts=(Sort("rank_score", "Score", "desc"), Sort("created_at", "Date de la run", "desc"), NAME_SORT,
           *(Sort(k, label, "desc", group="Stat") for k, label in STAT_LABELS.items()),
           Sort("stats_total", "Total des stats", "desc", group="Stat"),
           *(Sort(f"apt_{k}", f"Aptitude {label}", "desc", group="Aptitude") for k, label in APTITUDE_LABELS.items()),
           Sort("best_distance", "Meilleure aptitude de distance", "desc", group="Aptitude"),
           Sort("best_style", "Meilleure aptitude de style", "desc", group="Aptitude")),
))


def _annotate(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    if "prep_id" in args:
        raise ToolError("prep_id n'est plus accepté : un vétéran se rattache à une préparation par les outils de "
                        "préparation (prep_attach_veteran)")
    unknown = sorted(set(args) - {"id", "tags", "note"})
    if unknown:
        raise ToolError(f"Argument(s) inconnu(s) : {', '.join(unknown)} (attendus : id, tags, note)")
    changes = {k: args[k] for k in ("tags", "note") if k in args}
    result = queries.annotate_veteran(ctx.conn, account_id, args.get("id"), changes)
    return {**result, "freshness": queries.freshness(ctx.conn, account_id, "veterans")}


def _status(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    return queries.roster_status(ctx.conn, require_account(ctx))


register_tool(Tool(
    name="annotate_veteran",
    description="Pose l'annotation d'un vétéran du compte : étiquettes (keep_parent = parent à garder, candidate, "
                "reserve) et note libre. Seuls les champs fournis changent ; tags "
                "remplace la liste. L'annotation survit aux imports et à la sortie du jeu du vétéran.",
    input_schema={
        "type": "object",
        "properties": {
            "id": {"type": "integer", "description": "trained_chara_id du vétéran"},
            "tags": {"type": "array", "items": {"type": "string", "enum": list(queries.TAGS)}},
            "note": {"type": "string", "maxLength": queries.NOTE_MAX},
        },
        "required": ["id"],
        "additionalProperties": False,
    },
    handler=_annotate, write=True,
))

register_tool(Tool(
    name="roster_status",
    description="État du roster du compte : nombre d'umas, de cartes support, de vétérans en jeu et sortis, date et "
                "origine du dernier import de chaque famille.",
    input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    handler=_status,
))


def _request_upload(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    if "ticket" in args:
        try:
            ticket = int(args["ticket"])
        except (TypeError, ValueError):
            raise ToolError("ticket : identifiant entier attendu (donné seul, pour suivre un lien déjà demandé)") \
                from None
        try:
            return depot.ticket_status(ctx.conn, account_id, ticket)
        except LookupError as exc:
            raise ToolError(str(exc)) from None
    made = depot.create_ticket(ctx.conn, account_id)
    minutes = depot.TICKET_SECONDS // 60
    base = (ctx.base_url or "").rstrip("/")
    return {
        "ticket": made["id"], "url": f"{base}/depot/{made['token']}", "expires_at": depot.iso(made["expires_at"]),
        "valid_minutes": minutes,
        "next": (f"Donner ce lien au joueur (valable {minutes} minutes, une seule fois) : il l'ouvre dans son "
                 "navigateur et y dépose les fichiers d'export d'umadump. Attendre qu'il dise l'avoir fait, puis "
                 f"appeler request_upload avec ticket={made['id']} pour connaître le résultat de l'import."),
    }


register_tool(Tool(
    name="request_upload",
    description="Lien de dépôt pour les fichiers d'export du roster (card_data.json, support_card_data.json, "
                "trained_chara_data.json ; master.mdb pour un administrateur) : Claude ne peut pas transmettre "
                "lui-même des fichiers joints à la conversation. Crée un lien vers une page de Paddock, valable 10 "
                "minutes et une seule fois, où le joueur dépose ses fichiers, importés dans ce compte. Rappeler "
                "ensuite l'outil avec ticket seul : état (pending, used, expired) et résumé de l'import.",
    input_schema={
        "type": "object",
        "properties": {"ticket": {"type": "integer", "description": "suivi d'un lien déjà demandé (à donner seul)"}},
        "additionalProperties": False,
    },
    handler=_request_upload, write=True,
))
