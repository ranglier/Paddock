"""Ligne de commande : création d'un administrateur, sauvegarde ; configuration ; verrou du dossier de données."""

from __future__ import annotations

import io
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from paddock import __main__ as cli
from paddock.core import accounts, auth, backup, db
from paddock.core.config import load_settings


class CliTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.env = {"PADDOCK_DATA_DIR": str(self.dir / "donnees")}
        patcher = mock.patch.dict("os.environ", self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        db.migrate(load_settings().db_path)

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = cli.main(list(args))
            except SystemExit as exc:
                code = int(exc.code or 0)
        return code, out.getvalue(), err.getvalue()

    def user(self, username: str) -> sqlite3.Row | None:
        conn = sqlite3.connect(load_settings().db_path)
        conn.row_factory = sqlite3.Row
        self.addCleanup(conn.close)
        return conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

    def test_create_admin_from_secret_file(self) -> None:
        secret = self.dir / "mdp.txt"
        secret.write_text("mot-de-passe-solide\n", encoding="utf-8")
        code, out, _ = self.run_cli("create-admin", "jules", "--password-file", str(secret))
        self.assertEqual(code, 0, out)
        row = self.user("jules")
        self.assertEqual(row["role"], "admin")
        self.assertTrue(auth.verify_password("mot-de-passe-solide", row["password_hash"]))
        self.assertNotIn("mot-de-passe-solide", out)
        code, _, err = self.run_cli("create-admin", "jules", "--password-file", str(secret))
        self.assertNotEqual(code, 0)
        self.assertIn("déjà", err)

    def test_create_admin_prompts_without_echo(self) -> None:
        with mock.patch("getpass.getpass", side_effect=["mot-de-passe-saisi", "mot-de-passe-saisi"]) as prompt:
            code, _, _ = self.run_cli("create-admin", "jules")
        self.assertEqual(code, 0)
        self.assertEqual(prompt.call_count, 2)
        self.assertTrue(auth.verify_password("mot-de-passe-saisi", self.user("jules")["password_hash"]))

    def test_create_admin_refuses_mismatch_and_short_password(self) -> None:
        with mock.patch("getpass.getpass", side_effect=["mot-de-passe-1", "mot-de-passe-2"]):
            self.assertNotEqual(self.run_cli("create-admin", "jules")[0], 0)
        with mock.patch("getpass.getpass", side_effect=["court", "court"]):
            self.assertNotEqual(self.run_cli("create-admin", "jules")[0], 0)
        self.assertNotEqual(self.run_cli("create-admin", "mauvais nom!", "--password-file", "/inexistant")[0], 0)
        self.assertIsNone(self.user("jules"))

    def test_password_is_never_an_argument(self) -> None:
        code, _, _ = self.run_cli("create-admin", "jules", "--password", "en-clair-123")
        self.assertNotEqual(code, 0)

    def test_backup(self) -> None:
        cfg = load_settings()
        accounts.create_account(cfg.db_path, "jules", "mot-de-passe-solide", role="admin")
        code, out, _ = self.run_cli("backup")
        self.assertEqual(code, 0)
        archive = Path(out.strip())
        self.assertEqual(archive.parent, cfg.data_dir / "backups")
        with sqlite3.connect(archive) as conn:
            self.assertEqual(conn.execute("SELECT username FROM users").fetchall(), [("jules",)])
        for _ in range(3):
            backup.backup(cfg, keep=2)
        self.assertEqual(len(list((cfg.data_dir / "backups").glob("paddock-*.db"))), 2)
        self.assertEqual(list((cfg.data_dir / "backups").glob("*.part")), [])


class ConfigTest(unittest.TestCase):
    def test_secret_key_is_persistent_and_file_secrets_are_read(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = {"PADDOCK_DATA_DIR": tmp}
            first, second = load_settings(env), load_settings(env)
            self.assertEqual(first.secret_key, second.secret_key)
            self.assertGreaterEqual(len(first.secret_key), 32)
            key_file = Path(tmp) / "cle.txt"
            key_file.write_text("cle-fournie-par-un-secret\n", encoding="utf-8")
            cfg = load_settings({**env, "PADDOCK_SECRET_KEY_FILE": str(key_file), "PADDOCK_COOKIE_SECURE": "oui",
                                 "PADDOCK_PUBLIC_URL": "https://paddock.example/"})
            self.assertEqual(cfg.secret_key, "cle-fournie-par-un-secret")
            self.assertTrue(cfg.cookie_secure)
            self.assertEqual(cfg.public_url, "https://paddock.example")
            self.assertEqual(cfg.db_path, Path(tmp).resolve() / "paddock.db")

    def test_data_dir_lock(self) -> None:
        from paddock.app import DataDirLocked, lock_data_dir
        with tempfile.TemporaryDirectory() as tmp:
            lock = lock_data_dir(Path(tmp))
            try:
                with self.assertRaises(DataDirLocked):
                    lock_data_dir(Path(tmp))
            finally:
                lock.close()
            lock_data_dir(Path(tmp)).close()


if __name__ == "__main__":
    unittest.main()
