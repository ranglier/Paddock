"""Vétéranes saisies depuis une capture d'écran : saisie, lectures, rapprochement à l'import, fusion manuelle.

Référentiel et roster factices (tests/test_prep_support.py). Skills choisis dans des groupes distincts du mini
master.mdb (group_id = id // 10) : 190011 (unique), 290001, 990011.
"""

from __future__ import annotations

import json
from typing import Any
from unittest import mock

from paddock.brief import tools as brief_tools  # noqa: F401
from paddock.calc import tools as calc_tools  # noqa: F401
from paddock.core import db, toolkit
from paddock.core.toolkit import Conflict, NotFound, ToolContext, ToolError
from paddock.roster import captures, importer, parser
from paddock.roster import tools as roster_tools  # noqa: F401  (déclare les kinds et outils)
from tests.test_prep_support import PrepTestCase, account_export, custom_veteran

SKILLS = [190011, 290001, 990011]


def real(trained_id: int, card_id: int = 900101, **changes: Any) -> dict[str, Any]:
    """Vétéran d'export dont la signature est celle de capture_args() (sauf changements)."""
    changes.setdefault("skills", [(s, 3 if s == 190011 else 1) for s in SKILLS])
    return custom_veteran(trained_id, card_id=card_id, **changes)


def capture_args(**changes: Any) -> dict[str, Any]:
    """Saisie qui correspond exactement à real() : stats, aptitudes et skills de custom_veteran."""
    args = {
        "card_id": 900101, "rank_score": 12000, "captured_at": "2026-12-18",
        "stats": {"speed": 1100, "stamina": 800, "power": 900, "guts": 400, "wiz": 600},
        "aptitudes": {"turf": "A", "dirt": "G", "short": "G", "mile": "C", "middle": "A", "long": "D",
                      "front": "F", "pace": "C", "late": "A", "end": "E"},
        "skills": list(SKILLS),
    }
    args.update(changes)
    return args


def with_veterans(*extra: dict[str, Any]) -> dict[str, bytes]:
    """Export du compte de test (5001 à 5003) augmenté de vétérans."""
    base = [custom_veteran(5001, skills=[(290001, 1), (290002, 1)], factors=[(103, 0), (3301, 0)],
                           proper_running_style_senko=7),
            custom_veteran(5002, card_id=900201, skills=[(290003, 1)], factors=[(3301, 0)], speed=1250),
            custom_veteran(5003, skills=[(290001, 1)], factors=[(101, 0)], proper_distance_middle=8)]
    return account_export(base + list(extra))


class CaptureTestCase(PrepTestCase):
    def create(self, account_id: int | None = None, **changes: Any) -> dict[str, Any]:
        return self.tool("capture_create", capture_args(**changes), account_id)

    def apply_import(self, files: dict[str, bytes], account_id: int | None = None) -> dict[str, Any]:
        with db.transaction(self.db_path) as conn:
            return importer.apply(conn, account_id or self.account_id, parser.parse_files(files), "sync")

    def preview_import(self, files: dict[str, bytes]) -> dict[str, Any]:
        with db.transaction(self.db_path, write=False) as conn:
            return importer.preview(conn, self.account_id, parser.parse_files(files))

    def kind(self, name: str, method: str, *args: Any, account_id: int | None = None) -> Any:
        with db.transaction(self.db_path, write=False) as conn:
            return getattr(toolkit.KINDS[name], method)(ToolContext(conn, account_id or self.account_id), *args)

    def veteran_ids(self, filters: dict | None = None, account_id: int | None = None) -> list[int]:
        return [i["id"] for i in self.kind("veteran", "list", filters or {}, 0, 100, account_id=account_id)["items"]]

    def exists(self, trained_id: int, account_id: int | None = None) -> bool:
        return self.conn().execute("SELECT 1 FROM roster_veterans WHERE account_id = ? AND trained_chara_id = ?",
                                   (account_id or self.account_id, trained_id)).fetchone() is not None


class CreateTest(CaptureTestCase):
    def test_create_returns_provisional_with_negative_id(self) -> None:
        out = self.create()
        item = out["item"]
        self.assertLess(item["id"], 0)
        self.assertEqual(item["provenance"], "capture")
        self.assertEqual(item["capture"]["captured_at"], "2026-12-18")
        self.assertEqual(item["capture"]["state"], "pending")
        self.assertEqual(item["capture"]["revision"], 1)
        self.assertIn("factors", item["unknown"])
        self.assertIn("ancestors", item["unknown"])
        self.assertIn("deck", item["unknown"])
        self.assertIn("scenario_id", item["unknown"])
        row = self.conn().execute("SELECT source FROM roster_veterans WHERE trained_chara_id = ?",
                                  (item["id"],)).fetchone()
        self.assertEqual(row["source"], "capture")

    def test_ids_never_reused(self) -> None:
        first = self.create()["item"]
        self.tool("capture_delete", {"id": first["id"], "base_revision": 1})
        second = self.create()["item"]
        self.assertLess(second["id"], first["id"])

    def test_scenario_and_skill_levels_optional(self) -> None:
        out = self.create(scenario_id=1, skills=[{"skill_id": 190011, "level": 4}, 290001])["item"]
        self.assertEqual(out["scenario_id"], 1)
        self.assertNotIn("scenario_id", out["unknown"])
        levels = {s["skill_id"]: s["level"] for s in out["skills"]}
        self.assertEqual(levels, {190011: 4, 290001: None})

    def test_validation(self) -> None:
        bad = [
            {"card_id": 123},                                               # carte inconnue
            {"rank_score": 0}, {"rank_score": 10_000_000}, {"rank_score": "x"},
            {"stats": {"speed": 1100, "stamina": 800, "power": 900, "guts": 400}},   # stat manquante
            {"stats": {"speed": 5000, "stamina": 800, "power": 900, "guts": 400, "wiz": 600}},
            {"aptitudes": {**capture_args()["aptitudes"], "turf": "Z"}},
            {"aptitudes": {k: v for k, v in capture_args()["aptitudes"].items() if k != "end"}},
            {"skills": [999999]},                                           # skill inconnu
            {"skills": [290001, 290002]},                                   # même groupe de skill
            {"skills": [290001, 290001]},
            {"skills": "290001"},
            {"scenario_id": 77},
            {"captured_at": "18/12/2026"}, {"captured_at": "2999-01-01"},
            {"extra": 1},
        ]
        for changes in bad:
            with self.subTest(changes=changes), self.assertRaises(ToolError):
                self.create(**changes)
        self.assertEqual(self.count("roster_veteran_captures"), 0)

    def test_duplicate_of_imported_or_capture_refused(self) -> None:
        self.apply_import(with_veterans(real(5004)))
        with self.assertRaises(ToolError) as caught:
            self.create()
        self.assertIn("5004", str(caught.exception))
        other = self.create(rank_score=12001)["item"]
        with self.assertRaises(ToolError) as caught:
            self.create(rank_score=12001)
        self.assertIn(str(other["id"]), str(caught.exception))

    def test_cap_per_account(self) -> None:
        with mock.patch.object(captures, "MAX_CAPTURES", 2):
            self.create(rank_score=1)
            self.create(rank_score=2)
            with self.assertRaises(ToolError):
                self.create(rank_score=3)

    def test_reference_required(self) -> None:
        self.conn().execute("DELETE FROM ref_imports")
        with self.assertRaises(ToolError):
            self.create()


class EditTest(CaptureTestCase):
    def test_update_with_revision(self) -> None:
        item = self.create()["item"]
        out = self.tool("capture_update", {"id": item["id"], "base_revision": 1,
                                           "stats": {**capture_args()["stats"], "speed": 1101}})["item"]
        self.assertEqual(out["stats"]["speed"], 1101)
        self.assertEqual(out["capture"]["revision"], 2)
        with self.assertRaises(Conflict):
            self.tool("capture_update", {"id": item["id"], "base_revision": 1, "rank_score": 1})
        with self.assertRaises(ToolError):
            self.tool("capture_update", {"id": item["id"], "rank_score": 1})   # base_revision obligatoire

    def test_update_into_duplicate_refused(self) -> None:
        self.apply_import(with_veterans(real(5004)))
        item = self.create(rank_score=11000)["item"]
        with self.assertRaises(ToolError) as caught:
            self.tool("capture_update", {"id": item["id"], "base_revision": 1, "rank_score": 12000})
        self.assertIn("capture_confirm", str(caught.exception))

    def test_update_resets_state(self) -> None:
        item = self.create()["item"]
        self.apply_import(with_veterans())
        self.assertEqual(self.tool("capture_list", {})["items"][0]["state"], "unmatched")
        out = self.tool("capture_update", {"id": item["id"], "base_revision": 1, "rank_score": 12001})["item"]
        self.assertEqual(out["capture"]["state"], "pending")

    def test_delete_only_provisionals(self) -> None:
        item = self.create()["item"]
        for ident in (5001, "5001", -999):
            with self.subTest(ident=ident), self.assertRaises(NotFound):
                self.tool("capture_delete", {"id": ident, "base_revision": 1})
        self.assertTrue(self.exists(5001))
        with self.assertRaises(Conflict):
            self.tool("capture_delete", {"id": item["id"], "base_revision": 7})
        self.tool("annotate_veteran", {"id": item["id"], "note": "lue sur téléphone"})
        self.tool("capture_delete", {"id": item["id"], "base_revision": 1})
        self.assertFalse(self.exists(item["id"]))
        self.assertEqual(self.count("roster_veteran_captures"), 0)
        self.assertEqual(self.conn().execute("SELECT COUNT(*) FROM roster_veteran_notes WHERE trained_chara_id < 0")
                         .fetchone()[0], 0)

    def test_delete_refused_while_owned_parent_of_a_run(self) -> None:
        ids = self.build_tree()
        item = self.create()["item"]
        revision = self.conn().execute("SELECT revision FROM prep_runs WHERE id = ?", (ids["run"],)).fetchone()[0]
        self.tool("prep_update", {"node": "run", "id": ids["run"], "base_revision": revision,
                                  "changes": {"parents": {"owned": {"veteran_id": item["id"]}}}})
        with self.assertRaises(ToolError):
            self.tool("capture_delete", {"id": item["id"], "base_revision": 1})


class IsolationTest(CaptureTestCase):
    def test_other_account_cannot_see_or_touch(self) -> None:
        item = self.create()["item"]
        self.assertNotIn(item["id"], self.veteran_ids(account_id=self.other_id))
        self.assertEqual(self.tool("capture_list", {}, self.other_id)["total"], 0)
        for name, args in (("capture_update", {"id": item["id"], "base_revision": 1, "rank_score": 1}),
                           ("capture_delete", {"id": item["id"], "base_revision": 1}),
                           ("capture_confirm", {"id": item["id"], "veteran_id": 6001, "base_revision": 1}),
                           ("annotate_veteran", {"id": item["id"], "note": "x"})):
            with self.subTest(name=name), self.assertRaises(ToolError):
                self.tool(name, args, self.other_id)
        with self.assertRaises(ToolError):
            self.kind("veteran", "get", item["id"], account_id=self.other_id)
        # Même saisie dans l'autre compte : pas un doublon (chaque compte a son roster).
        self.create(account_id=self.other_id)
        # Un import de l'autre compte ne touche pas aux saisies de celui-ci.
        self.apply_import(account_export([real(6002)]), account_id=self.other_id)
        self.assertTrue(self.exists(item["id"]))


class ReadTest(CaptureTestCase):
    def test_list_get_search_with_provenance(self) -> None:
        item = self.create()["item"]
        self.assertEqual(self.veteran_ids(), [item["id"], 5001, 5002, 5003])
        self.assertEqual(self.veteran_ids({"provenance": "capture"}), [item["id"]])
        self.assertEqual(self.veteran_ids({"provenance": "import"}), [5001, 5002, 5003])
        self.assertEqual(self.veteran_ids({"status": "left"}), [])
        with self.assertRaises(ToolError):
            self.veteran_ids({"provenance": "autre"})
        listed = self.kind("veteran", "list", {"provenance": "capture"}, 0, 10)["items"][0]
        self.assertEqual(listed["provenance"], "capture")
        self.assertIsNone(listed["rank"])
        self.assertIsNone(listed["running_style"])
        self.assertEqual(listed["status"], "in_game")
        imported = self.kind("veteran", "get", 5001)
        self.assertEqual(imported["provenance"], "import")
        self.assertIsNone(imported.get("capture"))
        full = self.kind("veteran", "get", item["id"])
        for key in ("factors", "ancestors", "deck", "win_saddles", "fans", "wins", "chara_grade"):
            self.assertIsNone(full[key], key)
        self.assertEqual(full["name"], "[Dawn Test] Alpha Runner")
        hits = self.kind("veteran", "search", "Alpha", 10)
        self.assertIn(item["id"], [h["id"] for h in hits])
        label = next(h for h in hits if h["id"] == item["id"])["label"]
        self.assertIn("capture", label)

    def test_filters_apply_to_provisionals(self) -> None:
        item = self.create()["item"]
        self.assertIn(item["id"], self.veteran_ids({"skill_id": 290001}))
        self.assertIn(item["id"], self.veteran_ids({"distance": "middle", "distance_min": "A"}))
        self.assertNotIn(item["id"], self.veteran_ids({"factor_id": 101}))
        self.tool("annotate_veteran", {"id": item["id"], "tags": ["candidate"]})
        self.assertEqual(self.veteran_ids({"tag": "candidate"}), [item["id"]])

    def test_roster_status_and_overview(self) -> None:
        self.create()
        status = self.tool("roster_status", {})
        self.assertEqual(status["veterans"]["in_game"], 3)
        self.assertEqual(status["captures"]["count"], 1)
        self.assertEqual(status["captures"]["pending"], 1)
        with db.transaction(self.db_path, write=False) as conn:
            block = toolkit.OVERVIEW["veteran_captures"](ToolContext(conn, self.account_id))
        self.assertEqual(block["count"], 1)


class MatchTest(CaptureTestCase):
    def test_exact_match_replaces_and_inherits(self) -> None:
        ids = self.build_tree()
        item = self.create()["item"]
        cap = item["id"]
        self.tool("annotate_veteran", {"id": cap, "tags": ["keep_parent"], "note": "belle run"})
        self.tool("prep_attach_veteran", {"run_id": ids["run"], "veteran_id": cap, "label": "reserve",
                                          "note": "lue en capture"})
        revision = self.conn().execute("SELECT revision FROM prep_runs WHERE id = ?", (ids["run"],)).fetchone()[0]
        self.tool("prep_update", {"node": "run", "id": ids["run"], "base_revision": revision,
                                  "changes": {"parents": {"owned": {"veteran_id": cap}}}})
        order_before = [a["veteran_id"] for a in self.tool("run_compare", {"run_id": ids["run"]})
                        ["veterans"]["items"]]

        preview = self.preview_import(with_veterans(real(5004)))
        self.assertEqual([r["id"] for r in preview["captures"]["replaced"]], [cap])
        self.assertEqual(preview["captures"]["replaced"][0]["veteran_id"], 5004)
        self.assertTrue(self.exists(cap))                         # l'aperçu n'écrit rien

        summary = self.apply_import(with_veterans(real(5004)))
        block = summary["captures"]
        self.assertEqual(block["replaced"][0]["veteran_id"], 5004)
        self.assertEqual(block["replaced"][0]["inherited"]["annotation"], True)
        self.assertEqual(block["replaced"][0]["inherited"]["attachments"], [ids["run"]])
        self.assertEqual(block["replaced"][0]["inherited"]["owned_parent_of_runs"], [ids["run"]])
        self.assertEqual(block["unmatched"], [])
        self.assertIn("1 vétérane saisie par capture remplacée", block["message"])
        self.assertFalse(self.exists(cap))
        self.assertEqual(self.count("roster_veteran_captures"), 0)
        vet = self.kind("veteran", "get", 5004)
        self.assertEqual(vet["annotation"]["tags"], ["keep_parent"])
        self.assertEqual(vet["annotation"]["note"], "belle run")
        compared = self.tool("run_compare", {"run_id": ids["run"]})["veterans"]["items"]
        self.assertEqual([a["veteran_id"] for a in compared], [5004 if v == cap else v for v in order_before])
        link = next(a for a in compared if a["veteran_id"] == 5004)
        self.assertEqual((link["label"], link["note"]), ("reserve", "lue en capture"))
        run = self.conn().execute("SELECT parents_json FROM prep_runs WHERE id = ?", (ids["run"],)).fetchone()[0]
        self.assertEqual(json.loads(run)["owned"]["veteran_id"], 5004)
        stored = json.loads(self.conn().execute("SELECT summary FROM roster_imports ORDER BY id DESC").fetchone()[0])
        self.assertEqual(stored["captures"]["replaced"][0]["veteran_id"], 5004)

    def test_existing_annotation_and_attachment_of_real_are_kept(self) -> None:
        ids = self.build_tree()
        self.apply_import(with_veterans(real(5004)))
        self.tool("annotate_veteran", {"id": 5004, "note": "déjà annotée"})
        self.tool("prep_attach_veteran", {"run_id": ids["run"], "veteran_id": 5004, "note": "vraie"})
        # La vraie est déjà là : la saisie identique serait refusée ; on la saisit avec un écart puis on confirme.
        cap = self.create(rank_score=11999)["item"]["id"]
        self.tool("annotate_veteran", {"id": cap, "note": "provisoire"})
        self.tool("prep_attach_veteran", {"run_id": ids["run"], "veteran_id": cap, "note": "capture"})
        self.tool("prep_attach_veteran", {"run_id": ids["parent_run"], "veteran_id": cap, "note": "autre run"})
        out = self.tool("capture_confirm", {"id": cap, "veteran_id": 5004, "base_revision": 1})
        self.assertEqual(out["inherited"]["annotation"], False)
        self.assertEqual(out["inherited"]["attachments"], [ids["parent_run"]])
        self.assertTrue(any("annotation" in w for w in out["kept_existing"]))
        self.assertTrue(any(str(ids["run"]) in w for w in out["kept_existing"]))
        self.assertEqual(out["differences"]["rank_score"], {"capture": 11999, "veteran": 12000, "gap": 1})
        self.assertEqual(self.kind("veteran", "get", 5004)["annotation"]["note"], "déjà annotée")
        notes = {a["veteran_id"]: a["note"] for a in self.tool("run_compare", {"run_id": ids["run"]})
                 ["veterans"]["items"]}
        self.assertEqual(notes[5004], "vraie")
        self.assertNotIn(cap, notes)
        self.assertFalse(self.exists(cap))

    def test_no_match_keeps_provisional_with_candidates(self) -> None:
        cap = self.create(stats={**capture_args()["stats"], "speed": 1101})["item"]["id"]
        summary = self.apply_import(with_veterans(real(5004)))
        self.assertEqual([u["id"] for u in summary["captures"]["unmatched"]], [cap])
        self.assertIn("1 non retrouvée", summary["captures"]["message"])
        self.assertTrue(self.exists(cap))
        listed = self.tool("capture_list", {})["items"][0]
        self.assertEqual(listed["state"], "unmatched")
        self.assertEqual(listed["checked_at"], summary["imported_at"])
        self.assertIn(summary["imported_at"][:10], listed["state_text"])
        first = listed["candidates"][0]
        self.assertEqual(first["veteran_id"], 5004)
        self.assertEqual(first["differences"]["stats"], {"speed": {"capture": 1101, "veteran": 1100, "gap": -1}})
        self.assertEqual(first["differing_fields"], 1)
        self.assertEqual({c["veteran_id"] for c in listed["candidates"]}, {5001, 5003, 5004})
        self.assertEqual(self.tool("capture_list", {"state": "pending"})["total"], 0)
        # Confirmation manuelle
        self.tool("capture_confirm", {"id": cap, "veteran_id": 5004, "base_revision": 1})
        self.assertFalse(self.exists(cap))
        self.assertEqual(self.tool("capture_list", {})["total"], 0)

    def test_several_matches_no_automatic_merge(self) -> None:
        cap = self.create()["item"]["id"]
        summary = self.apply_import(with_veterans(real(5004), real(5005)))
        block = summary["captures"]
        self.assertEqual(block["replaced"], [])
        self.assertEqual(block["ambiguous"][0]["matches"], [5004, 5005])
        self.assertTrue(self.exists(cap))
        listed = self.tool("capture_list", {})["items"][0]
        self.assertEqual(listed["state"], "ambiguous")
        self.assertEqual(listed["matches"], [5004, 5005])
        self.tool("capture_confirm", {"id": cap, "veteran_id": 5005, "base_revision": 1})
        self.assertFalse(self.exists(cap))

    def test_two_captures_on_same_real_are_ambiguous(self) -> None:
        a = self.create()["item"]["id"]
        b = self.create(rank_score=12001)["item"]["id"]
        # Doublon exact refusé à la saisie : le cas est fabriqué en base.
        with db.transaction(self.db_path) as conn:
            conn.execute("UPDATE roster_veterans SET rank_score = 12000 WHERE trained_chara_id = ?", (b,))
        summary = self.apply_import(with_veterans(real(5004)))
        self.assertEqual(summary["captures"]["replaced"], [])
        self.assertEqual(sorted(x["id"] for x in summary["captures"]["ambiguous"]), sorted([a, b]))
        self.assertTrue(self.exists(a) and self.exists(b))

    def test_confirm_checks(self) -> None:
        cap = self.create()["item"]["id"]
        other_cap = self.create(rank_score=1)["item"]["id"]
        for target, error in ((5002, ToolError),          # autre carte
                              (other_cap, ToolError),     # une provisoire n'est pas une cible
                              (6001, NotFound),           # vétéran d'un autre compte
                              (424242, NotFound)):
            with self.subTest(target=target), self.assertRaises(error):
                self.tool("capture_confirm", {"id": cap, "veteran_id": target, "base_revision": 1})
        with self.assertRaises(Conflict):
            self.tool("capture_confirm", {"id": cap, "veteran_id": 5001, "base_revision": 5})
        with self.assertRaises(NotFound):
            self.tool("capture_confirm", {"id": 5001, "veteran_id": 5003, "base_revision": 1})

    def test_partial_import_without_trained_file_does_not_touch_captures(self) -> None:
        cap = self.create()["item"]["id"]
        files = with_veterans()
        del files["trained_chara_data.json"]
        summary = self.apply_import(files)
        self.assertNotIn("captures", summary)
        self.assertEqual(self.tool("capture_list", {})["items"][0]["state"], "pending")
        self.assertTrue(self.exists(cap))

    def test_imported_veterans_never_marked_left_because_of_captures(self) -> None:
        cap = self.create()["item"]["id"]
        summary = self.apply_import(with_veterans())
        self.assertEqual(summary["veterans"]["left"], [])
        self.assertIsNone(self.conn().execute("SELECT left_at FROM roster_veterans WHERE trained_chara_id = ?",
                                              (cap,)).fetchone()[0])

    def test_failed_import_merges_nothing(self) -> None:
        ids = self.build_tree()
        cap = self.create()["item"]["id"]
        self.tool("prep_attach_veteran", {"run_id": ids["run"], "veteran_id": cap})
        original = captures.apply_plan

        def broken(*args: Any, **kwargs: Any) -> Any:
            original(*args, **kwargs)
            raise RuntimeError("panne au milieu de l'import")
        with mock.patch.object(captures, "apply_plan", broken), self.assertRaises(RuntimeError):
            self.apply_import(with_veterans(real(5004)))
        self.assertTrue(self.exists(cap))
        self.assertFalse(self.exists(5004))
        self.assertEqual(self.conn().execute("SELECT COUNT(*) FROM prep_run_veterans WHERE trained_chara_id = ?",
                                             (cap,)).fetchone()[0], 1)


class NoCaptureRegressionTest(CaptureTestCase):
    def test_import_without_captures_is_unchanged(self) -> None:
        files = with_veterans(real(5004))
        preview = self.preview_import(files)
        summary = self.apply_import(files)
        self.assertNotIn("captures", preview)
        self.assertNotIn("captures", summary)
        self.assertEqual(summary["veterans"]["new"], [5004])
        self.assertEqual(summary["changes"], 1 + 0)
        again = self.apply_import(files)
        self.assertEqual(again["changes"], 0)
        self.assertNotIn("captures", again)
        status = self.tool("roster_status", {})
        self.assertEqual(status["captures"]["count"], 0)


class PrepOnCaptureTest(CaptureTestCase):
    def test_compare_and_keep_rule_with_unknown_factors(self) -> None:
        ids = self.build_tree()
        cap = self.create(aptitudes={**capture_args()["aptitudes"], "middle": "S"},
                          skills=[190011, 290001])["item"]["id"]
        self.tool("prep_attach_veteran", {"run_id": ids["run"], "veteran_id": cap})
        out = self.tool("run_compare", {"run_id": ids["run"]})
        item = next(i for i in out["veterans"]["items"] if i["veteran_id"] == cap)
        self.assertEqual(item["veteran"]["provenance"], "capture")
        self.assertEqual(item["veteran"]["capture"]["captured_at"], "2026-12-18")
        results = {r["type"]: r["result"] for r in item["rule"]}
        self.assertEqual(results["aptitude_min"], "met")
        self.assertEqual(results["stat_min"], "met")
        self.assertEqual(results["skills_all"], "met")
        self.assertEqual(results["factor_min"], "unknown")       # étincelles inconnues : jamais « non remplie »
        self.assertEqual(results["skills_count"], "not_met")   # un fait connu reste un fait
        self.assertEqual(item["stats"]["speed"]["gap"], 1100 - 1200)

    def test_higher_level_skill_covers_on_capture(self) -> None:
        with db.transaction(self.db_path) as conn:
            conn.execute("UPDATE ref_skills SET group_id = 777, grade_value = 100 WHERE id = 290004")
            conn.execute("UPDATE ref_skills SET group_id = 777, grade_value = 200 WHERE id = 290005")
        ids = self.build_tree()
        revision = self.conn().execute("SELECT revision FROM prep_runs WHERE id = ?", (ids["run"],)).fetchone()[0]
        self.tool("prep_update", {"node": "run", "id": ids["run"], "base_revision": revision, "changes": {
            "keep_rule": [{"type": "skills_all", "skill_ids": [290004]}]}})
        cap = self.create(skills=[190011, 290005])["item"]["id"]
        self.tool("prep_attach_veteran", {"run_id": ids["run"], "veteran_id": cap})
        item = next(i for i in self.tool("run_compare", {"run_id": ids["run"]})["veterans"]["items"]
                    if i["veteran_id"] == cap)
        self.assertEqual(item["rule"][0]["result"], "met")
        self.assertEqual(item["rule"][0]["observed"]["held_as"], {"290004": 290005})

    def test_cm_brief_marks_provisional(self) -> None:
        cap = self.create()["item"]["id"]
        out = self.tool("cm_brief", {"target": {"surface": "turf", "distance": 2000}, "sections": ["veterans"]})
        item = next(i for i in out["veterans"]["items"] if i["id"] == cap)
        self.assertEqual(item["provenance"], "capture")
        self.assertEqual(item["capture"]["captured_at"], "2026-12-18")
        self.assertIsNone(item["sparks"])
        self.assertIsNone(item["lineage"])

    def test_affinity_refuses_unknown_lineage(self) -> None:
        cap = self.create()["item"]["id"]
        with self.assertRaises(ToolError) as caught:
            self.tool("calc", {"name": "affinity", "args": {"trainee_card_id": 900101, "parent1_id": cap,
                                                            "parent2_id": 5002}})
        self.assertIn("capture", str(caught.exception))
