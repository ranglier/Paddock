"""Relevés de course : écriture en un appel, correction, suppression, lecture bornée, validation, isolement."""

from __future__ import annotations

import json
from unittest import mock

from paddock.core import db, toolkit
from paddock.core.toolkit import Conflict, NotFound, ToolError
from paddock.races import model
from tests.test_prep_support import account_export, custom_veteran
from tests.test_races_support import RaceTestCase, sheet
from tests.test_roster_captures import capture_args

TABLES = ("race_entries", "race_results", "race_runners", "race_opponents", "race_opponent_skills")


def full_args() -> dict:
    return {
        "date": "2026-12-01", "label": "finale groupe B", "note": "note courte", "source": "video",
        "races": [
            {"number": 1, "winner_card_id": 900101, "winner_style": "pace", "time": "2:01.3",
             "team": [{"veteran_id": 5001, "place": 1}, {"veteran_id": 5002, "place": 7}, {"card_id": 900201}]},
            {"number": 2, "winner_card_id": 900201, "won": False},
            {"number": 3},
        ],
        "opponents": [
            {"card_id": 900201, "race": 1, "style": "late", "role": "ace", "place": 2, "scenario_id": 1,
             "rank": "SS+", "rank_score": 14000,
             "stats": {"speed": 1200, "stamina": 700, "power": 900, "guts": 640, "wiz": None},
             "unique": {"skill_id": 190011, "activation": "seen"},
             "skills": [{"skill_id": 290001, "activation": "not_seen"}, {"skill_id": 290002}]},
            {"card_id": 900101},
        ],
    }


class WriteTest(RaceTestCase):
    def test_registry(self) -> None:
        for name in ("entry_create", "entry_update", "entry_remove"):
            self.assertTrue(toolkit.TOOLS[name].write, name)
        for name in ("entry_list", "opponent_stats"):
            self.assertFalse(toolkit.TOOLS[name].write, name)

    def test_full_entry_in_one_call(self) -> None:
        prep_id = self.prep()
        out = self.tool("entry_create", {"preparation_id": prep_id, **full_args()})
        self.assertEqual(out["preparation_id"], prep_id)
        self.assertEqual(out["preparation_updated_at"], self.get(prep_id)["updated_at"])
        entry = out["entry"]
        self.assertEqual((entry["date"], entry["label"], entry["note"], entry["source"], entry["source_label"],
                          entry["revision"]), ("2026-12-01", "finale groupe B", "note courte", "video", "vidéo", 1))
        self.assertEqual((entry["races_total"], entry["races_known"], entry["wins"], entry["opponents_total"]),
                         (3, 2, 1, 2))
        first, second, third = entry["races"]
        self.assertEqual((first["time"], first["won"], first["winner_uma"]["title"], first["winner_style"]),
                         ("2:01.3", True, "[Dawn Test]", "pace"))
        self.assertEqual([(r["veteran_id"], r["card_id"], r["place"]) for r in first["team"]],
                         [(5001, 900101, 1), (5002, 900201, 7), (None, 900201, None)])
        self.assertEqual((second["won"], second["time"], second["team"]), (False, None, []))
        self.assertIsNone(third["won"])
        seen, bare = entry["opponents"]
        self.assertEqual((seen["race"], seen["place"], seen["scenario"]["name"], seen["rank"], seen["rank_score"]),
                         (1, 2, "Test Scenario", "SS+", 14000))
        self.assertEqual(seen["stats"], {"speed": 1200, "stamina": 700, "power": 900, "guts": 640, "wiz": None})
        self.assertEqual(seen["unique"], {"skill_id": 190011, "name": "Fake Miracle", "activation": "seen"})
        self.assertEqual(seen["skills"], [
            {"skill_id": 290001, "name": "Front Push", "activation": "not_seen"},
            {"skill_id": 290002, "name": "Pressure Wave", "activation": None}])
        # Non relevé : null partout, jamais zéro ni « non vu ».
        self.assertEqual(set(bare["stats"].values()), {None})
        for key in ("race", "place", "style", "rank", "rank_score", "scenario_id", "unique"):
            self.assertIsNone(bare[key], key)
        self.assertEqual((bare["role"], bare["skills"]), ("unknown", []))

    def test_read_entry_can_be_sent_back(self) -> None:
        entry = self.create(self.prep(), **full_args())
        again = self.tool("entry_update", {"id": entry["id"], "base_revision": 1, "changes": {
            "races": entry["races"], "opponents": entry["opponents"]}})["entry"]
        for key in ("races", "opponents", "wins", "races_known"):
            self.assertEqual(again[key], entry[key], key)

    def test_partial_update_keeps_the_rest(self) -> None:
        entry = self.create(self.prep(), **full_args())
        out = self.tool("entry_update", {"id": entry["id"], "base_revision": 1, "changes": {"label": "manche 2"}})
        self.assertEqual((out["entry"]["label"], out["entry"]["revision"]), ("manche 2", 2))
        self.assertEqual(out["entry"]["opponents"], entry["opponents"])
        self.assertEqual(out["entry"]["races"], entry["races"])
        with self.assertRaisesRegex(Conflict, "Révision périmée"):
            self.tool("entry_update", {"id": entry["id"], "base_revision": 1, "changes": {"note": "x"}})
        with self.assertRaisesRegex(ToolError, "base_revision"):
            self.tool("entry_update", {"id": entry["id"], "changes": {"note": "x"}})
        with self.assertRaisesRegex(ToolError, "au moins un champ"):
            self.tool("entry_update", {"id": entry["id"], "base_revision": 2, "changes": {}})
        # Courses remplacées seules : les fiches gardent leur course, désignée par son numéro.
        races = self.tool("entry_update", {"id": entry["id"], "base_revision": 2, "changes": {
            "races": [{"number": 1, "time": "1:59"}]}})["entry"]
        self.assertEqual((races["races_total"], races["races"][0]["time"]), (1, "1:59.0"))
        self.assertEqual([o["race"] for o in races["opponents"]], [1, None])
        with self.assertRaisesRegex(ToolError, "course 1"):
            self.tool("entry_update", {"id": entry["id"], "base_revision": 3, "changes": {"races": []}})
        self.assertEqual(self.get(f"entry:{entry['id']}")["item"]["races_total"], 1)

    def test_null_lists_never_erase(self) -> None:
        entry = self.create(self.prep(), **full_args())
        for key in ("races", "opponents"):
            with self.assertRaisesRegex(ToolError, rf"{key} : .*liste vide \[\] pour vider, ou ne pas envoyer"):
                self.tool("entry_update", {"id": entry["id"], "base_revision": 1, "changes": {key: None}})
        self.assertEqual(self.get(f"entry:{entry['id']}")["item"], entry)
        out = self.tool("entry_update", {"id": entry["id"], "base_revision": 1, "changes": {"opponents": []}})
        self.assertEqual((out["entry"]["opponents_total"], out["entry"]["races_total"]), (0, 3))

    def test_same_date_and_label_is_reported_not_refused(self) -> None:
        prep_id = self.prep()
        args = {"preparation_id": prep_id, "date": "2026-12-01", "label": "Manche 1", "source": "video"}
        first = self.tool("entry_create", args)
        self.assertIsNone(first["warning"])
        again = self.tool("entry_create", {**args, "label": " manche 1 "})
        self.assertIn(f"entry:{first['entry']['id']}", again["warning"])
        self.assertIn("même date", again["warning"])
        self.assertIsNone(self.tool("entry_create", {**args, "label": "manche 2"})["warning"])
        self.assertIsNone(self.tool("entry_create", {**args, "preparation_id": self.prep("Autre")})["warning"])

    def test_remove(self) -> None:
        prep_id = self.prep()
        entry = self.create(prep_id, **full_args())
        with self.assertRaisesRegex(Conflict, "Révision périmée"):
            self.tool("entry_remove", {"id": entry["id"], "base_revision": 4})
        out = self.tool("entry_remove", {"id": entry["id"], "base_revision": 1})
        self.assertEqual((out["removed"], out["preparation_id"]), ({"node": "entry", "id": entry["id"]}, prep_id))
        for table in TABLES:
            self.assertEqual(self.count(table), 0, table)

    def test_removing_the_preparation_removes_its_entries(self) -> None:
        prep_id = self.prep()
        self.create(prep_id, **full_args())
        self.tool("prep_remove", {"node": "preparation", "id": prep_id, "base_revision": 1})
        for table in TABLES:
            self.assertEqual(self.count(table), 0, table)


class OutcomeTest(RaceTestCase):
    def won(self, race: dict, opponents: list[dict] | None = None) -> bool | None:
        entry = self.create(self.prep(), races=[{"number": 1, **race}], opponents=opponents or [])
        return entry["races"][0]["won"]

    def test_outcome_is_read_never_guessed(self) -> None:
        cards = [{"card_id": 900101}, {"card_id": 900201}, {"card_id": 900101}]
        self.assertIsNone(self.won({}))
        self.assertIsNone(self.won({"team": [{**cards[0], "place": 4}]}))   # deux places non relevées
        self.assertIsNone(self.won({"winner_card_id": 900101}))              # la même uma peut être adverse
        self.assertFalse(self.won({"team": [{**c, "place": p} for c, p in zip(cards, (2, 5, 9), strict=True)]}))
        self.assertTrue(self.won({"team": [{**cards[0], "place": 1}]}))
        self.assertFalse(self.won({}, [sheet(race=1, place=1)]))
        self.assertTrue(self.won({"won": True}))

    def test_contradictions_are_refused(self) -> None:
        cases = [
            ({"won": False, "team": [{"card_id": 900101, "place": 1}]}, [], "won"),
            ({"won": True}, [sheet(race=1, place=1)], "won"),
            ({"team": [{"card_id": 900101, "place": 1}]}, [sheet(race=1, place=1)], "place 1"),
            ({"winner_card_id": 900101, "team": [{"card_id": 900201, "place": 1}]}, [], "gagnante"),
        ]
        for race, opponents, message in cases:
            with self.assertRaisesRegex(ToolError, message, msg=str(race)):
                self.won(race, opponents)
        self.assertEqual(self.count("race_entries"), 0)   # refus : rien n'est écrit


    def test_new_sheets_are_checked_against_stored_races(self) -> None:
        entry = self.create(self.prep(), races=[{"number": 1, "won": True}])
        with self.assertRaisesRegex(ToolError, "course 1, won"):
            self.tool("entry_update", {"id": entry["id"], "base_revision": 1, "changes": {
                "opponents": [sheet(race=1, place=1)]}})
        self.assertEqual(self.get(f"entry:{entry['id']}")["item"], entry)
        out = self.tool("entry_update", {"id": entry["id"], "base_revision": 1, "changes": {
            "races": [{"number": 1}], "opponents": [sheet(race=1, place=1)]}})
        self.assertFalse(out["entry"]["races"][0]["won"])


class ValidationTest(RaceTestCase):
    def test_unknown_game_objects_are_refused(self) -> None:
        prep_id = self.prep()
        cases = [
            ({"opponents": [{"card_id": 111}]}, "fiche 1.*Carte d'uma 111 inconnue"),
            ({"opponents": [sheet(scenario_id=99)]}, "Scénario 99 inconnu"),
            ({"opponents": [sheet(skills=[{"skill_id": 5}])]}, "Skill 5 inconnu"),
            ({"opponents": [sheet(unique={"skill_id": 290001})]}, "290001 n'est pas un unique"),
            ({"races": [{"number": 1, "winner_card_id": 111}]}, "course 1.*Carte d'uma 111 inconnue"),
            ({"races": [{"number": 1, "team": [{"veteran_id": 9999}]}]}, "Vétéran 9999 introuvable"),
        ]
        for changes, message in cases:
            with self.assertRaisesRegex(ToolError, message, msg=str(changes)):
                self.create(prep_id, **changes)

    def test_malformed_inputs(self) -> None:
        prep_id = self.prep()
        skills = [{"skill_id": s} for s in (290001, 290002, 290003, 290004)]
        cases = [
            ({"date": "hier"}, "AAAA-MM-JJ"),
            ({"date": "2026-13-01"}, "AAAA-MM-JJ"),
            ({"source": "rumeur"}, "capture, video, story"),
            ({"label": "x" * 201}, "200"),
            ({"note": "a\x00"}, "contrôle"),
            ({"races": [{"number": 1}, {"number": 1}]}, "deux fois"),
            ({"races": [{"number": 9}]}, "1 à 5"),
            ({"races": [{"number": 1, "time": "vite"}]}, "2:01.3"),
            ({"races": [{"number": 1, "won": "oui"}]}, "won"),
            ({"races": [{"number": 1, "team": [{"card_id": 900101}] * 4}]}, "3 coureuses au plus"),
            ({"races": [{"number": 1, "team": [{"place": 1}]}]}, "veteran_id ou card_id"),
            ({"races": [{"number": 1, "team": [{"veteran_id": 5001, "card_id": 900201}]}]}, "ne correspond pas"),
            ({"races": [{"number": 1, "team": [{"veteran_id": 5001}, {"veteran_id": 5001}]}]}, "deux fois"),
            ({"opponents": [{}]}, "card_id"),
            ({"opponents": [sheet(race=2)]}, "course 2"),
            ({"opponents": [sheet(role="soutien")]}, "ace, debuffer, unknown"),
            ({"opponents": [sheet(0)]}, "laisser null"),
            ({"opponents": [sheet(stats={"charm": 3})]}, "charm"),
            ({"opponents": [sheet(place=19)]}, "1 à 18"),
            ({"opponents": [sheet(rank="n'importe quoi")]}, "rank"),
            ({"opponents": [sheet(skills=skills)]}, "3 skills au plus"),
            ({"opponents": [sheet(skills=[skills[0], skills[0]])]}, "deux fois"),
            ({"opponents": [sheet(skills=[{"skill_id": 290001, "activation": "peut-être"}])]}, "seen"),
            ({"opponents": "beaucoup"}, "liste"),
        ]
        for changes, message in cases:
            with self.assertRaisesRegex(ToolError, message, msg=str(changes)):
                self.create(prep_id, **changes)
        with self.assertRaisesRegex(ToolError, "date"):
            self.tool("entry_create", {"preparation_id": prep_id, "source": "video"})
        self.assertEqual(self.count("race_entries"), 0)

    def test_player_identity_is_refused(self) -> None:
        prep_id = self.prep()
        for key in ("name", "player_name", "trainer", "viewer_id", "player_id", "friend_code", "nom_du_joueur"):
            cases = ({key: "x"}, {"opponents": [sheet(**{key: "x"})]}, {"races": [{"number": 1, key: "x"}]},
                     {"races": [{"number": 1, "team": [{"card_id": 900101, key: "x"}]}]})
            for changes in cases:
                with self.assertRaisesRegex(ToolError, "aucun nom ni identifiant de joueur", msg=str(changes)):
                    self.create(prep_id, **changes)
        for field in ("label", "note"):
            with self.assertRaisesRegex(ToolError, "identifiant de joueur"):
                self.create(prep_id, **{field: "contre 000000000001"})
        entry = self.create(prep_id, note="le 2026-12-01, 1200 800 900 640")
        with self.assertRaisesRegex(ToolError, "aucun nom ni identifiant de joueur"):
            self.tool("entry_update", {"id": entry["id"], "base_revision": 1, "changes": {
                "opponents": [sheet(player_name="x")]}})
        columns = {r["name"] for t in TABLES for r in self.conn().execute(f"PRAGMA table_info({t})")}
        self.assertFalse([c for c in columns if "player" in c or "name" in c or "viewer" in c])

    def test_grouped_player_numbers_are_refused(self) -> None:
        prep_id = self.prep()
        refused = ("123 456 789 012", "123,456,789,012", "123-456-789", "123.456.789", "123\u202f456\u202f789\u202f012",
                   "contre le joueur 2 123 456 789 012.", "id 123456789")
        accepted = ("2026-12-19 14000", "temps 2:01.3, score 14 000", "1200 800 900 640 600", "800 700 900 640 500",
                    "Guts 821 999 775", "821 / 999 / 775 / 640", "score 1 234 567", "19-12-2026")
        for field in ("label", "note"):
            for text in refused:
                with self.assertRaisesRegex(ToolError, "identifiant de joueur", msg=text):
                    self.create(prep_id, **{field: text})
            for text in accepted:
                self.assertEqual(self.create(prep_id, **{field: text})[field], text)

    def test_limits_are_announced(self) -> None:
        prep_id = self.prep()
        with self.assertRaisesRegex(ToolError, "5 courses au plus par entrée"):
            self.create(prep_id, races=[{"number": n} for n in range(1, 7)])
        with self.assertRaisesRegex(ToolError, "12 fiches au plus par entrée"):
            self.create(prep_id, opponents=[sheet()] * 13)
        self.assertEqual(model.ENTRIES_MAX, 40)
        with mock.patch.object(model, "ENTRIES_MAX", 1):
            self.create(prep_id)
            with self.assertRaisesRegex(ToolError, "1 entrées au plus par préparation"):
                self.create(prep_id)


class ReadTest(RaceTestCase):
    def test_list_is_paginated_latest_first(self) -> None:
        prep_id = self.prep()
        ids = [self.create(prep_id, date=f"2026-12-0{n}", label=f"manche {n}")["id"] for n in (2, 3, 1)]
        self.create(self.prep("Autre"))
        out = self.tool("entry_list", {"preparation_id": prep_id, "limit": 2})
        self.assertEqual([e["id"] for e in out["items"]], [ids[1], ids[0]])
        self.assertEqual((out["total"], out["offset"], out["next_offset"]), (3, 0, 2))
        rest = self.tool("entry_list", {"preparation_id": prep_id, "offset": 2, "limit": 2})
        self.assertEqual(([e["id"] for e in rest["items"]], rest["next_offset"]), ([ids[2]], None))

    def test_summary_mode_and_single_entry(self) -> None:
        prep_id = self.prep()
        entry = self.create(prep_id, **full_args())
        item = self.tool("entry_list", {"preparation_id": prep_id, "detail": False})["items"][0]
        self.assertNotIn("races", item)
        self.assertNotIn("opponents", item)
        self.assertNotIn("note", item)
        self.assertEqual((item["wins"], item["races_known"], item["opponents_total"]), (1, 2, 2))
        node = self.get(f"entry:{entry['id']}")
        self.assertEqual((node["node"], node["item"]), ("entry", entry))
        summary = self.get(prep_id)["entries"]
        self.assertEqual((summary["total"], summary["opponents_total"]), (1, 2))
        self.assertIn("entry_list", summary["more"])

    def test_worst_case_stays_bounded(self) -> None:
        prep_id = self.prep()
        opponents = [sheet(stats=dict.fromkeys(("speed", "stamina", "power", "guts", "wiz"), 1234), race=1,
                           style="pace", role="ace", scenario_id=1, rank="SS+", rank_score=99999,
                           unique={"skill_id": 190011, "activation": "not_seen"},
                           skills=[{"skill_id": s, "activation": "not_seen"} for s in (290001, 290002, 290003)])
                     for _ in range(12)]
        races = [{"number": n, "winner_card_id": 900101, "winner_style": "pace", "time": "2:01.35",
                  "team": [{"veteran_id": v} for v in (5001, 5002, 5003)]} for n in range(1, 6)]
        for _ in range(8):
            self.create(prep_id, note="é" * model.NOTE_MAX, races=races, opponents=opponents)
        out = self.tool("entry_list", {"preparation_id": prep_id, "limit": 40})
        self.assertLess(len(json.dumps(out, ensure_ascii=False)), 60_000)
        self.assertLess(len(out["items"]), 8)
        self.assertEqual(out["next_offset"], len(out["items"]))
        self.assertIn("next_offset", out["trimmed"])
        short = self.tool("entry_list", {"preparation_id": prep_id, "limit": 40, "detail": False})
        self.assertEqual((len(short["items"]), short["trimmed"]), (8, None))


class IsolationTest(RaceTestCase):
    def test_prep_remove_says_what_it_destroys(self) -> None:
        self.assertIn("relevés de course", toolkit.TOOLS["prep_remove"].description)

    def test_other_account_cannot_read_or_write(self) -> None:
        prep_id = self.prep()
        entry = self.create(prep_id, **full_args())
        attempts = [
            ("entry_create", {"preparation_id": prep_id, "date": "2026-12-01", "source": "video"}),
            ("entry_update", {"id": entry["id"], "base_revision": 1, "changes": {"note": "x"}}),
            ("entry_remove", {"id": entry["id"], "base_revision": 1}),
            ("entry_list", {"preparation_id": prep_id}),
            ("opponent_stats", {"preparation_id": prep_id}),
        ]
        for name, args in attempts:
            with self.assertRaisesRegex(NotFound, "introuvable", msg=name):
                self.tool(name, args, account_id=self.other_id)
        with self.assertRaisesRegex(NotFound, "introuvable"):
            self.get(f"entry:{entry['id']}", account_id=self.other_id)
        self.assertEqual(self.get(f"entry:{entry['id']}")["item"], entry)

    def test_every_table_carries_the_account(self) -> None:
        self.create(self.prep(), **full_args())
        other = self.prep(account_id=self.other_id)
        self.create(other, account_id=self.other_id, races=[{"number": 1, "team": [{"veteran_id": 6001}]}],
                    opponents=[sheet(700, skills=[{"skill_id": 290001}])])
        for table in TABLES:
            rows = self.conn().execute(f"SELECT account_id, COUNT(*) AS n FROM {table} GROUP BY account_id")
            self.assertEqual({r["account_id"] for r in rows}, {self.account_id, self.other_id}, table)
        with db.transaction(self.db_path) as conn:
            conn.execute("DELETE FROM users WHERE id = ?", (self.account_id,))
        for table in TABLES:
            rows = self.conn().execute(f"SELECT DISTINCT account_id FROM {table}").fetchall()
            self.assertEqual([r[0] for r in rows], [self.other_id], table)

    def test_cannot_use_a_veteran_of_another_account(self) -> None:
        with self.assertRaisesRegex(NotFound, "Vétéran 6001 introuvable"):
            self.create(self.prep(), races=[{"number": 1, "team": [{"veteran_id": 6001}]}])


class CapturedVeteranTest(RaceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.capture_id = self.tool("capture_create", capture_args())["item"]["id"]
        self.entry = self.create(self.prep(), races=[{"number": 1, "team": [{"veteran_id": self.capture_id}]}])

    def runner(self) -> tuple:
        item = self.get(f"entry:{self.entry['id']}")["item"]
        return item["races"][0]["team"][0]["veteran_id"], item["revision"]

    def test_confirmed_capture_hands_over_its_results(self) -> None:
        self.assertEqual(self.runner(), (self.capture_id, 1))
        with db.transaction(self.db_path) as conn:
            from paddock.roster import captures
            captures.merge(conn, self.account_id, self.capture_id, 5001, write=False)
            self.assertEqual(conn.execute("SELECT trained_chara_id FROM race_runners").fetchone()[0], self.capture_id)
            captures.merge(conn, self.account_id, self.capture_id, 5001)
        self.assertEqual(self.runner(), (5001, 2))

    def test_deleted_capture_leaves_the_uma(self) -> None:
        self.tool("capture_delete", {"id": self.capture_id, "base_revision": 1})
        self.assertEqual(self.runner(), (None, 2))
        item = self.get(f"entry:{self.entry['id']}")["item"]
        self.assertEqual(item["races"][0]["team"][0]["card_id"], self.entry["races"][0]["team"][0]["card_id"])

    def test_corrected_capture_corrects_its_races(self) -> None:
        prep_id = self.prep()
        won = self.create(prep_id, races=[{"number": 1, "winner_card_id": 900101, "team": [
            {"veteran_id": self.capture_id, "place": 1}]}])
        self.tool("capture_update", {"id": self.capture_id, "base_revision": 1, "rank_score": 12001})
        self.assertEqual(self.runner(), (self.capture_id, 1))    # carte inchangée : entrée intacte
        self.tool("capture_update", {"id": self.capture_id, "base_revision": 2, "card_id": 900201})
        item = self.get(f"entry:{won['id']}")["item"]
        race = item["races"][0]
        self.assertEqual((item["revision"], race["team"][0]["card_id"], race["winner_card_id"]), (2, 900201, 900201))
        again = self.tool("entry_update", {"id": won["id"], "base_revision": 2, "changes": {"races": item["races"]}})
        self.assertEqual(again["entry"]["races"], item["races"])

    def test_confirmed_capture_takes_the_real_card(self) -> None:
        with db.transaction(self.db_path) as conn:
            from paddock.roster import captures
            captures.merge(conn, self.account_id, self.capture_id, 5002)
        team = self.get(f"entry:{self.entry['id']}")["item"]["races"][0]["team"]
        self.assertEqual((team[0]["veteran_id"], team[0]["card_id"]), (5002, 900201))

    def test_import_keeps_real_veterans(self) -> None:
        entry = self.create(self.prep(), races=[{"number": 1, "team": [{"veteran_id": 5001}]}])
        self.import_roster(account_export([custom_veteran(5003)]))
        team = self.get(f"entry:{entry['id']}")["item"]["races"][0]["team"]
        self.assertEqual(team[0]["veteran_id"], 5001)


class WithoutReferenceTest(RaceTestCase):
    with_reference = False

    def test_ids_are_accepted_without_reference(self) -> None:
        entry = self.create(self.prep(), opponents=[{"card_id": 111, "unique": {"skill_id": 5}}])
        self.assertIsNone(entry["opponents"][0]["uma"])
        self.assertEqual(entry["opponents"][0]["unique"], {"skill_id": 5, "name": None, "activation": None})
