"""Outils du connecteur pour la base de connaissance (paddock.knowledge.tools)."""

from __future__ import annotations

import json

from paddock.core import db, toolkit
from paddock.core.toolkit import ToolContext, ToolError
from paddock.knowledge import docs, model, tools  # noqa: F401  (enregistre les kinds et outils)
from tests.support import DbTestCase
from tests.test_knowledge_docs import FAKE_DOC


class KnowledgeToolsTest(DbTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.other_id = self.add_account("autre")
        with db.transaction(self.db_path) as conn:
            docs.import_document(conn, FAKE_DOC, title="Fake Reference", version="v1", source_date="2025-11-14")

    def call(self, name: str, args: dict, account_id: int | None = None, write: bool | None = None) -> dict:
        tool = toolkit.TOOLS[name]
        with db.transaction(self.db_path, write=tool.write if write is None else write) as conn:
            result = tool.handler(ToolContext(conn, self.account_id if account_id is None else account_id), args)
        json.dumps(result)
        return result

    def kind_call(self, kind: str, method: str, *args, account_id: int | None = None):
        with db.transaction(self.db_path, write=False) as conn:
            ctx = ToolContext(conn, self.account_id if account_id is None else account_id)
            return getattr(toolkit.KINDS[kind], method)(ctx, *args)

    def create(self, account_id=None, **args) -> dict:
        base = {"level": "fact", "text": "La foulée factice démarre au virage final", "status": "guide",
                "source_label": "Essai", "links": [{"type": "skill", "key": "900001"}]}
        base.update(args)
        return self.call("note_create", base, account_id=account_id)

    def test_registered(self) -> None:
        self.assertEqual(toolkit.KINDS["note"].scope, "account")
        self.assertEqual(toolkit.KINDS["doc_section"].scope, "ref")
        for name in ("doc_search", "notes_for", "notes_to_review"):
            self.assertFalse(toolkit.TOOLS[name].write)
        for name in ("note_create", "note_update", "note_review"):
            self.assertTrue(toolkit.TOOLS[name].write)

    def test_doc_search(self) -> None:
        result = self.call("doc_search", {"query": "festive grey runner"})
        self.assertEqual(len(result["results"]), 1)
        hit = result["results"][0]
        self.assertEqual(hit["section_path"], ["Mechanics", "Power Things"])
        self.assertEqual((hit["doc_title"], hit["doc_version"]), ("Fake Reference", "v1"))
        self.assertIn("[festive]", hit["excerpt"])
        self.assertLessEqual(len(hit["excerpt"]), tools.EXCERPT_CHARS + 1)
        self.assertEqual(result["documents"][0]["version"], "v1")
        with self.assertRaises(ToolError):
            self.call("doc_search", {"query": " "})

    def test_doc_section_kind(self) -> None:
        listed = self.kind_call("doc_section", "list", {"doc_title": "Fake Reference"}, 0, 3)
        self.assertEqual(listed["total"], 8)
        self.assertEqual(len(listed["items"]), 3)
        section = self.kind_call("doc_section", "get", listed["items"][1]["id"])
        self.assertIn("Alpha body text", section["text"])
        found = self.kind_call("doc_section", "search", "recoveries", 5)
        self.assertEqual(found[0]["kind"], "doc_section")

    def test_note_create_by_claude_is_to_validate(self) -> None:
        note = self.create()["note"]
        self.assertEqual((note["state"], note["author"]), ("to_validate", "claude"))
        self.assertEqual(note["links"], [{"type": "skill", "key": "900001", "name": None}])
        with self.assertRaises(ToolError):
            self.create(level="source")
        with self.assertRaises(ToolError):
            self.create(status="sûr")
        with self.assertRaises(ToolError):
            self.create(source_label="")

    def test_note_create_from_a_section(self) -> None:
        section = self.call("doc_search", {"query": "festive"})["results"][0]
        note = self.create(source_section_id=section["id"], status="document")["note"]
        self.assertEqual(note["source_note_id"], section["id"])
        # Essai de bout en bout : la réponse nommait source_note_id ce que l'outil reçoit en source_section_id, et
        # la date et l'adresse de la section n'étaient pas reprises.
        self.assertEqual(note["source_section_id"], section["id"])
        self.assertEqual(note["source"]["date"], "2025-11-14")
        own = self.create(source_section_id=section["id"], source_date="2025-12-01")["note"]
        self.assertEqual(own["source"]["date"], "2025-12-01")
        with self.assertRaises(ToolError):
            self.create(source_section_id=note["id"])

    def test_links_carry_reference_names(self) -> None:
        from paddock.ref.importer import import_master
        from tests.test_ref_fixtures import write_master
        import_master(self.db_path, write_master(self.data_dir / "master.mdb"))
        links = [{"type": "skill", "key": 290001}, {"type": "uma", "key": 900101}, {"type": "uma", "key": 9001},
                 {"type": "cm", "key": 22}, {"type": "support_card", "key": 30901}, {"type": "general", "key": "x"},
                 {"type": "skill", "key": 1}]
        note = self.create(links=links)["note"]
        names = {(link["type"], link["key"]): link["name"] for link in note["links"]}
        self.assertEqual(names[("skill", "290001")], "Front Push")
        self.assertEqual(names[("uma", "900101")], "[Dawn Test] Alpha Runner")
        self.assertEqual(names[("uma", "9001")], "Alpha Runner")
        self.assertEqual(names[("cm", "22")], "Test Cup")
        self.assertEqual(names[("support_card", "30901")], "[Test Card] Beta Comet")
        self.assertIsNone(names[("general", "x")])
        self.assertIsNone(names[("skill", "1")])
        listed = self.kind_call("note", "get", note["id"])
        self.assertEqual({link["name"] for link in listed["links"]} - {None}, set(names.values()) - {None})

    def test_note_kind_is_scoped_to_account(self) -> None:
        mine = self.create()["note"]
        theirs = self.create(account_id=self.other_id, text="Note factice de l'autre compte")["note"]
        with db.transaction(self.db_path) as conn:
            common = model.create_note(conn, level="fact", account_id=None, body="Note factice commune",
                                       source_label="x", status="document", author="import")
        listed = self.kind_call("note", "list", {}, 0, 25)
        self.assertEqual(sorted(n["id"] for n in listed["items"]), sorted([mine["id"], common]))
        self.assertEqual(listed["total"], 2)
        got = self.kind_call("note", "get", common)
        self.assertEqual((got["scope"], got["scope_label"]), ("shared", "commune"))
        mine_got = self.kind_call("note", "get", mine["id"])
        self.assertEqual((mine_got["scope"], mine_got["scope_label"]), ("account", "compte"))
        with self.assertRaises(ToolError):
            self.kind_call("note", "get", theirs["id"])
        found = self.kind_call("note", "search", "factice", 10)
        self.assertNotIn(theirs["id"], [f["id"] for f in found])
        self.assertEqual(self.kind_call("note", "list", {"object_type": "skill", "object_key": "900001"}, 0, 5)
                         ["total"], 1)
        self.assertEqual(self.kind_call("note", "list", {"query": "virage"}, 0, 5)["total"], 1)
        with self.assertRaises(ToolError):
            toolkit.KINDS["note"].list(ToolContext(self.conn(), None), {}, 0, 5)

    def test_note_update(self) -> None:
        note = self.create()["note"]
        self.call("note_review", {"id": note["id"], "verdict": "still_true"})
        updated = self.call("note_update", {"id": note["id"], "text": "Texte corrigé",
                                            "base_updated_at": note["updated_at"]})["note"]
        self.assertEqual(updated["text"], "Texte corrigé")
        self.assertEqual(updated["state"], "to_validate")
        with self.assertRaises(toolkit.Conflict):
            self.call("note_update", {"id": note["id"], "text": "x", "base_updated_at": "2000-01-01T00:00:00Z"})
        with self.assertRaises(toolkit.NotFound):
            self.call("note_update", {"id": note["id"], "text": "x"}, account_id=self.other_id)
        with self.assertRaises(ToolError):
            self.call("note_update", {"id": note["id"], "state": "validated"})

    def test_note_review_and_queue(self) -> None:
        note = self.create(links=[{"type": "cm", "key": "cm-test"}])["note"]
        queue = self.call("notes_to_review", {"context": {"cm": "cm-test"}})
        self.assertEqual(queue["total"], 1)
        self.assertTrue(queue["items"][0]["in_context"])
        reviewed = self.call("note_review", {"id": note["id"], "verdict": "still_true"})["note"]
        self.assertEqual(reviewed["state"], "validated")
        self.assertEqual(self.call("notes_to_review", {})["total"], 0)
        with self.assertRaises(ToolError):
            self.call("note_review", {"id": note["id"], "verdict": "still_true"}, account_id=self.other_id)

    def test_notes_for(self) -> None:
        guide = self.create(status="guide")["note"]
        verified = self.create(status="verified_in_game", text="Relevé factice")["note"]
        for note in (guide, verified):
            self.call("note_review", {"id": note["id"], "verdict": "still_true"})
        self.create(links=[{"type": "uma", "key": "1001"}])
        result = self.call("notes_for", {"objects": [{"type": "skill", "key": 900001}]})
        self.assertEqual([n["id"] for n in result["items"]], [verified["id"], guide["id"]])
        self.assertEqual(result["items"][0]["age_days"], 0)
        self.assertEqual(result["items"][0]["state_label"], "validée")
        self.assertIn("due", result["items"][0])
        with self.assertRaises(ToolError):
            self.call("notes_for", {"objects": []})

    def test_long_text_is_bounded_in_lists(self) -> None:
        self.create(text="mot " * 2000)
        item = self.call("notes_for", {"objects": [{"type": "skill", "key": "900001"}]})["items"][0]
        self.assertTrue(item["truncated"])
        self.assertLessEqual(len(item["text"]), tools.LIST_TEXT_CHARS + 1)
