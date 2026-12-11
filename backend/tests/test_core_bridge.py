"""Pont HTTP générique entre l'interface et les registres (core/bridge.py) : mêmes règles que le connecteur, compte
de la session. Vrai serveur uvicorn, deux comptes et un administrateur."""

from __future__ import annotations

import sqlite3
from contextlib import closing
import unittest
import urllib.parse

from paddock.core import accounts, throttle, toolkit
from paddock.core.toolkit import Kind, Tool, ToolContext, ToolError
from tests.test_core_connector import READ_ONLY_TOOL, TEST_KIND, WRITE_TOOL
from tests.test_core_harness import Server


async def _no_wait(_seconds: float) -> None:
    return None


def _failing(ctx: ToolContext, args: dict) -> dict:
    raise ToolError("Argument refusé : x manquant")


def _whoami(ctx: ToolContext, args: dict) -> dict:
    return {"account_id": ctx.account_id, "is_admin": ctx.is_admin, "args": args}


FILTERED = Kind(name="bridge_filtered", scope="ref", description="kind filtré",
                list=lambda ctx, filters, offset, limit: {"items": [{"filters": filters, "offset": offset,
                                                                     "limit": limit}], "total": 1},
                get=lambda ctx, ident: {"id": ident}, filters={"name": "nom contient"})
EXTRA_TOOLS = [
    Tool(name="bridge_fail", description="échoue", input_schema={"type": "object"}, handler=_failing),
    Tool(name="bridge_admin", description="réservé", input_schema={"type": "object"}, handler=_whoami,
         admin_only=True),
    Tool(name="bridge_whoami", description="contexte", input_schema={"type": "object"}, handler=_whoami),
]


class BridgeTest(unittest.TestCase):
    def setUp(self) -> None:
        pause, sleep = accounts.FAIL_PAUSE, throttle.sleep
        accounts.FAIL_PAUSE, throttle.sleep = 0, _no_wait
        self.addCleanup(setattr, accounts, "FAIL_PAUSE", pause)
        self.addCleanup(setattr, throttle, "sleep", sleep)
        for registry, item in ((toolkit.KINDS, TEST_KIND), (toolkit.KINDS, FILTERED),
                               (toolkit.TOOLS, READ_ONLY_TOOL), (toolkit.TOOLS, WRITE_TOOL),
                               *((toolkit.TOOLS, t) for t in EXTRA_TOOLS)):
            registry[item.name] = item
            self.addCleanup(registry.pop, item.name, None)
        self.server = Server()
        self.addCleanup(self.server.stop)
        with closing(sqlite3.connect(self.server.db_path)) as conn, conn:
            conn.execute("CREATE TABLE test_items (id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL "
                         "REFERENCES users(id) ON DELETE CASCADE, label TEXT NOT NULL)")
        self.ids = {name: self.server.add_user(name, f"{name}-mot-de-passe") for name in ("alice", "bob")}
        with closing(sqlite3.connect(self.server.db_path)) as conn, conn:
            conn.executemany("INSERT INTO test_items (account_id, label) VALUES (?, ?)",
                             [(self.ids["alice"], "pomme alice"), (self.ids["alice"], "poire alice"),
                              (self.ids["bob"], "pomme bob")])
        self.users = {}
        for name in ("alice", "bob"):
            browser = self.server.client()
            self.assertEqual(browser.login(name, f"{name}-mot-de-passe"), 200)
            self.users[name] = browser

    def test_session_required(self) -> None:
        anonymous = self.server.client()
        for path in ("/api/k/test_item", "/api/search?q=pomme", "/api/registry"):
            self.assertEqual(anonymous.call("GET", path)[0], 401, path)
        self.assertEqual(anonymous.call("POST", "/api/t/test_write", {"label": "x"})[0], 401)

    def test_each_account_sees_its_own_data(self) -> None:
        status, out, _ = self.users["alice"].call("GET", "/api/k/test_item")
        self.assertEqual(status, 200, out)
        self.assertEqual(sorted(i["label"] for i in out["items"]), ["poire alice", "pomme alice"])
        self.assertEqual(out["total"], 2)
        status, out, _ = self.users["bob"].call("GET", "/api/k/test_item?account_id=" + str(self.ids["alice"]))
        self.assertEqual(status, 400)   # filtre inconnu, jamais de compte par paramètre
        status, out, _ = self.users["bob"].call("GET", "/api/k/test_item")
        self.assertEqual([i["label"] for i in out["items"]], ["pomme bob"])
        alice_item = next(i["id"] for i in self.users["alice"].call("GET", "/api/k/test_item")[1]["items"])
        self.assertEqual(self.users["alice"].call("GET", f"/api/k/test_item/{alice_item}")[1]["label"],
                         "pomme alice")
        status, out, _ = self.users["bob"].call("GET", f"/api/k/test_item/{alice_item}")
        self.assertEqual(status, 400)
        self.assertIn("introuvable", out["detail"])
        status, out, _ = self.users["bob"].call("GET", "/api/search?q=pomme")
        self.assertEqual([r["label"] for r in out["items"]], ["pomme bob"])
        status, out, _ = self.users["alice"].call("GET", "/api/search?q=pomme&kinds=test_item&limit=1")
        self.assertEqual([r["label"] for r in out["items"]], ["pomme alice"])

    def test_filters_and_pagination(self) -> None:
        query = urllib.parse.urlencode({"name": "pomme", "offset": 3, "limit": 500})
        status, out, _ = self.users["alice"].call("GET", f"/api/k/bridge_filtered?{query}")
        self.assertEqual(status, 200, out)
        self.assertEqual(out["items"][0], {"filters": {"name": "pomme"}, "offset": 3, "limit": toolkit.MAX_LIMIT})
        self.assertEqual((out["offset"], out["limit"]), (3, toolkit.MAX_LIMIT))
        self.assertEqual(self.users["alice"].call("GET", "/api/k/bridge_filtered?offset=x")[0], 400)

    def test_unknown_kind_or_tool(self) -> None:
        status, out, _ = self.users["alice"].call("GET", "/api/k/inconnu")
        self.assertEqual(status, 404)
        self.assertIn("inconnu", out["detail"])
        self.assertEqual(self.users["alice"].call("GET", "/api/k/inconnu/1")[0], 404)
        self.assertEqual(self.users["alice"].call("POST", "/api/t/inconnu", {})[0], 404)

    def test_tools(self) -> None:
        status, out, _ = self.users["alice"].call("POST", "/api/t/test_write", {"label": "nouveau"})
        self.assertEqual(status, 200, out)
        with closing(sqlite3.connect(self.server.db_path)) as conn, conn:
            row = conn.execute("SELECT account_id, label FROM test_items WHERE id = ?", (out["id"],)).fetchone()
        self.assertEqual(row, (self.ids["alice"], "nouveau"))
        status, out, _ = self.users["alice"].call("POST", "/api/t/test_sneaky", {})
        self.assertEqual(status, 500)
        self.assertIn("lecture seule", out["detail"])
        status, out, _ = self.users["alice"].call("POST", "/api/t/bridge_fail", {})
        self.assertEqual((status, out["detail"]), (400, "Argument refusé : x manquant"))
        status, out, _ = self.users["bob"].call("POST", "/api/t/bridge_whoami", {"account_id": self.ids["alice"]})
        self.assertEqual(out["account_id"], self.ids["bob"])
        self.assertEqual(self.users["alice"].call("POST", "/api/t/bridge_whoami", [1])[0], 400)

    def test_origin_checked_for_tools(self) -> None:
        status, _, _ = self.users["alice"].call("POST", "/api/t/test_write", {"label": "x"}, origin=None)
        self.assertEqual(status, 403)
        status, _, _ = self.users["alice"].call("POST", "/api/t/test_write", {"label": "x"},
                                                origin="https://ailleurs.example")
        self.assertEqual(status, 403)

    def test_admin_only(self) -> None:
        status, out, _ = self.users["alice"].call("POST", "/api/t/bridge_admin", {})
        self.assertEqual(status, 403)
        self.assertIn("administrateur", out["detail"])
        status, out, _ = self.server.admin.call("POST", "/api/t/bridge_admin", {})
        self.assertEqual((status, out["is_admin"]), (200, True))
        names = {t["name"] for t in self.users["alice"].call("GET", "/api/registry")[1]["tools"]}
        self.assertNotIn("bridge_admin", names)
        names = {t["name"] for t in self.server.admin.call("GET", "/api/registry")[1]["tools"]}
        self.assertIn("bridge_admin", names)

    def test_registry_and_overview(self) -> None:
        status, out, _ = self.users["alice"].call("GET", "/api/registry")
        self.assertEqual(status, 200)
        kinds = {k["name"]: k for k in out["kinds"]}
        self.assertEqual(kinds["test_item"]["scope"], "account")
        self.assertEqual(kinds["bridge_filtered"]["filters"], {"name": "nom contient"})
        tools = {t["name"]: t for t in out["tools"]}
        self.assertTrue(tools["test_write"]["write"])
        self.assertFalse(tools["test_sneaky"]["write"])
        self.assertIn("input_schema", tools["test_write"])
        status, out, _ = self.users["bob"].call("GET", "/api/overview")
        self.assertEqual(status, 200)
        self.assertEqual(out["account"]["username"], "bob")
        self.assertEqual(out["kinds"]["test_item"]["total"], 1)
        self.assertIn("status", out)


if __name__ == "__main__":
    unittest.main()


class ErrorKindsTest(unittest.TestCase):
    """Intégration C3 : « introuvable » et « conflit de révision » donnent 404 et 409 par le pont, une erreur d'outil
    lisible par le connecteur."""

    def setUp(self) -> None:
        def missing(ctx, args):
            raise toolkit.NotFound("Objet introuvable dans ce compte")

        def conflict(ctx, args):
            raise toolkit.Conflict("Révision périmée : relisez l'objet")
        tools = [Tool(name="bridge_missing", description="introuvable", input_schema={"type": "object"},
                      handler=missing),
                 Tool(name="bridge_conflict", description="conflit", input_schema={"type": "object"},
                      handler=conflict, write=True)]
        for tool in tools:
            toolkit.TOOLS[tool.name] = tool
            self.addCleanup(toolkit.TOOLS.pop, tool.name, None)
        self.server = Server()
        self.addCleanup(self.server.stop)

    def test_status_codes_and_mcp(self) -> None:
        from tests.test_core_harness import call_tool, oauth_tokens
        self.assertTrue(issubclass(toolkit.NotFound, ToolError))
        self.assertTrue(issubclass(toolkit.Conflict, ToolError))
        status, out, _ = self.server.admin.call("POST", "/api/t/bridge_missing", {})
        self.assertEqual((status, out["detail"]), (404, "Objet introuvable dans ce compte"))
        status, out, _ = self.server.admin.call("POST", "/api/t/bridge_conflict", {})
        self.assertEqual((status, out["detail"]), (409, "Révision périmée : relisez l'objet"))
        self.server.admin.call("PUT", "/api/admin/connector", {"enabled": True})
        token = oauth_tokens(self.server, self.server.admin, "admin", "admin-mot-de-passe")["access_token"]
        self.assertEqual(call_tool(self.server, token, "bridge_missing"), (True, "Objet introuvable dans ce compte"))
        self.assertEqual(call_tool(self.server, token, "bridge_conflict"),
                         (True, "Révision périmée : relisez l'objet"))
