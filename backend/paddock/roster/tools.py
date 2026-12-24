"""Déclaration des kinds et outils du roster auprès du connecteur (voir core/toolkit.py).

Portée « account » : le compte vient toujours du contexte (require_account), jamais d'un argument.
"""

from __future__ import annotations

from typing import Any

from paddock.core.toolkit import Kind, Sort, SortChoice, Tool, ToolContext, ToolError, clamp_limit, \
    register_guide_section, register_kind, register_overview, register_tool, require_account
from paddock.roster import captures, depot, names, queries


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
                "(rarity), niveau d'éveil (talent_level), date d'obtention, aptitudes de base de la carte "
                "(base_aptitudes : lettres du référentiel, avant tout héritage ; null si la carte y est inconnue). "
                "id = card_id.",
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
                "id = trained_chara_id. Un vétéran sorti du jeu reste visible avec status=left. Les vétéranes "
                "saisies depuis une capture d'écran (provenance capture, id négatif, bloc capture avec la date) "
                "en font partie : lignée, facteurs, deck, victoires et rang y valent null (inconnus, pas absents).",
    list=_list("veteran", queries.list_veterans), get=_get("veteran", queries.get_veteran),
    search=_search(queries.search_veterans),
    filters={
        "status": "in_game (défaut), left (sorti du jeu) ou all",
        "provenance": "all (défaut), import (export du PC) ou capture (saisie provisoire depuis une capture)",
        "card_id": "identifiant de carte d'uma",
        "name": NAME_HELP,
        "min_score": "score d'évaluation minimal (rank_score)",
        "distance": "short, mile, middle ou long", "distance_min": APTITUDE_HELP,
        "style": "front, pace, late ou end ; plusieurs séparés par des virgules (front,pace) : au moins un des styles "
                 "atteint style_min",
        "style_min": APTITUDE_HELP,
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


# --- Vétéranes saisies depuis une capture d'écran ------------------------------------------------------------------

def _account_tool(fn):
    def handler(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        account_id = require_account(ctx)
        out = fn(ctx.conn, account_id, dict(args or {}))
        return {**out, "freshness": queries.freshness(ctx.conn, account_id, "veterans")}
    return handler


def _item(fn):
    def run(conn, account_id: int, args: dict[str, Any]) -> dict[str, Any]:
        made = fn(conn, account_id, args)
        full = names.one(conn, "veteran", queries.get_veteran(conn, account_id, made["id"]))
        return {"item": full, "check": CHECK}
    return run


CHECK = ("Relire cette saisie champ par champ contre les captures (score, cinq stats, dix aptitudes, chaque skill "
         "et son niveau doré ou blanc), puis dire au joueur ce qui reste inconnu : lignée, étincelles, deck, "
         "victoires (et le scénario s'il n'a pas été donné).")


def _list_captures(conn, account_id: int, args: dict[str, Any]) -> dict[str, Any]:
    unknown = sorted(set(args) - {"state", "offset", "limit"})
    if unknown:
        raise ToolError(f"Argument(s) inconnu(s) : {', '.join(unknown)} (attendus : state, offset, limit)")
    try:
        offset = max(0, int(args.get("offset") or 0))
    except (TypeError, ValueError):
        raise ToolError("offset : entier attendu") from None
    out = captures.list_captures(conn, account_id, args.get("state"), offset, clamp_limit(args.get("limit")))
    decorate = names.Names(conn)
    for item in out["items"]:
        item.update({k: v for k, v in decorate.uma_card(item["card_id"]).items()})
        item["skills"] = [{**s, **decorate.skill(s["skill_id"])} for s in item["skills"]]
    out["reference"] = decorate.reference()
    return out


SKILL_ITEM = {"oneOf": [{"type": "integer"}, {"type": "object", "additionalProperties": False,
                                               "required": ["skill_id"],
                                               "properties": {"skill_id": {"type": "integer"},
                                                              "level": {"type": "integer", "minimum": 1,
                                                                        "maximum": captures.SKILL_LEVEL_MAX}}}]}
LETTER = {"type": "string", "enum": list(captures.LETTERS)}
CAPTURE_FIELDS = {
    "card_id": {"type": "integer", "description": "carte d'uma (tenue) : kind uma, id"},
    "rank_score": {"type": "integer", "minimum": 1, "description": "score d'évaluation affiché (pas le rang)"},
    "stats": {"type": "object", "additionalProperties": False, "required": list(captures.STATS),
              "properties": {k: {"type": "integer", "minimum": 1, "maximum": captures.STAT_MAX}
                             for k in captures.STATS}},
    "aptitudes": {"type": "object", "additionalProperties": False,
                  "required": ["turf", "dirt", "short", "mile", "middle", "long", "front", "pace", "late", "end"],
                  "properties": {k: LETTER for k in ("turf", "dirt", "short", "mile", "middle", "long", "front",
                                                     "pace", "late", "end")}},
    "skills": {"type": "array", "minItems": 1, "maxItems": captures.SKILLS_MAX, "items": SKILL_ITEM,
               "description": "tous les skills de la fiche, unique compris : identifiants (kind skill) ; level "
                              "facultatif (niveau de l'unique lu sur la capture)"},
    "scenario_id": {"type": "integer", "description": "scénario (kind scenario), seulement s'il est connu"},
    "captured_at": {"type": "string", "description": "date de la capture, AAAA-MM-JJ"},
}
CAPTURE_ID = {"type": "integer", "description": "id de la vétérane saisie par capture (négatif)"}
REVISION = {"type": "integer", "description": "révision lue (capture.revision ou capture_list)"}

register_tool(Tool(
    name="capture_create",
    description="Saisit une vétérane provisoire lue sur des captures d'écran du jeu (runs faites sur téléphone, "
                "pas encore dans un export du PC). Obligatoire : card_id, rank_score, stats, aptitudes (dix "
                "lettres), skills, captured_at ; scenario_id si connu. La lignée, les étincelles, le deck et "
                "l'identifiant du jeu ne se voient pas sur une capture : ils restent inconnus. Refuse un doublon "
                "exact. Au prochain import de l'export du PC, la vraie vétérane de même signature exacte la "
                "remplace et reprend annotation et rattachements. Relire ensuite la saisie contre les captures.",
    input_schema={"type": "object", "additionalProperties": False,
                  "required": ["card_id", "rank_score", "stats", "aptitudes", "skills", "captured_at"],
                  "properties": CAPTURE_FIELDS},
    handler=_account_tool(_item(captures.create)), write=True,
))

register_tool(Tool(
    name="capture_update",
    description="Corrige une vétérane saisie par capture (erreur de lecture) : id, base_revision et seulement les "
                "champs à changer (skills remplace la liste). La remet en attente du prochain import.",
    input_schema={"type": "object", "additionalProperties": False, "required": ["id", "base_revision"],
                  "properties": {"id": CAPTURE_ID, "base_revision": REVISION, **CAPTURE_FIELDS}},
    handler=_account_tool(_item(captures.update)), write=True,
))

register_tool(Tool(
    name="capture_delete",
    description="Supprime une vétérane saisie par capture (jamais une vétérane importée), avec son annotation et "
                "ses rattachements aux runs. Seulement à la demande du joueur.",
    input_schema={"type": "object", "additionalProperties": False, "required": ["id", "base_revision"],
                  "properties": {"id": CAPTURE_ID, "base_revision": REVISION}},
    handler=_account_tool(captures.delete), write=True,
))

register_tool(Tool(
    name="capture_list",
    description="Vétéranes saisies par capture et leur état : pending (en attente du prochain import), unmatched "
                "(non retrouvée dans l'export de checked_at), ambiguous (plusieurs vétéranes de même signature : "
                "matches). Pour unmatched et ambiguous : candidates, vétéranes importées de la même carte avec "
                "leurs écarts champ par champ (les moins différentes d'abord), pour que le joueur tranche.",
    input_schema={"type": "object", "additionalProperties": False, "properties": {
        "state": {"type": "string", "enum": list(captures.STATES)},
        "offset": {"type": "integer", "minimum": 0}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}},
    handler=_account_tool(_list_captures),
))

register_tool(Tool(
    name="capture_confirm",
    description="Fusion décidée par le joueur : la vétérane saisie par capture id est la vétérane importée "
                "veteran_id (même carte). Celle-ci reprend son annotation et ses rattachements, sans rien écraser "
                "de ce qu'elle a déjà ; la saisie disparaît. Renvoie les écarts constatés. Seulement après accord "
                "explicite du joueur.",
    input_schema={"type": "object", "additionalProperties": False, "required": ["id", "veteran_id", "base_revision"],
                  "properties": {"id": CAPTURE_ID, "veteran_id": {"type": "integer"}, "base_revision": REVISION}},
    handler=_account_tool(captures.confirm), write=True,
))

register_overview("veteran_captures", lambda ctx: captures.counts(ctx.conn, require_account(ctx)))

register_guide_section("Vétéranes saisies depuis des captures d'écran", f"""\
Quand le joueur envoie des captures d'une vétérane entraînée sur téléphone (pas encore dans un export du PC) :
1. Lire les captures : carte (tenue, retrouvée par search kind uma), score d'évaluation, cinq stats, dix \
aptitudes (turf, dirt, short, mile, middle, long, front, pace, late, end : lettres G à S), tous les skills avec \
l'unique (identifiants par search kind skill ; doré, blanc, simple, double et unique hérité sont des skills \
distincts), date de la capture, scénario seulement s'il est visible.
2. capture_create avec ces champs. Exemple : {{card_id, rank_score, captured_at: "AAAA-MM-JJ", \
stats: {{speed, stamina, power, guts, wiz}}, aptitudes: {{turf: "A", dirt: "G", ...}}, \
skills: [{{skill_id, level}} pour l'unique, puis les identifiants]}}.
3. Relire la saisie renvoyée champ par champ contre les captures ; corriger par capture_update (id, base_revision).
4. Dire au joueur ce qui reste inconnu : lignée, étincelles (facteurs), deck, victoires, fans, rang (et scénario).
La saisie (id négatif, provenance capture) se lit, s'annote, se rattache à une run et se compare comme un \
vétéran ; une condition sur les facteurs y donne « inconnu ». Pas de calcul d'affinité avec elle comme parent \
(lignée inconnue : refusé).
Au prochain import de l'export du PC, rapprochement par signature exacte (carte, score, stats, aptitudes, \
ensemble des skills) : une seule correspondance la remplace (annotation et rattachements repris) ; aucune ou \
plusieurs : elle reste, capture_list montre l'état et les vétéranes proches avec les écarts ; capture_confirm \
(accord du joueur) ou capture_delete. Jamais de fusion sur une ressemblance : une erreur de lecture doit se voir. \
{captures.MAX_CAPTURES} saisies au plus par compte. Pas de formulaire de saisie dans l'interface : la saisie \
passe par Claude.""")
