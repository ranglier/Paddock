"""Import de master.mdb vers les tables ref_* : upsert, idempotence, retraits, tolérance."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

from paddock.ref.importer import import_master
from tests.support import DbTestCase
from tests.test_ref_fixtures import master_data, write_master


class ImportTest(DbTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.master = write_master(self.data_dir / "master.mdb")

    def test_pal_and_group_cards_get_a_type_label(self) -> None:
        # Cartes sans entraînement (command_id 0) : le type vient de support_card_type (2 Pal, 3 Group).
        data = master_data()
        base = dict(data["support_card_data"][0])
        for card_id, kind in ((30903, 2), (30904, 3), (30905, 9)):
            data["support_card_data"].append({**base, "id": card_id, "command_type": 0, "command_id": 0,
                                              "support_card_type": kind, "unique_effect_id": 0})
        import_master(self.db_path, write_master(self.master, data))
        rows = dict(self.conn().execute("SELECT id, type_label FROM ref_support_cards").fetchall())
        self.assertEqual((rows[30901], rows[30903], rows[30904], rows[30905]), ("Speed", "Pal", "Group", None))

    def test_migration_labels_cards_already_imported(self) -> None:
        import_master(self.db_path, self.master)
        conn = self.conn()
        conn.execute("UPDATE ref_support_cards SET type_label = NULL, support_card_type = 3 WHERE id = 30902")
        conn.commit()
        sql = (Path(__file__).parents[1] / "paddock" / "migrations" / "017_ref_support_type_labels.sql").read_text()
        conn.executescript(sql)
        rows = dict(conn.execute("SELECT id, type_label FROM ref_support_cards").fetchall())
        self.assertEqual((rows[30901], rows[30902]), ("Speed", "Group"))

    def test_initial_import_fills_tables_and_journal(self) -> None:
        summary = import_master(self.db_path, self.master)
        self.assertTrue(summary["changed"])
        self.assertEqual(summary["tables"]["ref_skills"]["added"], 9)
        self.assertEqual(summary["tables"]["ref_uma_cards"]["added"], 2)
        self.assertEqual(summary["tables"]["ref_support_card_hints"]["added"], 7)
        self.assertEqual(summary["tables"]["ref_skill_effects"]["added"], 11)
        self.assertEqual(summary["warnings"], [])
        conn = self.conn()
        row = conn.execute("SELECT * FROM ref_imports").fetchone()
        self.assertEqual(row["source_sha256"], hashlib.sha256(self.master.read_bytes()).hexdigest())
        self.assertEqual(json.loads(row["summary"])["ref_skills"]["added"], 9)
        skill = conn.execute("SELECT * FROM ref_skills WHERE id = 290001").fetchone()
        self.assertEqual((skill["name"], skill["need_skill_point"], skill["required_styles"]), ("Front Push", 180, "2"))
        self.assertIsNone(conn.execute("SELECT required_distances FROM ref_skills WHERE id = 290001").fetchone()[0])
        self.assertEqual(conn.execute("SELECT required_distances FROM ref_skills WHERE id = 290004").fetchone()[0],
                         "2,3")
        card = conn.execute("SELECT * FROM ref_uma_cards WHERE id = 900101").fetchone()
        self.assertEqual((card["unique_skill_id"], card["apt_medium"], card["title"]), (190011, 7, "[Dawn Test]"))
        effect = conn.execute("SELECT * FROM ref_support_card_effects WHERE effect_table_id = 30901 "
                              "AND effect_type = 1").fetchone()
        self.assertEqual((effect["init"], effect["lv5"], effect["lv25"], effect["lv40"]), (10, None, 15, 20))
        cm = conn.execute("SELECT * FROM ref_cms WHERE id = 22").fetchone()
        self.assertEqual(cm["start_at"], "2023-11-14T22:13:20Z")
        self.assertIsNone(cm["notice_at"])

    def test_reimport_same_file_changes_nothing(self) -> None:
        import_master(self.db_path, self.master)
        before = self.conn().execute("SELECT * FROM ref_skills ORDER BY id").fetchall()
        summary = import_master(self.db_path, self.master)
        self.assertFalse(summary["changed"])
        for counts in summary["tables"].values():
            self.assertEqual(counts["added"] + counts["modified"] + counts["retired"], 0)
        self.assertEqual(summary["tables"]["ref_skills"]["unchanged"], 9)
        after = self.conn().execute("SELECT * FROM ref_skills ORDER BY id").fetchall()
        self.assertEqual([tuple(r) for r in before], [tuple(r) for r in after])

    def test_modified_row_is_updated(self) -> None:
        import_master(self.db_path, self.master)
        data = master_data()
        data["single_mode_skill_need_point"][1]["need_skill_point"] = 170
        write_master(self.master, data)
        summary = import_master(self.db_path, self.master)
        self.assertEqual(summary["tables"]["ref_skills"]["modified"], 1)
        self.assertEqual(summary["tables"]["ref_skills"]["unchanged"], 8)
        row = self.conn().execute("SELECT need_skill_point, import_id FROM ref_skills WHERE id = 290001").fetchone()
        self.assertEqual(row["need_skill_point"], 170)
        self.assertEqual(row["import_id"], summary["import_id"])

    def test_escaped_line_break_in_text_becomes_real(self) -> None:
        # text_data porte des sauts de ligne écrits « \\n » (deux caractères) : affichés tels quels sinon.
        data = master_data()
        for row in data["text_data"]:
            if row["category"] == 119:
                row["text"] = "Test\\nScenario"
        write_master(self.master, data)
        import_master(self.db_path, self.master)
        name = self.conn().execute("SELECT name FROM ref_scenarios WHERE id = 1").fetchone()[0]
        self.assertEqual(name, "Test\nScenario")

    def test_disappeared_row_is_retired_then_restored(self) -> None:
        import_master(self.db_path, self.master)
        data = master_data()
        data["single_mode_hint_gain"] = [h for h in data["single_mode_hint_gain"] if h["id"] != 7]
        write_master(self.master, data)
        summary = import_master(self.db_path, self.master)
        self.assertEqual(summary["tables"]["ref_support_card_hints"]["retired"], 1)
        row = self.conn().execute("SELECT retired_at FROM ref_support_card_hints WHERE id = 7").fetchone()
        self.assertIsNotNone(row["retired_at"])
        again = import_master(self.db_path, self.master)
        self.assertEqual(again["tables"]["ref_support_card_hints"]["retired"], 0)
        write_master(self.master)
        back = import_master(self.db_path, self.master)
        self.assertEqual(back["tables"]["ref_support_card_hints"]["modified"], 1)
        row = self.conn().execute("SELECT retired_at FROM ref_support_card_hints WHERE id = 7").fetchone()
        self.assertIsNone(row["retired_at"])

    def test_missing_table_gives_warning_and_keeps_rows(self) -> None:
        import_master(self.db_path, self.master)
        data = master_data()
        del data["single_mode_scenario"]
        write_master(self.master, data)
        summary = import_master(self.db_path, self.master)
        self.assertTrue(any("single_mode_scenario" in w for w in summary["warnings"]))
        self.assertNotIn("ref_scenarios", summary["tables"])
        row = self.conn().execute("SELECT retired_at FROM ref_scenarios WHERE id = 1").fetchone()
        self.assertIsNone(row["retired_at"])

    def test_missing_column_gives_warning_and_keeps_value(self) -> None:
        import_master(self.db_path, self.master)
        data = master_data()
        for row in data["skill_data"]:
            del row["icon_id"]
        write_master(self.master, data)
        summary = import_master(self.db_path, self.master)
        self.assertTrue(any("icon_id" in w for w in summary["warnings"]))
        self.assertEqual(summary["tables"]["ref_skills"]["modified"], 0)
        self.assertEqual(self.conn().execute("SELECT icon_id FROM ref_skills WHERE id = 290001").fetchone()[0],
                         20011)

    def test_missing_text_table_keeps_names(self) -> None:
        import_master(self.db_path, self.master)
        data = master_data()
        del data["text_data"]
        write_master(self.master, data)
        summary = import_master(self.db_path, self.master)
        self.assertTrue(any("text_data" in w for w in summary["warnings"]))
        self.assertEqual(self.conn().execute("SELECT name FROM ref_skills WHERE id = 290001").fetchone()[0],
                         "Front Push")

    def test_master_is_opened_read_only(self) -> None:
        mtime = self.master.stat().st_mtime_ns
        import_master(self.db_path, self.master)
        self.assertEqual(self.master.stat().st_mtime_ns, mtime)
        self.assertFalse(Path(str(self.master) + "-journal").exists())

    def test_command_line(self) -> None:
        backend = Path(__file__).resolve().parent.parent
        result = subprocess.run([sys.executable, "-m", "paddock.ref.importer", "--db", str(self.db_path),
                                 str(self.master)], cwd=backend, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ref_skills", result.stdout)
        self.assertEqual(self.conn().execute("SELECT COUNT(*) FROM ref_imports").fetchone()[0], 1)


class UntrustedOpenTest(DbTestCase):
    """Revue de sécurité, B1 : base reçue ouverte en mode défensif, chemin échappé dans l'URI."""

    def test_path_with_uri_characters(self) -> None:
        folder = self.data_dir / "dossier?mode=rwc#x%41"
        folder.mkdir()
        master = write_master(folder / "master ?#%.mdb")
        summary = import_master(self.db_path, master)
        self.assertEqual(summary["tables"]["ref_skills"]["added"], 9)
        from paddock.ref import pipeline
        pipeline.check_master(master)

    def test_opened_defensively(self) -> None:
        import sqlite3
        from paddock.core import db
        from paddock.ref.importer import Source
        from paddock.watch import diff
        master = write_master(self.data_dir / "master.mdb")
        source = Source(master)
        try:
            for conn in (source.conn, diff.open_read_only(master), db.open_untrusted(master)):
                self.assertEqual(conn.execute("PRAGMA trusted_schema").fetchone()[0], 0)
                self.assertEqual(conn.execute("PRAGMA query_only").fetchone()[0], 1)
                self.assertTrue(conn.getconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE))
                with self.assertRaises(sqlite3.OperationalError):
                    conn.execute("CREATE TABLE essai (x)")
                if conn is not source.conn:
                    conn.close()
        finally:
            source.close()
