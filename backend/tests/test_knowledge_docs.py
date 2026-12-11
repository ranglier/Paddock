"""Import d'un texte de référence par sections (paddock.knowledge.docs)."""

from __future__ import annotations

import io
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from paddock.core import db
from paddock.knowledge import docs, model
from tests.support import DbTestCase

SEP = "________________"

# Document factice qui reprend la structure d'un export texte de Google Docs : onglets annoncés par
# « Document Tabs: », table des matières à plat, titres sans marque, séparateurs de page, tableaux aplatis
# (une cellule par ligne, précédée d'une tabulation), fins de ligne CRLF et BOM.
FAKE_DOC = "\r\n".join([
    "﻿Fake Reference",
    "A small guide for tests.",
    "",
    "",
    "Table Of Contents",
    "This tab lists what follows, in order, so that you can jump around easily.",
    "Alpha Topic",
    "Beta Topic",
    "Missing Topic",
    "Feel free to ask questions if anything is unclear in this document.",
    "",
    "",
    "Alpha Topic",
    "Alpha body text explaining things.",
    "",
    "",
    "Sub Heading One",
    "Detail for the sub heading.",
    SEP,
    "",
    "",
    "Beta Topic",
    "Beta text with a table.",
    "\tRank",
    "\tS",
    "\tA",
    "\tValue",
    "\t+5%",
    "\t0%",
    "",
    SEP,
    "Second Page Title",
    "Text after the separator.",
    "Mechanics",
    "Detailed numbers.",
    "",
    "",
    "Document Tabs: Main Page | Mechanics",
    "",
    "",
    "Mechanics",
    "Effectiveness",
    "Speed Things",
    "Power Things",
    "Effectiveness",
    "Speed Things",
    "Speed is simple.",
    "Power Things",
    "Power is complex. The festive grey runner needs three recoveries.",
    "",
])


class SplitSectionsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.sections = docs.split_sections(FAKE_DOC, default_tab="Main Page")
        self.by_path = {" > ".join(s.path): s for s in self.sections}

    def test_paths(self) -> None:
        self.assertEqual(list(self.by_path), [
            "Main Page",
            "Main Page > Alpha Topic",
            "Main Page > Alpha Topic > Sub Heading One",
            "Main Page > Beta Topic",
            "Main Page > Beta Topic > Second Page Title",
            "Mechanics",
            "Mechanics > Effectiveness > Speed Things",
            "Mechanics > Power Things",
        ])

    def test_table_cells_are_joined(self) -> None:
        self.assertIn("Rank | S | A | Value | +5% | 0%", self.by_path["Main Page > Beta Topic"].text)

    def test_text_is_clean(self) -> None:
        alpha = self.by_path["Main Page > Alpha Topic"].text
        self.assertEqual(alpha, "Alpha body text explaining things.")
        self.assertNotIn(SEP, "".join(s.text for s in self.sections))
        self.assertNotIn("﻿", self.sections[0].text)
        self.assertIn("Fake Reference", self.sections[0].text)

    def test_keys_are_unique(self) -> None:
        sections = docs.split_sections("Title\r\nIntro.\r\n" + SEP + "\r\nSame\r\nOne.\r\n" + SEP
                                       + "\r\nSame\r\nTwo.\r\n", default_tab="Doc")
        keys = [s.key for s in sections]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(keys[-1], "Doc > Same #2")


class ImportDocumentTest(DbTestCase):
    def _import(self, text: str, version: str) -> dict:
        with db.transaction(self.db_path) as conn:
            return docs.import_document(conn, text, title="Fake Reference", version=version,
                                        source_date="2025-11-14", source_url="https://example.org/doc")

    def _sections(self) -> dict[str, dict]:
        rows = self.conn().execute("SELECT * FROM knowledge_notes WHERE level = 'source'").fetchall()
        return {r["section_key"]: dict(r) for r in rows}

    def test_first_import(self) -> None:
        summary = self._import(FAKE_DOC, "v1")
        self.assertEqual(summary["added"], 8)
        sections = self._sections()
        speed = sections["Mechanics > Effectiveness > Speed Things"]
        self.assertIsNone(speed["account_id"])
        self.assertEqual((speed["status"], speed["author"], speed["doc_version"]), ("document", "import", "v1"))
        self.assertEqual(speed["source_url"], "https://example.org/doc")

    def test_reimport_keeps_unchanged_and_replaces_modified(self) -> None:
        self._import(FAKE_DOC, "v1")
        before = self._sections()
        with db.transaction(self.db_path) as conn:
            fact_id = model.create_note(conn, level="fact", account_id=self.account_id, body="Trois récupérations",
                                        source_label="Fake Reference", status="document", author="player",
                                        source_note_id=before["Mechanics > Power Things"]["id"])
            other_fact = model.create_note(conn, level="fact", account_id=self.account_id, body="Vitesse",
                                           source_label="Fake Reference", status="document", author="player",
                                           source_note_id=before["Mechanics > Effectiveness > Speed Things"]["id"])
        changed = FAKE_DOC.replace("needs three recoveries", "needs four recoveries")
        changed = changed.replace("Detail for the sub heading.\r\n", "")
        summary = self._import(changed.replace("Sub Heading One\r\n", ""), "v2")
        self.assertEqual((summary["unchanged"], summary["modified"], summary["added"], summary["removed"]),
                         (6, 1, 0, 1))
        self.assertEqual(summary["flagged_facts"], 1)
        after = self._sections()
        for key in ("Mechanics > Effectiveness > Speed Things", "Mechanics > Power Things"):
            self.assertEqual(after[key]["id"], before[key]["id"])
        self.assertEqual(after["Mechanics > Power Things"]["doc_version"], "v2")
        self.assertIn("four", after["Mechanics > Power Things"]["body"])
        self.assertEqual(after["Main Page > Alpha Topic > Sub Heading One"]["state"], "stale")
        with db.transaction(self.db_path, write=False) as conn:
            self.assertIsNotNone(model.get_note(conn, fact_id, self.account_id)["review_reason"])
            self.assertIsNone(model.get_note(conn, other_fact, self.account_id)["review_reason"])
            self.assertEqual(model.search_notes(conn, "three", None, levels=("source",)), [])
            self.assertEqual(len(model.search_notes(conn, "four recoveries", None, levels=("source",))), 1)

    def test_reimport_same_version_is_idempotent(self) -> None:
        self._import(FAKE_DOC, "v1")
        summary = self._import(FAKE_DOC, "v1")
        self.assertEqual((summary["added"], summary["modified"], summary["removed"]), (0, 0, 0))

    def test_command_line(self) -> None:
        path = self.data_dir / "doc.txt"
        path.write_bytes(FAKE_DOC.encode("utf-8"))
        out = io.StringIO()
        with redirect_stdout(out):
            code = docs.main(["--db", str(self.db_path), "--title", "Fake Reference", "--version", "v1",
                              "--date", "2025-11-14", str(path)])
        self.assertEqual(code, 0)
        self.assertIn("8 ajoutée(s)", out.getvalue())
        self.assertEqual(len(self._sections()), 8)


REFDOC = os.environ.get("PADDOCK_TEST_REFDOC")


@unittest.skipUnless(REFDOC, "PADDOCK_TEST_REFDOC non défini")
class RealDocumentTest(DbTestCase):
    """Validation locale sur le vrai document (jamais dans le dépôt)."""

    def test_real_document(self) -> None:
        text = Path(REFDOC).read_text(encoding="utf-8-sig")
        with db.transaction(self.db_path) as conn:
            summary = docs.import_document(conn, text, title="Umamusume Global Reference Document",
                                           version="2025-11-14", source_date="2025-11-14")
            print(f"\nSections du vrai document : {summary['added']}")
            found = []
            for query in ("Christmas Oguri", "Oguri Cap (Christmas)"):
                rows = model.search_notes(conn, query, None, levels=("source",), limit=10)
                print(f"« {query} » : " + " ; ".join(json_path(r) for r in rows[:5]))
                found += [r for r in rows if "three recoveries" in r["body"] or "3 healing skills" in r["body"]]
        self.assertGreater(summary["added"], 100)
        self.assertTrue(found)


def json_path(row: dict) -> str:
    import json
    return " > ".join(json.loads(row["section_path"]))
