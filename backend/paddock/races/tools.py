"""Relevés de course exposés au connecteur : écrire, corriger, supprimer, lire une entrée, et « face au peloton ».

Contrat JSON : docs/fr/releves-course.md. Le compte vient toujours du contexte (require_account).
"""

from __future__ import annotations

from typing import Any

from paddock.core.toolkit import Tool, ToolContext, ToolError, clamp_limit, register_guide_section, register_tool, \
    require_account
from paddock.prep import common
from paddock.prep import model as prep_model
from paddock.races import field, model


def _written(ctx: ToolContext, prep_id: int) -> dict[str, Any]:
    return {"preparation_id": prep_id, "preparation_updated_at": prep_model.touch(ctx.conn, prep_id)}


def _entry(ctx: ToolContext, account_id: int, entry_id: int, prep_id: int) -> dict[str, Any]:
    written = _written(ctx, prep_id)
    return {"entry": model.Reader(ctx.conn, account_id).entry(model.entry_row(ctx.conn, account_id, entry_id)),
            **written}


def entry_create(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    entry_id, prep_id, warning = model.create(ctx.conn, account_id, args)
    return {**_entry(ctx, account_id, entry_id, prep_id), "warning": warning}


def entry_update(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    return _entry(ctx, account_id, *model.update(ctx.conn, account_id, args))


def entry_remove(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    entry_id, prep_id = model.remove(ctx.conn, require_account(ctx), args)
    return {"removed": {"node": "entry", "id": entry_id}, **_written(ctx, prep_id)}


def _flag(args: dict[str, Any], key: str, default: bool) -> bool:
    value = args.get(key)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ToolError(f"{key} : true ou false attendu")
    return value


def entry_list(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    prep_id = prep_model.prep_row(ctx.conn, account_id, args.get("preparation_id"))["id"]
    offset = common.integer(args.get("offset") or 0, "offset", 0)
    limit = min(model.ENTRIES_MAX, clamp_limit(args.get("limit", 10)))
    return model.Reader(ctx.conn, account_id).entries(prep_id, offset, limit, _flag(args, "detail", True))


def opponent_stats(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    prep_id, target = args.get("preparation_id"), args.get("target")
    if (prep_id is None) == (target is None):
        raise ToolError("preparation_id ou target attendu, un seul des deux")
    debuffers = _flag(args, "include_debuffers", False)
    if target is None:
        return {"opponents": field.of_preparation(ctx.conn, account_id, prep_id, debuffers)}
    return {"opponents": field.of_target(ctx.conn, account_id, target, debuffers)}


ID = {"type": "integer", "minimum": 1}
REVISION = {"type": "integer", "minimum": 1, "description": "révision de l'entrée lue (contrôle de concurrence)"}
CARD = {"type": "integer", "minimum": 1, "description": "carte d'uma (id du kind uma)"}
PLACE = {"type": ["integer", "null"], "minimum": 1, "maximum": model.PLACE_MAX,
         "description": "place à l'arrivée ; null : non relevée"}
STYLE = {"type": ["string", "null"], "enum": [*common.STYLES, None]}
STAT = {"type": ["integer", "null"], "minimum": 1, "maximum": prep_model.STAT_MAX}
SKILL = {"type": "object", "required": ["skill_id"], "additionalProperties": False, "properties": {
    "skill_id": {"type": "integer", "minimum": 1, "description": "id du kind skill"},
    "activation": {"type": ["string", "null"], "enum": [*model.ACTIVATIONS, None],
                   "description": "seen : vu se déclencher ; not_seen : regardé, non vu ; null : non relevé"}}}
RACE_SCHEMA = {"type": "object", "required": ["number"], "additionalProperties": False, "properties": {
    "number": {"type": "integer", "minimum": 1, "maximum": model.RACES_MAX},
    "winner_card_id": {**CARD, "type": ["integer", "null"]}, "winner_style": STYLE,
    "time": {"type": ["string", "null"], "description": "temps de la gagnante, minutes:secondes.dixièmes (2:01.3)"},
    "won": {"type": ["boolean", "null"], "description": "l'équipe du joueur a gagné ; null : résultat non relevé. "
                                                        "Inutile si les places le disent."},
    "team": {"type": "array", "maxItems": model.TEAM_MAX, "description": "coureuses alignées par le joueur",
             "items": {"type": "object", "additionalProperties": False, "properties": {
                 "veteran_id": {"type": ["integer", "null"], "description": "vétérane du roster, ou saisie par "
                                "capture (identifiant négatif)"},
                 "card_id": {**CARD, "type": ["integer", "null"], "description": "à défaut de veteran_id"},
                 "place": PLACE}}}}}
OPPONENT_SCHEMA = {"type": "object", "required": ["card_id"], "additionalProperties": False, "properties": {
    "card_id": CARD,
    "race": {"type": ["integer", "null"], "description": "numéro d'une course de l'entrée ; null : inconnue"},
    "style": STYLE,
    "role": {"type": "string", "enum": list(model.ROLES), "description": "as, débuffeuse, inconnu (par défaut)"},
    "stats": {"type": "object", "additionalProperties": False, "properties": {s: STAT for s in common.STATS},
              "description": "stat illisible : null ou absente, jamais 0"},
    "rank": {"type": ["string", "null"], "description": "rang affiché, en lettres (SS+)"},
    "rank_score": {"type": ["integer", "null"], "minimum": 1, "maximum": model.SCORE_MAX}, "place": PLACE,
    "scenario_id": {"type": ["integer", "null"], "description": "id du kind scenario"},
    "unique": {**SKILL, "type": ["object", "null"]},
    "skills": {"type": "array", "maxItems": model.SKILLS_MAX, "items": SKILL,
               "description": f"{model.SKILLS_MAX} au plus, en plus de l'unique"}}}
ENTRY_PROPERTIES = {
    "date": {"type": "string", "description": "date de l'entrée, AAAA-MM-JJ"},
    "label": {"type": "string", "maxLength": prep_model.SHORT, "description": "manche ou étiquette libre"},
    "note": {"type": "string", "maxLength": model.NOTE_MAX},
    "source": {"type": "string", "enum": list(model.SOURCES),
               "description": "capture (image), video, story (récit du joueur)"},
    "races": {"type": "array", "maxItems": model.RACES_MAX, "items": RACE_SCHEMA},
    "opponents": {"type": "array", "maxItems": model.OPPONENTS_MAX, "items": OPPONENT_SCHEMA},
}
IDENTITY = "Aucun nom ni identifiant de joueur adverse : ces champs sont refusés. "

register_tool(Tool(
    name="entry_create",
    description="Écrit en un appel une entrée de Champions Meeting d'une préparation : date, manche, ses courses "
                f"({model.RACES_MAX} au plus) et les fiches adverses lues ({model.OPPONENTS_MAX} au plus). À appeler "
                "après un récapitulatif validé par le joueur. Ce qui n'a pas été lu reste null, jamais 0 ni « non "
                "vu ». "
                f"{IDENTITY}{model.ENTRIES_MAX} entrées au plus par préparation. Lire entry_list avant, pour ne pas "
                "écrire deux fois la même manche ; warning le signale. Renvoie l'entrée et sa révision.",
    input_schema={"type": "object", "required": ["preparation_id", "date", "source"], "additionalProperties": False,
                  "properties": {"preparation_id": ID, **ENTRY_PROPERTIES}},
    handler=entry_create, write=True,
))
register_tool(Tool(
    name="entry_update",
    description="Corrige une entrée : seuls les champs de changes changent ; races et opponents sont remplacés en "
                "entier (renvoyer la liste lue, corrigée). base_revision obligatoire : refus si l'entrée a changé "
                f"depuis sa lecture. {IDENTITY}",
    input_schema={"type": "object", "required": ["id", "base_revision", "changes"], "additionalProperties": False,
                  "properties": {"id": ID, "base_revision": REVISION, "changes": {
                      "type": "object", "additionalProperties": False, "properties": ENTRY_PROPERTIES}}},
    handler=entry_update, write=True,
))
register_tool(Tool(
    name="entry_remove",
    description="Supprime une entrée, ses courses et ses fiches adverses. base_revision obligatoire.",
    input_schema={"type": "object", "required": ["id", "base_revision"], "additionalProperties": False,
                  "properties": {"id": ID, "base_revision": REVISION}},
    handler=entry_remove, write=True,
))
register_tool(Tool(
    name="entry_list",
    description="Entrées de course d'une préparation, la plus récente d'abord, avec courses et fiches adverses ; "
                "detail false : comptes seulement (victoires sur courses au résultat relevé, nombre de fiches). "
                "Paginée : reprendre à next_offset. Une seule entrée : get, kind preparation, id entry:<id>.",
    input_schema={"type": "object", "required": ["preparation_id"], "additionalProperties": False, "properties": {
        "preparation_id": ID, "offset": {"type": "integer", "minimum": 0},
        "limit": {"type": "integer", "minimum": 1, "maximum": model.ENTRIES_MAX}, "detail": {"type": "boolean"}}},
    handler=entry_list,
))
register_tool(Tool(
    name="opponent_stats",
    description="Face au peloton : minimum, médiane, maximum et effectif de chaque stat sur les fiches adverses "
                "relevées, pour une préparation (preparation_id) ou pour toutes celles du compte de même surface et "
                "même catégorie de distance (target). Débuffeuses exclues par défaut, leur nombre est donné. Fiches "
                "choisies par le joueur, pas un tirage : toujours reprendre bias. Aucun jugement sur l'écart.",
    input_schema={"type": "object", "additionalProperties": False, "properties": {
        "preparation_id": ID,
        "target": {"type": "object", "required": ["surface", "distance_category"], "additionalProperties": False,
                   "properties": {"surface": {"type": "string", "enum": list(common.SURFACES)},
                                  "distance_category": {"type": "string", "enum": list(common.DISTANCE_CATEGORIES)}}},
        "include_debuffers": {"type": "boolean", "description": "false par défaut"}}},
    handler=opponent_stats,
))

register_guide_section("Relevés de course : formats et lecture", f"""\
Une entrée de Champions Meeting = une date, une manche, jusqu'à {model.RACES_MAX} courses et {model.OPPONENTS_MAX} \
fiches adverses. Le joueur ne saisit rien : lire ses images, lui montrer un récapitulatif, puis écrire en un seul \
appel après son accord. Avant d'écrire, lire entry_list (detail false) : si la manche y est déjà, la compléter par \
entry_update. warning dans la réponse d'entry_create : une entrée de même date et même étiquette existait déjà.
entry_create : {{preparation_id, date (AAAA-MM-JJ), label, note, source capture|video|story, races, opponents}}.
- races : [{{number (1 à {model.RACES_MAX}), winner_card_id, winner_style, time ("2:01.3"), won, team: [{{veteran_id \
ou card_id, place}}]}}] ; tout est facultatif sauf number. won : true, false, ou null si le résultat n'est pas relevé \
; en lecture, il est tiré des places quand elles suffisent.
- opponents : [{{card_id (obligatoire), race (numéro de la course), style, role ace|debuffer|unknown, stats {{speed, \
stamina, power, guts, wiz}}, rank, rank_score, place, scenario_id, unique {{skill_id, activation}}, skills \
[{{skill_id, activation}}] ({model.SKILLS_MAX} au plus)}}]. Une fiche par adversaire vue : ne pas la \
répéter à chaque course, elle compterait plusieurs fois.
- Non relevé = null ou champ absent, partout. activation : seen (vu se déclencher), not_seen (regardé, non vu), null \
(non relevé). Une stat illisible n'est jamais 0.
- Jamais de nom ni d'identifiant de joueur, y compris dans label et note.
entry_update {{id, base_revision, changes}} : races et opponents sont remplacés en entier ([] vide la \
liste, null est refusé) ; entry_remove \
{{id, base_revision}}. Lecture : entry_list, ou get (kind preparation, id entry:<id>).
Bloc opponents (opponent_stats, run_compare, get run:<id>) : par stat, min, median, max et count (fiches où elle a été \
lue) ; count général : fiches avec au moins une stat ; by_role_excluded : débuffeuses écartées ; bias : à redire dès \
que ces nombres sont cités. Statut : relevé en jeu sur des fiches choisies par le joueur, pas une moyenne des \
adversaires. same_preparation false : aucune fiche utilisable dans cette préparation (ni fiche, ou seulement des \
débuffeuses ou des fiches sans stat, comptées dans own_unusable) ; nombres d'une autre du compte (from, note), de même \
surface et même catégorie de distance, à même distance d'abord. count 0 : fiches relevées, aucune utilisable. null : \
aucune fiche.""")
