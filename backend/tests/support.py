"""Outils communs aux tests : base temporaire migrée, compte de test."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from paddock.core import db


class DbTestCase(unittest.TestCase):
    """Base SQLite neuve et migrée pour chaque test ; self.db_path, self.account_id (compte « jules »)."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.db_path = self.data_dir / "paddock.db"
        db.migrate(self.db_path)
        self.account_id = self.add_account("jules")

    def add_account(self, username: str, role: str = "user") -> int:
        with db.transaction(self.db_path) as conn:
            return db.insert(conn, "users", {"username": username, "password_hash": "x", "role": role})

    def conn(self) -> sqlite3.Connection:
        """Connexion hors transaction, fermée à la fin du test."""
        conn = db.connect(self.db_path)
        self.addCleanup(conn.close)
        return conn
