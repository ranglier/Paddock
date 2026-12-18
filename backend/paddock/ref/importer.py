"""Import de master.mdb (base SQLite installée par le jeu) vers les tables ref_*.

Upsert table par table dans une seule transaction : ligne ajoutée, modifiée, inchangée, ou retirée (disparue de
master.mdb : retired_at renseigné, jamais supprimée). Réimporter le même fichier ne change aucune ligne ; l'import
est tout de même journalisé dans ref_imports (la date de vérification fait foi pour la fraîcheur).

Tolérance aux évolutions du jeu : une table source absente fait sauter la table ref_* correspondante (avertissement,
aucune ligne retirée) ; une colonne source absente donne un avertissement et laisse la valeur déjà connue en place.

Commande : python -m paddock.ref.importer --db <base> <master.mdb>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from paddock.core import db
from paddock.ref import conditions


class _Missing:
    """Valeur d'une colonne absente de master.mdb : la colonne ref_* correspondante n'est pas touchée."""

    def __repr__(self) -> str:
        return "MISSING"


MISSING: Any = _Missing()
TEXT_TABLE = "text_data"
# Fin « sans limite » des dates du jeu (1er janvier 2050), gardée telle quelle.
NO_DATE = (0, None)


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso(value: Any) -> Any:
    """Horodatage Unix (secondes) vers ISO 8601 UTC ; 0 ou vide -> None."""
    if value is MISSING:
        return MISSING
    if value in NO_DATE:
        return None
    return datetime.fromtimestamp(int(value), UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def undefined(value: Any) -> Any:
    """-1 (palier non défini dans support_card_effect_table) -> None."""
    return None if value == -1 else value


def combine(fn: Callable[..., Any], *values: Any) -> Any:
    return MISSING if any(v is MISSING for v in values) else fn(*values)


def pick(found: Any, col: str, empty_none: bool = False) -> Any:
    """Colonne d'une ligne trouvée par lookup : MISSING si la table manque, None si la ligne manque."""
    if found is MISSING or found is None:
        return found
    value = found[col]
    return (value or None) if empty_none and value is not MISSING else value


class Row(dict):
    def __missing__(self, key: str) -> Any:
        return MISSING


class Source:
    """master.mdb ouvert en lecture seule ; avertissements des tables et colonnes manquantes."""

    def __init__(self, path: Path) -> None:
        self.conn = db.open_untrusted(path)
        self.conn.row_factory = sqlite3.Row
        self.tables = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.warnings: list[str] = []
        self._texts: dict[int, dict[int, str]] | None = None

    def close(self) -> None:
        self.conn.close()

    def warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)

    def has(self, table: str) -> bool:
        return table in self.tables

    def columns(self, table: str) -> set[str]:
        return {r[1] for r in self.conn.execute(f"PRAGMA table_info([{table}])")}

    def rows(self, table: str, cols: Iterable[str], order: str | None = None) -> list[Row]:
        """Lignes de table, colonnes demandées ; une colonne absente vaut MISSING. Table absente : liste vide
        (l'appelant a vérifié has() pour les tables obligatoires)."""
        if not self.has(table):
            self.warn(f"Table {table} absente de master.mdb")
            return []
        wanted = list(cols)
        present = self.columns(table)
        for col in wanted:
            if col not in present:
                self.warn(f"Colonne {table}.{col} absente de master.mdb : valeur déjà connue conservée")
        selected = [c for c in wanted if c in present]
        sql = f"SELECT {', '.join(f'[{c}]' for c in selected) or '1'} FROM [{table}]"
        if order and all(c.strip() in present for c in order.split(",")):
            sql += f" ORDER BY {order}"
        return [Row({c: r[c] for c in selected}) for r in self.conn.execute(sql)]

    def lookup(self, table: str, key: str, cols: Iterable[str]) -> dict[Any, Row]:
        """Table facultative indexée par key ; absente : dictionnaire qui renvoie une ligne toute MISSING."""
        if not self.has(table):
            self.warn(f"Table {table} absente de master.mdb : valeurs déjà connues conservées")
            return _AllMissing()
        return {r[key]: r for r in self.rows(table, [key, *cols])}

    def text(self, category: int) -> dict[int, str]:
        if self._texts is None:
            if not self.has(TEXT_TABLE):
                self.warn(f"Table {TEXT_TABLE} absente de master.mdb : noms et textes déjà connus conservés")
                self._texts = {}
            else:
                self._texts = {}
                for r in self.rows(TEXT_TABLE, ["category", "index", "text"]):
                    self._texts.setdefault(r["category"], {})[r["index"]] = _unescape(r["text"])
        if not self.has(TEXT_TABLE):
            return _AllMissing()
        return _TextCategory(self._texts.get(category, {}))


def _unescape(text: Any) -> Any:
    """text_data écrit ses sauts de ligne « \\n » (deux caractères) : rendus en vrais sauts de ligne."""
    return text.replace("\\n", "\n") if isinstance(text, str) else text


class _AllMissing(dict):
    def __missing__(self, key: Any) -> Any:
        return Row()

    def get(self, key: Any, default: Any = None) -> Any:  # noqa: ARG002
        return MISSING


class _TextCategory(dict):
    def get(self, key: Any, default: Any = None) -> Any:  # noqa: ARG002
        return super().get(key)


@dataclass(frozen=True)
class TableSpec:
    """Table ref_* : clé (identifiants du jeu), colonnes de valeur, tables sources obligatoires, constructeur."""

    name: str
    key: tuple[str, ...]
    columns: tuple[str, ...]
    sources: tuple[str, ...]
    build: Callable[[Source], Iterable[dict[str, Any]]]


# --- Constructeurs ---------------------------------------------------------------------------------------------

def build_characters(src: Source) -> Iterator[dict[str, Any]]:
    names = src.text(6)
    for r in src.rows("chara_data", ["id", "birth_year", "birth_month", "birth_day", "start_date"]):
        yield {"id": r["id"], "name": names.get(r["id"]), "birth_year": r["birth_year"],
               "birth_month": r["birth_month"], "birth_day": r["birth_day"], "start_at": iso(r["start_date"])}


APTITUDE_COLUMNS = {
    "apt_short": "proper_distance_short", "apt_mile": "proper_distance_mile", "apt_medium": "proper_distance_middle",
    "apt_long": "proper_distance_long", "apt_front": "proper_running_style_nige",
    "apt_pace": "proper_running_style_senko", "apt_late": "proper_running_style_sashi",
    "apt_end": "proper_running_style_oikomi", "apt_turf": "proper_ground_turf", "apt_dirt": "proper_ground_dirt",
}
STAT_COLUMNS = {"speed": "speed", "stamina": "stamina", "power": "pow", "guts": "guts", "wiz": "wiz"}


def _card_rarities(src: Source) -> dict[int, list[Row]]:
    rows = src.rows("card_rarity_data", ["id", "card_id", "rarity", "skill_set", *STAT_COLUMNS.values(),
                                         *(f"max_{c}" for c in STAT_COLUMNS.values()), *APTITUDE_COLUMNS.values()],
                    order="card_id, rarity")
    by_card: dict[int, list[Row]] = {}
    for r in rows:
        by_card.setdefault(r["card_id"], []).append(r)
    return by_card


def _skill_sets(src: Source) -> dict[Any, Row]:
    return src.lookup("skill_set", "id", ["skill_id1", "skill_level1"])


def build_uma_cards(src: Source) -> Iterator[dict[str, Any]]:
    names, titles = src.text(4), src.text(5)
    rarities = _card_rarities(src) if src.has("card_rarity_data") else None
    skill_sets = _skill_sets(src)
    for r in src.rows("card_data", ["id", "chara_id", "default_rarity", "limited_chara", "running_style",
                                    "talent_speed", "talent_stamina", "talent_pow", "talent_guts", "talent_wiz"]):
        row = {"id": r["id"], "chara_id": r["chara_id"], "name": names.get(r["id"]), "title": titles.get(r["id"]),
               "default_rarity": r["default_rarity"], "limited_chara": r["limited_chara"],
               "running_style": r["running_style"], "talent_speed": r["talent_speed"],
               "talent_stamina": r["talent_stamina"], "talent_power": r["talent_pow"],
               "talent_guts": r["talent_guts"], "talent_wiz": r["talent_wiz"]}
        if rarities is None:
            row.update({c: MISSING for c in (*APTITUDE_COLUMNS, "unique_skill_id")})
        else:
            # Aptitudes : identiques pour toutes les raretés d'une carte dans la base de décembre 2026 ; on lit la
            # plus haute. Unique : premier skill du skill_set de la plus haute rareté.
            top = (rarities.get(r["id"]) or [Row()])[-1]
            row.update({col: (top[src_col] if top else None) for col, src_col in APTITUDE_COLUMNS.items()})
            row["unique_skill_id"] = pick(skill_sets.get(top["skill_set"]) if top else None, "skill_id1", True)
        yield row


def build_uma_card_rarities(src: Source) -> Iterator[dict[str, Any]]:
    skill_sets = _skill_sets(src)
    for card_id, rows in _card_rarities(src).items():
        for r in rows:
            skill_set = skill_sets.get(r["skill_set"])
            row = {"card_id": card_id, "rarity": r["rarity"], "unique_skill_id": pick(skill_set, "skill_id1", True),
                   "unique_skill_level": pick(skill_set, "skill_level1")}
            for col, src_col in STAT_COLUMNS.items():
                row[col] = r[src_col]
                row[f"max_{col}"] = r[f"max_{src_col}"]
            yield row


def build_uma_card_skills(src: Source) -> Iterator[dict[str, Any]]:
    cards: dict[Any, list[int]] = {}
    for r in src.rows("card_data", ["id", "available_skill_set_id"]):
        cards.setdefault(r["available_skill_set_id"], []).append(r["id"])
    for r in src.rows("available_skill_set", ["available_skill_set_id", "skill_id", "need_rank"], order="id"):
        for card_id in cards.get(r["available_skill_set_id"], []):
            yield {"card_id": card_id, "skill_id": r["skill_id"], "need_rank": r["need_rank"]}


SKILL_BLOCKS = (1, 2)
EFFECT_SLOTS = (1, 2, 3)


def _skill_columns() -> list[str]:
    cols = ["id", "rarity", "group_id", "grade_value", "skill_category", "tag_id", "icon_id", "unique_skill_id_1",
            "unique_skill_id_2", "is_general_skill", "start_date", "end_date"]
    for n in SKILL_BLOCKS:
        cols += [f"precondition_{n}", f"condition_{n}", f"float_ability_time_{n}", f"float_cooldown_time_{n}"]
        for m in EFFECT_SLOTS:
            cols += [f"ability_type_{n}_{m}", f"float_ability_value_{n}_{m}", f"ability_value_usage_{n}_{m}",
                     f"ability_value_level_usage_{n}_{m}", f"additional_activate_type_{n}_{m}",
                     f"target_type_{n}_{m}", f"target_value_{n}_{m}"]
    return cols


def _skill_rows(src: Source) -> list[Row]:
    return src.rows("skill_data", _skill_columns(), order="id")


def _blocks(r: Row) -> list[tuple[Any, Any]]:
    blocks = []
    for n in SKILL_BLOCKS:
        pre, cond = r[f"precondition_{n}"], r[f"condition_{n}"]
        if cond is MISSING or pre is MISSING:
            return MISSING
        if cond:
            blocks.append((pre, cond))
    return blocks


def _required(blocks: Any, var: str) -> Any:
    if blocks is MISSING:
        return MISSING
    values = conditions.required_values(blocks, var)
    return ",".join(str(v) for v in values) if values else None


def build_skills(src: Source) -> Iterator[dict[str, Any]]:
    names, descriptions = src.text(47), src.text(48)
    costs = src.lookup("single_mode_skill_need_point", "id", ["need_skill_point"])
    for r in _skill_rows(src):
        blocks = _blocks(r)
        cost = costs.get(r["id"])
        yield {"id": r["id"], "name": names.get(r["id"]), "description": descriptions.get(r["id"]),
               "rarity": r["rarity"], "group_id": r["group_id"], "grade_value": r["grade_value"],
               "skill_category": r["skill_category"], "tag_id": r["tag_id"], "icon_id": r["icon_id"],
               "unique_skill_id_1": r["unique_skill_id_1"], "unique_skill_id_2": r["unique_skill_id_2"],
               "is_general_skill": r["is_general_skill"],
               "need_skill_point": pick(cost, "need_skill_point"),
               "required_styles": _required(blocks, conditions.STYLE_VAR),
               "required_distances": _required(blocks, conditions.DISTANCE_VAR),
               "required_grounds": _required(blocks, conditions.GROUND_VAR),
               "start_at": iso(r["start_date"]), "end_at": iso(r["end_date"])}


def build_skill_conditions(src: Source) -> Iterator[dict[str, Any]]:
    for r in _skill_rows(src):
        for n in SKILL_BLOCKS:
            if not r[f"condition_{n}"]:
                continue
            yield {"skill_id": r["id"], "idx": n, "precondition": r[f"precondition_{n}"],
                   "condition": r[f"condition_{n}"], "duration_raw": r[f"float_ability_time_{n}"],
                   "cooldown_raw": r[f"float_cooldown_time_{n}"]}


def build_skill_effects(src: Source) -> Iterator[dict[str, Any]]:
    for r in _skill_rows(src):
        for n in SKILL_BLOCKS:
            for m in EFFECT_SLOTS:
                ability = r[f"ability_type_{n}_{m}"]
                if not ability:
                    continue
                yield {"skill_id": r["id"], "idx": n, "slot": m, "ability_type": ability,
                       "value_raw": r[f"float_ability_value_{n}_{m}"],
                       "value_usage": r[f"ability_value_usage_{n}_{m}"],
                       "value_level_usage": r[f"ability_value_level_usage_{n}_{m}"],
                       "additional_activate_type": r[f"additional_activate_type_{n}_{m}"],
                       "target_type": r[f"target_type_{n}_{m}"], "target_value": r[f"target_value_{n}_{m}"]}


# Cartes sans entraînement (command_id 0) : type lu dans support_card_type. Termes du jeu (texte 296/411 de master.mdb :
# « Pal and Group Support Card ») ; correspondance 2 = Pal, 3 = Group relevée sur la composition des deux
# ensembles (statut : relevé sur les données). Même correspondance dans la migration 017.
SUPPORT_TYPE_LABELS = {2: "Pal", 3: "Group"}


def build_support_cards(src: Source) -> Iterator[dict[str, Any]]:
    names, titles, commands = src.text(75), src.text(76), src.text(55)
    for r in src.rows("support_card_data", ["id", "chara_id", "rarity", "support_card_type", "command_type",
                                            "command_id", "effect_table_id", "unique_effect_id", "skill_set_id",
                                            "start_date"]):
        yield {"id": r["id"], "chara_id": r["chara_id"], "name": names.get(r["id"]), "title": titles.get(r["id"]),
               "rarity": r["rarity"], "support_card_type": r["support_card_type"],
               "command_type": r["command_type"], "command_id": r["command_id"],
               "type_label": (combine(lambda c: commands.get(c) if c else None, r["command_id"])
                              or SUPPORT_TYPE_LABELS.get(r["support_card_type"])),
               "effect_table_id": r["effect_table_id"], "unique_effect_id": r["unique_effect_id"] or None,
               "skill_set_id": r["skill_set_id"], "start_at": iso(r["start_date"])}


LEVELS = tuple(range(5, 55, 5))


def build_support_card_effects(src: Source) -> Iterator[dict[str, Any]]:
    effect_names = src.text(151)
    for r in src.rows("support_card_effect_table", ["id", "type", "init", *(f"limit_lv{lv}" for lv in LEVELS)],
                      order="id, type"):
        row = {"effect_table_id": r["id"], "effect_type": r["type"], "effect_name": effect_names.get(r["type"]),
               "init": undefined(r["init"])}
        for lv in LEVELS:
            row[f"lv{lv}"] = combine(undefined, r[f"limit_lv{lv}"])
        yield row


def build_support_card_unique_effects(src: Source) -> Iterator[dict[str, Any]]:
    names = src.text(155)
    cols = ["id", "lv"]
    for n in (0, 1):
        cols += [f"type_{n}", f"value_{n}", *(f"value_{n}_{k}" for k in range(1, 5))]
    for r in src.rows("support_card_unique_effect", cols):
        row = {"id": r["id"], "name": names.get(r["id"]), "unlock_level": r["lv"]}
        for n in (0, 1):
            values = [r[f"value_{n}"], *(r[f"value_{n}_{k}"] for k in range(1, 5))]
            row[f"type_{n}"] = r[f"type_{n}"]
            row[f"values_{n}"] = combine(lambda *v: json.dumps(list(v)), *values)
        yield row


def build_support_card_hints(src: Source) -> Iterator[dict[str, Any]]:
    for r in src.rows("single_mode_hint_gain", ["id", "support_card_id", "hint_group", "hint_gain_type",
                                                "hint_value_1", "hint_value_2"], order="id"):
        yield {"id": r["id"], "card_id": r["support_card_id"], "hint_group": r["hint_group"],
               "gain_type": r["hint_gain_type"], "value_1": r["hint_value_1"], "value_2": r["hint_value_2"],
               "skill_id": combine(lambda t, v: v if t == 0 else None, r["hint_gain_type"], r["hint_value_1"])}


def build_factors(src: Source) -> Iterator[dict[str, Any]]:
    names, descriptions = src.text(147), src.text(172)
    for r in src.rows("succession_factor", ["factor_id", "factor_group_id", "rarity", "grade", "factor_type",
                                            "effect_group_id", "start_date", "end_date"]):
        yield {"id": r["factor_id"], "name": names.get(r["factor_id"]),
               "description": descriptions.get(r["factor_id"]), "group_id": r["factor_group_id"],
               "rarity": r["rarity"], "grade": r["grade"], "factor_type": r["factor_type"],
               "effect_group_id": r["effect_group_id"], "start_at": iso(r["start_date"]),
               "end_at": iso(r["end_date"])}


def build_relations(src: Source) -> Iterator[dict[str, Any]]:
    for r in src.rows("succession_relation", ["relation_type", "relation_point"]):
        yield dict(r)


def build_relation_members(src: Source) -> Iterator[dict[str, Any]]:
    for r in src.rows("succession_relation_member", ["id", "relation_type", "chara_id"]):
        yield dict(r)


def build_relation_ranks(src: Source) -> Iterator[dict[str, Any]]:
    for r in src.rows("succession_relation_rank", ["relation_rank", "rank_value_min", "rank_value_max"]):
        yield {"relation_rank": r["relation_rank"], "value_min": r["rank_value_min"],
               "value_max": r["rank_value_max"]}


def build_win_saddles(src: Source) -> Iterator[dict[str, Any]]:
    names = src.text(111)
    slots = [f"race_instance_id_{i}" for i in range(1, 9)]
    for r in src.rows("single_mode_wins_saddle", ["id", "priority", "group_id", "condition", "win_saddle_type",
                                                  *slots]):
        yield {"id": r["id"], "name": names.get(r["id"]), "group_id": r["group_id"], "priority": r["priority"],
               "condition": r["condition"], "win_saddle_type": r["win_saddle_type"],
               "race_instance_ids": combine(lambda *v: json.dumps([x for x in v if x]), *(r[s] for s in slots))}


def build_race_tracks(src: Source) -> Iterator[dict[str, Any]]:
    names, short = src.text(34), src.text(35)
    for r in src.rows("race_track", ["id", "area"]):
        yield {"id": r["id"], "name": names.get(r["id"]), "short_name": short.get(r["id"]), "area": r["area"]}


def build_race_courses(src: Source) -> Iterator[dict[str, Any]]:
    statuses = src.lookup("race_course_set_status", "course_set_status_id", ["target_status_1", "target_status_2"])
    for r in src.rows("race_course_set", ["id", "race_track_id", "distance", "ground", "inout", "turn", "fence_set",
                                          "float_lane_max", "course_set_status_id", "finish_time_min",
                                          "finish_time_max"]):
        status = statuses.get(r["course_set_status_id"]) if r["course_set_status_id"] is not MISSING else None
        yield {"id": r["id"], "track_id": r["race_track_id"], "distance": r["distance"], "ground": r["ground"],
               "inout": r["inout"], "turn": r["turn"], "fence_set": r["fence_set"],
               "float_lane_max": r["float_lane_max"],
               "status_stat_1": pick(status, "target_status_1", True),
               "status_stat_2": pick(status, "target_status_2", True),
               "finish_time_min": r["finish_time_min"], "finish_time_max": r["finish_time_max"]}


def build_races(src: Source) -> Iterator[dict[str, Any]]:
    names = src.text(32)
    for r in src.rows("race", ["id", "group", "grade", "course_set", "entry_num", "is_dirtgrade", "start_date"]):
        yield {"id": r["id"], "name": names.get(r["id"]), "race_group": r["group"], "grade": r["grade"],
               "course_set_id": r["course_set"], "entry_num": r["entry_num"], "is_dirtgrade": r["is_dirtgrade"],
               "start_at": iso(r["start_date"])}


def build_race_instances(src: Source) -> Iterator[dict[str, Any]]:
    names = src.text(28)
    for r in src.rows("race_instance", ["id", "race_id", "date", "time", "race_number"]):
        yield {"id": r["id"], "race_id": r["race_id"], "name": names.get(r["id"]), "date": r["date"],
               "time": r["time"], "race_number": r["race_number"]}


def build_cms(src: Source) -> Iterator[dict[str, Any]]:
    names = src.text(206)
    for r in src.rows("champions_schedule", ["id", "resource_id", "start_date", "end_date", "notice_date"]):
        yield {"id": r["id"], "name": names.get(r["id"]), "resource_id": r["resource_id"],
               "start_at": iso(r["start_date"]), "end_at": iso(r["end_date"]), "notice_at": iso(r["notice_date"])}


def build_cm_rounds(src: Source) -> Iterator[dict[str, Any]]:
    for r in src.rows("champions_round_schedule", ["id", "champions_id", "round", "round_detail", "start_date",
                                                   "end_date"]):
        yield {"id": r["id"], "cm_id": r["champions_id"], "round": r["round"], "round_detail": r["round_detail"],
               "start_at": iso(r["start_date"]), "end_at": iso(r["end_date"])}


def build_cm_races(src: Source) -> Iterator[dict[str, Any]]:
    race_conditions = src.lookup("race_condition", "id", ["season", "weather", "ground"])
    for r in src.rows("champions_race_condition", ["champions_id", "round_id", "race_instance_id",
                                                   "race_condition_id"]):
        cond = race_conditions.get(r["race_condition_id"]) if r["race_condition_id"] is not MISSING else None
        yield {"cm_id": r["champions_id"], "round_id": r["round_id"], "race_instance_id": r["race_instance_id"],
               "race_condition_id": r["race_condition_id"],
               "season": pick(cond, "season"), "weather": pick(cond, "weather"),
               "ground_condition": pick(cond, "ground")}


def build_scenarios(src: Source) -> Iterator[dict[str, Any]]:
    names, descriptions = src.text(119), src.text(120)
    for r in src.rows("single_mode_scenario", ["id", "sort_id", "start_date", "end_date", "max_speed",
                                               "max_stamina", "max_pow", "max_guts", "max_wiz"]):
        yield {"id": r["id"], "name": names.get(r["id"]), "description": descriptions.get(r["id"]),
               "sort_id": r["sort_id"], "start_at": iso(r["start_date"]), "end_at": iso(r["end_date"]),
               "max_speed": r["max_speed"], "max_stamina": r["max_stamina"], "max_power": r["max_pow"],
               "max_guts": r["max_guts"], "max_wiz": r["max_wiz"]}


def build_scenario_cards(src: Source) -> Iterator[dict[str, Any]]:
    """Lien scénario > carte, déduit (statut : relevé sur les données ; migration 019) : un personnage du scénario
    sans carte d'uma est relié à ses cartes support et aux cartes de groupe dont il est membre ; une carte interdite
    dans ce scénario n'est pas reliée."""
    umas = {r["chara_id"] for r in src.rows("card_data", ["chara_id"])}
    cards: dict[Any, list[tuple[Any, str]]] = {}
    for r in src.rows("support_card_data", ["id", "chara_id"], order="id"):
        cards.setdefault(r["chara_id"], []).append((r["id"], "card"))
    if src.has("support_card_group"):
        for r in src.rows("support_card_group", ["id", "support_card_id", "chara_id"], order="id"):
            cards.setdefault(r["chara_id"], []).append((r["support_card_id"], "group"))
    else:
        src.warn("Table support_card_group absente de master.mdb : cartes de groupe non reliées à leur scénario")
    restricted = set()
    if src.has("single_mode_restrict_support"):
        restricted = {(r["scenario_id"], r["support_card_id"])
                      for r in src.rows("single_mode_restrict_support", ["scenario_id", "support_card_id"])}
    seen: set[tuple[Any, Any]] = set()
    for r in src.rows("single_mode_special_chara", ["id", "scenario_id", "chara_id"], order="id"):
        if r["chara_id"] in umas:
            continue
        for card, via in cards.get(r["chara_id"], []):
            key = (r["scenario_id"], card)
            if key in seen or key in restricted:
                continue
            seen.add(key)
            yield {"scenario_id": r["scenario_id"], "support_card_id": card, "chara_id": r["chara_id"], "via": via}


def build_scenario_restrictions(src: Source) -> Iterator[dict[str, Any]]:
    for r in src.rows("single_mode_restrict_support", ["id", "scenario_id", "support_card_id"], order="id"):
        yield {"scenario_id": r["scenario_id"], "support_card_id": r["support_card_id"]}


def _spec(name: str, key: tuple[str, ...], columns: str, sources: tuple[str, ...],
          build: Callable[[Source], Iterable[dict[str, Any]]]) -> TableSpec:
    return TableSpec(name, key, tuple(columns.split()), sources, build)


SPECS: tuple[TableSpec, ...] = (
    _spec("ref_characters", ("id",), "name birth_year birth_month birth_day start_at", ("chara_data",),
          build_characters),
    _spec("ref_uma_cards", ("id",),
          "chara_id name title default_rarity limited_chara running_style talent_speed talent_stamina talent_power "
          "talent_guts talent_wiz " + " ".join(APTITUDE_COLUMNS) + " unique_skill_id", ("card_data",),
          build_uma_cards),
    _spec("ref_uma_card_rarities", ("card_id", "rarity"),
          "unique_skill_id unique_skill_level speed stamina power guts wiz max_speed max_stamina max_power max_guts "
          "max_wiz", ("card_rarity_data",), build_uma_card_rarities),
    _spec("ref_uma_card_skills", ("card_id", "skill_id"), "need_rank", ("card_data", "available_skill_set"),
          build_uma_card_skills),
    _spec("ref_skills", ("id",),
          "name description rarity group_id grade_value skill_category tag_id icon_id unique_skill_id_1 "
          "unique_skill_id_2 is_general_skill need_skill_point required_styles required_distances required_grounds "
          "start_at end_at", ("skill_data",), build_skills),
    _spec("ref_skill_conditions", ("skill_id", "idx"), "precondition condition duration_raw cooldown_raw",
          ("skill_data",), build_skill_conditions),
    _spec("ref_skill_effects", ("skill_id", "idx", "slot"),
          "ability_type value_raw value_usage value_level_usage additional_activate_type target_type target_value",
          ("skill_data",), build_skill_effects),
    _spec("ref_support_cards", ("id",),
          "chara_id name title rarity support_card_type command_type command_id type_label effect_table_id "
          "unique_effect_id skill_set_id start_at", ("support_card_data",), build_support_cards),
    _spec("ref_support_card_effects", ("effect_table_id", "effect_type"),
          "effect_name init " + " ".join(f"lv{lv}" for lv in LEVELS), ("support_card_effect_table",),
          build_support_card_effects),
    _spec("ref_support_card_unique_effects", ("id",), "name unlock_level type_0 values_0 type_1 values_1",
          ("support_card_unique_effect",), build_support_card_unique_effects),
    _spec("ref_support_card_hints", ("id",), "card_id hint_group gain_type value_1 value_2 skill_id",
          ("single_mode_hint_gain",), build_support_card_hints),
    _spec("ref_factors", ("id",), "name description group_id rarity grade factor_type effect_group_id start_at end_at",
          ("succession_factor",), build_factors),
    _spec("ref_succession_relations", ("relation_type",), "relation_point", ("succession_relation",),
          build_relations),
    _spec("ref_succession_relation_members", ("id",), "relation_type chara_id", ("succession_relation_member",),
          build_relation_members),
    _spec("ref_succession_relation_ranks", ("relation_rank",), "value_min value_max", ("succession_relation_rank",),
          build_relation_ranks),
    _spec("ref_win_saddles", ("id",), "name group_id priority condition win_saddle_type race_instance_ids",
          ("single_mode_wins_saddle",), build_win_saddles),
    _spec("ref_race_tracks", ("id",), "name short_name area", ("race_track",), build_race_tracks),
    _spec("ref_race_courses", ("id",),
          "track_id distance ground inout turn fence_set float_lane_max status_stat_1 status_stat_2 finish_time_min "
          "finish_time_max", ("race_course_set",), build_race_courses),
    _spec("ref_races", ("id",), "name race_group grade course_set_id entry_num is_dirtgrade start_at", ("race",),
          build_races),
    _spec("ref_race_instances", ("id",), "race_id name date time race_number", ("race_instance",),
          build_race_instances),
    _spec("ref_cms", ("id",), "name resource_id start_at end_at notice_at", ("champions_schedule",), build_cms),
    _spec("ref_cm_rounds", ("id",), "cm_id round round_detail start_at end_at", ("champions_round_schedule",),
          build_cm_rounds),
    _spec("ref_cm_races", ("cm_id", "round_id"),
          "race_instance_id race_condition_id season weather ground_condition", ("champions_race_condition",),
          build_cm_races),
    _spec("ref_scenarios", ("id",), "name description sort_id start_at end_at max_speed max_stamina max_power "
          "max_guts max_wiz", ("single_mode_scenario",), build_scenarios),
    _spec("ref_scenario_cards", ("scenario_id", "support_card_id"), "chara_id via",
          ("single_mode_special_chara", "support_card_data", "card_data"), build_scenario_cards),
    _spec("ref_scenario_restricted_cards", ("scenario_id", "support_card_id"), "",
          ("single_mode_restrict_support",), build_scenario_restrictions),
)


# --- Upsert -------------------------------------------------------------------------------------------------------

def upsert(conn: sqlite3.Connection, spec: TableSpec, rows: Iterable[dict[str, Any]], import_id: int, now: str,
           warn: Callable[[str], None]) -> dict[str, int]:
    """Applique les lignes de master.mdb à une table ref_* ; renvoie les compteurs."""
    existing: dict[tuple, sqlite3.Row] = {
        tuple(r[k] for k in spec.key): r
        for r in conn.execute(f"SELECT {', '.join((*spec.key, *spec.columns, 'retired_at'))} FROM {spec.name}")
    }
    counts = {"added": 0, "modified": 0, "unchanged": 0, "retired": 0, "total": 0}
    seen: set[tuple] = set()
    where = " AND ".join(f"{k} = ?" for k in spec.key)
    for row in rows:
        key = tuple(row[k] for k in spec.key)
        if any(k is MISSING or k is None for k in key):
            continue
        if key in seen:
            warn(f"{spec.name} : clé {key} en double dans master.mdb, première ligne gardée")
            continue
        seen.add(key)
        values = {c: row[c] for c in spec.columns if row.get(c, MISSING) is not MISSING}
        old = existing.get(key)
        if old is None:
            cols = [*spec.key, *values, "import_id", "updated_at"]
            conn.execute(f"INSERT INTO {spec.name} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                         [*key, *values.values(), import_id, now])
            counts["added"] += 1
            continue
        changed = {c: v for c, v in values.items() if old[c] != v}
        if changed or old["retired_at"] is not None:
            sets = [f"{c} = ?" for c in changed] + ["retired_at = NULL", "import_id = ?", "updated_at = ?"]
            conn.execute(f"UPDATE {spec.name} SET {', '.join(sets)} WHERE {where}",
                         [*changed.values(), import_id, now, *key])
            counts["modified"] += 1
        else:
            counts["unchanged"] += 1
    for key, old in existing.items():
        if key not in seen and old["retired_at"] is None:
            conn.execute(f"UPDATE {spec.name} SET retired_at = ?, import_id = ?, updated_at = ? WHERE {where}",
                         [now, import_id, now, *key])
            counts["retired"] += 1
    counts["total"] = len(seen)
    return counts


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def import_master(db_path: Path, master_path: Path, resource_version: str | None = None) -> dict[str, Any]:
    """Importe master.mdb dans les tables ref_* de la base Paddock (déjà migrée). Résumé : par table, lignes
    ajoutées, modifiées, inchangées, retirées et total lu ; avertissements ; changed (au moins une ligne changée).
    master.mdb ne porte pas de version des ressources : resource_version, si l'appelant la connaît."""
    started = time.monotonic()
    master_path = Path(master_path)
    sha256 = file_sha256(master_path)
    src = Source(master_path)
    try:
        with db.transaction(Path(db_path)) as conn:
            now = _now()
            import_id = int(conn.execute(
                "INSERT INTO ref_imports (imported_at, source_sha256, source_size, resource_version) "
                "VALUES (?, ?, ?, ?)", (now, sha256, master_path.stat().st_size, resource_version)).lastrowid)
            tables: dict[str, dict[str, int]] = {}
            for spec in SPECS:
                missing = [t for t in spec.sources if not src.has(t)]
                if missing:
                    src.warn(f"{spec.name} non mise à jour : table {', '.join(missing)} absente de master.mdb")
                    continue
                tables[spec.name] = upsert(conn, spec, spec.build(src), import_id, now, src.warn)
            duration_ms = int((time.monotonic() - started) * 1000)
            conn.execute("UPDATE ref_imports SET duration_ms = ?, summary = ?, warnings = ? WHERE id = ?",
                         (duration_ms, json.dumps(tables), json.dumps(src.warnings, ensure_ascii=False), import_id))
    finally:
        src.close()
    changed = any(c["added"] or c["modified"] or c["retired"] for c in tables.values())
    return {"import_id": import_id, "imported_at": now, "sha256": sha256, "duration_ms": duration_ms,
            "changed": changed, "tables": tables, "warnings": list(src.warnings)}


def format_summary(summary: dict[str, Any]) -> str:
    lines = [f"Import {summary['import_id']} du {summary['imported_at']} ({summary['duration_ms']} ms), "
             f"SHA-256 {summary['sha256']}",
             "Aucun changement." if not summary["changed"] else "Changements appliqués.",
             f"{'table':36} {'ajoutées':>9} {'modifiées':>9} {'inchangées':>10} {'retirées':>9} {'total':>7}"]
    for name, c in summary["tables"].items():
        lines.append(f"{name:36} {c['added']:>9} {c['modified']:>9} {c['unchanged']:>10} {c['retired']:>9} "
                     f"{c['total']:>7}")
    lines += [f"Avertissement : {w}" for w in summary["warnings"]]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m paddock.ref.importer",
                                     description="Importe master.mdb dans les tables ref_* de Paddock.")
    parser.add_argument("--db", required=True, type=Path, help="base SQLite de Paddock")
    parser.add_argument("--resource-version", default=None, help="version des ressources du jeu, si connue")
    parser.add_argument("master", type=Path, help="fichier master.mdb")
    args = parser.parse_args(argv)
    if not args.master.is_file():
        print(f"Fichier introuvable : {args.master}", file=sys.stderr)
        return 2
    db.migrate(args.db)
    print(format_summary(import_master(args.db, args.master, args.resource_version)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
