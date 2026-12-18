"""Petite base factice pour les tests des tris : référentiel (noms inventés), roster de deux comptes, notes et
préparations. Valeurs choisies pour que chaque tri donne un ordre différent de l'ordre par identifiant, avec des
égalités (départage par identifiant) et des valeurs absentes (rangées en dernier)."""

from __future__ import annotations

import sqlite3
from typing import Any

from paddock.core import db

NOW = "2026-12-01T00:00:00Z"
CHARACTERS = {1: "beta", 2: "Alpha", 3: "gamma"}
# id : (personnage, nom affiché, étoiles de départ)
UMA_CARDS = {101: (2, "[Zed] Alpha", 3), 102: (1, "[Ace] beta", 2), 103: (3, "[Mid] gamma", 1),
             104: (2, "[Bee] Alpha", 3)}
# id : (personnage, nom, rareté, type_label, command_id, support_card_type)
SUPPORT_CARDS = {201: (3, "[Xo] gamma", 3, "Speed", 101, 1), 202: (2, "[Yo] Alpha", 1, "Wit", 106, 1),
                 203: (1, "[Zo] beta", 2, "Power", 102, 1), 204: (2, "[Ao] Alpha", 3, None, 0, 2),
                 205: (1, "[Bo] beta", 3, "Stamina", 105, 1)}
# id : (nom, rareté, coût)
SKILLS = {301: ("Zeta", 1, 120), 302: ("alpha", 2, 200), 303: ("Mid", 3, None), 304: ("beta", 1, 120)}
FACTORS = {401: ("Power", 3), 402: ("apex", 1), 403: ("Mile", 3)}
# id : (nom, piste)
RACES = {501: ("Zeta Cup", 1), 502: ("alpha Stakes", 2), 503: ("Mid Derby", 1)}
COURSES = {1: 2400, 2: 1200}
CMS = {601: ("Leo Cup", "2026-08-01T00:00:00Z"), 602: ("aries Cup", "2026-04-01T00:00:00Z"),
       603: ("Virgo Cup", "2026-09-01T00:00:00Z")}
SCENARIOS = {701: ("Zeta Finale", "2020-01-01T00:00:00Z", 1), 702: ("alpha Cup", "2026-03-01T00:00:00Z", 2)}


def insert(conn: sqlite3.Connection, table: str, rows: list[dict[str, Any]]) -> None:
    for row in rows:
        db.insert(conn, table, row)


def fill_reference(conn: sqlite3.Connection) -> None:
    import_id = db.insert(conn, "ref_imports", {"source_sha256": "0" * 64, "source_size": 1})
    common = {"import_id": import_id, "updated_at": NOW}
    insert(conn, "ref_characters", [{"id": i, "name": n, **common} for i, n in CHARACTERS.items()])
    insert(conn, "ref_uma_cards", [{"id": i, "chara_id": c, "name": n, "title": n.split("]")[0] + "]",
                                    "default_rarity": r, **common} for i, (c, n, r) in UMA_CARDS.items()])
    insert(conn, "ref_support_cards", [
        {"id": i, "chara_id": c, "name": n, "title": n.split("]")[0] + "]", "rarity": r, "type_label": t,
         "command_id": cmd, "support_card_type": kind, **common}
        for i, (c, n, r, t, cmd, kind) in SUPPORT_CARDS.items()])
    insert(conn, "ref_skills", [{"id": i, "name": n, "rarity": r, "need_skill_point": cost, "description": "",
                                 **common} for i, (n, r, cost) in SKILLS.items()])
    insert(conn, "ref_factors", [{"id": i, "name": n, "rarity": r, "factor_type": 1, "group_id": i, **common}
                                 for i, (n, r) in FACTORS.items()])
    insert(conn, "ref_race_tracks", [{"id": 1, "name": "Piste", **common}])
    insert(conn, "ref_race_courses", [{"id": i, "track_id": 1, "distance": d, "ground": 1, "turn": 1, **common}
                                      for i, d in COURSES.items()])
    insert(conn, "ref_races", [{"id": i, "name": n, "grade": 100, "course_set_id": c, **common}
                               for i, (n, c) in RACES.items()])
    insert(conn, "ref_cms", [{"id": i, "name": n, "start_at": s, "end_at": s, **common}
                             for i, (n, s) in CMS.items()])
    insert(conn, "ref_scenarios", [{"id": i, "name": n, "start_at": s, "sort_id": o, **common}
                                   for i, (n, s, o) in SCENARIOS.items()])


def veteran(account_id: int, trained_id: int, card_id: int, score: int, stats: tuple[int, int, int, int, int],
            apts: dict[str, int], created: str, left: bool = False) -> dict[str, Any]:
    speed, stamina, power, guts, wiz = stats
    row = {"account_id": account_id, "trained_chara_id": trained_id, "card_id": card_id, "speed": speed,
           "stamina": stamina, "power": power, "guts": guts, "wiz": wiz, "running_style": 2, "rank": 10,
           "rank_score": score, "chara_grade": 1, "rarity": 3, "talent_level": 1, "scenario_id": 1, "fans": 1,
           "wins": 1, "created_at": created, "fingerprint": str(trained_id),
           "left_at": NOW if left else None}
    for key in ("turf", "dirt", "short", "mile", "middle", "long", "front", "pace", "late", "end"):
        row[f"apt_{key}"] = apts.get(key, 1)
    return row


def fill_roster(conn: sqlite3.Connection, account_id: int, other_id: int) -> None:
    insert(conn, "roster_umas", [
        {"account_id": account_id, "card_id": 101, "rarity": 3, "talent_level": 2, "obtained_at": "2026-02-01"},
        {"account_id": account_id, "card_id": 102, "rarity": 5, "talent_level": 1, "obtained_at": "2026-03-01"},
        {"account_id": account_id, "card_id": 103, "rarity": 3, "talent_level": 5, "obtained_at": "2026-01-01"},
        {"account_id": other_id, "card_id": 104, "rarity": 5, "talent_level": 5, "obtained_at": "2026-12-01"},
    ])
    support = {"exp": 0, "max_level": 50}
    insert(conn, "roster_supports", [
        {"account_id": account_id, "support_card_id": 201, "limit_break_count": 2, "level": 45,
         "obtained_at": "2026-02-01", **support},
        {"account_id": account_id, "support_card_id": 202, "limit_break_count": 4, "level": 40, **support,
         "max_level": 40, "obtained_at": "2026-03-01"},
        {"account_id": account_id, "support_card_id": 203, "limit_break_count": 2, "level": 30,
         "obtained_at": "2026-01-01", **support},
        {"account_id": account_id, "support_card_id": 204, "limit_break_count": 0, "level": 50,
         "obtained_at": "2026-04-01", **support},
        {"account_id": other_id, "support_card_id": 205, "limit_break_count": 4, "level": 50,
         "obtained_at": "2026-12-01", **support},
    ])
    insert(conn, "roster_veterans", [
        veteran(account_id, 11, 101, 15000, (1200, 800, 900, 400, 500), {"middle": 7, "long": 5, "pace": 8},
                "2026-01-10 10:00:00"),
        veteran(account_id, 12, 102, 18000, (1000, 1100, 700, 500, 600), {"middle": 8, "short": 8, "end": 6},
                "2026-03-10 10:00:00"),
        veteran(account_id, 13, 103, 15000, (1100, 600, 800, 900, 1000), {"middle": 6, "long": 8, "late": 7,
                                                                          "turf": 8}, "2026-02-10 10:00:00"),
        veteran(account_id, 14, 104, 9000, (800, 800, 800, 800, 800), {"mile": 7, "front": 8},
                "2026-04-10 10:00:00", left=True),
        veteran(other_id, 21, 101, 30000, (1500, 1500, 1500, 1500, 1500), {"middle": 8, "long": 8, "pace": 8},
                "2026-12-10 10:00:00"),
    ])


def fill_notes(conn: sqlite3.Connection, account_id: int, other_id: int) -> None:
    base = {"source_label": "test", "author": "player", "level": "fact"}
    insert(conn, "knowledge_notes", [
        {**base, "account_id": account_id, "title": "zèbre rapide", "body": "texte un", "status": "guide",
         "updated_at": "2026-05-01T00:00:00Z", "created_at": "2026-01-01T00:00:00Z", "reviewed_at": None},
        {**base, "account_id": account_id, "title": "Abricot", "body": "texte deux rapide",
         "status": "heuristic", "updated_at": "2026-07-01T00:00:00Z", "created_at": "2026-02-01T00:00:00Z",
         "reviewed_at": "2026-06-01T00:00:00Z"},
        {**base, "account_id": account_id, "title": "", "body": "Mangue sans titre", "status": "verified_in_game",
         "updated_at": "2026-03-01T00:00:00Z", "created_at": "2026-03-01T00:00:00Z", "reviewed_at": None},
        {**base, "account_id": other_id, "title": "Autre compte", "body": "rapide aussi", "status": "document",
         "updated_at": "2026-12-01T00:00:00Z", "created_at": "2026-12-01T00:00:00Z", "reviewed_at": None},
    ])


def fill_preps(conn: sqlite3.Connection, account_id: int, other_id: int) -> None:
    insert(conn, "prep_preparations", [
        {"account_id": account_id, "title": "zénith", "cm_id": 601, "updated_at": "2026-05-01T00:00:00Z"},
        {"account_id": account_id, "title": "Aube", "target_json": '{"start_at": "2026-10-01T00:00:00Z"}',
         "updated_at": "2026-02-01T00:00:00Z"},
        {"account_id": account_id, "title": "milieu", "updated_at": "2026-09-01T00:00:00Z"},
        {"account_id": other_id, "title": "autre", "cm_id": 603, "updated_at": "2026-12-01T00:00:00Z"},
    ])
