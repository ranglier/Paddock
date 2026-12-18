"""Sauvegarde « -maj » faite par deploy/update.sh juste avant le redémarrage : nom distinct, rotation à part des
sauvegardes quotidiennes, qui ne la suppriment pas (et réciproquement)."""

from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from paddock import __main__ as cli
from paddock.core import backup, db
from paddock.core.config import load_settings


class BackupSuffixTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = load_settings({"PADDOCK_DATA_DIR": tmp.name})
        db.migrate(self.cfg.db_path)

    def names(self) -> list[str]:
        return sorted(p.name for p in self.cfg.backup_dir.glob("*.db"))

    def test_suffix_rotated_apart(self) -> None:
        archive = backup.backup(self.cfg, suffix="maj")
        self.assertRegex(archive.name, r"^paddock-\d{8}-\d{6}(-\d+)?-maj\.db$")
        for _ in range(backup.SUFFIX_KEEP + 2):
            backup.backup(self.cfg, suffix="maj")
        (self.cfg.backup_dir / "paddock-20260101-000000-avant-restauration.db").write_bytes(b"")
        for _ in range(3):
            backup.backup(self.cfg, keep=2)
        names = self.names()
        self.assertEqual(len([n for n in names if n.endswith("-maj.db")]), backup.SUFFIX_KEEP)
        self.assertEqual(len([n for n in names if n.endswith("-avant-restauration.db")]), 1)
        self.assertEqual(len([n for n in names if not n.endswith(("-maj.db", "-avant-restauration.db"))]), 2)

    def test_invalid_suffix(self) -> None:
        for bad in ("", "../x", "MAJ", "a" * 40):
            with self.assertRaises(ValueError):
                backup.backup(self.cfg, suffix=bad)

    def test_command(self) -> None:
        out = io.StringIO()
        with mock.patch.dict("os.environ", {"PADDOCK_DATA_DIR": str(self.cfg.data_dir)}), redirect_stdout(out):
            code = cli.main(["backup", "--suffix", "maj"])
        self.assertEqual(code, 0)
        self.assertTrue(Path(out.getvalue().strip()).name.endswith("-maj.db"))
        help_text = io.StringIO()
        with redirect_stdout(help_text), self.assertRaises(SystemExit):
            cli.main(["backup", "--help"])
        self.assertIn("--suffix", help_text.getvalue())


if __name__ == "__main__":
    unittest.main()
