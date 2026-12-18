"""Migrations et transactions (socle repris de Maze)."""

from __future__ import annotations

import sqlite3

from paddock.core import db
from tests.support import DbTestCase


class MigrationsTest(DbTestCase):
    def test_all_migrations_applied_without_gap(self) -> None:
        files = db.migration_files()
        self.assertEqual([n for n, _, _ in files], list(range(1, len(files) + 1)))
        applied = db.applied_migrations(self.conn())
        self.assertEqual(sorted(applied), [n for n, _, _ in files])

    def test_migrate_twice_is_idempotent(self) -> None:
        db.migrate(self.db_path)
        self.assertIsNone(db.schema_problem(self.conn()))

    def test_account_gets_a_session_key(self) -> None:
        row = self.conn().execute("SELECT session_key FROM users WHERE id = ?", (self.account_id,)).fetchone()
        self.assertEqual(len(row["session_key"]), 32)

    def test_read_only_transaction_refuses_writes(self) -> None:
        with self.assertRaises(sqlite3.OperationalError):
            with db.transaction(self.db_path, write=False) as conn:
                conn.execute("INSERT INTO users (username, password_hash) VALUES ('x', 'y')")
