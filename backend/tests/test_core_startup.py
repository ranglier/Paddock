"""Démarrage : veille lancée dans le cycle de vie de l'application (désactivée par défaut) et arrêtée proprement ;
commandes import-ref et import-doc de python -m paddock."""

from __future__ import annotations

import io
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from paddock import __main__ as cli
from paddock.core import db
from paddock.core.config import load_settings
from paddock.watch import http as watch_http
from tests.test_core_harness import Server
from tests.test_ref_fixtures import master_data, write_master


class FakeVersion:
    def __init__(self) -> None:
        self.calls = 0
        self.called = threading.Event()

    def __call__(self, method, url, headers, body, timeout):
        self.calls += 1
        self.called.set()
        payload = {"app_version": "1.0.0", "resource_version": "10001", "updated_at": "2026-12-01T00:00:00Z"}
        return watch_http.Response(200, {}, json.dumps(payload).encode())


class WatchLifecycleTest(unittest.TestCase):
    def start(self, env: dict[str, str]) -> tuple[Server, FakeVersion]:
        fake = FakeVersion()
        patches = [mock.patch.dict(os.environ, env), mock.patch.object(watch_http, "urllib_transport", fake)]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop("PADDOCK_NOTIFY_URL", None)
        return Server(), fake

    def test_disabled_by_default(self) -> None:
        server, fake = self.start({"PADDOCK_WATCH_ENABLED": ""})
        time.sleep(0.3)
        server.stop()
        self.assertEqual(fake.calls, 0)

    def test_enabled_runs_and_stops(self) -> None:
        server, fake = self.start({"PADDOCK_WATCH_ENABLED": "1"})
        try:
            self.assertTrue(fake.called.wait(5))
            for _ in range(100):
                with closing(sqlite3.connect(server.db_path)) as conn:
                    if conn.execute("SELECT COUNT(*) FROM watch_versions").fetchone()[0]:
                        break
                time.sleep(0.05)
            with closing(sqlite3.connect(server.db_path)) as conn:
                self.assertEqual(conn.execute("SELECT resource_version FROM watch_versions").fetchone()[0], "10001")
        finally:
            server.stop()
        self.assertFalse(server.thread.is_alive())
        self.assertEqual(fake.calls, 1)


class ImportCommandsTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        patcher = mock.patch.dict(os.environ, {"PADDOCK_DATA_DIR": str(self.dir / "donnees")})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("PADDOCK_NOTIFY_URL", None)

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = cli.main(list(args))
            except SystemExit as exc:
                code = int(exc.code or 0)
        return code, out.getvalue(), err.getvalue()

    def count(self, sql: str) -> int:
        with closing(sqlite3.connect(load_settings().db_path)) as conn:
            return conn.execute(sql).fetchone()[0]

    def test_import_ref(self) -> None:
        first = write_master(self.dir / "a.mdb", primary_keys={"skill_data": "id"})
        code, out, err = self.run_cli("import-ref", str(first))
        self.assertEqual(code, 0, err)
        self.assertIn("Import", out)
        self.assertEqual(self.count("SELECT COUNT(*) FROM ref_imports"), 1)
        self.assertTrue((load_settings().data_dir / "reference" / "master.mdb").is_file())
        changed = master_data()
        changed["skill_data"][0]["float_ability_time_1"] = 1
        second = write_master(self.dir / "b.mdb", changed, primary_keys={"skill_data": "id"})
        code, out, err = self.run_cli("import-ref", str(second), "--resource-version", "10002")
        self.assertEqual(code, 0, err)
        self.assertIn("alerte", out)
        self.assertEqual(self.count("SELECT COUNT(*) FROM watch_alerts WHERE kind = 'reference_changed'"), 1)
        self.assertTrue(first.is_file())   # copie, le fichier d'origine reste en place

    def test_import_ref_refuses_a_bad_file(self) -> None:
        bad = self.dir / "faux.mdb"
        bad.write_bytes(b"pas une base")
        code, _, err = self.run_cli("import-ref", str(bad))
        self.assertNotEqual(code, 0)
        self.assertIn("master.mdb", err)
        code, _, err = self.run_cli("import-ref", str(self.dir / "absent.mdb"))
        self.assertNotEqual(code, 0)

    def test_import_doc(self) -> None:
        text = self.dir / "doc.txt"
        text.write_text("Document Tabs:\nMechanics\n\nSpeed\n\nLa vitesse compte.\n", encoding="utf-8")
        code, out, err = self.run_cli("import-doc", str(text), "--title", "Document de test", "--version", "v1")
        self.assertEqual(code, 0, err)
        self.assertIn("Document de test", out)
        self.assertGreater(self.count("SELECT COUNT(*) FROM knowledge_notes WHERE level = 'source'"), 0)
        db.migrate(load_settings().db_path)
