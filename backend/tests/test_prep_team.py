"""Bloc « team » de la lecture d'une préparation : l'équipe déduite des rattachements « candidate », sans saisie."""

from __future__ import annotations

import json
from typing import Any

from paddock.core import db
from paddock.prep import model
from tests.test_prep_support import PrepTestCase, account_export, custom_veteran


class TeamTest(PrepTestCase):
    def setUp(self) -> None:
        super().setUp()
        with db.transaction(self.db_path) as conn:
            import_id = conn.execute("SELECT MAX(id) FROM ref_imports").fetchone()[0]
            conn.execute("INSERT INTO ref_uma_cards (id, chara_id, name, title, import_id, updated_at) "
                         "VALUES (900301, 9003, '[Mist Test] Gamma Star', '[Mist Test]', ?, "
                         "'2026-01-01T00:00:00Z')", (import_id,))
        crowd = [custom_veteran(5010 + n, card_id=900201) for n in range(7)]
        self.import_roster(account_export([
            custom_veteran(5001, skills=[(290001, 1), (290002, 1)], proper_running_style_senko=7),
            custom_veteran(5002, card_id=900201, skills=[(290003, 1)], speed=1250),
            custom_veteran(5003, skills=[(290001, 1)], proper_distance_middle=8),
            custom_veteran(5004, card_id=900301, skills=[(290002, 1)]),
            *crowd,
        ]))
        prep = self.tool("prep_create", {"title": "CM équipe", "target": {"surface": "turf", "distance": 2000}})
        self.prep_id = prep["preparation"]["id"]

    def candidate(self, card_id: int, role: str = "", style: str | None = None) -> int:
        fields: dict[str, Any] = {"card_id": card_id, "role": role}
        if style:
            fields["style"] = style
        return self.tool("prep_add", {"node": "candidate", "parent_id": self.prep_id, "fields": fields})["item"]["id"]

    def add_run(self, candidate_id: int, kind: str = "build", **fields: Any) -> int:
        return self.tool("prep_add", {"node": "run", "parent_id": candidate_id,
                                      "fields": {"kind": kind, **fields}})["item"]["id"]

    def attach(self, run_id: int, veteran_id: int, label: str = "candidate", note: str = "") -> None:
        self.tool("prep_attach_veteran", {"run_id": run_id, "veteran_id": veteran_id, "label": label, "note": note})

    def set_updated(self, run_id: int, veteran_id: int, when: str) -> None:
        with db.transaction(self.db_path) as conn:
            conn.execute("UPDATE prep_run_veterans SET updated_at = ? WHERE run_id = ? AND trained_chara_id = ?",
                         (when, run_id, veteran_id))

    def team(self, account_id: int | None = None) -> dict[str, Any]:
        return self.get(self.prep_id, account_id)["team"]

    def three(self) -> list[int]:
        a = self.candidate(900101, "as", "pace")
        b = self.candidate(900201, "debuffer", "front")
        c = self.candidate(900301, "", "late")
        return [a, b, c]

    def test_three_candidates_each_with_a_retained_veteran(self) -> None:
        a, b, c = self.three()
        run_a = self.add_run(a, keep_rule=[{"type": "skills_all", "skill_ids": [290001, 290003]},
                                       {"type": "stat_min", "stat": "speed", "min": 1000}])
        self.attach(run_a, 5003, "reserve")
        self.attach(run_a, 5001, note="la bonne")
        run_b = self.add_run(b)
        self.attach(run_b, 5002)
        self.attach(self.add_run(c), 5004)
        team = self.team()
        self.assertEqual([m["candidate"]["id"] for m in team["members"]], [a, b, c])
        self.assertEqual([m["veteran"]["id"] for m in team["members"]], [5001, 5002, 5004])
        self.assertEqual(team["empty_slots"], 0)
        self.assertEqual(team["extra"], [])
        self.assertEqual(team["duplicates"], [])
        first = team["members"][0]
        self.assertEqual(first["candidate"]["role"], "as")
        self.assertEqual(first["candidate"]["style"], "pace")
        self.assertEqual(first["candidate"]["card_id"], 900101)
        self.assertEqual(first["candidate"]["name"], "[Dawn Test] Alpha Runner")
        self.assertFalse(first["ambiguous"])
        self.assertEqual(first["others"], [])
        vet = first["veteran"]
        self.assertEqual(vet["note"], "la bonne")
        self.assertEqual(vet["run"]["id"], run_a)
        self.assertEqual(vet["provenance"], "import")
        self.assertEqual(vet["rank_score"], 12000)
        self.assertEqual(vet["stats"]["speed"], 1100)
        self.assertEqual(vet["chara_id"], 9001)
        self.assertEqual(vet["aptitudes"], {"turf": "A", "medium": "A", "pace": "A"})
        self.assertEqual(vet["keep_skills"], [
            {"skill_id": 290001, "name": "Front Push", "present": True},
            {"skill_id": 290003, "name": self.get_skill_name(290003), "present": False}])
        self.assertEqual(team["target"], {"surface": "turf", "distance_category": "medium"})

    def get_skill_name(self, skill_id: int) -> str | None:
        with db.transaction(self.db_path, write=False) as conn:
            row = conn.execute("SELECT name FROM ref_skills WHERE id = ?", (skill_id,)).fetchone()
        return row[0] if row else None

    def test_candidate_without_retained_veteran(self) -> None:
        a = self.candidate(900101, "as")
        run_a = self.add_run(a)
        self.attach(run_a, 5001, "reserve")
        self.attach(run_a, 5003, "discarded")
        team = self.team()
        self.assertIsNone(team["members"][0]["veteran"])
        self.assertFalse(team["members"][0]["ambiguous"])
        self.assertEqual(team["empty_slots"], 2)

    def test_parent_runs_are_not_part_of_the_team(self) -> None:
        a = self.candidate(900101, "as")
        self.attach(self.add_run(a, kind="parent", card_id=900201), 5002)
        self.assertIsNone(self.team()["members"][0]["veteran"])

    def test_two_retained_takes_most_recent_and_flags(self) -> None:
        a = self.candidate(900101, "as")
        run_1, run_2 = self.add_run(a), self.add_run(a)
        self.attach(run_1, 5003)
        self.attach(run_2, 5001)
        self.set_updated(run_1, 5003, "2026-12-10T10:00:00Z")
        self.set_updated(run_2, 5001, "2026-12-01T10:00:00Z")
        member = self.team()["members"][0]
        self.assertEqual(member["veteran"]["id"], 5003)
        self.assertTrue(member["ambiguous"])
        self.assertEqual(member["others"], [{"veteran_id": 5001, "run_id": run_2,
                                             "updated_at": "2026-12-01T10:00:00Z"}])

    def test_same_veteran_in_two_runs_is_not_ambiguous(self) -> None:
        a = self.candidate(900101, "as")
        self.attach(self.add_run(a), 5001)
        self.attach(self.add_run(a), 5001)
        member = self.team()["members"][0]
        self.assertEqual(member["veteran"]["id"], 5001)
        self.assertFalse(member["ambiguous"])

    def test_duplicate_character(self) -> None:
        a = self.candidate(900101, "as")
        b = self.candidate(900201, "debuffer")
        c = self.candidate(900101, "")
        self.attach(self.add_run(a), 5001)
        self.attach(self.add_run(b), 5002)
        self.attach(self.add_run(c), 5003)
        team = self.team()
        self.assertEqual(len(team["duplicates"]), 1)
        dup = team["duplicates"][0]
        self.assertEqual(dup["chara_id"], 9001)
        self.assertEqual(dup["veteran_ids"], [5001, 5003])
        self.assertEqual(dup["candidate_ids"], [a, c])
        self.assertEqual(dup["name"], "Alpha Runner")

    def test_more_than_three_candidates(self) -> None:
        ids = self.three()
        d = self.candidate(900101, "réserve")
        self.tool("prep_update", {"node": "candidate", "id": ids[2], "base_revision": 1, "changes": {"position": 9}})
        team = self.team()
        self.assertEqual([m["candidate"]["id"] for m in team["members"]], [ids[0], ids[1], d])
        self.assertEqual([m["candidate"]["id"] for m in team["extra"]], [ids[2]])
        self.assertEqual(team["empty_slots"], 0)
        self.assertEqual(team["size"], 3)

    def test_empty_preparation(self) -> None:
        team = self.team()
        self.assertEqual((team["members"], team["extra"], team["empty_slots"]), ([], [], 3))

    def test_accounts_are_isolated(self) -> None:
        a = self.candidate(900101, "as")
        self.attach(self.add_run(a), 5001)
        other = self.tool("prep_create", {"title": "autre"}, account_id=self.other_id)["preparation"]["id"]
        cand = self.tool("prep_add", {"node": "candidate", "parent_id": other, "fields": {"card_id": 900101}},
                         account_id=self.other_id)["item"]["id"]
        run = self.tool("prep_add", {"node": "run", "parent_id": cand, "fields": {"kind": "build"}},
                        account_id=self.other_id)["item"]["id"]
        self.tool("prep_attach_veteran", {"run_id": run, "veteran_id": 6001}, account_id=self.other_id)
        mine = self.team()
        theirs = self.get(other, self.other_id)["team"]
        self.assertEqual(mine["members"][0]["veteran"]["id"], 5001)
        self.assertEqual(theirs["members"][0]["veteran"]["id"], 6001)
        self.assertNotIn("6001", json.dumps(mine))
        # Run forgée en base au nom d'un autre compte sous ma candidate : ignorée.
        with db.transaction(self.db_path) as conn:
            conn.execute("UPDATE prep_runs SET account_id = ? WHERE candidate_id = ?", (self.other_id, a))
        self.assertIsNone(self.team()["members"][0]["veteran"])

    def test_run_with_more_attached_than_get_shows(self) -> None:
        a = self.candidate(900201, "debuffer")
        run_a = self.add_run(a)
        for n in range(6):
            self.attach(run_a, 5010 + n, "reserve")
        self.attach(run_a, 5016, note="septième")
        got = self.get(self.prep_id)
        run = got["candidates"][0]["runs"][0]
        self.assertEqual(len(run["veterans"]), model.ATTACHED_PREVIEW)
        self.assertNotIn(5016, [v["veteran_id"] for v in run["veterans"]])
        self.assertEqual(got["team"]["members"][0]["veteran"]["id"], 5016)
        self.assertEqual(got["team"]["members"][0]["veteran"]["note"], "septième")

    def test_without_style_or_target_keeps_known_aptitudes(self) -> None:
        self.tool("prep_update", {"node": "preparation", "id": self.prep_id, "base_revision": 1,
                                  "changes": {"target": {"surface": None, "distance": None}}})
        a = self.candidate(900101, "as")
        self.attach(self.add_run(a), 5001)
        team = self.team()
        self.assertEqual(team["target"], {"surface": None, "distance_category": None})
        self.assertEqual(team["members"][0]["veteran"]["aptitudes"], {})

    def test_team_block_is_bounded(self) -> None:
        veterans = [5001, 5002, 5003, 5004, *range(5010, 5017)]
        rule = [{"type": "skills_all", "skill_ids": [290001, 290002, 290003]}]
        for _ in range(model.CANDIDATES_MAX):
            run_id = self.add_run(self.candidate(900101, "rôle " * 30, "pace"), keep_rule=rule)
            for vet in veterans:
                self.attach(run_id, vet, note="n" * 2000)
        team = self.team()
        self.assertEqual(len(team["members"]) + len(team["extra"]), model.CANDIDATES_MAX)
        member = team["members"][0]
        self.assertEqual((len(member["others"]), member["others_total"]), (10, len(veterans) - 1))
        self.assertNotIn("note", team["extra"][0]["veteran"])
        self.assertEqual((team["extra"][0]["others"], team["extra"][0]["others_total"]), ([], len(veterans) - 1))
        self.assertEqual(team["members"][0]["veteran"]["keep_skills_total"], 3)
        self.assertLess(len(json.dumps(team, ensure_ascii=False)), 16_000)
        got = self.get(self.prep_id)
        self.assertLess(len(json.dumps(got, ensure_ascii=False)), 80_000)
