"""Fabrique d'exports umadump factices pour les tests du roster (noms et identifiants inventés).

Les valeurs ne viennent d'aucun compte réel : identifiants de joueur hors de toute plage plausible, identifiants
d'objets choisis pour être lisibles dans les tests.
"""

from __future__ import annotations

import copy
import json
import unittest
from typing import Any

# Identifiant de compte de jeu factice de l'utilisateur : ne doit jamais apparaître dans la base.
SELF_VIEWER_ID = 731_904_268_115
# Identifiants factices de prêteurs (autres joueurs).
LENDER_A = 402_118_557_390
LENDER_B = 509_663_201_884

ANCESTOR_POSITIONS = (10, 20, 11, 12, 21, 22)


def uma(card_id: int, rarity: int = 3, talent_level: int = 1, created: str = "2026-01-02 10:00:00",
        skills: list[dict[str, int]] | None = None) -> dict[str, Any]:
    return {"card_id": card_id, "rarity": rarity, "talent_level": talent_level, "create_time": created,
            "skill_data_array": skills or []}


def support(card_id: int, limit_break: int = 0, level: int = 20, exp: int = 500, max_level: int = 40,
            stock: int = 0, viewer_id: int = SELF_VIEWER_ID) -> dict[str, Any]:
    return {"viewer_id": viewer_id, "support_card_id": card_id, "exp": exp, "limit_break_count": limit_break,
            "favorite_flag": 0, "stock": stock, "possess_time": "2026-01-03 11:00:00",
            "create_time": "2026-01-03 11:00:00",
            "extra_data": {"level": level, "max_level": max_level, "best_training": 0}}


def ancestor(position_id: int, card_id: int, owner: int = 0, factors: list[tuple[int, int]] | None = None,
             saddles: list[int] | None = None) -> dict[str, Any]:
    return {"position_id": position_id, "card_id": card_id, "rank": 15, "rarity": 3, "talent_level": 2,
            "factor_info_array": [{"factor_id": f, "level": lv} for f, lv in (factors or [(101, 0)])],
            "win_saddle_id_array": list(saddles or [1, 2]), "owner_viewer_id": owner}


def veteran(trained_id: int, card_id: int = 900101, score: int = 12000, middle: int = 7, late: int = 7,
            skills: list[tuple[int, int]] | None = None, factors: list[tuple[int, int]] | None = None,
            ancestors: list[dict[str, Any]] | None = None, locked: int = 0,
            viewer_id: int = SELF_VIEWER_ID) -> dict[str, Any]:
    if ancestors is None:
        ancestors = [ancestor(10, 900201, owner=0), ancestor(20, 900301, owner=LENDER_A),
                     ancestor(11, 900401, owner=LENDER_B), ancestor(12, 900501, owner=SELF_VIEWER_ID),
                     ancestor(21, 900601, owner=0), ancestor(22, 900701, owner=LENDER_A)]
    return {
        "viewer_id": viewer_id, "trained_chara_id": trained_id, "owner_viewer_id": 0,
        "owner_trained_chara_id": trained_id + 77, "single_mode_chara_id": 3, "chara_seed": 4242,
        "card_id": card_id, "succession_trained_chara_id_1": 0, "succession_trained_chara_id_2": 0,
        "use_type": 0, "speed": 1100, "stamina": 800, "power": 900, "wiz": 600, "guts": 400, "fans": 150000,
        "rank_score": score, "rank": 16, "scenario_id": 1, "route_id": 0, "arrive_route_race_id": 0,
        "proper_ground_turf": 7, "proper_ground_dirt": 1,
        "proper_running_style_nige": 2, "proper_running_style_senko": 5, "proper_running_style_sashi": late,
        "proper_running_style_oikomi": 3,
        "proper_distance_short": 1, "proper_distance_mile": 5, "proper_distance_middle": middle,
        "proper_distance_long": 4,
        "succession_num": 0, "rarity": 3, "is_saved": 1, "is_locked": locked, "talent_level": 3,
        "race_cloth_id": 0, "chara_grade": 9, "running_style": 3, "nickname_id": 0, "wins": 10,
        "register_time": "2026-02-01 20:00:00", "create_time": "2026-02-01 20:00:00",
        "skill_array": [{"skill_id": s, "level": lv} for s, lv in (skills or [(10001, 1), (10002, 1)])],
        "support_card_list": [{"position": p, "support_card_id": 30000 + p, "exp": 100, "limit_break_count": 4}
                              for p in range(1, 7)],
        "race_result_list": [{"turn": 12, "program_id": 5, "weather": 1, "ground_condition": 1,
                              "running_style": 3, "popularity": 1, "result_rank": 1, "result_time": 1000,
                              "prize_money": 100}],
        "win_saddle_id_array": [1, 3, 5],
        "nickname_id_array": [1, 2],
        "factor_info_array": [{"factor_id": f, "level": lv} for f, lv in (factors or [(101, 0), (2013, 0)])],
        "factor_extend_array": [],
        "succession_chara_array": ancestors,
        "icon_type": 0, "memo": "",
    }


def export(umas: list[dict] | None = None, supports: list[dict] | None = None,
           veterans: list[dict] | None = None) -> dict[str, bytes]:
    """Fichiers d'un export, tels que reçus (octets). Familles à None : fichier absent."""
    files: dict[str, bytes] = {}
    if umas is not None:
        files["card_data.json"] = json.dumps(umas).encode()
    if supports is not None:
        files["support_card_data.json"] = json.dumps(supports).encode()
    if veterans is not None:
        files["trained_chara_data.json"] = json.dumps(veterans).encode()
    return files


def base_export() -> dict[str, bytes]:
    """Export de référence : 3 umas, 3 cartes support, 3 vétérans."""
    return export(
        umas=[uma(900101, rarity=3, talent_level=2), uma(900201, rarity=4), uma(900301, rarity=5,
                                                                               skills=[{"skill_id": 1, "level": 3}])],
        supports=[support(30001, limit_break=4, level=50), support(30002, limit_break=2, level=35),
                  support(30003, limit_break=0, level=1)],
        veterans=[veteran(5001, card_id=900101, score=12000, middle=7, late=7),
                  veteran(5002, card_id=900201, score=9000, middle=5, late=8),
                  veteran(5003, card_id=900101, score=15000, middle=8, late=4)],
    )


def modified(files: dict[str, bytes], name: str, fn) -> dict[str, bytes]:
    """Copie de l'export où fn(liste) modifie le fichier name."""
    data = json.loads(files[name])
    data = copy.deepcopy(data)
    fn(data)
    out = dict(files)
    out[name] = json.dumps(data).encode()
    return out


class FactoryTest(unittest.TestCase):
    def test_base_export_is_valid_json_lists(self) -> None:
        files = base_export()
        self.assertEqual(sorted(files), ["card_data.json", "support_card_data.json", "trained_chara_data.json"])
        for content in files.values():
            self.assertIsInstance(json.loads(content), list)
