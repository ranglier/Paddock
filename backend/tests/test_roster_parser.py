"""Lecture et validation des trois fichiers d'umadump."""

from __future__ import annotations

import json
import unittest

from paddock.roster import parser
from tests.test_roster_support import (LENDER_A, LENDER_B, SELF_VIEWER_ID, base_export, export, modified, support,
                                       uma, veteran)


class ParseExportTest(unittest.TestCase):
    def test_parses_three_families(self) -> None:
        parsed = parser.parse_files(base_export())
        self.assertEqual(len(parsed.umas), 3)
        self.assertEqual(len(parsed.supports), 3)
        self.assertEqual(len(parsed.veterans), 3)
        self.assertEqual(set(parsed.hashes), {"card_data.json", "support_card_data.json", "trained_chara_data.json"})
        first = parsed.umas[0]
        self.assertEqual((first.card_id, first.rarity, first.talent_level), (900101, 3, 2))
        self.assertEqual(first.obtained_at, "2026-01-02T10:00:00")
        card = parsed.supports[0]
        self.assertEqual((card.support_card_id, card.limit_break_count, card.level, card.max_level),
                         (30001, 4, 50, 40))

    def test_veteran_details(self) -> None:
        vet = parser.parse_files(base_export()).veterans[0]
        self.assertEqual(vet.trained_chara_id, 5001)
        self.assertEqual(vet.aptitudes["middle"], 7)
        self.assertEqual(vet.aptitudes["late"], 7)
        self.assertEqual(vet.aptitudes["turf"], 7)
        self.assertEqual([(s.skill_id, s.level) for s in vet.skills], [(10001, 1), (10002, 1)])
        self.assertEqual([(f.factor_id, f.level) for f in vet.factors], [(101, 0), (2013, 0)])
        self.assertEqual([a.position_id for a in vet.ancestors], [10, 20, 11, 12, 21, 22])
        self.assertEqual(len(vet.deck), 6)
        self.assertEqual(vet.saddles, [1, 3, 5])

    def test_self_viewer_id_is_dropped_and_lenders_kept(self) -> None:
        parsed = parser.parse_files(base_export())
        lenders = {a.position_id: a.lender_viewer_id for a in parsed.veterans[0].ancestors}
        self.assertEqual(lenders, {10: None, 20: LENDER_A, 11: LENDER_B, 12: None, 21: None, 22: LENDER_A})
        self.assertNotIn(str(SELF_VIEWER_ID), repr(parsed))

    def test_partial_export(self) -> None:
        parsed = parser.parse_files(export(supports=[support(30001)]))
        self.assertIsNone(parsed.umas)
        self.assertIsNone(parsed.veterans)
        self.assertEqual(len(parsed.supports), 1)

    def test_unknown_keys_are_tolerated(self) -> None:
        files = modified(base_export(), "trained_chara_data.json", lambda d: d[0].update({"new_key": [1, 2]}))
        files = modified(files, "card_data.json", lambda d: d[0].update({"other": {"x": 1}}))
        self.assertEqual(len(parser.parse_files(files).veterans), 3)

    def test_unknown_file_name_is_refused(self) -> None:
        with self.assertRaisesRegex(parser.ParseError, "inconnu"):
            parser.parse_files({"autre.json": b"[]"})

    def test_no_file(self) -> None:
        with self.assertRaisesRegex(parser.ParseError, "Aucun fichier"):
            parser.parse_files({})


class MalformedTest(unittest.TestCase):
    def assert_error(self, files: dict[str, bytes], *fragments: str) -> str:
        with self.assertRaises(parser.ParseError) as caught:
            parser.parse_files(files)
        message = str(caught.exception)
        for fragment in fragments:
            self.assertIn(fragment, message)
        self.assertNotIn(str(SELF_VIEWER_ID), message)
        return message

    def test_not_json(self) -> None:
        self.assert_error({"card_data.json": b"{pas du json"}, "card_data.json", "JSON")

    def test_not_a_list(self) -> None:
        self.assert_error({"card_data.json": b'{"card_id": 1}'}, "card_data.json", "liste")

    def test_item_not_an_object(self) -> None:
        self.assert_error({"card_data.json": b"[1]"}, "card_data.json", "élément 1")

    def test_missing_key(self) -> None:
        bad = uma(900101)
        del bad["rarity"]
        self.assert_error(export(umas=[uma(900102), bad]), "élément 2", "rarity")

    def test_wrong_type(self) -> None:
        bad = veteran(5001)
        bad["speed"] = "1100"
        self.assert_error(export(veterans=[bad]), "trained_chara_data.json", "speed", "entier")

    def test_boolean_is_not_an_integer(self) -> None:
        bad = support(30001)
        bad["limit_break_count"] = True
        self.assert_error(export(supports=[bad]), "limit_break_count")

    def test_aptitude_out_of_range(self) -> None:
        self.assert_error(export(veterans=[veteran(5001, middle=9)]), "proper_distance_middle", "1 à 8")

    def test_unknown_ancestor_position(self) -> None:
        bad = veteran(5001)
        bad["succession_chara_array"][0]["position_id"] = 13
        self.assert_error(export(veterans=[bad]), "position_id")

    def test_duplicate_identifier(self) -> None:
        self.assert_error(export(veterans=[veteran(5001), veteran(5001)]), "5001", "double")

    def test_viewer_id_value_never_in_messages(self) -> None:
        bad = veteran(5001)
        bad["viewer_id"] = "x"
        self.assert_error(export(veterans=[bad]), "viewer_id")

    def test_bad_date(self) -> None:
        self.assert_error(export(umas=[uma(900101, created="hier")]), "create_time", "date")

    def test_nested_error_path(self) -> None:
        bad = veteran(5001)
        bad["skill_array"][1]["level"] = None
        self.assert_error(export(veterans=[bad]), "skill_array", "level")

    def test_utf8_bom_is_accepted(self) -> None:
        content = b"\xef\xbb\xbf" + json.dumps([uma(900101)]).encode()
        self.assertEqual(len(parser.parse_files({"card_data.json": content}).umas), 1)


class SecurityReviewTest(unittest.TestCase):
    """Revue de sécurité : A6 (JSON très imbriqué) et B2 (export sans viewer_id)."""

    def test_deeply_nested_json_is_a_parse_error(self) -> None:
        deep = b"[" * 200_000 + b"]" * 200_000
        for name in (parser.CARD_FILE, parser.SUPPORT_FILE, parser.TRAINED_FILE):
            with self.subTest(name=name), self.assertRaises(parser.ParseError) as caught:
                parser.parse_files({name: deep})
            self.assertIn("imbriqué", str(caught.exception))

    @staticmethod
    def _without_viewer_id(items: list[dict]) -> list[dict]:
        for item in items:
            item.pop("viewer_id", None)
        return items

    def test_no_viewer_id_keeps_no_owner(self) -> None:
        vets = self._without_viewer_id([veteran(5001)])
        parsed = parser.parse_files(export(veterans=vets))
        self.assertEqual({a.lender_viewer_id for a in parsed.veterans[0].ancestors}, {None})
        self.assertTrue(any("viewer_id" in w for w in parsed.warnings), parsed.warnings)
        self.assertNotIn(str(SELF_VIEWER_ID), json.dumps(parsed.warnings))

    def test_viewer_id_from_another_file_is_used(self) -> None:
        vets = self._without_viewer_id([veteran(5001)])
        parsed = parser.parse_files(export(veterans=vets, supports=[support(30001)]))
        lenders = {a.position_id: a.lender_viewer_id for a in parsed.veterans[0].ancestors}
        self.assertEqual(lenders, {10: None, 20: LENDER_A, 11: LENDER_B, 12: None, 21: None, 22: LENDER_A})
        self.assertEqual(parsed.warnings, [])

    def test_warning_in_import_summary(self) -> None:
        from paddock.core import db
        from paddock.roster import upload
        from tests.support import DbTestCase
        case = DbTestCase()
        case.setUp()
        try:
            with db.transaction(case.db_path) as conn:
                out = upload.receive_upload(conn, case.account_id,
                                            export(veterans=self._without_viewer_id([veteran(5001)])), "manual")
                self.assertTrue(any("viewer_id" in w for w in out["warnings"]))
                stored = conn.execute("SELECT COUNT(*) FROM roster_veteran_ancestors "
                                      "WHERE lender_viewer_id IS NOT NULL").fetchone()[0]
            self.assertEqual(stored, 0)
        finally:
            case.doCleanups()
