"""Outils Team Trials du connecteur et du pont : lire l'équipe et la file, poser une place, tenir la file.

Le compte vient toujours du contexte (require_account). Contrat JSON : docs/fr/team-trials.md.
"""

from __future__ import annotations

from typing import Any

from paddock.core.toolkit import Tool, ToolContext, ToolError, register_guide_section, register_tool, require_account
from paddock.prep import common
from paddock.trials import model


def trials_team(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    reader = model.Reader(ctx.conn, require_account(ctx))
    expected = ("line_id", "category", "position", "closed_offset", "closed_limit")
    unknown = sorted(set(args) - set(expected))
    if unknown:
        raise ToolError(f"Argument(s) inconnu(s) : {', '.join(unknown)} (attendus : {', '.join(expected)})")
    if args.get("category") is not None or args.get("position") is not None:
        if args.get("line_id") is not None:
            raise ToolError("line_id, ou category et position : l'un ou l'autre")
        place = model.place_of(args.get("category"), args.get("position"))
        return {"slot": reader.slot(*place), "freshness": reader.freshness()}
    if args.get("line_id") is not None:
        return {"line": reader.line_of(args["line_id"]), "freshness": reader.freshness()}
    offset, limit = args.get("closed_offset"), args.get("closed_limit")
    return reader.team(0 if offset is None else common.integer(offset, "closed_offset", 0, 1_000_000),
                       model.CLOSED_LIMIT if limit is None
                       else common.integer(limit, "closed_limit", 0, model.CLOSED_LIMIT_MAX))


def trials_slot_set(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    category, position = model.set_slot(ctx.conn, account_id, args or {})
    reader = model.Reader(ctx.conn, account_id)
    duplicates, unknown = reader.duplicates(reader.slots())
    return {"slot": reader.slot(category, position), "duplicates": duplicates, "chara_unknown": unknown,
            "freshness": reader.freshness()}


def _line(ctx: ToolContext, account_id: int, ident: int) -> dict[str, Any]:
    reader = model.Reader(ctx.conn, account_id)
    return {"item": reader.line_of(ident), "order": reader.order()}


def trials_queue_add(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    return _line(ctx, account_id, model.add_line(ctx.conn, account_id, args or {}))


def trials_queue_update(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    return _line(ctx, account_id, model.update_line(ctx.conn, account_id, args or {}))


def trials_queue_reorder(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    model.reorder(ctx.conn, account_id, args or {})
    return {"order": model.Reader(ctx.conn, account_id).order()}


ID = {"type": "integer", "minimum": 1}
CATEGORY = {"type": "string", "enum": list(model.CATEGORIES),
            "description": "sprint, mile, medium, long (gazon) ou dirt (terre, distances Mile)"}
PLACE = {"type": "integer", "minimum": 1, "maximum": 3}
REVISION = {"type": "integer", "minimum": 0, "description": "révision lue par trials_team (contrôle de concurrence)"}
LINE = {
    "category": CATEGORY,
    "slot": {"type": ["integer", "null"], "minimum": 1, "maximum": 3,
             "description": "place visée dans la catégorie, facultative"},
    "title": {"type": "string", "maxLength": model.TITLE_MAX, "description": "intitulé de la run à faire"},
    "reason": {"type": "string", "maxLength": model.REASON_MAX, "description": "pourquoi cette run, en texte libre"},
    "run_id": {"type": ["integer", "null"], "description": "run d'une préparation du compte (prep_add), facultative : "
                                                           "la ligne ouvre alors sa fiche de run"},
}

register_tool(Tool(
    name="trials_team",
    description="Team Trials du compte en un appel : les 15 places (cinq catégories de trois ; vétérane posée, "
                "style, note, stats, aptitudes de la catégorie, score du jeu, nombre de skills blancs et dorés, "
                "scénario, date, provenance, révision), les personnages présents plusieurs fois, la couverture par "
                "catégorie (nombre de personnages à A ou mieux), la file des runs à faire dans l'ordre posé et les "
                "dernières lignes closes. Des faits : aucune note, aucun ordre calculé, aucune place désignée ; le "
                "barème n'est pas vérifié sur Global. L'équipe n'est pas dans l'export du jeu : elle est posée à la "
                "main. Réponse bornée : trimmed liste ce qui a été raccourci. line_id seul : une ligne de la file en "
                "entier ; category et position : une place en entier.",
    input_schema={"type": "object", "additionalProperties": False, "properties": {
        "line_id": ID, "category": CATEGORY, "position": PLACE, "closed_offset": {"type": "integer", "minimum": 0},
        "closed_limit": {"type": "integer", "minimum": 0, "maximum": model.CLOSED_LIMIT_MAX}}},
    handler=trials_team,
))
register_tool(Tool(
    name="trials_slot_set",
    description="Pose ou remplace la vétérane d'une place de Team Trials (veteran_id du compte, négatif pour une "
                "saisie par capture ; null la retire), change le style joué ou la note. Seuls les champs fournis "
                "changent. base_revision obligatoire (0 pour une place jamais remplie). Un personnage déjà posé "
                "ailleurs, même dans une autre tenue, est signalé dans duplicates sans être refusé.",
    input_schema={"type": "object", "additionalProperties": False,
                  "required": ["category", "position", "base_revision"], "properties": {
                      "category": CATEGORY, "position": PLACE, "base_revision": REVISION,
                      "veteran_id": {"type": ["integer", "null"]},
                      "style": {"type": ["string", "null"], "enum": [*common.STYLES, None]},
                      "note": {"type": "string", "maxLength": model.NOTE_MAX}}},
    handler=trials_slot_set, write=True,
))
register_tool(Tool(
    name="trials_queue_add",
    description=f"Ajoute une run à faire à la file des Team Trials : intitulé, catégorie, place visée, raison, run "
                f"liée. position : rang voulu (1 = première), sinon en fin de file. L'ordre est celui que le joueur "
                f"ou Claude pose ; Paddock ne le calcule jamais. {model.OPEN_MAX} lignes à faire au plus.",
    input_schema={"type": "object", "additionalProperties": False, "required": ["title", "category"],
                  "properties": {**LINE, "position": {"type": "integer", "minimum": 1}}},
    handler=trials_queue_add, write=True,
))
register_tool(Tool(
    name="trials_queue_update",
    description="Modifie ou clôt une ligne de la file des Team Trials : changes avec les seuls champs à changer "
                "(category, slot, title, reason, run_id, state). state done (faite) ou dropped (abandonnée) la clôt ; "
                "todo la rouvre en fin de file. base_revision obligatoire. L'ordre se change par trials_queue_reorder.",
    input_schema={"type": "object", "additionalProperties": False, "required": ["id", "base_revision", "changes"],
                  "properties": {"id": ID, "base_revision": REVISION, "changes": {
                      "type": "object", "additionalProperties": False, "minProperties": 1,
                      "properties": {**LINE, "state": {"type": "string", "enum": list(model.STATES)}}}}},
    handler=trials_queue_update, write=True,
))
register_tool(Tool(
    name="trials_queue_reorder",
    description="Pose l'ordre de la file des Team Trials : lines, toutes les lignes à faire dans l'ordre voulu, "
                "chacune avec la révision lue. Refus si une ligne a changé, manque ou a été close entre-temps "
                "(relire).",
    input_schema={"type": "object", "additionalProperties": False, "required": ["lines"], "properties": {
        "lines": {"type": "array", "minItems": 1, "maxItems": model.OPEN_MAX, "items": {
            "type": "object", "additionalProperties": False, "required": ["id", "base_revision"],
            "properties": {"id": ID, "base_revision": REVISION}}}}},
    handler=trials_queue_reorder, write=True,
))

register_guide_section("Team Trials : équipe et file de runs", """\
Cinq catégories (sprint, mile, medium, long sur gazon ; dirt sur terre, distances Mile), trois places chacune : 15 \
places, un personnage une seule fois sur les 15, toutes tenues confondues (statut : document). Le barème des Team \
Trials est non vérifié sur le serveur Global : ne rien en déduire sans le dire.
Ligne du produit : Paddock montre des faits par place et garde l'ordre de la file ; cet ordre est posé par le joueur, \
ou par Claude à sa demande, jamais calculé. Ni note, ni place désignée par l'appli. Si Claude propose un ordre, il en \
donne les raisons (champ reason) et le joueur décide.
Lire : trials_team. L'export du jeu ne contient pas l'équipe en place : demander au joueur, ou lire ses captures.
Poser une vétérane : trials_slot_set {category: "mile", position: 2, base_revision: 0, veteran_id: 5001, \
style: "pace"} ; retirer : veteran_id null (style et note restent, sauf s'ils sont fournis). duplicates signale un \
personnage en double sans bloquer ; below_a liste les aptitudes sous A.
Skills d'une place : white, gold, unique, other (rareté inconnue) ; un unique hérité compte dans white. Une saisie par \
capture garde ses inconnues à null.
File : trials_queue_add {title, category, slot (1 à 3), reason, run_id, position (rang, sinon fin de file)} ; \
trials_queue_update {id, base_revision, changes} ; state done ou dropped pour clore ; trials_queue_reorder {lines: \
[{id, base_revision}, ...]} avec toute la file. Chaque écriture rend order : l'ordre et les révisions à jour.
Préparer une run : créer sa fiche dans une préparation (prep_create, prep_add), puis la lier par run_id : le joueur \
l'ouvre depuis la file. trimmed (null d'ordinaire) dit ce qui a été raccourci pour tenir la taille : reasons, \
closed (moins de lignes closes : suite par closed_offset = closed.next_offset), notes, runs, titles. Les textes coupés \
portent reason_cut, note_cut, title_cut ou run.cut : les relire entiers avant de les réécrire, par trials_team \
{line_id} ou {category, position}.""")
