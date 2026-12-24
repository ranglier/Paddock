"""Préparations exposées au connecteur : kind « preparation », outils d'écriture et run_compare.

Contrat JSON : docs/fr/preparations.md. Le compte vient toujours du contexte (require_account).
"""

from __future__ import annotations

from typing import Any

from paddock.core.toolkit import Kind, Sort, SortChoice, Tool, ToolContext, ToolError, clamp_limit, \
    register_guide_section, register_kind, register_tool, require_account
from paddock.prep import common, compare, model
from paddock.races import field as race_field, model as race_model

COMPARE_MAX = 50
NODE_SCHEMA = {"type": "string", "enum": list(model.NODES)}


def _offset(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        raise ToolError("offset : entier attendu") from None


def _list(ctx: ToolContext, filters: dict[str, Any], offset: int, limit: int,
          sort: SortChoice | None = None) -> dict[str, Any]:
    return model.list_preparations(ctx.conn, require_account(ctx), filters or {}, _offset(offset), clamp_limit(limit),
                                   sort)


def _get(ctx: ToolContext, ident: Any) -> dict[str, Any]:
    """Préparation (identifiant), ou un nœud entier : « run:<id> » (tous ses rattachements), « candidate:<id> », ou une
    entrée de course : « entry:<id> ». Une run porte aussi opponents, les stats des fiches adverses relevées."""
    account_id = require_account(ctx)
    reader = model.Reader(ctx.conn, account_id)
    text = str(ident).strip()
    if ":" in text:
        node, _, number = text.partition(":")
        if node not in ("run", "candidate", "entry") or not number.strip().isdigit():
            raise ToolError("id : identifiant de préparation, ou run:<id>, ou candidate:<id>, ou entry:<id>")
        if node == "entry":
            row = race_model.entry_row(ctx.conn, account_id, int(number))
            return {"node": node, "item": race_model.Reader(ctx.conn, account_id).entry(row),
                    "freshness": reader.freshness()}
        out = {"node": node, "item": reader.node(node, int(number)), "freshness": reader.freshness()}
        if node == "run":
            out["opponents"] = race_field.for_run(ctx.conn, account_id, out["item"]["preparation_id"])
        return out
    prep = reader.preparation(model.prep_row(ctx.conn, account_id, ident))
    return {**prep, "entries": race_model.Reader(ctx.conn, account_id).summary(prep["id"])}


def _search(ctx: ToolContext, query: str, limit: int) -> list[dict[str, Any]]:
    return model.search_preparations(ctx.conn, require_account(ctx), str(query or ""), clamp_limit(limit))


register_kind(Kind(
    name="preparation", scope="account",
    description="Préparations de Champions Meeting du compte : cible (CM du référentiel ou description libre, "
                "dates et leur statut), état, notes ; candidates (uma, rôle, style) ; runs planifiées (build ou "
                "parent : scénario, deck, cibles de stats, règle de conservation, achats par type de skill, "
                "parents, raisons) ; vétérans obtenus rattachés. get renvoie l'arbre complet avec les noms et une "
                "révision par nœud (à passer en base_revision pour modifier). Bornée : dans get d'une préparation, 5 "
                "vétérans rattachés par run (veterans_total, veterans_more) ; une run ou une candidate entière : "
                "get avec id run:<id> ou candidate:<id>. get renvoie aussi team : l'équipe déduite (trois premières "
                "candidates, vétérane rattachée « candidate » d'une run build, doublons de personnage). entries : "
                "nombre de relevés de course (entry_list ; un relevé : id entry:<id>).",
    list=_list, get=_get, search=_search,
    filters={"state": "draft (brouillon), in_progress (en cours) ou done (terminée)"},
    sorts=(Sort("updated_at", "Modification", "desc"), Sort("title", "Titre"),
           Sort("cm_date", "Date du CM (cible)", "desc")),
))


def _written(ctx: ToolContext, prep_id: int | None) -> dict[str, Any]:
    if prep_id is None:
        return {"preparation_id": None, "preparation_updated_at": None}
    return {"preparation_id": prep_id, "preparation_updated_at": model.touch(ctx.conn, prep_id)}


def prep_create(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    prep_id = model.create_preparation(ctx.conn, account_id, args or {})
    written = _written(ctx, prep_id)
    return {"preparation": _get(ctx, prep_id), **written}


def prep_update(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    node = args.get("node")
    ident, prep_id = model.update_node(ctx.conn, account_id, node, args.get("id"), args.get("base_revision"),
                                       args.get("changes"))
    written = _written(ctx, prep_id)
    return {"node": node, "item": model.Reader(ctx.conn, account_id).node(node, ident), **written}


def prep_add(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    node = args.get("node")
    ident, prep_id = model.add_node(ctx.conn, account_id, node, args.get("parent_id"), args.get("fields"))
    written = _written(ctx, prep_id)
    return {"node": node, "item": model.Reader(ctx.conn, account_id).node(node, ident), **written}


def prep_remove(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    node = args.get("node")
    prep_id = model.remove_node(ctx.conn, account_id, node, args.get("id"), args.get("base_revision"))
    removed = {"node": node, "id": int(args["id"])}
    if node == "preparation":
        return {"removed": removed, "preparation_id": prep_id, "preparation_updated_at": None}
    return {"removed": removed, **_written(ctx, prep_id)}


def prep_attach_veteran(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    run_id, veteran_id, prep_id = model.attach_veteran(ctx.conn, account_id, args or {})
    written = _written(ctx, prep_id)
    return {"item": model.Reader(ctx.conn, account_id).attachment_of(run_id, veteran_id), **written}


def prep_detach_veteran(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    run_id, veteran_id, prep_id = model.detach_veteran(ctx.conn, account_id, args or {})
    return {"removed": {"run_id": run_id, "veteran_id": veteran_id}, **_written(ctx, prep_id)}


def run_compare(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    limit = min(COMPARE_MAX, clamp_limit(args.get("limit", 25)))
    return compare.run_compare(ctx.conn, account_id, args.get("run_id"), _offset(args.get("offset")), limit)


ID = {"type": "integer", "minimum": 1}
REVISION = {"type": "integer", "minimum": 1, "description": "révision du nœud lue par get (contrôle de concurrence)"}
DATE_HELP = "date ISO : AAAA-MM-JJ ou AAAA-MM-JJTHH:MM:SSZ"
TARGET_SCHEMA = {
    "type": "object", "description": "cible libre ; en modification, chaque clé fournie remplace, null efface",
    "properties": {
        "racecourse": {"type": ["string", "null"]},
        "surface": {"type": ["string", "null"], "enum": [*common.SURFACES, None]},
        "distance": {"type": ["integer", "null"], "minimum": 1000, "maximum": 4000},
        "distance_category": {"type": ["string", "null"], "enum": [*common.DISTANCE_CATEGORIES, None]},
        "direction": {"type": ["string", "null"], "enum": [*model.DIRECTIONS, None]},
        "season": {"type": ["string", "null"], "enum": [*model.SEASONS, None]},
        "weather": {"type": ["string", "null"], "enum": [*model.WEATHERS, None]},
        "ground_condition": {"type": ["string", "null"], "enum": [*model.GROUND_CONDITIONS, None]},
        "start_at": {"type": ["string", "null"], "description": DATE_HELP},
        "end_at": {"type": ["string", "null"], "description": DATE_HELP},
        "date_status": {"type": ["string", "null"], "enum": [*model.DATE_STATUSES, None]},
    },
    "additionalProperties": False,
}
FIELDS_HELP = ("préparation : title, cm_id, target, state, notes ; candidate : card_id, role, style, position ; "
               "run : kind, label, card_id (parent), scenario_id, deck [{support_card_id, source owned|borrowed}], "
               "stat_targets {stat: valeur}, keep_rule [{type aptitude_min|stat_min|skills_all|skills_count|"
               "factor_min, …, label}], purchases [{category, label, rank, reason, skills [{skill_id, note}]}], "
               "parents {owned {veteran_id}, borrowed {lender_id, lender_name, card_id, score, description, alternates "
               "[{lender_id, lender_name, card_id, score, affinity, note}], chosen_lender_id}}, reasons, position. "
               "Formats détaillés : ressource paddock://guide, section « Préparations : formats des champs ».")

register_tool(Tool(
    name="prep_create",
    description="Crée une préparation de CM du compte : titre, CM du référentiel (cm_id) et/ou cible libre "
                "(hippodrome, surface, distance, sens, saison, météo, terrain, dates et leur statut estimated ou "
                "confirmed), état (draft par défaut), notes. Renvoie la préparation complète.",
    input_schema={"type": "object", "required": ["title"], "additionalProperties": False, "properties": {
        "title": {"type": "string", "maxLength": model.SHORT}, "cm_id": {"type": ["integer", "null"]},
        "target": TARGET_SCHEMA, "state": {"type": "string", "enum": list(model.STATES)},
        "notes": {"type": "string", "maxLength": model.LONG}}},
    handler=prep_create, write=True,
))
register_tool(Tool(
    name="prep_update",
    description="Modifie un nœud (preparation, candidate ou run) : champs partiels dans changes ; deck, "
                "stat_targets, keep_rule, purchases et parents sont remplacés en entier. base_revision obligatoire : "
                "refus si le nœud a changé (relire avec get). " + FIELDS_HELP,
    input_schema={"type": "object", "required": ["node", "id", "base_revision", "changes"],
                  "additionalProperties": False, "properties": {
                      "node": NODE_SCHEMA, "id": ID, "base_revision": REVISION, "changes": {"type": "object"}}},
    handler=prep_update, write=True,
))
register_tool(Tool(
    name="prep_add",
    description="Ajoute une candidate à une préparation (node candidate, parent_id = préparation, card_id "
                "obligatoire) ou une run à une candidate (node run, parent_id = candidate, kind obligatoire, "
                "card_id obligatoire pour une run parent). " + FIELDS_HELP,
    input_schema={"type": "object", "required": ["node", "parent_id", "fields"], "additionalProperties": False,
                  "properties": {"node": {"type": "string", "enum": ["candidate", "run"]}, "parent_id": ID,
                                 "fields": {"type": "object"}}},
    handler=prep_add, write=True,
))
register_tool(Tool(
    name="prep_remove",
    description="Supprime un nœud et ses descendants (préparation : candidates, runs et rattachements, et aussi ses "
                "relevés de course : entrées, courses et fiches adverses, qui ne se réimportent pas). "
                "base_revision obligatoire. Les vétérans eux-mêmes ne sont pas touchés.",
    input_schema={"type": "object", "required": ["node", "id", "base_revision"], "additionalProperties": False,
                  "properties": {"node": NODE_SCHEMA, "id": ID, "base_revision": REVISION}},
    handler=prep_remove, write=True,
))
register_tool(Tool(
    name="prep_attach_veteran",
    description="Rattache un vétéran du compte (veteran_id = trained_chara_id) à une run, avec une étiquette "
                "(candidate par défaut, reserve, discarded) et une note. Déjà rattaché : modifie étiquette et "
                "note, base_revision du rattachement obligatoire.",
    input_schema={"type": "object", "required": ["run_id", "veteran_id"], "additionalProperties": False,
                  "properties": {"run_id": ID, "veteran_id": ID,
                                 "label": {"type": "string", "enum": list(model.LABELS)},
                                 "note": {"type": "string", "maxLength": model.NOTE}, "base_revision": REVISION}},
    handler=prep_attach_veteran, write=True,
))
register_tool(Tool(
    name="prep_detach_veteran",
    description="Détache un vétéran d'une run (base_revision facultatif, contrôlé s'il est fourni).",
    input_schema={"type": "object", "required": ["run_id", "veteran_id"], "additionalProperties": False,
                  "properties": {"run_id": ID, "veteran_id": ID, "base_revision": REVISION}},
    handler=prep_detach_veteran, write=True,
))
register_tool(Tool(
    name="run_compare",
    description="Pour une run, les vétérans rattachés face aux cibles et à la règle de conservation : stats et "
                "écart à chaque cible, chaque condition remplie, non remplie ou inconnue avec la valeur constatée, "
                "skills attendus présents et absents ; unique_chain : déclenchements de skills demandés par l'unique "
                "et skills prévus qui comptent. Des faits seulement : aucun score, aucun classement ; ordre "
                "de rattachement. opponents : stats des fiches adverses relevées en course, avec leur biais (null sans "
                "fiche). À Claude de comparer et de dire ce qu'il en tire, sources à l'appui.",
    input_schema={"type": "object", "required": ["run_id"], "additionalProperties": False, "properties": {
        "run_id": ID, "offset": {"type": "integer", "minimum": 0},
        "limit": {"type": "integer", "minimum": 1, "maximum": COMPARE_MAX}}},
    handler=run_compare,
))

register_guide_section("Préparations : formats des champs", f"""\
Arbre : préparation > candidates ({model.CANDIDATES_MAX} au plus) > runs ({model.RUNS_MAX} au plus par candidate) > \
vétérans rattachés ({model.ATTACHED_MAX} au plus par run). get d'une préparation montre \
{model.ATTACHED_PREVIEW} rattachements par run (veterans_total, veterans_more) ; get avec id run:<id> ou \
candidate:<id> lit un nœud entier. Chaque nœud porte revision, à passer en base_revision pour le modifier.
Champs d'une run (prep_add fields, prep_update changes) :
- kind : build (la candidate elle-même) ou parent (card_id obligatoire : l'uma entraînée comme parent) ; label ;
  scenario_id (kind scenario) ; reasons (texte) ; position.
- deck : au plus {model.DECK_MAX} objets {{support_card_id, source}} ; source owned (dans le roster du compte) ou \
borrowed.
- stat_targets : {{speed, stamina, power, guts, wiz}} entiers de 0 à {model.STAT_MAX}, seules les stats utiles.
- keep_rule : liste de conditions (20 au plus), chacune avec label facultatif :
  {{type: aptitude_min, aptitude: turf|dirt|sprint|mile|medium|long|front|pace|late|end, min: lettre S à G}} ;
  {{type: stat_min, stat, min: entier}} ;
  {{type: skills_all, skill_ids: [identifiants]}} (tous présents) ;
  {{type: skills_count, skill_ids: [...], min: n}} (au moins n présents) ;
  {{type: factor_min, factor_group_id (group_id du kind factor), min_stars: 1 à 3}} (facteur propre du vétéran).
  Skills comparés par identifiant exact : version dorée, blanche et unique héritée sont des skills distincts.
- purchases : achats par type, {model.PURCHASES_MAX} au plus : {{category (clé libre courte), label, rank (ordre \
d'achat, entier), reason, skills: [{{skill_id, note}}]}}.
- parents : {{owned: {{veteran_id}}, borrowed: {{lender_id (identifiant du prêteur, chiffres), lender_name (nom du \
dresseur), card_id (uma du parent), score (score du parent dans le jeu), description, alternates, \
chosen_lender_id}}}} ; chaque clé facultative ; parents est remplacé en entier.
  alternates : remplaçants dans l'ordre d'essai, {model.ALTERNATES_MAX} au plus : [{{lender_id (obligatoire), \
lender_name, card_id, score, affinity (entier donné par calc affinity ou parent_search), note \
({model.LENDER_NOTE} caractères)}}]. Un prêteur par entrée, jamais dans description : la fiche de run donne à chacun \
sa ligne et son bouton Copier.
  chosen_lender_id : prêteur réellement utilisé, le principal ou l'un des alternates ; à écrire quand le joueur le dit.
  En lecture s'ajoutent uma (nom de la carte) et lender (nom et score du parent partagé, relevé gardé de uma.moe) : \
jamais stockés, ignorés en écriture. parents.affinity et l'étincelle rose de deck_check portent sur le prêteur de \
chosen_lender_id, sinon sur le principal ; affinity.lender dit lequel.
  Ne jamais écrire l'identifiant du compte de jeu du joueur lui-même.
Lecture d'une run entière (get run:<id>) : chaque skill de keep_rule et de purchases porte need_skill_point (coût de \
base, hors indices), conditions (condition brute, par bloc) et flags (depends_on_position, depends_on_other_runner, \
random_point : variables de la condition ; position_in_all_cases, other_runner_in_all_cases : false si une branche \
« @ » ou un bloc s'en passe). Des faits, pas une fiabilité ; get d'une préparation ne les reprend pas.
unique_chain (runs build : get run:<id>, run_compare, cm_brief rubrique unique_chains) : ce que la condition de \
l'unique demande en déclenchements de skills ; null si elle ne porte aucun compteur activate_count_* ou si \
l'unique est inconnu. counter et needs (compteur, minimum) ; planned : récupérations prévues d'office (obligatoires \
de keep_rule, purchases, et ce qu'une liste skills_count impose au minimum) ; planned_max : listes prises en entier ; spare \
(planned - needs) ; counted_skills (choice : ne vient que d'une liste au choix) ; counts : combien dépendent de la position \
(position), dans un des cas de leur condition (position_some_cases), ont une condition inconnue (position_unknown) ou \
un compte par le jeu non établi (unverified). wit_only_chance (heuristique) : needs skills donnés partent tous au seul \
test de Wit, cible wit_used ; ignores : la position n'est pas modélisée. Selon le cas : needs_by_case (minimums \
différents d'une branche à l'autre ; needs, spare null), in_all_cases false (un des cas s'en passe ; spare null), \
other_counters (autres compteurs exigés), unverified, unparsed (termes non lus, bruts). planned null : compteur dont \
les skills comptés ne sont pas établis.
Candidate : card_id (carte d'uma), role (texte libre), style (front, pace, late, end), position.
Préparation : title, cm_id (kind cm), target {{racecourse, surface, distance, distance_category, direction, season, \
weather, ground_condition, start_at, end_at (AAAA-MM-JJ ou AAAA-MM-JJTHH:MM:SSZ), date_status \
estimated|confirmed}}, state draft|in_progress|done, notes.
Rattachement : prep_attach_veteran {{run_id, veteran_id, label candidate|reserve|discarded, note}} ; run_compare \
confronte les vétérans rattachés aux cibles et à la règle.
Équipe (team dans get d'une préparation) : déduite, sans saisie. members : les trois premières candidates (ordre \
des positions), extra : les suivantes. Vétérane retenue d'une candidate : son rattachement label candidate sur une \
run build ; plusieurs : le plus récemment modifié, ambiguous true et others (à trancher par prep_attach_veteran, \
label reserve). duplicates : personnage présent plusieurs fois parmi les retenues (une uma ne figure qu'une fois dans \
une équipe). Pour composer l'équipe : positions des candidates et étiquettes des rattachements.""")
