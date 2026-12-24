"""Kinds du référentiel (portée « ref ») : skill, uma, character, support_card, factor, race, cm, scenario.

Chaque réponse porte un bloc freshness (date et empreinte SHA-256 du dernier import de master.mdb). Les lignes
retirées du jeu sont exclues. Des faits seulement : aucun tri par intérêt, aucun score ; les tris offerts (Sort)
portent sur une valeur du jeu (nom, rareté, coût, distance, date). Les listes d'umas et de cartes support marquent
celles que possède le compte du contexte (owned), lu dans le roster de ce seul compte.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from paddock.core.toolkit import Kind, Sort, SortChoice, ToolContext, ToolError, clamp_limit, \
    register_guide_section, register_kind, sql_order
from paddock.ref import queries

ACTIVE = "retired_at IS NULL"
CODES = {
    "style": {v: k for k, v in queries.STYLES.items()},
    "distance": {v: k for k, v in queries.DISTANCES.items()},
    "surface": {v: k for k, v in queries.SURFACES.items()},
}
CODE_HELP = {"style": "1 front, 2 pace, 3 late, 4 end", "distance": "1 sprint, 2 mile, 3 medium, 4 long",
             "surface": "1 turf, 2 dirt"}


def freshness(ctx: ToolContext) -> dict[str, Any]:
    info = queries.last_import(ctx.conn)
    if info is None:
        return {"imported_at": None, "sha256": None, "source": "master.mdb",
                "note": "référentiel jamais importé"}
    return info


def _int(filters: dict[str, Any], name: str) -> int | None:
    value = filters.get(name)
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ToolError(f"Filtre {name} : entier attendu, reçu {value!r}") from None


def _code(filters: dict[str, Any], name: str) -> int | None:
    value = filters.get(name)
    if value is None or value == "":
        return None
    if isinstance(value, str) and value.strip().lower() in CODES[name]:
        return CODES[name][value.strip().lower()]
    try:
        code = int(value)
    except (TypeError, ValueError):
        code = None
    if code not in CODES[name].values():
        raise ToolError(f"Filtre {name} : valeur inconnue {value!r} ({CODE_HELP[name]})")
    return code


def _check(filters: dict[str, Any], allowed: dict[str, str]) -> None:
    unknown = sorted(set(filters) - set(allowed) - {"include_retired"})
    if unknown:
        raise ToolError(f"Filtre(s) inconnu(s) : {', '.join(unknown)} ; filtres possibles : "
                        f"{', '.join(sorted(allowed))}")


def _like(text: Any) -> str:
    escaped = str(text).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class Query:
    """Construction d'un SELECT paginé ; table : clause FROM, table principale sous l'alias t."""

    def __init__(self, ctx: ToolContext, table: str, columns: str, filters: dict[str, Any], order: str) -> None:
        self.ctx, self.table, self.columns, self.order = ctx, table, columns, order
        self.where: list[str] = [] if filters.get("include_retired") else [f"t.{ACTIVE}"]
        self.params: list[Any] = []

    def add(self, clause: str, *params: Any) -> None:
        self.where.append(clause)
        self.params.extend(params)

    def run(self, offset: int, limit: int | None) -> dict[str, Any]:
        """limit None : toutes les lignes (filtrage complété hors SQL par l'appelant, qui pagine lui-même)."""
        limit = clamp_limit(limit) if limit is not None else -1
        offset = max(0, int(offset or 0))
        where = f"WHERE {' AND '.join(self.where)}" if self.where else ""
        total = self.ctx.conn.execute(f"SELECT COUNT(*) FROM {self.table} {where}", self.params).fetchone()[0]
        rows = self.ctx.conn.execute(
            f"SELECT {self.columns} FROM {self.table} {where} ORDER BY {self.order} LIMIT ? OFFSET ?",
            [*self.params, limit, offset]).fetchall()
        return {"items": [dict(r) for r in rows], "total": total, "offset": offset, "limit": limit,
                "freshness": freshness(self.ctx)}


def _name_filter(q: Query, filters: dict[str, Any], column: str = "t.name") -> None:
    if filters.get("name"):
        q.add(f"{column} LIKE ? ESCAPE '\\'", _like(filters["name"]))


def _search(kind: str, table: str, label: str, snippet: str,
            extra: tuple[str, ...] = ()) -> Callable[[ToolContext, str, int], list]:
    """extra : colonnes de la table rendues telles quelles (rareté, type), pour les badges de l'interface."""
    columns = "".join(f", t.{c} AS {c}" for c in extra)

    def search(ctx: ToolContext, query: str, limit: int) -> list[dict[str, Any]]:
        rows = ctx.conn.execute(
            f"SELECT t.id AS id, {label} AS label, {snippet} AS snippet{columns} FROM {table} t "
            f"WHERE t.{ACTIVE} AND {label} LIKE ? ESCAPE '\\' ORDER BY t.id LIMIT ?",
            (_like(query), clamp_limit(limit))).fetchall()
        fresh = freshness(ctx)
        return [{"kind": kind, "id": r["id"], "label": r["label"], "snippet": r["snippet"],
                 **{c: r[c] for c in extra}, "freshness": fresh} for r in rows]
    return search


def _ident(ident: Any) -> int | None:
    try:
        return int(str(ident).strip())
    except (TypeError, ValueError):
        return None


def _get(kind: str, fetch: Callable[[Any, int], dict[str, Any] | None]) -> Callable[[ToolContext, Any], dict]:
    def get(ctx: ToolContext, ident: Any) -> dict[str, Any]:
        number = _ident(ident)
        data = fetch(ctx.conn, number) if number is not None else None
        if data is None:
            raise ToolError(f"{kind} introuvable : {ident!r}")
        data["freshness"] = freshness(ctx)
        return data
    return get


# --- Tris -----------------------------------------------------------------------------------------------------
# Clé -> expression écrite ici. Nom d'une uma ou d'une carte : personnage, puis nom complet (qui commence par la
# tenue entre crochets), casse ignorée.

NAME = Sort("name", "Nom")
CARD_NAME = Sort("name", "Nom (personnage, puis tenue)")
CHARA_THEN_NAME = ("(SELECT h.name FROM ref_characters h WHERE h.id = t.chara_id) COLLATE NOCASE",
                   "t.name COLLATE NOCASE")
TYPE_ORDER = ("CASE lower(t.type_label) WHEN 'speed' THEN 1 WHEN 'stamina' THEN 2 WHEN 'power' THEN 3 "
              "WHEN 'guts' THEN 4 WHEN 'wit' THEN 5 WHEN 'pal' THEN 6 WHEN 'group' THEN 7 END")


def _order(sort: SortChoice | None, expressions: dict[str, Any], default: str) -> str:
    return sql_order(sort, expressions, "t.id", default=default)


def _mark_owned(ctx: ToolContext, result: dict[str, Any], table: str, column: str, fields: tuple[str, ...]) -> None:
    """owned : ce que le compte du contexte possède de chaque objet de la page (None : pas possédé). Rien sans
    compte (tâche du serveur)."""
    if ctx.account_id is None:
        return
    ids = [item["id"] for item in result["items"]]
    owned: dict[int, dict[str, Any]] = {}
    if ids:
        marks = ", ".join("?" for _ in ids)
        for row in ctx.conn.execute(f"SELECT {column}, {', '.join(fields)} FROM {table} WHERE account_id = ? "
                                    f"AND {column} IN ({marks})", [ctx.account_id, *ids]):
            owned[row[column]] = {f: row[f] for f in fields}
    for item in result["items"]:
        item["owned"] = owned.get(item["id"])


# --- skill ----------------------------------------------------------------------------------------------------

SKILL_SORTS = {"name": "t.name COLLATE NOCASE", "rarity": "t.rarity", "cost": "t.need_skill_point"}
UMA_SORTS = {"name": CHARA_THEN_NAME, "rarity": "t.default_rarity"}
SUPPORT_SORTS = {"name": CHARA_THEN_NAME, "rarity": "t.rarity", "type": TYPE_ORDER}

SKILL_FILTERS = {
    "name": "nom contient (casse ignorée)",
    "rarity": "rareté du jeu (1 blanc, 2 doré, 3 à 5 unique, 6 : sens non établi)",
    "style": "la condition exige ce style (front, pace, late, end ou 1 à 4)",
    "distance": "la condition exige cette distance (sprint, mile, medium, long ou 1 à 4)",
    "surface": "la condition exige cette surface (turf, dirt ou 1, 2)",
    "effect_type": "a un effet de ce type (ability_type, ex. 27 vitesse cible, 31 accélération, 9 récupération)",
    "condition": "la condition ou la précondition contient ce texte tel quel (ex. activate_count_heal>=3, "
                 "running_style==2&phase_firsthalf_random==2)",
}


def _required_clause(q: Query, column: str, code: int | None) -> None:
    if code is not None:
        q.add(f"(',' || t.{column} || ',') LIKE ?", f"%,{code},%")


def skill_list(ctx: ToolContext, filters: dict[str, Any], offset: int, limit: int,
               sort: SortChoice | None = None) -> dict[str, Any]:
    _check(filters, SKILL_FILTERS)
    q = Query(ctx, "ref_skills t", "t.id, t.name, t.rarity, t.need_skill_point, t.description", filters,
              _order(sort, SKILL_SORTS, "t.id"))
    _name_filter(q, filters)
    if (rarity := _int(filters, "rarity")) is not None:
        q.add("t.rarity = ?", rarity)
    _required_clause(q, "required_styles", _code(filters, "style"))
    _required_clause(q, "required_distances", _code(filters, "distance"))
    _required_clause(q, "required_grounds", _code(filters, "surface"))
    if (effect := _int(filters, "effect_type")) is not None:
        q.add(f"EXISTS (SELECT 1 FROM ref_skill_effects e WHERE e.skill_id = t.id AND e.ability_type = ? "
              f"AND e.{ACTIVE})", effect)
    if filters.get("condition"):
        pattern = _like(str(filters["condition"]).strip())
        q.add(f"EXISTS (SELECT 1 FROM ref_skill_conditions c WHERE c.skill_id = t.id AND c.{ACTIVE} AND "
              "(c.condition LIKE ? ESCAPE '\\' OR c.precondition LIKE ? ESCAPE '\\'))", pattern, pattern)
    return q.run(offset, limit)


def skill_get(ctx: ToolContext, ident: Any) -> dict[str, Any]:
    number = _ident(ident)
    if number is None:
        ids = queries.find_skill_ids(ctx.conn, str(ident).strip())
        if len(ids) > 1:
            return {"matches": [queries.skill_summary(ctx.conn, i) for i in ids],
                    "note": "plusieurs skills portent ce nom : demander get avec l'identifiant",
                    "freshness": freshness(ctx)}
        number = ids[0] if ids else None
    data = queries.skill(ctx.conn, number) if number is not None else None
    if data is None:
        raise ToolError(f"skill introuvable : {ident!r}")
    data["own_skill_of"] = queries.umas_with_skill(ctx.conn, number)
    data["unique_of"] = queries.umas_with_unique(ctx.conn, number)
    data["hint_from"] = queries.cards_giving_hint(ctx.conn, number)
    meta = queries.event_skills_meta(ctx.conn)
    data["event_from"] = {**meta, "cards": queries.cards_with_event_skill(ctx.conn, number)
                          if meta["state"] == "fetched" else None}
    data["freshness"] = freshness(ctx)
    return data


# --- uma, character -------------------------------------------------------------------------------------------

UMA_FILTERS = {"name": "nom complet contient", "chara_id": "personnage", "rarity": "rareté de départ (étoiles)",
               "skill_id": "a ce skill en skill propre", "unique_skill_id": "a ce skill pour unique"}


def uma_list(ctx: ToolContext, filters: dict[str, Any], offset: int, limit: int,
             sort: SortChoice | None = None) -> dict[str, Any]:
    _check(filters, UMA_FILTERS)
    q = Query(ctx, "ref_uma_cards t", "t.id, t.name, t.title, t.chara_id, t.default_rarity, t.unique_skill_id",
              filters, _order(sort, UMA_SORTS, "t.id"))
    _name_filter(q, filters)
    for name, column in (("chara_id", "chara_id"), ("rarity", "default_rarity"),
                         ("unique_skill_id", "unique_skill_id")):
        if (value := _int(filters, name)) is not None:
            q.add(f"t.{column} = ?", value)
    if (skill_id := _int(filters, "skill_id")) is not None:
        q.add(f"EXISTS (SELECT 1 FROM ref_uma_card_skills s WHERE s.card_id = t.id AND s.skill_id = ? "
              f"AND s.{ACTIVE})", skill_id)
    result = q.run(offset, limit)
    _mark_owned(ctx, result, "roster_umas", "card_id", ("rarity", "talent_level"))
    return result


CHARACTER_FILTERS = {"name": "nom contient"}


def character_list(ctx: ToolContext, filters: dict[str, Any], offset: int, limit: int,
                   sort: SortChoice | None = None) -> dict[str, Any]:
    _check(filters, CHARACTER_FILTERS)
    q = Query(ctx, "ref_characters t", "t.id, t.name", filters,
              _order(sort, {"name": "t.name COLLATE NOCASE"}, "t.id"))
    _name_filter(q, filters)
    return q.run(offset, limit)


# --- support_card ---------------------------------------------------------------------------------------------

SUPPORT_FILTERS = {
    "name": "nom complet contient", "id": "identifiant de carte", "chara_id": "personnage",
    "rarity": "rareté (1, 2, 3)",
    "type": "type de carte : libellé (speed, stamina, power, guts, wit, pal, group) ou command_id",
    "hint_skill_id": "donne ce skill en indice",
    "style": "avec distance/surface : ajoute à chaque carte hints_total et hints_compatible",
    "distance": "voir style", "surface": "voir style",
}


def support_card_list(ctx: ToolContext, filters: dict[str, Any], offset: int, limit: int,
                      sort: SortChoice | None = None) -> dict[str, Any]:
    _check(filters, SUPPORT_FILTERS)
    q = Query(ctx, "ref_support_cards t", "t.id, t.name, t.title, t.rarity, t.type_label, t.command_id, "
              "t.support_card_type", filters, _order(sort, SUPPORT_SORTS, "t.id"))
    _name_filter(q, filters)
    for name in ("id", "chara_id", "rarity"):
        if (value := _int(filters, name)) is not None:
            q.add(f"t.{name} = ?", value)
    kind = filters.get("type")
    if kind not in (None, ""):
        number = _ident(kind)
        if number is not None:
            q.add("t.command_id = ?", number)
        else:
            q.add("t.type_label = ? COLLATE NOCASE", str(kind).strip())
    if (skill_id := _int(filters, "hint_skill_id")) is not None:
        q.add(f"EXISTS (SELECT 1 FROM ref_support_card_hints h WHERE h.card_id = t.id AND h.skill_id = ? "
              f"AND h.gain_type = 0 AND h.{ACTIVE})", skill_id)
    result = q.run(offset, limit)
    _mark_owned(ctx, result, "roster_supports", "support_card_id", ("limit_break_count", "level", "max_level"))
    style, distance, surface = _code(filters, "style"), _code(filters, "distance"), _code(filters, "surface")
    if (style, distance, surface) != (None, None, None):
        for item in result["items"]:
            hints = queries.support_card_hints(ctx.conn, item["id"], style, distance, surface)
            item["hints_total"], item["hints_compatible"] = hints["total"], hints["compatible"]
            item["hints_incompatible"] = [{"skill_id": h["skill_id"], "name": h["name"], "conflicts": h["conflicts"]}
                                          for h in hints["hints"] if not h["compatible"]]
        result["hint_rule"] = ("compatible : la condition du skill a au moins une branche sans running_style, "
                               "distance_type ou ground_type contraire (fait mécanique, pas un jugement)")
    return result


# --- factor, race, cm, scenario -------------------------------------------------------------------------------

FACTOR_FILTERS = {"name": "nom contient", "stars": "nombre d'étoiles (rareté)", "factor_type": "type brut",
                  "group_id": "groupe de facteurs"}


def factor_list(ctx: ToolContext, filters: dict[str, Any], offset: int, limit: int,
                sort: SortChoice | None = None) -> dict[str, Any]:
    _check(filters, FACTOR_FILTERS)
    q = Query(ctx, "ref_factors t", "t.id, t.name, t.rarity AS stars, t.factor_type, t.group_id", filters,
              _order(sort, {"name": "t.name COLLATE NOCASE", "stars": "t.rarity"}, "t.id"))
    _name_filter(q, filters)
    for name, column in (("stars", "rarity"), ("factor_type", "factor_type"), ("group_id", "group_id")):
        if (value := _int(filters, name)) is not None:
            q.add(f"t.{column} = ?", value)
    return q.run(offset, limit)


RACE_FILTERS = {"name": "nom contient", "grade": "code de grade brut (ex. 100)", "surface": "turf, dirt ou 1, 2",
                "distance": "distance exacte en mètres", "distance_min": "distance minimale (m)",
                "distance_max": "distance maximale (m)", "track": "hippodrome : nom contient"}
RACE_TABLE = ("ref_races t LEFT JOIN ref_race_courses c ON c.id = t.course_set_id "
              "LEFT JOIN ref_race_tracks k ON k.id = c.track_id")


def race_list(ctx: ToolContext, filters: dict[str, Any], offset: int, limit: int,
              sort: SortChoice | None = None) -> dict[str, Any]:
    _check(filters, RACE_FILTERS)
    q = Query(ctx, RACE_TABLE, "t.id, t.name, t.grade, c.distance, c.ground, c.turn, k.name AS track_name",
              filters, _order(sort, {"name": "t.name COLLATE NOCASE", "distance": "c.distance"}, "t.id"))
    _name_filter(q, filters)
    if (grade := _int(filters, "grade")) is not None:
        q.add("t.grade = ?", grade)
    if (surface := _code(filters, "surface")) is not None:
        q.add("c.ground = ?", surface)
    for name, op in (("distance", "="), ("distance_min", ">="), ("distance_max", "<=")):
        if (value := _int(filters, name)) is not None:
            q.add(f"c.distance {op} ?", value)
    if filters.get("track"):
        q.add("k.name LIKE ? ESCAPE '\\'", _like(filters["track"]))
    result = q.run(offset, limit)
    for item in result["items"]:
        item["surface"] = queries.SURFACES.get(item["ground"])
        item["turn_label"] = queries.TURNS.get(item["turn"])
    return result


CM_FILTERS = {"name": "nom contient", "start_from": "début à partir de (date ISO)",
              "start_to": "début jusqu'à (date ISO)", "surface": "turf, dirt ou 1, 2",
              "distance": "distance exacte en mètres", "track": "hippodrome : nom contient"}
CM_COURSE_FILTERS = ("surface", "distance", "track")


def cm_list(ctx: ToolContext, filters: dict[str, Any], offset: int, limit: int,
            sort: SortChoice | None = None) -> dict[str, Any]:
    _check(filters, CM_FILTERS)
    q = Query(ctx, "ref_cms t", "t.id, t.name, t.start_at, t.end_at", filters,
              _order(sort, {"name": "t.name COLLATE NOCASE", "start_at": "t.start_at"}, "t.start_at, t.id"))
    _name_filter(q, filters)
    if filters.get("start_from"):
        q.add("t.start_at >= ?", str(filters["start_from"]))
    if filters.get("start_to"):
        q.add("t.start_at <= ?", str(filters["start_to"]))
    surface, distance = _code(filters, "surface"), _int(filters, "distance")
    track = str(filters.get("track") or "").strip().lower()
    if not any(filters.get(k) not in (None, "") for k in CM_COURSE_FILTERS):
        result = q.run(offset, limit)
        for item in result["items"]:
            _cm_course(ctx, item)
        return result
    # Piste déduite des manches (une seule course par CM) : filtrée ici, quelques dizaines de CM au plus.
    everything = q.run(0, None)
    kept = []
    for item in everything["items"]:
        _cm_course(ctx, item)
        if surface is not None and item["surface"] != queries.SURFACES.get(surface):
            continue
        if distance is not None and item["distance"] != distance:
            continue
        if track and track not in str(item["track_name"] or "").lower():
            continue
        kept.append(item)
    limit, offset = clamp_limit(limit), max(0, int(offset or 0))
    return {**everything, "items": kept[offset:offset + limit], "total": len(kept), "offset": offset, "limit": limit}


def _cm_course(ctx: ToolContext, item: dict[str, Any]) -> None:
    course = (queries.cm(ctx.conn, item["id"]) or {}).get("course") or {}
    item.update({k: course.get(k) for k in ("track_name", "distance", "surface", "turn_label")})


SCENARIO_FILTERS = {"name": "nom contient"}


def scenario_list(ctx: ToolContext, filters: dict[str, Any], offset: int, limit: int,
                  sort: SortChoice | None = None) -> dict[str, Any]:
    _check(filters, SCENARIO_FILTERS)
    q = Query(ctx, "ref_scenarios t", "t.id, t.name, t.start_at, t.end_at", filters,
              _order(sort, {"name": "t.name COLLATE NOCASE", "start_at": "t.start_at"}, "t.sort_id, t.id"))
    _name_filter(q, filters)
    return q.run(offset, limit)


REF_KINDS: dict[str, Kind] = {
    k.name: k for k in (
        Kind("skill", "ref", "Skill du jeu : nom, description, rareté, coût, conditions, effets lisibles, classe "
             "factuelle de la condition, umas qui l'ont en propre ou en unique, cartes qui le donnent en indice, "
             "cartes dont un événement peut le donner en indice (event_from, source GameTora). get accepte "
             "l'identifiant ou le nom exact.", skill_list, skill_get,
             _search("skill", "ref_skills", "t.name", "t.description", ("rarity",)), SKILL_FILTERS),
        Kind("uma", "ref", "Carte d'uma (tenue) : aptitudes de base, skills propres et rang requis, skill unique "
             "et sa condition, stats par rareté. list : owned = étoiles et éveil si le compte la possède, sinon "
             "null.", uma_list, _get("uma", queries.uma_card),
             _search("uma", "ref_uma_cards", "t.name", "t.title", ("default_rarity",)), UMA_FILTERS),
        Kind("character", "ref", "Personnage : cartes d'uma, cartes support, relations de succession.",
             character_list, _get("character", queries.character),
             _search("character", "ref_characters", "t.name", "NULL"), CHARACTER_FILTERS),
        Kind("support_card", "ref", "Carte support : type, rareté, paliers bruts d'effets (sans interpolation), "
             "effet unique, indices de skills, skills que ses événements peuvent donner en indice (event_skills, "
             "source GameTora) ; list avec style/distance/surface donne la part d'indices "
             "compatibles ; owned = limit breaks et niveau si le compte la possède, sinon null.",
             support_card_list, _get("support_card", queries.support_card),
             _search("support_card", "ref_support_cards", "t.name", "t.type_label",
                     ("rarity", "type_label", "support_card_type")), SUPPORT_FILTERS),
        Kind("factor", "ref", "Facteur (étincelle) : nom, groupe, type, étoiles.", factor_list,
             _get("factor", queries.factor), _search("factor", "ref_factors", "t.name", "t.description"),
             FACTOR_FILTERS),
        Kind("race", "ref", "Course : piste (hippodrome, distance, surface, sens), grade, instances.", race_list,
             _get("race", queries.race), _search("race", "ref_races", "t.name", "NULL"), RACE_FILTERS),
        Kind("cm", "ref", "Champions Meeting (calendrier de master.mdb) : dates, manches, course et conditions.",
             cm_list, _get("cm", queries.cm), _search("cm", "ref_cms", "t.name", "t.start_at"), CM_FILTERS),
        Kind("scenario", "ref", ("Scénario d'entraînement : nom, description, dates, plafonds de stats ; get : "
                                 "cartes Pal ou Group reliées (cards, règle déduite des données : cards_rule) et "
                                 "cartes interdites (restricted_cards)."),
             scenario_list, _get("scenario", queries.scenario),
             _search("scenario", "ref_scenarios", "t.name", "t.description"), SCENARIO_FILTERS),
    )
}

REF_SORTS: dict[str, tuple[Sort, ...]] = {
    "skill": (NAME, Sort("rarity", "Rareté", "desc"), Sort("cost", "Coût en points de skill")),
    "uma": (CARD_NAME, Sort("rarity", "Étoiles de départ", "desc")),
    "character": (NAME,),
    "support_card": (CARD_NAME, Sort("rarity", "Rareté", "desc"), Sort("type", "Type (Speed à Wit)")),
    "factor": (NAME, Sort("stars", "Étoiles", "desc")),
    "race": (NAME, Sort("distance", "Distance")),
    "cm": (Sort("start_at", "Date de début", "desc"), NAME),
    "scenario": (NAME, Sort("start_at", "Date de début", "desc")),
}

for _name, _kind in REF_KINDS.items():
    REF_KINDS[_name] = register_kind(replace(_kind, freshness=freshness, sorts=REF_SORTS[_name]))

register_guide_section("Skills d'événements des cartes support", """\
Les événements d'une carte support peuvent donner des skills en indice, que master.mdb ne relie pas à la carte. Source :
jeu de données public de GameTora, relevé par l'instance ; statut guide, non vérifié en jeu ; citer la source et la date
(read_at : lecture des données ; checked_at : dernière vérification).
- get support_card : event_skills (skills, même règle de compatibilité que hints) ; get skill : event_from (cards) ;
  cm_brief, rubrique supports : event_skills {total, compatible} par carte ; get run:<id> : event_hints (skills de la
  règle et des achats, avec les cartes du deck) et, dans deck_check, event_cards de chaque fait keep_skill.
- state not_fetched (non renseigné) : le relevé n'a jamais abouti, listes à null. Le dire ; ne pas conclure à une
  absence.
- Dire « peut donner » ou « indice possible par événement », jamais « donne » : une chaîne d'événements peut ne pas
  aller au bout, et le skill reste à acheter. Le détail par événement (choix, tirage) n'est pas connu de Paddock.
- source_field : champ de GameTora qui a servi. event_skills_en, s'il n'est pas vide, est lu comme la liste du serveur
  Global : hypothèse non vérifiée.
- event_hints.trimmed : liste coupée (skills_total en donne le compte) ; lire alors event_from de chaque skill.""")
