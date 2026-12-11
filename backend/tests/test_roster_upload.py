"""Réception d'un envoi (script de synchronisation ou page de dépôt), et validation sur un export réel."""

from __future__ import annotations

import json
import os
import time
import unittest
from pathlib import Path

from paddock.core import db
from paddock.roster import parser, upload
from tests.support import DbTestCase
from tests.test_roster_importer import all_values
from tests.test_roster_support import base_export

EXPORT_DIR = os.environ.get("PADDOCK_TEST_EXPORT_DIR", "")


class ReceiveUploadTest(DbTestCase):
    def receive(self, files: dict[str, bytes], origin: str = "sync") -> dict:
        with db.transaction(self.db_path) as conn:
            return upload.receive_upload(conn, self.account_id, files, origin)

    def test_three_files_and_master(self) -> None:
        files = {**base_export(), "master.mdb": b"SQLite format 3\x00..."}
        result = self.receive(files)
        self.assertEqual(result["changes"], 9)
        self.assertEqual(result["not_handled"], ["master.mdb"])

    def test_preview_upload_writes_nothing(self) -> None:
        with db.transaction(self.db_path, write=False) as conn:
            result = upload.preview_upload(conn, self.account_id, base_export())
        self.assertEqual(result["changes"], 9)
        self.assertEqual(self.conn().execute("SELECT COUNT(*) FROM roster_imports").fetchone()[0], 0)

    def test_only_master_is_refused(self) -> None:
        with self.assertRaisesRegex(parser.ParseError, "Aucun fichier"):
            self.receive({"master.mdb": b"x"})

    def test_too_large_file_is_refused(self) -> None:
        big = b"[" + b" " * (upload.MAX_JSON_BYTES + 1) + b"]"
        with self.assertRaisesRegex(parser.ParseError, "trop gros"):
            self.receive({"card_data.json": big})

    def test_bad_origin(self) -> None:
        with self.assertRaises(ValueError):
            self.receive(base_export(), origin="cron")


@unittest.skipUnless(EXPORT_DIR, "PADDOCK_TEST_EXPORT_DIR non défini")
class RealExportTest(DbTestCase):
    """Export réel désigné par PADDOCK_TEST_EXPORT_DIR (jamais dans le dépôt)."""

    def test_real_export(self) -> None:
        folder = Path(EXPORT_DIR)
        files = {name: (folder / name).read_bytes() for name in parser.EXPORT_FILES}
        viewer_ids = {item["viewer_id"] for name in (parser.SUPPORT_FILE, parser.TRAINED_FILE)
                      for item in json.loads(files[name])}
        started = time.perf_counter()
        with db.transaction(self.db_path) as conn:
            first = upload.receive_upload(conn, self.account_id, files, "sync")
        elapsed = time.perf_counter() - started
        self.assertEqual(len(first["umas"]["new"]), 43)
        self.assertEqual(len(first["supports"]["new"]), 218)
        self.assertEqual(len(first["veterans"]["new"]), 109)
        with db.transaction(self.db_path) as conn:
            second = upload.receive_upload(conn, self.account_id, files, "sync")
        self.assertEqual(second["changes"], 0)
        values = all_values(self.conn())
        for viewer_id in viewer_ids:
            self.assertFalse([v for v in values if str(viewer_id) in v], "viewer_id présent dans la base")
        print(f"\n[export réel] import initial en {elapsed:.2f} s, réimport : {second['changes']} changement(s)")
