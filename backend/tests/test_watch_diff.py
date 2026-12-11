"""Veille : comparaison de deux master.mdb (bases factices ; vrai fichier si PADDOCK_TEST_MASTER_MDB)."""

from __future__ import annotations

import io
import json
import os
import shutil
import sqlite3
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from paddock.watch import diff
from tests.support import DbTestCase

SCHEMA = """
CREATE TABLE skill_data (id INTEGER PRIMARY KEY, rarity INTEGER, grade_value INTEGER);
CREATE TABLE support_card_effect_table (id INTEGER, type INTEGER, init INTEGER, limit_lv50 INTEGER,
                                        PRIMARY KEY (id, type));
CREATE TABLE card_data (id INTEGER PRIMARY KEY, chara_id INTEGER, available_skill_set_id INTEGER);
CREATE TABLE available_skill_set (id INTEGER PRIMARY KEY, available_skill_set_id INTEGER, skill_id INTEGER,
                                  need_rank INTEGER);
CREATE TABLE single_mode_hint_gain (id INTEGER PRIMARY KEY, support_card_id INTEGER, hint_gain_type INTEGER,
                                    hint_value_1 INTEGER);
CREATE TABLE no_key (a INTEGER, b TEXT);
"""


def make_db(path: Path, script: str) -> Path:
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA + script)
    conn.commit()
    conn.close()
    return path


BASE_ROWS = """
INSERT INTO skill_data VALUES (1, 1, 100), (2, 2, 200), (3, 1, 300);
INSERT INTO support_card_effect_table VALUES (90, 1, 5, 10), (90, 2, 0, 20), (91, 1, 1, 1);
INSERT INTO card_data VALUES (501, 50, 501), (502, 51, 502);
INSERT INTO available_skill_set VALUES (1, 501, 1, 2), (2, 502, 3, 2);
INSERT INTO single_mode_hint_gain VALUES (1, 90, 0, 2), (2, 91, 1, 0);
INSERT INTO no_key VALUES (1, 'x');
"""


class DiffTest(DbTestCase):
    def setUp(self):
        super().setUp()
        self.old = make_db(self.data_dir / "old.mdb", BASE_ROWS)
        self.new = make_db(self.data_dir / "new.mdb", BASE_ROWS + """
            UPDATE skill_data SET grade_value = 250 WHERE id = 2;
            DELETE FROM skill_data WHERE id = 3;
            INSERT INTO skill_data VALUES (4, 3, 400);
            UPDATE support_card_effect_table SET limit_lv50 = 25 WHERE id = 90 AND type = 2;
            UPDATE available_skill_set SET need_rank = 3 WHERE id = 1;
            UPDATE single_mode_hint_gain SET hint_value_1 = 4 WHERE id = 1;
        """)

    def test_rows_added_removed_modified(self):
        result = diff.compare(self.old, self.new)
        skill = result["tables"]["skill_data"]
        self.assertEqual(skill["status"], "compared")
        self.assertEqual(skill["primary_key"], ["id"])
        self.assertEqual((skill["added"], skill["removed"], skill["modified"]), (1, 1, 1))
        self.assertEqual(skill["samples"]["added"], [{"id": 4}])
        self.assertEqual(skill["samples"]["removed"], [{"id": 3}])
        self.assertEqual(skill["samples"]["modified"], [{"key": {"id": 2}, "changes": {"grade_value": [200, 250]}}])
        effect = result["tables"]["support_card_effect_table"]
        self.assertEqual(effect["primary_key"], ["id", "type"])
        self.assertEqual(effect["samples"]["modified"],
                         [{"key": {"id": 90, "type": 2}, "changes": {"limit_lv50": [20, 25]}}])
        self.assertEqual(result["tables"]["card_data"]["modified"], 0)
        self.assertTrue(result["changed"])

    def test_objects_by_type(self):
        objects = diff.compare(self.old, self.new)["objects"]
        self.assertEqual(objects["skill"], [1, 2, 3, 4])   # 1 : skill de l'ensemble 501 ; 2 et 4 : indices
        self.assertEqual(objects["support_card"], [90])
        self.assertEqual(objects["uma"], [501])

    def test_table_missing_on_one_side(self):
        old = make_db(self.data_dir / "a.mdb", "")
        new = make_db(self.data_dir / "b.mdb", "CREATE TABLE succession_factor (factor_id INTEGER PRIMARY KEY,"
                                               " grade INTEGER); INSERT INTO succession_factor VALUES (7, 1);")
        result = diff.compare(old, new)
        table = result["tables"]["succession_factor"]
        self.assertEqual(table["status"], "missing_in_old")
        self.assertEqual(table["added"], 1)
        self.assertEqual(result["objects"]["factor"], [7])
        self.assertEqual(result["tables"]["skill_data"]["added"], 0)
        self.assertEqual(diff.compare(new, old)["tables"]["succession_factor"]["status"], "missing_in_new")
        self.assertEqual(result["tables"]["support_card_unique_effect"]["status"], "missing_in_both")

    def test_identical_files(self):
        result = diff.compare(self.old, self.old)
        self.assertFalse(result["changed"])
        self.assertEqual(result["objects"], {})

    def test_generic_any_table_and_no_primary_key(self):
        result = diff.compare(self.old, self.new, tables=["no_key", "card_data"])
        self.assertEqual(set(result["tables"]), {"no_key", "card_data"})
        self.assertEqual(result["tables"]["no_key"]["status"], "no_primary_key")
        everything = diff.compare(self.old, self.new, tables="*")
        self.assertIn("available_skill_set", everything["tables"])

    def test_column_added(self):
        new = make_db(self.data_dir / "c.mdb", BASE_ROWS + "ALTER TABLE card_data ADD COLUMN extra INTEGER;")
        table = diff.compare(self.old, new, tables=["card_data"])["tables"]["card_data"]
        self.assertEqual(table["columns_added"], ["extra"])
        self.assertEqual(table["modified"], 0)

    def test_samples_are_bounded(self):
        rows = ";".join(f"INSERT INTO skill_data VALUES ({i}, 1, 1)" for i in range(100, 300)) + ";"
        new = make_db(self.data_dir / "d.mdb", BASE_ROWS + rows)
        result = diff.compare(self.old, new, tables=["skill_data"], max_samples=10)
        table = result["tables"]["skill_data"]
        self.assertEqual(table["added"], 200)
        self.assertEqual(len(table["samples"]["added"]), 10)
        self.assertTrue(table["truncated"])
        self.assertEqual(len(result["objects"]["skill"]), 200)

    def test_files_opened_read_only(self):
        before = self.new.read_bytes()
        diff.compare(self.old, self.new)
        self.assertEqual(self.new.read_bytes(), before)
        self.assertFalse(Path(str(self.new) + "-journal").exists())
        self.assertFalse(Path(str(self.new) + "-wal").exists())

    def test_summary_has_no_path(self):
        text = json.dumps(diff.compare(self.old, self.new))
        self.assertNotIn(str(self.data_dir), text)

    def test_cli(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = diff.main([str(self.old), str(self.new)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["objects"]["support_card"], [90])

    def test_record_reference_change_creates_alert(self):
        summary = diff.compare(self.old, self.new)
        conn = self.conn()
        alert_id = diff.record_reference_change(conn, summary)
        row = conn.execute("SELECT * FROM watch_alerts WHERE id = ?", (alert_id,)).fetchone()
        self.assertEqual(row["kind"], "reference_changed")
        detail = json.loads(row["detail"])
        self.assertEqual(detail["objects"]["uma"], [501])
        self.assertEqual(detail["tables"]["skill_data"]["modified"], 1)

    def test_record_reference_change_without_change(self):
        self.assertIsNone(diff.record_reference_change(self.conn(), diff.compare(self.old, self.old)))


@unittest.skipUnless(os.environ.get("PADDOCK_TEST_MASTER_MDB"), "PADDOCK_TEST_MASTER_MDB non défini")
class RealMasterDiffTest(unittest.TestCase):
    def test_real_file_against_modified_copy(self):
        source = Path(os.environ["PADDOCK_TEST_MASTER_MDB"])
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "copy.mdb"
            shutil.copyfile(source, copy)
            conn = sqlite3.connect(copy)
            skill_id = conn.execute("SELECT MIN(id) FROM skill_data").fetchone()[0]
            conn.execute("UPDATE skill_data SET grade_value = grade_value + 1 WHERE id = ?", (skill_id,))
            card_id = conn.execute("SELECT MAX(id) FROM card_data").fetchone()[0]
            conn.execute("DELETE FROM card_data WHERE id = ?", (card_id,))
            factor_id = conn.execute("SELECT MAX(factor_id) FROM succession_factor").fetchone()[0] + 1
            conn.execute("INSERT INTO succession_factor (factor_id, factor_group_id, rarity, grade, factor_type,"
                         " effect_group_id, start_date, end_date) VALUES (?, 0, 1, 1, 1, 0, 0, 0)", (factor_id,))
            conn.commit()
            conn.close()
            started = time.perf_counter()
            result = diff.compare(source, copy)
            elapsed = time.perf_counter() - started
        print(f"\nComparaison du vrai master.mdb : {elapsed:.2f} s")
        tables = result["tables"]
        self.assertTrue(all(t["status"] == "compared" for t in tables.values()), tables)
        self.assertEqual(tables["skill_data"]["modified"], 1)
        self.assertEqual(tables["card_data"]["removed"], 1)
        self.assertEqual(tables["succession_factor"]["added"], 1)
        self.assertEqual(sum(t["added"] + t["removed"] + t["modified"] for t in tables.values()), 3)
        self.assertIn(skill_id, result["objects"]["skill"])
        self.assertEqual(result["objects"]["uma"], [card_id])
        self.assertEqual(result["objects"]["factor"], [factor_id])
