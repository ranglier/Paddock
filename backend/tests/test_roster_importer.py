"""Import des exports : aperçu des différences, application, idempotence, vétérans sortis, annotations."""

from __future__ import annotations

import json

from paddock.core import db
from paddock.roster import importer, parser, queries
from tests.support import DbTestCase
from tests.test_roster_support import (LENDER_A, LENDER_B, SELF_VIEWER_ID, base_export, export, modified, support,
                                       veteran)

ROSTER_TABLES = ("roster_umas", "roster_supports", "roster_veterans", "roster_veteran_skills",
                 "roster_veteran_factors", "roster_veteran_ancestors", "roster_veteran_saddles",
                 "roster_veteran_deck", "roster_veteran_notes")


def all_values(conn) -> list[str]:
    """Toutes les valeurs de toutes les tables de la base, en texte."""
    out = []
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    for table in tables:
        for row in conn.execute(f"SELECT * FROM {table}"):
            out.extend(str(v) for v in tuple(row))
    return out


class ImporterTestCase(DbTestCase):
    def apply(self, files: dict[str, bytes], account_id: int | None = None, origin: str = "sync") -> dict:
        with db.transaction(self.db_path) as conn:
            return importer.apply(conn, account_id or self.account_id, parser.parse_files(files), origin)

    def preview(self, files: dict[str, bytes], account_id: int | None = None) -> dict:
        with db.transaction(self.db_path, write=False) as conn:
            return importer.preview(conn, account_id or self.account_id, parser.parse_files(files))

    def snapshot(self) -> dict[str, list[tuple]]:
        conn = self.conn()
        return {t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2")] for t in ROSTER_TABLES}

    def count(self, table: str, where: str = "1", *args) -> int:
        return self.conn().execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", args).fetchone()[0]


class InitialImportTest(ImporterTestCase):
    def test_preview_writes_nothing(self) -> None:
        summary = self.preview(base_export())
        self.assertEqual(summary["umas"]["new"], [900101, 900201, 900301])
        self.assertEqual(summary["supports"]["new"], [30001, 30002, 30003])
        self.assertEqual(summary["veterans"]["new"], [5001, 5002, 5003])
        self.assertEqual(summary["changes"], 9)
        self.assertEqual(self.count("roster_umas"), 0)
        self.assertEqual(self.count("roster_imports"), 0)

    def test_initial_import(self) -> None:
        summary = self.apply(base_export())
        self.assertEqual(summary["changes"], 9)
        self.assertIn("import_id", summary)
        self.assertEqual(self.count("roster_umas"), 3)
        self.assertEqual(self.count("roster_supports"), 3)
        self.assertEqual(self.count("roster_veterans"), 3)
        self.assertEqual(self.count("roster_veteran_skills"), 6)
        self.assertEqual(self.count("roster_veteran_ancestors"), 9 * 2)
        self.assertEqual(self.count("roster_veteran_deck"), 18)
        # 2 facteurs propres + 6 ancêtres à 1 facteur, par vétéran
        self.assertEqual(self.count("roster_veteran_factors"), 3 * 8)
        self.assertEqual(self.count("roster_veteran_saddles"), 3 * (3 + 6 * 2))
        row = self.conn().execute("SELECT * FROM roster_imports").fetchone()
        self.assertEqual(row["origin"], "sync")
        self.assertEqual(row["card_sha256"], parser.parse_files(base_export()).hashes["card_data.json"])
        self.assertEqual(json.loads(row["summary"])["changes"], 9)

    def test_bad_origin_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            self.apply(base_export(), origin="autre")

    def test_source_and_dates_on_rows(self) -> None:
        self.apply(base_export())
        row = self.conn().execute("SELECT source, updated_at, import_id FROM roster_supports").fetchone()
        self.assertEqual(row["source"], "umadump")
        self.assertTrue(row["updated_at"].endswith("Z"))
        self.assertIsNotNone(row["import_id"])


class ReimportTest(ImporterTestCase):
    def test_identical_reimport_changes_nothing(self) -> None:
        self.apply(base_export())
        before = self.snapshot()
        self.assertEqual(self.preview(base_export())["changes"], 0)
        summary = self.apply(base_export())
        self.assertEqual(summary["changes"], 0)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.count("roster_imports"), 2)

    def test_support_level_up(self) -> None:
        self.apply(base_export())
        files = modified(base_export(), "support_card_data.json",
                         lambda d: d[1].update({"limit_break_count": 3, "extra_data": {
                             "level": 40, "max_level": 45, "best_training": 0}}))
        summary = self.preview(files)
        self.assertEqual(summary["changes"], 1)
        change = summary["supports"]["changed"][0]
        self.assertEqual(change["support_card_id"], 30002)
        self.assertEqual(change["before"], {"limit_break_count": 2, "level": 35, "max_level": 40})
        self.assertEqual(change["after"], {"limit_break_count": 3, "level": 40, "max_level": 45})
        self.apply(files)
        row = self.conn().execute("SELECT level, limit_break_count FROM roster_supports WHERE support_card_id = 30002"
                                  ).fetchone()
        self.assertEqual(tuple(row), (40, 3))

    def test_new_uma_and_new_card(self) -> None:
        self.apply(base_export())
        files = modified(base_export(), "support_card_data.json", lambda d: d.append(support(30009)))
        files = modified(files, "card_data.json", lambda d: d[0].update({"rarity": 4}))
        summary = self.apply(files)
        self.assertEqual(summary["supports"]["new"], [30009])
        self.assertEqual(summary["umas"]["changed"][0]["after"], {"rarity": 4, "talent_level": 2})


class VeteranLifecycleTest(ImporterTestCase):
    def without(self, trained_id: int) -> dict[str, bytes]:
        return modified(base_export(), "trained_chara_data.json",
                        lambda d: d.__setitem__(slice(None), [v for v in d if v["trained_chara_id"] != trained_id]))

    def test_sold_then_restored(self) -> None:
        self.apply(base_export())
        summary = self.apply(self.without(5002))
        self.assertEqual(summary["veterans"]["left"], [5002])
        row = self.conn().execute("SELECT left_at FROM roster_veterans WHERE trained_chara_id = 5002").fetchone()
        self.assertIsNotNone(row["left_at"])
        self.assertEqual(self.count("roster_veteran_skills", "trained_chara_id = 5002"), 2)
        self.assertEqual(self.apply(self.without(5002))["changes"], 0)
        summary = self.apply(base_export())
        self.assertEqual(summary["veterans"]["restored"], [5002])
        self.assertEqual(self.count("roster_veterans", "left_at IS NULL"), 3)

    def test_changed_veteran_rewrites_children(self) -> None:
        self.apply(base_export())
        files = modified(base_export(), "trained_chara_data.json",
                         lambda d: d[0].update({"is_locked": 1, "skill_array": [{"skill_id": 10003, "level": 1}]}))
        summary = self.apply(files)
        self.assertEqual(summary["veterans"]["changed"], [5001])
        skills = [r[0] for r in self.conn().execute(
            "SELECT skill_id FROM roster_veteran_skills WHERE trained_chara_id = 5001")]
        self.assertEqual(skills, [10003])

    def test_annotation_survives_import_and_sale(self) -> None:
        self.apply(base_export())
        with db.transaction(self.db_path) as conn:
            queries.annotate_veteran(conn, self.account_id, 5002, {"tags": ["keep_parent"], "note": "bonne lignée"})
        self.apply(base_export())
        self.apply(self.without(5002))
        self.apply(base_export())
        row = self.conn().execute("SELECT keep_parent, note FROM roster_veteran_notes WHERE trained_chara_id = 5002"
                                  ).fetchone()
        self.assertEqual(tuple(row), (1, "bonne lignée"))


class PartialImportTest(ImporterTestCase):
    def test_only_given_families_are_touched(self) -> None:
        self.apply(base_export())
        summary = self.apply(export(supports=[support(30001, limit_break=4, level=50)]))
        self.assertEqual(summary["families"], ["supports"])
        self.assertEqual(summary["supports"]["removed"], [30002, 30003])
        self.assertNotIn("veterans", summary)
        self.assertEqual(self.count("roster_umas"), 3)
        self.assertEqual(self.count("roster_veterans", "left_at IS NULL"), 3)
        row = self.conn().execute("SELECT * FROM roster_imports ORDER BY id DESC").fetchone()
        self.assertIsNone(row["card_sha256"])
        self.assertIsNone(row["trained_sha256"])
        self.assertIsNotNone(row["support_sha256"])

    def test_malformed_file_writes_nothing(self) -> None:
        with self.assertRaises(parser.ParseError):
            self.apply({"card_data.json": b"[]", "trained_chara_data.json": b"{"})
        self.assertEqual(self.count("roster_imports"), 0)


class IdentifiersTest(ImporterTestCase):
    def test_self_viewer_id_nowhere_in_database(self) -> None:
        self.apply(base_export(), origin="manual")
        self.apply(modified(base_export(), "trained_chara_data.json", lambda d: d.pop()))
        values = all_values(self.conn())
        self.assertFalse([v for v in values if str(SELF_VIEWER_ID) in v])

    def test_lender_ids_kept(self) -> None:
        self.apply(base_export())
        rows = dict(self.conn().execute(
            "SELECT position_id, lender_viewer_id FROM roster_veteran_ancestors WHERE trained_chara_id = 5001"))
        self.assertEqual(rows, {10: None, 20: LENDER_A, 11: LENDER_B, 12: None, 21: None, 22: LENDER_A})


class AccountIsolationTest(ImporterTestCase):
    def test_two_accounts_do_not_interfere(self) -> None:
        other = self.add_account("autre")
        self.apply(base_export())
        summary = self.apply(export(veterans=[veteran(5001, score=1)]), account_id=other)
        self.assertEqual(summary["veterans"]["new"], [5001])
        self.assertEqual(self.count("roster_veterans", "account_id = ?", self.account_id), 3)
        self.assertEqual(self.count("roster_veterans", "account_id = ? AND left_at IS NULL", self.account_id), 3)
        score = self.conn().execute("SELECT rank_score FROM roster_veterans WHERE account_id = ? AND "
                                    "trained_chara_id = 5001", (self.account_id,)).fetchone()[0]
        self.assertEqual(score, 12000)

    def test_account_deletion_cascades(self) -> None:
        self.apply(base_export())
        with db.transaction(self.db_path) as conn:
            queries.annotate_veteran(conn, self.account_id, 5001, {"tags": ["candidate"]})
            conn.execute("DELETE FROM users WHERE id = ?", (self.account_id,))
        for table in ROSTER_TABLES + ("roster_imports",):
            self.assertEqual(self.count(table), 0, table)
