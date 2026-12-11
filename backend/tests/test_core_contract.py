"""Contrat des domaines, deuxième vague : contexte enrichi (db_path, is_admin), outils réservés aux administrateurs,
fraîcheur des kinds et crochets de l'outil overview, recherche renvoyant une liste ou un dict.

Vrai serveur uvicorn (tests/test_core_harness.py), deux comptes et un administrateur.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
import unittest

from paddock.core import accounts, throttle, toolkit
from paddock.core.toolkit import Kind, Tool, ToolContext
from tests.test_core_harness import ADMIN, Server, call_tool, mcp, oauth_tokens


async def _no_wait(_seconds: float) -> None:
    return None


SEEN: dict[str, object] = {}


def _list(ctx: ToolContext, filters: dict, offset: int, limit: int) -> dict:
    return {"items": [{"id": 1, "label": "objet"}], "total": 1}


def _get(ctx: ToolContext, ident) -> dict:
    return {"id": ident}


def _search_dict(ctx: ToolContext, query: str, limit: int) -> dict:
    return {"items": [{"kind": "contract_dict", "id": 1, "label": f"dict {query}", "snippet": ""}],
            "note": "ignorée par le socle"}


def _search_list(ctx: ToolContext, query: str, limit: int) -> list:
    return [{"kind": "contract_list", "id": 2, "label": f"liste {query}", "snippet": ""}]


def _freshness(ctx: ToolContext) -> dict:
    return {"imported_at": "2026-12-01T00:00:00Z", "source": "test"}


def _whoami(ctx: ToolContext, args: dict) -> dict:
    SEEN["db_path"] = ctx.db_path
    return {"account_id": ctx.account_id, "is_admin": ctx.is_admin, "has_db_path": ctx.db_path is not None}


def _hook(ctx: ToolContext) -> dict:
    return {"account_id": ctx.account_id}


def _broken_hook(ctx: ToolContext) -> dict:
    raise RuntimeError("panne")


KINDS = [
    Kind(name="contract_dict", scope="ref", description="kind de test (recherche en dict)", list=_list, get=_get,
         search=_search_dict, freshness=_freshness),
    Kind(name="contract_list", scope="ref", description="kind de test (recherche en liste)", list=_list, get=_get,
         search=_search_list),
]
TOOLS = [
    Tool(name="contract_whoami", description="contexte vu par un outil", input_schema={"type": "object"},
         handler=_whoami),
    Tool(name="contract_admin", description="outil réservé", input_schema={"type": "object"}, handler=_whoami,
         admin_only=True),
]


class ContractTest(unittest.TestCase):
    def setUp(self) -> None:
        pause, sleep = accounts.FAIL_PAUSE, throttle.sleep
        accounts.FAIL_PAUSE, throttle.sleep = 0, _no_wait
        self.addCleanup(setattr, accounts, "FAIL_PAUSE", pause)
        self.addCleanup(setattr, throttle, "sleep", sleep)
        for item in KINDS:
            toolkit.KINDS[item.name] = item
            self.addCleanup(toolkit.KINDS.pop, item.name, None)
        for item in TOOLS:
            toolkit.TOOLS[item.name] = item
            self.addCleanup(toolkit.TOOLS.pop, item.name, None)
        toolkit.OVERVIEW["contract_hook"] = _hook
        toolkit.OVERVIEW["contract_broken"] = _broken_hook
        self.addCleanup(toolkit.OVERVIEW.pop, "contract_hook", None)
        self.addCleanup(toolkit.OVERVIEW.pop, "contract_broken", None)
        self.server = Server()
        self.addCleanup(self.server.stop)
        self.server.add_user("alice", "alice-mot-de-passe")
        self.assertEqual(self.server.admin.call("PUT", "/api/admin/connector", {"enabled": True})[0], 200)
        browser = self.server.client()
        self.assertEqual(browser.login("alice", "alice-mot-de-passe"), 200)
        self.alice = oauth_tokens(self.server, browser, "alice", "alice-mot-de-passe")["access_token"]
        self.root = oauth_tokens(self.server, self.server.admin, *ADMIN)["access_token"]

    def test_context_carries_db_path_and_role(self) -> None:
        error, out = call_tool(self.server, self.alice, "contract_whoami")
        self.assertFalse(error, out)
        self.assertEqual((out["is_admin"], out["has_db_path"]), (False, True))
        self.assertEqual(SEEN["db_path"], self.server.db_path)
        self.assertTrue(call_tool(self.server, self.root, "contract_whoami")[1]["is_admin"])

    def test_admin_only_tool(self) -> None:
        names = {t["name"] for t in mcp(self.server, self.alice, "tools/list")[1]["result"]["tools"]}
        self.assertNotIn("contract_admin", names)
        error, message = call_tool(self.server, self.alice, "contract_admin")
        self.assertTrue(error)
        self.assertIn("administrateur", message)
        names = {t["name"] for t in mcp(self.server, self.root, "tools/list")[1]["result"]["tools"]}
        self.assertIn("contract_admin", names)
        error, out = call_tool(self.server, self.root, "contract_admin")
        self.assertFalse(error, out)
        self.assertTrue(out["is_admin"])
        with closing(sqlite3.connect(self.server.db_path)) as conn, conn:
            logged = conn.execute("SELECT ok, detail FROM mcp_log WHERE tool = 'contract_admin' ORDER BY id").fetchall()
        self.assertEqual([r[0] for r in logged], [0, 1])

    def test_overview_aggregates_freshness_and_hooks(self) -> None:
        error, out = call_tool(self.server, self.alice, "overview")
        self.assertFalse(error, out)
        self.assertEqual(out["kinds"]["contract_dict"]["freshness"], _freshness(None))
        self.assertNotIn("freshness", out["kinds"]["contract_list"])
        self.assertEqual(out["status"]["contract_hook"], {"account_id": out["account"]["id"]})
        self.assertIsNone(out["status"]["contract_broken"])
        self.assertNotIn("contract_admin", out["tools"])
        # Crochets des domaines branchés à l'intégration.
        self.assertIn("notes_to_review", out["status"])
        self.assertIn("watch", out["status"])
        self.assertIn("contract_admin", call_tool(self.server, self.root, "overview")[1]["tools"])

    def test_search_accepts_list_or_dict(self) -> None:
        error, out = call_tool(self.server, self.alice, "search",
                               {"query": "x", "kinds": ["contract_dict", "contract_list"]})
        self.assertFalse(error, out)
        self.assertEqual([r["label"] for r in out["results"]], ["dict x", "liste x"])


class SearchMergeTest(unittest.TestCase):
    def test_each_kind_gets_its_share(self) -> None:
        # Essai de bout en bout : le nom d'une uma renvoyait 24 sections du document et aucune uma, aucun vétéran (les
        # résultats étaient pris kind après kind dans l'ordre alphabétique).
        from paddock.core import mcp
        per_kind = [("a", [{"id": i} for i in range(30)]), ("b", [{"id": "b1"}, {"id": "b2"}]), ("c", [])]
        merged, counts = mcp.merge_search(per_kind, 5)
        self.assertEqual([r["id"] for r in merged], [0, "b1", 1, "b2", 2])
        self.assertEqual(counts, {"a": 30, "b": 2, "c": 0})
        merged, _ = mcp.merge_search(per_kind, 50)
        self.assertEqual(len(merged), 32)


class SearchItemsTest(unittest.TestCase):
    def test_normalisation(self) -> None:
        self.assertEqual(toolkit.search_items([{"id": 1}]), [{"id": 1}])
        self.assertEqual(toolkit.search_items({"items": [{"id": 2}], "total": 1}), [{"id": 2}])
        self.assertEqual(toolkit.search_items(None), [])


if __name__ == "__main__":
    unittest.main()
