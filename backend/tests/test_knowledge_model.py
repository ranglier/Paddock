"""Base de connaissance : table des notes, rattachements, visibilité par compte, recherche plein texte."""

from __future__ import annotations

import sqlite3

from paddock.core import db
from paddock.knowledge import model
from tests.support import DbTestCase


class KnowledgeModelTest(DbTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.other_id = self.add_account("autre")

    def _fact(self, conn, account_id, body="Un fait factice", **kwargs):
        args = dict(level="fact", account_id=account_id, body=body, source_label="Essai", status="guide",
                    author="player")
        args.update(kwargs)
        return model.create_note(conn, **args)

    def test_fts5_is_available(self) -> None:
        row = self.conn().execute("SELECT name FROM sqlite_master WHERE name = 'knowledge_notes_fts'").fetchone()
        self.assertIsNotNone(row)

    def test_create_note_with_links(self) -> None:
        with db.transaction(self.db_path) as conn:
            note_id = self._fact(conn, self.account_id, links=[("skill", 100101), ("cm", "cm-test")])
            note = model.get_note(conn, note_id, self.account_id)
        self.assertEqual(note["level"], "fact")
        self.assertEqual(note["status_label"], "guide")
        self.assertEqual(note["state"], "validated")
        self.assertEqual(sorted((l["type"], l["key"]) for l in note["links"]),
                         [("cm", "cm-test"), ("skill", "100101")])
        self.assertIsNotNone(note["reviewed_at"])

    def test_invalid_values_are_refused(self) -> None:
        with db.transaction(self.db_path) as conn:
            with self.assertRaises(ValueError):
                self._fact(conn, self.account_id, status="certain")
            with self.assertRaises(ValueError):
                self._fact(conn, self.account_id, links=[("planet", "x")])
            with self.assertRaises(ValueError):
                self._fact(conn, self.account_id, body="  ")

    def test_source_cannot_belong_to_an_account(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            with db.transaction(self.db_path) as conn:
                conn.execute("INSERT INTO knowledge_notes (level, account_id, body, status, author, section_key) "
                              "VALUES ('source', ?, 'x', 'document', 'import', 'k')", (self.account_id,))

    def test_account_sees_common_and_own_notes_only(self) -> None:
        with db.transaction(self.db_path) as conn:
            common = self._fact(conn, None, author="import")
            mine = self._fact(conn, self.account_id)
            theirs = self._fact(conn, self.other_id)
            self.assertIsNotNone(model.get_note(conn, common, self.account_id))
            self.assertIsNotNone(model.get_note(conn, mine, self.account_id))
            self.assertIsNone(model.get_note(conn, theirs, self.account_id))

    def test_full_text_search_respects_account(self) -> None:
        with db.transaction(self.db_path) as conn:
            self._fact(conn, self.account_id, body="Le skill factice démarre en ligne droite")
            self._fact(conn, self.other_id, body="Le skill factice démarre en virage")
            found = model.search_notes(conn, "factice demarre", self.account_id, levels=("fact", "rule"))
        self.assertEqual(len(found), 1)
        self.assertIn("ligne droite", found[0]["body"])

    def test_fts_follows_updates_and_deletes(self) -> None:
        with db.transaction(self.db_path) as conn:
            note_id = self._fact(conn, self.account_id, body="ancien texte")
            model.update_note(conn, note_id, {"body": "nouveau libellé"})
            self.assertEqual(model.search_notes(conn, "ancien", self.account_id), [])
            self.assertEqual(len(model.search_notes(conn, "libelle", self.account_id)), 1)
            conn.execute("DELETE FROM knowledge_notes WHERE id = ?", (note_id,))
            self.assertEqual(model.search_notes(conn, "libelle", self.account_id), [])

    def test_fts_query_quotes_words(self) -> None:
        self.assertEqual(model.fts_query("Alpha Runner (Winter)"), '"Alpha"* "Runner"* "Winter"*')
        self.assertIsNone(model.fts_query("  ( ) "))


class NoteBoundsTest(DbTestCase):
    """Revue de sécurité, A7 : titre et libellé de source bornés en mise à jour comme à la création."""

    def test_update_bounds_text_fields(self) -> None:
        with db.transaction(self.db_path) as conn:
            note_id = model.create_note(conn, level="fact", account_id=self.account_id, body="Un fait factice",
                                        source_label="Essai", status="guide", author="player")
            model.update_note(conn, note_id, {"title": "t" * 10_000, "source_label": "s" * 10_000,
                                              "source_url": "https://exemple.invalid/" + "u" * 10_000,
                                              "source_date": "d" * 10_000})
            row = conn.execute("SELECT * FROM knowledge_notes WHERE id = ?", (note_id,)).fetchone()
        self.assertEqual(len(row["title"]), model.MAX_TITLE)
        self.assertEqual(len(row["source_label"]), model.MAX_TITLE)
        self.assertLessEqual(len(row["source_url"]), model.MAX_URL)
        self.assertLessEqual(len(row["source_date"]), model.MAX_DATE)

    def test_non_text_values_refused(self) -> None:
        with db.transaction(self.db_path) as conn:
            note_id = model.create_note(conn, level="fact", account_id=self.account_id, body="Un fait factice",
                                        source_label="Essai", status="guide", author="player")
            for field in ("title", "source_label", "source_url", "source_date", "body"):
                with self.subTest(field=field), self.assertRaises(ValueError):
                    model.update_note(conn, note_id, {field: {"objet": 1}})
            with self.assertRaises(ValueError):
                model.create_note(conn, level="fact", account_id=self.account_id, body="x", source_label="Essai",
                                  status="guide", author="player", source_url=["liste"])
