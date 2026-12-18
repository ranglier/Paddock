"""Fabrique d'un mini master.mdb factice pour les tests du référentiel.

Mêmes noms de tables et de colonnes que la base du jeu (sous-ensemble des colonnes lues par l'importeur), valeurs
et noms inventés. MASTER_DATA est copié à chaque appel : un test peut modifier sa copie avant d'écrire la base.
"""

from __future__ import annotations

import copy
import sqlite3
import unittest
from pathlib import Path
from typing import Any

T0 = 1700000000  # horodatage factice (secondes Unix)


def _skill(skill_id: int, rarity: int, cond1: str, effects1: list[tuple[int, int, int, int]], time1: int = 30000,
           cooldown1: int = 5000000, pre1: str = "", cond2: str = "", effects2: list | None = None,
           time2: int = 0, unique1: int = 0) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": skill_id, "rarity": rarity, "group_id": skill_id // 10, "grade_value": 100, "skill_category": 0,
        "tag_id": "401", "icon_id": 20011, "unique_skill_id_1": unique1, "unique_skill_id_2": 0,
        "is_general_skill": 1, "precondition_1": pre1, "condition_1": cond1, "float_ability_time_1": time1,
        "float_cooldown_time_1": cooldown1, "precondition_2": "", "condition_2": cond2,
        "float_ability_time_2": time2, "float_cooldown_time_2": 5000000 if cond2 else 0,
        "start_date": T0, "end_date": 2524608000,
    }
    for n, effects in ((1, effects1), (2, effects2 or [])):
        for m in (1, 2, 3):
            ability, value, target, target_value = effects[m - 1] if m <= len(effects) else (0, 0, 0, 0)
            row[f"ability_type_{n}_{m}"] = ability
            row[f"float_ability_value_{n}_{m}"] = value
            row[f"target_type_{n}_{m}"] = target
            row[f"target_value_{n}_{m}"] = target_value
            row[f"ability_value_usage_{n}_{m}"] = 1
            row[f"ability_value_level_usage_{n}_{m}"] = 1
            row[f"additional_activate_type_{n}_{m}"] = 0
    return row


SKILLS = [
    _skill(190011, 5, "activate_count_heal>=3&distance_rate>=50", [(27, 2500, 1, 0), (31, 3000, 1, 0)], 50000),
    _skill(990011, 1, "activate_count_heal>=3&distance_rate>=50", [(27, 500, 1, 0)], unique1=190011),
    _skill(290001, 1, "running_style==2&phase_firsthalf_random==2&order_rate<=50", [(31, 2000, 1, 0)], 18000),
    _skill(290002, 2, "distance_type==3&phase_random==2&order_rate>50", [(21, -2500, 9, 18)]),
    _skill(290003, 1, "distance_type==2&all_corner_random==1", [(27, 1500, 1, 0)], 24000),
    _skill(290004, 1, "distance_type==2&phase_random==1@distance_type==3&phase_random==1", [(27, 1500, 1, 0)]),
    _skill(290005, 1, "ground_type==2&is_lastspurt==1", [(27, 1500, 1, 0)]),
    _skill(290006, 1, "rotation==1", [(1, 400000, 1, 0)], -1, 0),
    _skill(290007, 1, "running_style==1&bashin_diff_behind<=1", [(9, 350, 1, 0)],
           cond2="running_style==2&order==1", effects2=[(9, 150, 1, 0)], time2=0),
]

TEXTS = {
    6: {9001: "Alpha Runner", 9002: "Beta Comet", 9003: "Gamma Star"},
    4: {900101: "[Dawn Test] Alpha Runner", 900201: "[Iron Test] Beta Comet"},
    5: {900101: "[Dawn Test]", 900201: "[Iron Test]"},
    47: {190011: "Fake Miracle", 990011: "Fake Miracle", 290001: "Front Push", 290002: "Pressure Wave",
         290003: "Mile Corner Test", 290004: "Either Gait", 290005: "Dirt Dash", 290006: "Green Right",
         290007: "Two Blocks"},
    48: {190011: "Descr unique.", 290001: "Descr front push.", 290002: "Descr pressure."},
    75: {30901: "[Test Card] Beta Comet", 30902: "[Other Card] Gamma Star"},
    76: {30901: "[Test Card]", 30902: "[Other Card]"},
    55: {101: "Speed", 105: "Stamina"},
    147: {101: "Speed", 103: "Speed", 3301: "Medium"},
    172: {101: "Descr facteur."},
    151: {1: "Friendship Bonus", 9: "Initial Speed"},
    155: {30901: "Unique test"},
    111: {1: "Test Crown"},
    34: {10006: "Test Racecourse"},
    35: {10006: "Testville"},
    32: {6026: "Test Cup Race"},
    28: {600026: "Test Cup Race (instance)"},
    206: {22: "Test Cup"},
    119: {1: "Test Scenario"},
    120: {1: "Descr scénario."},
}


def _texts() -> list[dict[str, Any]]:
    rows, n = [], 0
    for category, entries in TEXTS.items():
        for index, text in entries.items():
            n += 1
            rows.append({"id": n, "category": category, "index": index, "text": text})
    return rows


def _rarity(card_id: int, rarity: int, unique: int) -> dict[str, Any]:
    row = {"id": card_id * 100 + rarity, "card_id": card_id, "rarity": rarity, "skill_set": card_id * 100 + rarity,
           "speed": 80 + rarity, "stamina": 80, "pow": 80, "guts": 80, "wiz": 80, "max_speed": 1200,
           "max_stamina": 1200, "max_pow": 1200, "max_guts": 1200, "max_wiz": 1200}
    for col, value in (("proper_distance_short", 2), ("proper_distance_mile", 5), ("proper_distance_middle", 7),
                       ("proper_distance_long", 7), ("proper_running_style_nige", 1),
                       ("proper_running_style_senko", 7), ("proper_running_style_sashi", 7),
                       ("proper_running_style_oikomi", 5), ("proper_ground_turf", 7), ("proper_ground_dirt", 1)):
        row[col] = value
    return row


def _effect(table_id: int, effect_type: int, init: int, **levels: int) -> dict[str, Any]:
    row = {"id": table_id, "type": effect_type, "init": init}
    for lv in range(5, 55, 5):
        row[f"limit_lv{lv}"] = levels.get(f"lv{lv}", -1)
    return row


MASTER_DATA: dict[str, list[dict[str, Any]]] = {
    "text_data": _texts(),
    "chara_data": [{"id": cid, "birth_year": 2000, "birth_month": 1, "birth_day": i, "start_date": T0}
                   for i, cid in enumerate((9001, 9002, 9003), start=1)],
    "card_data": [
        {"id": 900101, "chara_id": 9001, "default_rarity": 3, "limited_chara": 0, "available_skill_set_id": 900101,
         "talent_speed": 10, "talent_stamina": 0, "talent_pow": 10, "talent_guts": 0, "talent_wiz": 10,
         "running_style": 2},
        {"id": 900201, "chara_id": 9002, "default_rarity": 1, "limited_chara": 0, "available_skill_set_id": 900201,
         "talent_speed": 0, "talent_stamina": 20, "talent_pow": 0, "talent_guts": 0, "talent_wiz": 10,
         "running_style": 3},
    ],
    "card_rarity_data": [_rarity(900101, r, 190011) for r in (3, 4, 5)] + [_rarity(900201, 1, 190011)],
    "skill_set": [{"id": 900101 * 100 + r, "skill_id1": 190011, "skill_level1": r - 2} for r in (3, 4, 5)]
    + [{"id": 900201 * 100 + 1, "skill_id1": 190011, "skill_level1": 1}],
    "available_skill_set": [
        {"id": 1, "available_skill_set_id": 900101, "skill_id": 290001, "need_rank": 0},
        {"id": 2, "available_skill_set_id": 900101, "skill_id": 290002, "need_rank": 3},
        {"id": 3, "available_skill_set_id": 900201, "skill_id": 290002, "need_rank": 3},
        {"id": 4, "available_skill_set_id": 900201, "skill_id": 290006, "need_rank": 2},
    ],
    "skill_data": SKILLS,
    "single_mode_skill_need_point": [
        {"id": 990011, "need_skill_point": 200}, {"id": 290001, "need_skill_point": 180},
        {"id": 290002, "need_skill_point": 160}, {"id": 290003, "need_skill_point": 110},
    ],
    "support_card_data": [
        {"id": 30901, "chara_id": 9002, "rarity": 3, "effect_table_id": 30901, "unique_effect_id": 30901,
         "command_type": 1, "command_id": 101, "support_card_type": 1, "skill_set_id": 0, "start_date": T0},
        {"id": 30902, "chara_id": 9003, "rarity": 3, "effect_table_id": 30902, "unique_effect_id": 0,
         "command_type": 1, "command_id": 105, "support_card_type": 1, "skill_set_id": 0, "start_date": T0},
    ],
    "support_card_effect_table": [_effect(30901, 1, 10, lv25=15, lv40=20), _effect(30901, 9, 10, lv50=35),
                                  _effect(30902, 1, 5, lv50=25)],
    "support_card_unique_effect": [
        {"id": 30901, "lv": 30, "type_0": 101, "value_0": 100, "value_0_1": 1, "value_0_2": 20, "value_0_3": 0,
         "value_0_4": 0, "type_1": 0, "value_1": 0, "value_1_1": 0, "value_1_2": 0, "value_1_3": 0, "value_1_4": 0},
    ],
    "single_mode_hint_gain": [
        {"id": i, "support_card_id": 30901, "hint_group": i, "hint_gain_type": 0, "hint_value_1": skill,
         "hint_value_2": 1} for i, skill in enumerate((290001, 290002, 290003, 290004, 290005), start=1)
    ] + [
        {"id": 6, "support_card_id": 30901, "hint_group": 6, "hint_gain_type": 1, "hint_value_1": 1,
         "hint_value_2": 6},
        {"id": 7, "support_card_id": 30902, "hint_group": 1, "hint_gain_type": 0, "hint_value_1": 290001,
         "hint_value_2": 1},
    ],
    "succession_factor": [
        {"factor_id": 101, "factor_group_id": 1, "rarity": 1, "grade": 1, "factor_type": 1, "effect_group_id": 11,
         "start_date": T0, "end_date": 2524608000},
        {"factor_id": 103, "factor_group_id": 1, "rarity": 3, "grade": 1, "factor_type": 1, "effect_group_id": 13,
         "start_date": T0, "end_date": 2524608000},
        {"factor_id": 3301, "factor_group_id": 33, "rarity": 1, "grade": 1, "factor_type": 2,
         "effect_group_id": 3301, "start_date": T0, "end_date": 2524608000},
    ],
    "succession_relation": [{"relation_type": 101, "relation_point": 2}, {"relation_type": 102, "relation_point": 3}],
    "succession_relation_member": [
        {"id": 1, "relation_type": 101, "chara_id": 9001}, {"id": 2, "relation_type": 101, "chara_id": 9002},
        {"id": 3, "relation_type": 102, "chara_id": 9002}, {"id": 4, "relation_type": 102, "chara_id": 9003},
    ],
    "succession_relation_rank": [{"relation_rank": 1, "rank_value_min": 0, "rank_value_max": 50},
                                 {"relation_rank": 2, "rank_value_min": 51, "rank_value_max": 150}],
    "single_mode_wins_saddle": [
        {"id": 1, "priority": 1, "group_id": 1, "condition": 0, "win_saddle_type": 0,
         **{f"race_instance_id_{i}": (600026 if i == 1 else 0) for i in range(1, 9)}},
    ],
    "race_track": [{"id": 10006, "area": 2}],
    "race_course_set_status": [{"course_set_status_id": 6, "target_status_1": 1, "target_status_2": 2}],
    "race_course_set": [
        {"id": 10611, "race_track_id": 10006, "distance": 1600, "ground": 2, "inout": 1, "turn": 2,
         "fence_set": 10611, "float_lane_max": 12500, "course_set_status_id": 6, "finish_time_min": 941000,
         "finish_time_max": 1080000},
        {"id": 10606, "race_track_id": 10006, "distance": 2400, "ground": 1, "inout": 1, "turn": 2,
         "fence_set": 10606, "float_lane_max": 13500, "course_set_status_id": 0, "finish_time_min": 1400000,
         "finish_time_max": 1500000},
    ],
    "race": [{"id": 6026, "group": 11, "grade": 100, "course_set": 10611, "entry_num": 9, "is_dirtgrade": 0,
              "start_date": T0}],
    "race_instance": [{"id": 600026, "race_id": 6026, "date": 0, "time": 2, "race_number": 0}],
    "race_condition": [{"id": 26, "area": 0, "season": 4, "weather": 4, "ground": 3, "rate": 1}],
    "champions_schedule": [{"id": 22, "resource_id": 6, "start_date": T0, "end_date": T0 + 864000,
                            "notice_date": 0}],
    "champions_round_schedule": [
        {"id": 1, "champions_id": 22, "round": 1, "round_detail": 0, "start_date": T0, "end_date": T0 + 3600},
        {"id": 2, "champions_id": 22, "round": 2, "round_detail": 0, "start_date": T0 + 3600,
         "end_date": T0 + 7200},
    ],
    "champions_race_condition": [
        {"champions_id": 22, "round_id": 0, "race_instance_id": 600026, "race_condition_id": 26},
        {"champions_id": 22, "round_id": 1, "race_instance_id": 600026, "race_condition_id": 26},
    ],
    # Lien scénario > carte (migration 019) : personnage 9901 sans carte d'uma, membre d'un groupe 30999 absent
    # des cartes (la ligne reste lisible), carte interdite dans un scénario 9 absent.
    "single_mode_special_chara": [{"id": 1, "scenario_id": 1, "chara_id": 9901}],
    "support_card_group": [{"id": 1, "support_card_id": 30999, "chara_id": 9901, "outing_max": 1}],
    "single_mode_restrict_support": [{"id": 1, "scenario_id": 9, "support_card_id": 30999}],
    "single_mode_scenario": [{"id": 1, "sort_id": 1, "start_date": T0, "end_date": 2524608000, "max_speed": 200,
                              "max_stamina": 200, "max_pow": 200, "max_guts": 200, "max_wiz": 200}],
}


def master_data() -> dict[str, list[dict[str, Any]]]:
    return copy.deepcopy(MASTER_DATA)


def write_master(path: Path, data: dict[str, list[dict[str, Any]]] | None = None,
                 primary_keys: dict[str, str] | None = None) -> Path:
    """Écrit le mini master.mdb (remplace le fichier s'il existe). primary_keys : table -> colonne déclarée clé
    primaire (comme dans la base du jeu ; utile à la comparaison de deux fichiers)."""
    primary_keys = primary_keys or {}
    data = master_data() if data is None else data
    path.unlink(missing_ok=True)
    conn = sqlite3.connect(path)
    try:
        for table, rows in data.items():
            if not rows:
                continue
            cols = list(rows[0].keys())
            defs = [f"[{c}]" + (" PRIMARY KEY" if primary_keys.get(table) == c else "") for c in cols]
            conn.execute(f"CREATE TABLE {table} ({', '.join(defs)})")
            conn.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' for _ in cols)})",
                             [[r.get(c) for c in cols] for r in rows])
        conn.commit()
    finally:
        conn.close()
    return path


class FixtureTest(unittest.TestCase):
    def test_fixture_is_self_consistent(self) -> None:
        data = master_data()
        skill_ids = {s["id"] for s in data["skill_data"]}
        hinted = {h["hint_value_1"] for h in data["single_mode_hint_gain"] if h["hint_gain_type"] == 0}
        self.assertTrue(hinted <= skill_ids)
        self.assertTrue(set(TEXTS[47]) <= skill_ids)
