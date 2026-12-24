"""Lectures du référentiel (tables ref_*), pour les kinds du connecteur et pour les autres domaines.

Fonctions pures sur une connexion ouverte (row_factory sqlite3.Row). Les lignes retirées (retired_at renseigné) sont
ignorées. Chaque conversion porte son statut dans docs/fr/referentiel.md.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from paddock.ref import conditions

VALUE_SCALE = 10000  # valeurs et durées de skill_data en dix-millièmes (brief du projet ; cohérent avec le document)

# Types d'effet (ability_type) : libellé, unité de la valeur convertie, statut de l'interprétation.
EFFECT_TYPES: dict[int, tuple[str, str | None, str]] = {
    1: ("Stat : Vitesse (Speed)", "points",
        "document : Left-Handed et Fall donnent +40 Speed ; type 1 dans master.mdb"),
    2: ("Stat : Endurance (Stamina)", "points", "document : Standard Distance donne +40 Stamina ; type 2"),
    3: ("Stat : Puissance (Power)", "points", "déduit de l'ordre Speed, Stamina, Power, Guts, Wit ; non vérifié"),
    4: ("Stat : Guts", "points", "déduit de l'ordre Speed, Stamina, Power, Guts, Wit ; non vérifié"),
    5: ("Stat : Sagesse (Wit)", "points", "déduit de l'ordre Speed, Stamina, Power, Guts, Wit ; non vérifié"),
    8: ("Champ de vision", None, "déduit des descriptions de skills ; unité non établie"),
    9: ("Récupération d'endurance", "fraction de l'endurance max",
        "brief du projet ; document : récupération dorée 5,5 % (valeur 550)"),
    10: ("Départ (temps de réaction)", None, "brief du projet ; unité non établie"),
    21: ("Vitesse courante (baisse ; la cible dit qui la subit)", "m/s",
         "brief du projet (vitesse des adversaires) ; document : débuff doré -0,25 m/s ; aussi utilisé sur soi"),
    22: ("Vitesse courante", "m/s", "brief du projet"),
    27: ("Vitesse cible", "m/s", "brief du projet ; document (skills de vitesse en m/s)"),
    28: ("Changement de couloir", None, "brief du projet ; unité non établie"),
    31: ("Accélération", "m/s²", "brief du projet ; document (skills d'accélération)"),
}
UNKNOWN_EFFECT = ("Type non établi", None, "sens non établi : valeur brute / 10000 sans unité")
TARGET_TYPES = {1: "soi"}  # les autres codes (4, 9, 10, 18 à 23) ne sont pas établis : renvoyés bruts

# Aptitudes (proper_* de card_rarity_data) : 1 à 8 lus comme G à S. Statut : usage courant, non vérifié dans la
# base (master.mdb ne porte pas les lettres).
APTITUDE_GRADES = {1: "G", 2: "F", 3: "E", 4: "D", 5: "C", 6: "B", 7: "A", 8: "S"}
# Codes vérifiés dans master.mdb par concordance avec les descriptions des skills (docs/fr/referentiel.md).
STYLES = {1: "front", 2: "pace", 3: "late", 4: "end"}
DISTANCES = {1: "sprint", 2: "mile", 3: "medium", 4: "long"}
SURFACES = {1: "turf", 2: "dirt"}
TURNS = {1: "right", 2: "left"}

ACTIVE = "retired_at IS NULL"


def _dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    data = dict(row)
    for meta in ("import_id", "updated_at", "retired_at"):
        data.pop(meta, None)
    return data


def _all(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    return [_dict(r) for r in conn.execute(sql, params)]  # type: ignore[misc]


def _one(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> dict[str, Any] | None:
    return _dict(conn.execute(sql, params).fetchone())


def last_import(conn: sqlite3.Connection) -> dict[str, Any] | None:
    row = conn.execute("SELECT id, imported_at, source_sha256, resource_version FROM ref_imports "
                       "ORDER BY id DESC LIMIT 1").fetchone()
    if row is None:
        return None
    return {"import_id": row["id"], "imported_at": row["imported_at"], "sha256": row["source_sha256"],
            "resource_version": row["resource_version"], "source": "master.mdb"}


# --- Skills ---------------------------------------------------------------------------------------------------

def _seconds(raw: int | None) -> tuple[float | None, str]:
    if raw is None:
        return None, "unknown"
    if raw < 0:
        return None, "permanent"
    if raw == 0:
        return 0.0, "instant"
    return raw / VALUE_SCALE, "timed"


def readable_effect(effect: dict[str, Any]) -> dict[str, Any]:
    label, unit, status = EFFECT_TYPES.get(effect["ability_type"], UNKNOWN_EFFECT)
    raw = effect["value_raw"]
    return {"ability_type": effect["ability_type"], "label": label,
            "value": None if raw is None else raw / VALUE_SCALE, "unit": unit, "value_raw": raw,
            "target_type": effect["target_type"], "target_label": TARGET_TYPES.get(effect["target_type"]),
            "target_value": effect["target_value"], "status": status,
            "value_usage": effect["value_usage"], "value_level_usage": effect["value_level_usage"],
            "additional_activate_type": effect["additional_activate_type"]}


def skill(conn: sqlite3.Connection, skill_id: int) -> dict[str, Any] | None:
    """Skill complet : nom, description, rareté, coût, blocs de déclenchement avec leurs effets lisibles, classe
    factuelle de la condition."""
    data = _one(conn, f"SELECT * FROM ref_skills WHERE id = ? AND {ACTIVE}", (skill_id,))
    if data is None:
        return None
    effects: dict[int, list[dict[str, Any]]] = {}
    for e in _all(conn, f"SELECT * FROM ref_skill_effects WHERE skill_id = ? AND {ACTIVE} ORDER BY idx, slot",
                  (skill_id,)):
        effects.setdefault(e["idx"], []).append(readable_effect(e))
    blocks = []
    for c in _all(conn, f"SELECT * FROM ref_skill_conditions WHERE skill_id = ? AND {ACTIVE} ORDER BY idx",
                  (skill_id,)):
        duration, kind = _seconds(c["duration_raw"])
        cooldown, _ = _seconds(c["cooldown_raw"])
        blocks.append({"idx": c["idx"], "precondition": c["precondition"] or None, "condition": c["condition"],
                       "duration_base_s": duration, "duration_kind": kind, "cooldown_base_s": cooldown,
                       "effects": effects.get(c["idx"], [])})
    data.pop("required_styles", None)
    data.pop("required_distances", None)
    data.pop("required_grounds", None)
    data["conditions"] = blocks
    data["condition_profile"] = conditions.profile([(b["precondition"], b["condition"]) for b in blocks])
    data["duration_rule"] = ("durée en course = durée de base x distance de la course / 1000 "
                             "(Reference Document, section des calculs de skills ; statut : document)")
    return data


def skill_blocks(conn: sqlite3.Connection, skill_id: int) -> list[tuple[str | None, str | None]]:
    return [(r["precondition"], r["condition"]) for r in conn.execute(
        f"SELECT precondition, condition FROM ref_skill_conditions WHERE skill_id = ? AND {ACTIVE} ORDER BY idx",
        (skill_id,))]


def find_skill_ids(conn: sqlite3.Connection, name: str) -> list[int]:
    """Skills dont le nom est exactement name (casse ignorée), unique et version héritée comprises."""
    return [r[0] for r in conn.execute(
        f"SELECT id FROM ref_skills WHERE name = ? COLLATE NOCASE AND {ACTIVE} ORDER BY id", (name,))]


def skill_summary(conn: sqlite3.Connection, skill_id: int) -> dict[str, Any] | None:
    return _one(conn, f"SELECT id, name, rarity, need_skill_point FROM ref_skills WHERE id = ? AND {ACTIVE}",
                (skill_id,))


# --- Umas -----------------------------------------------------------------------------------------------------

def _aptitudes(card: dict[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    groups = {"distance": ("short", "mile", "medium", "long"), "style": ("front", "pace", "late", "end"),
              "surface": ("turf", "dirt")}
    return {group: {name: {"value": card[f"apt_{name}"], "grade": APTITUDE_GRADES.get(card[f"apt_{name}"])}
                    for name in names} for group, names in groups.items()}


def uma_card(conn: sqlite3.Connection, card_id: int) -> dict[str, Any] | None:
    """Carte d'uma : aptitudes, skills propres et rang requis, skill unique avec sa condition."""
    card = _one(conn, f"SELECT * FROM ref_uma_cards WHERE id = ? AND {ACTIVE}", (card_id,))
    if card is None:
        return None
    card["aptitudes"] = _aptitudes(card)
    card["aptitude_grade_status"] = "lettres G à S selon l'usage courant, non vérifiées dans master.mdb"
    for name in ("short", "mile", "medium", "long", "front", "pace", "late", "end", "turf", "dirt"):
        card.pop(f"apt_{name}")
    card["skills"] = _all(conn, f"""
        SELECT s.skill_id, k.name, k.rarity, s.need_rank FROM ref_uma_card_skills s
        LEFT JOIN ref_skills k ON k.id = s.skill_id
        WHERE s.card_id = ? AND s.{ACTIVE} ORDER BY s.need_rank, s.skill_id""", (card_id,))
    card["unique_skill"] = skill(conn, card["unique_skill_id"]) if card["unique_skill_id"] else None
    card["rarities"] = _all(conn, f"SELECT * FROM ref_uma_card_rarities WHERE card_id = ? AND {ACTIVE} "
                                  "ORDER BY rarity", (card_id,))
    return card


def umas_with_skill(conn: sqlite3.Connection, skill_id: int) -> list[dict[str, Any]]:
    """Cartes d'uma qui ont skill_id en skill propre, avec le rang requis."""
    return _all(conn, f"""
        SELECT c.id, c.name, c.title, c.chara_id, s.need_rank FROM ref_uma_card_skills s
        JOIN ref_uma_cards c ON c.id = s.card_id AND c.{ACTIVE}
        WHERE s.skill_id = ? AND s.{ACTIVE} ORDER BY c.id""", (skill_id,))


def umas_with_unique(conn: sqlite3.Connection, skill_id: int) -> list[dict[str, Any]]:
    return _all(conn, f"SELECT id, name, title, chara_id FROM ref_uma_cards WHERE unique_skill_id = ? AND {ACTIVE} "
                      "ORDER BY id", (skill_id,))


# --- Cartes support -------------------------------------------------------------------------------------------

LEVEL_COLUMNS = ("init", *(f"lv{lv}" for lv in range(5, 55, 5)))


def support_card(conn: sqlite3.Connection, card_id: int) -> dict[str, Any] | None:
    """Carte support : paliers d'effets bruts (aucune interpolation), effet unique, indices de skills, skills
    d'événements."""
    card = _one(conn, f"SELECT * FROM ref_support_cards WHERE id = ? AND {ACTIVE}", (card_id,))
    if card is None:
        return None
    effects = []
    for e in _all(conn, f"SELECT * FROM ref_support_card_effects WHERE effect_table_id = ? AND {ACTIVE} "
                        "ORDER BY effect_type", (card["effect_table_id"],)):
        effects.append({"effect_type": e["effect_type"], "name": e["effect_name"],
                        "levels": {c: e[c] for c in LEVEL_COLUMNS if e[c] is not None}})
    card["effects"] = effects
    card["effects_rule"] = ("paliers bruts de support_card_effect_table (init, lv5 à lv50) ; palier absent = non "
                            "défini ; valeur entre deux paliers non calculée (interpolation non vérifiée)")
    unique = None
    if card["unique_effect_id"]:
        unique = _one(conn, f"SELECT * FROM ref_support_card_unique_effects WHERE id = ? AND {ACTIVE}",
                      (card["unique_effect_id"],))
        if unique:
            for n in (0, 1):
                unique[f"values_{n}"] = json.loads(unique[f"values_{n}"] or "[]")
    card["unique_effect"] = unique
    card["hints"] = support_card_hints(conn, card_id)["hints"]
    meta = event_skills_meta(conn)
    events = support_card_event_skills(conn, card_id)
    fetched = meta["state"] == "fetched"
    card["event_skills"] = {**meta, "source_field": events["source_field"],
                            "skills": events["skills"] if fetched else None, "note": EVENT_SKILLS_NOTE}
    return card


def support_card_hints(conn: sqlite3.Connection, card_id: int, style: int | None = None,
                       distance: int | None = None, surface: int | None = None) -> dict[str, Any]:
    """Indices de skills d'une carte et, pour un style, une distance et une surface donnés (codes du jeu), ceux
    dont la condition ne les contredit pas. Règle : un indice est compatible si un bloc de sa condition a une
    branche sans terme running_style, distance_type ou ground_type contraire ; les autres variables ne comptent
    pas. Fait mécanique, pas un jugement."""
    constraints = {k: v for k, v in ((conditions.STYLE_VAR, style), (conditions.DISTANCE_VAR, distance),
                                     (conditions.GROUND_VAR, surface)) if v is not None}
    hints = []
    for h in _all(conn, f"""
            SELECT h.skill_id, k.name, k.rarity, k.need_skill_point FROM ref_support_card_hints h
            LEFT JOIN ref_skills k ON k.id = h.skill_id
            WHERE h.card_id = ? AND h.gain_type = 0 AND h.{ACTIVE} ORDER BY h.hint_group, h.id""", (card_id,)):
        if any(x["skill_id"] == h["skill_id"] for x in hints):
            continue
        h.update(conditions.satisfiable(skill_blocks(conn, h["skill_id"]), constraints))
        hints.append(h)
    others = _all(conn, f"SELECT gain_type, value_1, value_2 FROM ref_support_card_hints WHERE card_id = ? "
                        f"AND gain_type <> 0 AND {ACTIVE} ORDER BY id", (card_id,))
    return {"card_id": card_id, "constraints": constraints, "total": len(hints),
            "compatible": sum(1 for h in hints if h["compatible"]), "hints": hints, "other_gains": others}


# Skills d'événements : relevé de GameTora (ref/event_skills.py), jamais master.mdb.
EVENT_SKILLS_TASK = "event_skills:gametora"
EVENT_SKILLS_NOTE = ("Indices possibles par événement : la carte peut donner ces skills en indice ; une chaîne "
                     "d'événements peut ne pas aller au bout, et le skill reste à acheter. Source tierce, non "
                     "vérifiée en jeu.")


def event_skills_meta(conn: sqlite3.Connection) -> dict[str, Any]:
    """Provenance des skills d'événements, à joindre à toute réponse qui en sert. state : fetched, ou not_fetched si
    le relevé n'a jamais abouti (à dire, ne pas lire comme une absence). read_at : lecture des données ; checked_at :
    dernière vérification réussie (données inchangées depuis read_at)."""
    row = conn.execute("SELECT read_at FROM ref_event_skill_reads ORDER BY id DESC LIMIT 1").fetchone()
    checked = conn.execute("SELECT last_success_at FROM watch_schedule WHERE task = ?",
                           (EVENT_SKILLS_TASK,)).fetchone()
    return {"state": "fetched" if row else "not_fetched", "state_label": "relevé" if row else "non renseigné",
            "source": "GameTora", "status": "guide", "read_at": row["read_at"] if row else None,
            "checked_at": checked["last_success_at"] if row and checked else None}


def support_card_event_skills(conn: sqlite3.Connection, card_id: int, style: int | None = None,
                              distance: int | None = None, surface: int | None = None) -> dict[str, Any]:
    """Skills que les événements d'une carte peuvent donner en indice ; compatibilité : règle de
    support_card_hints. À lire avec event_skills_meta : une table jamais relevée donne aussi une liste vide."""
    constraints = {k: v for k, v in ((conditions.STYLE_VAR, style), (conditions.DISTANCE_VAR, distance),
                                     (conditions.GROUND_VAR, surface)) if v is not None}
    skills, field = [], None
    for s in _all(conn, """
            SELECT e.skill_id, k.name, k.rarity, k.need_skill_point, e.source_field
            FROM ref_support_card_event_skills e JOIN ref_skills k ON k.id = e.skill_id AND k.retired_at IS NULL
            WHERE e.support_card_id = ? ORDER BY e.skill_id""", (card_id,)):
        field = s.pop("source_field")
        s.update(conditions.satisfiable(skill_blocks(conn, s["skill_id"]), constraints))
        skills.append(s)
    return {"source_field": field, "total": len(skills), "compatible": sum(1 for s in skills if s["compatible"]),
            "skills": skills}


def cards_with_event_skill(conn: sqlite3.Connection, skill_id: int) -> list[dict[str, Any]]:
    """Cartes dont un événement peut donner ce skill en indice."""
    return _all(conn, f"""
        SELECT c.id, c.name, c.title, c.rarity, c.type_label FROM ref_support_card_event_skills e
        JOIN ref_support_cards c ON c.id = e.support_card_id AND c.{ACTIVE}
        WHERE e.skill_id = ? ORDER BY c.id""", (skill_id,))


def deck_event_skills(conn: sqlite3.Connection, deck_ids: list[int], skill_ids: list[int]) -> dict[int, list[int]]:
    """Pour chaque skill demandé, les cartes du deck (dans son ordre) dont un événement peut le donner en indice ;
    un skill sans carte n'y figure pas."""
    marks = ", ".join("?" for _ in deck_ids)
    found = {(r[0], r[1]) for r in conn.execute(
        f"SELECT support_card_id, skill_id FROM ref_support_card_event_skills WHERE support_card_id IN ({marks})",
        deck_ids)}
    out = {s: [c for c in deck_ids if (c, s) in found] for s in skill_ids}
    return {s: cards for s, cards in out.items() if cards}


def cards_giving_hint(conn: sqlite3.Connection, skill_id: int) -> list[dict[str, Any]]:
    return _all(conn, f"""
        SELECT DISTINCT c.id, c.name, c.title, c.rarity, c.type_label FROM ref_support_card_hints h
        JOIN ref_support_cards c ON c.id = h.card_id AND c.{ACTIVE}
        WHERE h.skill_id = ? AND h.gain_type = 0 AND h.{ACTIVE} ORDER BY c.id""", (skill_id,))


# --- Facteurs, personnages, courses, CM, scénarios -----------------------------------------------------------

def factor(conn: sqlite3.Connection, factor_id: int) -> dict[str, Any] | None:
    data = _one(conn, f"SELECT * FROM ref_factors WHERE id = ? AND {ACTIVE}", (factor_id,))
    if data is not None:
        data["stars"] = data["rarity"]  # rareté = nombre d'étoiles (vérifié le 11 décembre, cadrage)
    return data


def character(conn: sqlite3.Connection, chara_id: int) -> dict[str, Any] | None:
    data = _one(conn, f"SELECT * FROM ref_characters WHERE id = ? AND {ACTIVE}", (chara_id,))
    if data is None:
        return None
    data["uma_cards"] = _all(conn, f"SELECT id, name, title FROM ref_uma_cards WHERE chara_id = ? AND {ACTIVE} "
                                   "ORDER BY id", (chara_id,))
    data["support_cards"] = _all(conn, f"SELECT id, name, title, rarity FROM ref_support_cards WHERE chara_id = ? "
                                       f"AND {ACTIVE} ORDER BY id", (chara_id,))
    data["relation_types"] = [r[0] for r in conn.execute(
        f"SELECT relation_type FROM ref_succession_relation_members WHERE chara_id = ? AND {ACTIVE} "
        "ORDER BY relation_type", (chara_id,))]
    return data


def course(conn: sqlite3.Connection, course_id: int | None) -> dict[str, Any] | None:
    if course_id is None:
        return None
    data = _one(conn, f"""
        SELECT c.*, t.name AS track_name, t.short_name AS track_short_name FROM ref_race_courses c
        LEFT JOIN ref_race_tracks t ON t.id = c.track_id WHERE c.id = ? AND c.{ACTIVE}""", (course_id,))
    if data is not None:
        data["surface"] = SURFACES.get(data["ground"])
        data["turn_label"] = TURNS.get(data["turn"])
    return data


def race(conn: sqlite3.Connection, race_id: int) -> dict[str, Any] | None:
    data = _one(conn, f"SELECT * FROM ref_races WHERE id = ? AND {ACTIVE}", (race_id,))
    if data is None:
        return None
    data.update({k: v for k, v in (course(conn, data["course_set_id"]) or {}).items() if k != "id"})
    data["instances"] = _all(conn, f"SELECT id, name, date, time, race_number FROM ref_race_instances "
                                   f"WHERE race_id = ? AND {ACTIVE} ORDER BY id", (race_id,))
    return data


def race_instance(conn: sqlite3.Connection, instance_id: int) -> dict[str, Any] | None:
    inst = _one(conn, f"SELECT * FROM ref_race_instances WHERE id = ? AND {ACTIVE}", (instance_id,))
    if inst is None:
        return None
    base = race(conn, inst["race_id"]) or {}
    base.pop("instances", None)
    return {"race_instance_id": instance_id, "race_id": inst["race_id"], "race_name": base.get("name"),
            "instance_name": inst["name"], **{k: v for k, v in base.items() if k not in ("id", "name")}}


RACE_CONDITION_CODES = ("season, weather, ground_condition : codes bruts de race_condition. Dans les conditions de "
                        "skills, weather 1 à 4 = sunny, cloudy, rainy, snowy, season 2 à 4 = summer, fall, winter "
                        "et ground_condition 1 = firm (concordance avec les descriptions des skills) ; que "
                        "race_condition suive le même codage n'est pas vérifié")


def cm(conn: sqlite3.Connection, cm_id: int) -> dict[str, Any] | None:
    """Champions Meeting : dates, manches, course de chaque manche (piste, distance, surface, sens, conditions)."""
    data = _one(conn, f"SELECT * FROM ref_cms WHERE id = ? AND {ACTIVE}", (cm_id,))
    if data is None:
        return None
    data["rounds"] = _all(conn, f"SELECT id, round, round_detail, start_at, end_at FROM ref_cm_rounds "
                                f"WHERE cm_id = ? AND {ACTIVE} ORDER BY start_at, id", (cm_id,))
    races = []
    for r in _all(conn, f"SELECT * FROM ref_cm_races WHERE cm_id = ? AND {ACTIVE} ORDER BY round_id", (cm_id,)):
        r.pop("cm_id")
        round_id = r.pop("round_id")
        races.append({"round_id": round_id, **r, **(race_instance(conn, r["race_instance_id"]) or {})})
    data["races"] = races
    courses = {r.get("course_set_id") for r in races}
    data["course"] = course(conn, courses.pop()) if len(courses) == 1 else None
    data["codes"] = RACE_CONDITION_CODES
    return data


def cm_end_dates(conn: sqlite3.Connection, keys: list[str]) -> dict[str, str]:
    """Dates de fin des CM (clé = identifiant de ref_cms en texte) ; clés inconnues ou non numériques ignorées.
    Chargeur des dates de fin pour l'hygiène de la base de connaissance (knowledge.hygiene.set_cm_end_loader)."""
    ids = sorted({int(k) for k in keys if str(k).strip().isdigit()})
    out: dict[str, str] = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        rows = conn.execute(f"SELECT id, end_at FROM ref_cms WHERE id IN ({', '.join('?' for _ in chunk)}) "
                            "AND end_at IS NOT NULL", chunk)
        out.update({str(r["id"]): r["end_at"] for r in rows})
    return out


SCENARIO_CARDS_RULE = (
    "Déduit de master.mdb (statut : relevé sur les données, non vérifié en jeu) : un personnage du scénario "
    "(single_mode_special_chara) qui n'a aucune carte d'uma est relié à ses cartes support (support_card_data) et aux "
    "cartes de groupe dont il est membre (support_card_group) ; une carte interdite dans ce scénario "
    "(single_mode_restrict_support) n'est pas reliée.")


def scenario_cards(conn: sqlite3.Connection, scenario_id: int) -> list[dict[str, Any]]:
    """Cartes Pal ou Group reliées au scénario (règle SCENARIO_CARDS_RULE), par identifiant."""
    return _all(conn, f"""
        SELECT l.support_card_id, l.chara_id, l.via, s.name, s.title, s.rarity, s.support_card_type, s.type_label
        FROM ref_scenario_cards l LEFT JOIN ref_support_cards s ON s.id = l.support_card_id AND s.{ACTIVE}
        WHERE l.scenario_id = ? AND l.{ACTIVE} ORDER BY l.support_card_id""", (scenario_id,))


def scenario_restricted_cards(conn: sqlite3.Connection, scenario_id: int) -> list[int]:
    """Cartes interdites dans le scénario (single_mode_restrict_support)."""
    return [r[0] for r in conn.execute(
        f"SELECT support_card_id FROM ref_scenario_restricted_cards WHERE scenario_id = ? AND {ACTIVE} "
        "ORDER BY support_card_id", (scenario_id,))]


def scenario(conn: sqlite3.Connection, scenario_id: int) -> dict[str, Any] | None:
    found = _one(conn, f"SELECT * FROM ref_scenarios WHERE id = ? AND {ACTIVE}", (scenario_id,))
    if found is not None:
        found["cards"] = scenario_cards(conn, scenario_id)
        found["cards_rule"] = SCENARIO_CARDS_RULE
        found["restricted_cards"] = scenario_restricted_cards(conn, scenario_id)
    return found
