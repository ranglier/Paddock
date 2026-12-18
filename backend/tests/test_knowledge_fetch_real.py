"""Chemin complet de récupération sur le vrai document de référence (PADDOCK_TEST_REFDOC), avec un faux transport
qui rejoue la forme observée de Google Docs : 302 vers googleusercontent.com, puis 200 avec le texte. Aucun appel
réseau ; le document n'entre pas dans le dépôt."""

from __future__ import annotations

import os
import re
import unittest
from datetime import timedelta
from pathlib import Path

from paddock.core import db
from paddock.knowledge import fetch, sources
from tests.support import DbTestCase
from tests.test_knowledge_fetch import CONTENT, DOC_ID, HOSTS, NOW, FakeTransport, reply

REFDOC = os.environ.get("PADDOCK_TEST_REFDOC")
EXPECTED_SECTIONS = 343


@unittest.skipUnless(REFDOC, "PADDOCK_TEST_REFDOC non défini")
class RealDocumentFetchTest(DbTestCase):
    def transport(self, body: bytes) -> FakeTransport:
        return FakeTransport(reply(302, Location=CONTENT),
                             reply(200, body, Content_Type="text/plain; charset=UTF-8"))

    def test_full_path_then_unchanged(self) -> None:
        body = Path(REFDOC).read_bytes()
        with db.transaction(self.db_path) as conn:
            source = sources.create_source(conn, "Umamusume Global Reference Document",
                                           f"https://docs.google.com/document/d/{DOC_ID}/edit", hosts=HOSTS, now=NOW)
        first = fetch.check_source(self.db_path, source["id"], self.transport(body), NOW, hosts=HOSTS,
                                   notify_transport=FakeTransport())
        self.assertEqual(first["status"], "ok", first)
        self.assertEqual(first["summary"]["sections"], EXPECTED_SECTIONS)
        self.assertEqual(first["summary"]["added"], EXPECTED_SECTIONS)
        with db.transaction(self.db_path, write=False) as conn:
            row = sources.get_source(conn, source["id"])
            count = conn.execute("SELECT COUNT(*) FROM knowledge_notes WHERE level = 'source'").fetchone()[0]
        self.assertEqual(count, EXPECTED_SECTIONS)
        self.assertRegex(row["changelog_date"] or "", re.compile(r"^\d{4}-\d{2}-\d{2}$"))
        self.assertEqual(row["content_size"], len(body.decode("utf-8-sig").encode("utf-8")))

        second = fetch.check_source(self.db_path, source["id"], self.transport(body), NOW + timedelta(days=8),
                                    hosts=HOSTS, notify_transport=FakeTransport())
        self.assertEqual(second["status"], "unchanged", second)
        self.assertIsNone(second["summary"])
        with db.transaction(self.db_path, write=False) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM watch_alerts").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
