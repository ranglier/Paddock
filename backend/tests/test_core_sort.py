"""Contrat des tris (core/toolkit.py) : déclaration Kind.sorts, validation de la clé et du sens, ordre SQL et Python
stable, exposition par le pont HTTP, par le connecteur MCP (list, tools/list, overview) et dans le guide.

Vrai serveur uvicorn (tests/test_core_harness.py), deux comptes : un tri ne fait jamais sortir les lignes d'un
autre compte.
"""

from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing

from paddock.core import accounts, guide, throttle, toolkit
from paddock.core.toolkit import Kind, Sort, SortChoice, ToolContext, ToolError
from tests.test_core_harness import Server, call_tool, mcp, oauth_tokens


async def _no_wait(_seconds: float) -> None:
    return None


ORDER = {"label": "s.label COLLATE NOCASE", "score": "s.score"}


def _list(ctx: ToolContext, filters: dict, offset: int, limit: int, sort: SortChoice | None = None) -> dict:
    account = toolkit.require_account(ctx)
    order = toolkit.sql_order(sort, ORDER, "s.id", default="s.id")
    rows = ctx.conn.execute(f"SELECT id, label, score FROM sort_items s WHERE account_id = ? ORDER BY {order} "
                            "LIMIT ? OFFSET ?", (account, limit, offset)).fetchall()
    total = ctx.conn.execute("SELECT COUNT(*) FROM sort_items WHERE account_id = ?", (account,)).fetchone()[0]
    return {"items": [dict(r) for r in rows], "total": total}


SORTED = Kind(name="sort_item", scope="account", description="objets triables", list=_list,
              get=lambda ctx, ident: {"id": ident},
              sorts=(Sort("label", "Nom"), Sort("score", "Score", "desc"),
                     Sort("apt_x", "Aptitude X", "desc", group="Aptitude")))
UNSORTED = Kind(name="sort_none", scope="ref", description="sans tri",
                list=lambda ctx, filters, offset, limit: {"items": [], "total": 0}, get=lambda ctx, ident: {})


class ResolveTest(unittest.TestCase):
    def test_no_sort_keeps_default(self) -> None:
        self.assertIsNone(toolkit.resolve_sort(SORTED, None, None))
        self.assertIsNone(toolkit.resolve_sort(SORTED, "", ""))

    def test_default_and_explicit_direction(self) -> None:
        self.assertEqual(toolkit.resolve_sort(SORTED, "score", None), SortChoice("score", "desc", "Score"))
        self.assertEqual(toolkit.resolve_sort(SORTED, "score", "asc").direction, "asc")
        self.assertEqual(toolkit.resolve_sort(SORTED, "label", "DESC").direction, "desc")

    def test_unknown_key_is_an_error(self) -> None:
        with self.assertRaises(ToolError) as caught:
            toolkit.resolve_sort(SORTED, "score; DROP TABLE users", None)
        self.assertIn("Tri inconnu", str(caught.exception))
        self.assertIn("label, score", str(caught.exception))
        with self.assertRaises(ToolError) as caught:
            toolkit.resolve_sort(UNSORTED, "label", None)
        self.assertIn("aucun", str(caught.exception))

    def test_bad_direction(self) -> None:
        for direction in ("up", 1, "asc desc"):
            with self.assertRaises(ToolError):
                toolkit.resolve_sort(SORTED, "label", direction)
        with self.assertRaises(ToolError):
            toolkit.resolve_sort(SORTED, None, "asc")

    def test_register_checks_declarations(self) -> None:
        for sorts in ((Sort("a", "A"), Sort("a", "B")), (Sort("a", "A", "haut"),), (Sort("a b", "A"),)):
            kind = Kind(name="sort_bad", scope="ref", description="", list=_list, get=lambda c, i: {}, sorts=sorts)
            with self.assertRaises(ValueError):
                toolkit.register_kind(kind)
            self.assertNotIn("sort_bad", toolkit.KINDS)

    def test_describe(self) -> None:
        self.assertEqual(toolkit.describe_sorts(SORTED)[2],
                         {"key": "apt_x", "label": "Aptitude X", "direction": "desc", "group": "Aptitude"})
        self.assertEqual(toolkit.describe_sorts(UNSORTED), [])


class OrderHelpersTest(unittest.TestCase):
    def test_sql_order(self) -> None:
        self.assertEqual(toolkit.sql_order(None, ORDER, "s.id", default="s.id"), "s.id")
        self.assertEqual(toolkit.sql_order(SortChoice("score", "desc", "Score"), ORDER, "s.id", default="s.id"),
                         "s.score DESC NULLS LAST, s.id")
        with self.assertRaises(ToolError):
            toolkit.sql_order(SortChoice("apt_x", "asc", "Aptitude X"), ORDER, "s.id", default="s.id")
        several = {"name": ("a.name COLLATE NOCASE", "s.label")}
        self.assertEqual(toolkit.sql_order(SortChoice("name", "desc", "Nom"), several, "s.id", default="s.id"),
                         "a.name COLLATE NOCASE DESC NULLS LAST, s.label DESC NULLS LAST, s.id")

    def test_sort_items_is_stable_with_nulls_last(self) -> None:
        items = [{"id": 4, "v": 1}, {"id": 1, "v": None}, {"id": 3, "v": 2}, {"id": 2, "v": 1}]
        keys = {"v": lambda i: i["v"]}
        asc = toolkit.sort_items(items, SortChoice("v", "asc", "V"), keys, lambda i: i["id"])
        self.assertEqual([i["id"] for i in asc], [2, 4, 3, 1])
        desc = toolkit.sort_items(items, SortChoice("v", "desc", "V"), keys, lambda i: i["id"])
        self.assertEqual([i["id"] for i in desc], [3, 2, 4, 1])
        self.assertEqual(toolkit.sort_items(items, None, keys, lambda i: i["id"]), items)


class ExposureTest(unittest.TestCase):
    def setUp(self) -> None:
        pause, sleep = accounts.FAIL_PAUSE, throttle.sleep
        accounts.FAIL_PAUSE, throttle.sleep = 0, _no_wait
        self.addCleanup(setattr, accounts, "FAIL_PAUSE", pause)
        self.addCleanup(setattr, throttle, "sleep", sleep)
        for kind in (SORTED, UNSORTED):
            toolkit.KINDS[kind.name] = kind
            self.addCleanup(toolkit.KINDS.pop, kind.name, None)
        self.server = Server()
        self.addCleanup(self.server.stop)
        self.ids = {name: self.server.add_user(name, f"{name}-mot-de-passe") for name in ("alice", "bob")}
        with closing(sqlite3.connect(self.server.db_path)) as conn, conn:
            conn.execute("CREATE TABLE sort_items (id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL, "
                         "label TEXT NOT NULL, score INTEGER)")
            rows = [("delta", 30), ("Alpha", 10), ("charlie", None), ("bravo", 30), ("echo", 20)]
            conn.executemany("INSERT INTO sort_items (account_id, label, score) VALUES (?, ?, ?)",
                             [(self.ids["alice"], label, score) for label, score in rows])
            conn.executemany("INSERT INTO sort_items (account_id, label, score) VALUES (?, ?, ?)",
                             [(self.ids["bob"], "aaa bob", 99), (self.ids["bob"], "zzz bob", 0)])
        self.browser = self.server.client()
        self.assertEqual(self.browser.login("alice", "alice-mot-de-passe"), 200)

    def labels(self, out: dict) -> list[str]:
        return [i["label"] for i in out["items"]]

    def test_bridge_sorts_and_paginates(self) -> None:
        status, out, _ = self.browser.call("GET", "/api/k/sort_item")
        self.assertEqual(status, 200, out)
        self.assertEqual(self.labels(out), ["delta", "Alpha", "charlie", "bravo", "echo"])   # ordre inchangé
        self.assertIsNone(out["sort"])
        status, out, _ = self.browser.call("GET", "/api/k/sort_item?sort=label")
        self.assertEqual(self.labels(out), ["Alpha", "bravo", "charlie", "delta", "echo"])
        self.assertEqual(out["sort"], {"key": "label", "direction": "asc", "label": "Nom"})
        status, out, _ = self.browser.call("GET", "/api/k/sort_item?sort=score")
        self.assertEqual(self.labels(out), ["delta", "bravo", "echo", "Alpha", "charlie"])   # égalité : id
        seen = []
        for offset in range(0, 5, 2):
            page = self.browser.call("GET", f"/api/k/sort_item?sort=score&direction=asc&offset={offset}&limit=2")[1]
            seen += self.labels(page)
        self.assertEqual(seen, ["Alpha", "echo", "delta", "bravo", "charlie"])
        self.assertNotIn("bob", " ".join(seen))

    def test_bridge_errors(self) -> None:
        status, out, _ = self.browser.call("GET", "/api/k/sort_item?sort=inconnu")
        self.assertEqual(status, 400)
        self.assertIn("Tri inconnu", out["detail"])
        self.assertEqual(self.browser.call("GET", "/api/k/sort_item?sort=label&direction=haut")[0], 400)
        self.assertEqual(self.browser.call("GET", "/api/k/sort_none?sort=label")[0], 400)

    def test_registry(self) -> None:
        kinds = {k["name"]: k for k in self.browser.call("GET", "/api/registry")[1]["kinds"]}
        self.assertEqual([s["key"] for s in kinds["sort_item"]["sorts"]], ["label", "score", "apt_x"])
        self.assertEqual(kinds["sort_item"]["sorts"][1]["direction"], "desc")
        self.assertEqual(kinds["sort_none"]["sorts"], [])

    def test_mcp_list_and_schema(self) -> None:
        self.assertEqual(self.server.admin.call("PUT", "/api/admin/connector", {"enabled": True})[0], 200)
        token = oauth_tokens(self.server, self.browser, "alice", "alice-mot-de-passe")["access_token"]
        error, out = call_tool(self.server, token, "list", {"kind": "sort_item", "sort": "label",
                                                            "direction": "desc", "limit": 3})
        self.assertFalse(error, out)
        self.assertEqual(self.labels(out), ["echo", "delta", "charlie"])
        self.assertEqual(out["sort"]["direction"], "desc")
        error, message = call_tool(self.server, token, "list", {"kind": "sort_item", "sort": "x"})
        self.assertTrue(error)
        self.assertIn("Tri inconnu", message)
        tools = {t["name"]: t for t in mcp(self.server, token, "tools/list")[1]["result"]["tools"]}
        props = tools["list"]["inputSchema"]["properties"]
        self.assertEqual(props["direction"]["enum"], ["asc", "desc"])
        self.assertIn("sort", props)
        self.assertIn("tri", tools["list"]["description"])
        error, out = call_tool(self.server, token, "overview")
        self.assertEqual(out["kinds"]["sort_item"]["sorts"], ["label", "score", "apt_x"])

    def test_guide_lists_sorts(self) -> None:
        text = guide.guide_text()
        self.assertIn("tri score : Score (décroissant par défaut)", text)
        self.assertIn("tri label : Nom (croissant par défaut)", text)
