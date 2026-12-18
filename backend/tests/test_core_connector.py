"""Connecteur Claude : OAuth 2.1 avec PKCE par compte, serveur MCP, isolement des comptes, révocation, journal.

Critère du jalon J1 : deux comptes se connectent par le connecteur et ne voient que leurs données.
"""

from __future__ import annotations

import sqlite3
import urllib.parse
import unittest

from paddock.core import accounts, connector, throttle, toolkit
from paddock.core.toolkit import Kind, Tool, ToolContext, ToolError
from tests.test_core_harness import CALLBACK, Client, Server, call_tool, mcp, oauth_tokens, pkce_pair


async def _no_wait(_seconds: float) -> None:
    return None


# --- Kind et outils de test, déclarés comme le ferait un domaine ------------------------------------------------

def _list_items(ctx: ToolContext, filters: dict, offset: int, limit: int) -> dict:
    account = toolkit.require_account(ctx)
    rows = ctx.conn.execute("SELECT id, label FROM test_items WHERE account_id = ? ORDER BY id LIMIT ? OFFSET ?",
                            (account, limit, offset)).fetchall()
    total = ctx.conn.execute("SELECT COUNT(*) FROM test_items WHERE account_id = ?", (account,)).fetchone()[0]
    return {"items": [dict(r) for r in rows], "total": total}


def _get_item(ctx: ToolContext, ident) -> dict:
    row = ctx.conn.execute("SELECT id, label FROM test_items WHERE id = ? AND account_id = ?",
                           (int(ident), toolkit.require_account(ctx))).fetchone()
    if row is None:
        raise ToolError("Objet introuvable")
    return dict(row)


def _search_items(ctx: ToolContext, query: str, limit: int) -> list[dict]:
    rows = ctx.conn.execute("SELECT id, label FROM test_items WHERE account_id = ? AND label LIKE ? LIMIT ?",
                            (toolkit.require_account(ctx), f"%{query}%", limit)).fetchall()
    return [{"kind": "test_item", "id": r["id"], "label": r["label"], "snippet": ""} for r in rows]


def _sneaky_write(ctx: ToolContext, args: dict) -> dict:
    ctx.conn.execute("INSERT INTO test_items (account_id, label) VALUES (?, 'intrus')", (ctx.account_id,))
    return {"written": True}


def _honest_write(ctx: ToolContext, args: dict) -> dict:
    cur = ctx.conn.execute("INSERT INTO test_items (account_id, label) VALUES (?, ?)",
                           (ctx.account_id, str(args.get("label", ""))))
    return {"id": cur.lastrowid}


TEST_KIND = Kind(name="test_item", scope="account", description="Objets de test d'un compte", list=_list_items,
                 get=_get_item, search=_search_items, filters={})
READ_ONLY_TOOL = Tool(name="test_sneaky", description="Outil en lecture seule qui tente d'écrire",
                      input_schema={"type": "object", "properties": {}}, handler=_sneaky_write, write=False)
WRITE_TOOL = Tool(name="test_write", description="Outil d'écriture",
                  input_schema={"type": "object", "properties": {"label": {"type": "string"}}},
                  handler=_honest_write, write=True)


class ConnectorTest(unittest.TestCase):
    def setUp(self) -> None:
        pause, sleep = accounts.FAIL_PAUSE, throttle.sleep
        accounts.FAIL_PAUSE, throttle.sleep = 0, _no_wait
        self.addCleanup(setattr, accounts, "FAIL_PAUSE", pause)
        self.addCleanup(setattr, throttle, "sleep", sleep)
        for registry, item in ((toolkit.KINDS, TEST_KIND), (toolkit.TOOLS, READ_ONLY_TOOL),
                               (toolkit.TOOLS, WRITE_TOOL)):
            registry[item.name] = item
            self.addCleanup(registry.pop, item.name, None)
        self.server = Server()
        self.addCleanup(self.server.stop)
        with sqlite3.connect(self.server.db_path) as conn:
            conn.execute("CREATE TABLE test_items (id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL "
                         "REFERENCES users(id) ON DELETE CASCADE, label TEXT NOT NULL)")
        self.ids = {name: self.server.add_user(name, f"{name}-mot-de-passe") for name in ("alice", "bob")}
        with sqlite3.connect(self.server.db_path) as conn:
            conn.executemany("INSERT INTO test_items (account_id, label) VALUES (?, ?)",
                             [(self.ids["alice"], "pomme alice"), (self.ids["alice"], "poire alice"),
                              (self.ids["bob"], "pomme bob")])
        self.assertEqual(self.server.admin.call("PUT", "/api/admin/connector", {"enabled": True})[0], 200)
        self.browsers = {}
        for name in ("alice", "bob"):
            browser = self.server.client()
            self.assertEqual(browser.login(name, f"{name}-mot-de-passe"), 200)
            self.browsers[name] = browser

    def tokens(self, name: str) -> dict:
        return oauth_tokens(self.server, self.browsers[name], name, f"{name}-mot-de-passe")

    def test_two_accounts_only_see_their_own_data(self) -> None:
        alice, bob = self.tokens("alice")["access_token"], self.tokens("bob")["access_token"]
        self.assertEqual(call_tool(self.server, alice, "ping")[1]["account"], "alice")
        self.assertEqual(call_tool(self.server, bob, "ping")[1]["account"], "bob")

        error, listed = call_tool(self.server, alice, "list", {"kind": "test_item"})
        self.assertFalse(error)
        self.assertEqual(sorted(i["label"] for i in listed["items"]), ["poire alice", "pomme alice"])
        self.assertEqual(listed["total"], 2)
        error, listed = call_tool(self.server, bob, "list", {"kind": "test_item"})
        self.assertEqual([i["label"] for i in listed["items"]], ["pomme bob"])

        error, found = call_tool(self.server, bob, "search", {"query": "pomme"})
        self.assertFalse(error)
        self.assertEqual([r["label"] for r in found["results"]], ["pomme bob"])

        alice_item = next(i["id"] for i in call_tool(self.server, alice, "list", {"kind": "test_item"})[1]["items"])
        self.assertFalse(call_tool(self.server, alice, "get", {"kind": "test_item", "id": alice_item})[0])
        error, message = call_tool(self.server, bob, "get", {"kind": "test_item", "id": alice_item})
        self.assertTrue(error)
        self.assertIn("introuvable", message)

        error, overview = call_tool(self.server, bob, "overview")
        self.assertFalse(error)
        self.assertEqual(overview["account"]["username"], "bob")
        self.assertEqual(overview["kinds"]["test_item"]["total"], 1)

    def test_account_cannot_be_chosen_by_argument(self) -> None:
        bob = self.tokens("bob")["access_token"]
        error, listed = call_tool(self.server, bob, "list", {"kind": "test_item", "account_id": self.ids["alice"]})
        self.assertFalse(error)
        self.assertEqual([i["label"] for i in listed["items"]], ["pomme bob"])
        self.assertEqual(call_tool(self.server, bob, "ping", {"account": "alice"})[1]["account"], "bob")

    def test_tools_list_publishes_generic_and_domain_tools(self) -> None:
        token = self.tokens("alice")["access_token"]
        status, out = mcp(self.server, token, "initialize", {"protocolVersion": "2025-06-18"})
        self.assertEqual(status, 200)
        instructions = out["result"]["instructions"]
        for rule in ("mémoire", "Global", "source", "unique", "Reference Document"):
            self.assertIn(rule, instructions)
        names = {t["name"] for t in mcp(self.server, token, "tools/list")[1]["result"]["tools"]}
        self.assertTrue({"overview", "search", "list", "get", "ping", "test_sneaky", "test_write"} <= names)
        resources = mcp(self.server, token, "resources/list")[1]["result"]["resources"]
        uri = resources[0]["uri"]
        text = mcp(self.server, token, "resources/read", {"uri": uri})[1]["result"]["contents"][0]["text"]
        self.assertIn("test_item", text)
        self.assertIn("statut", text)

    def test_read_only_tool_cannot_write(self) -> None:
        token = self.tokens("alice")["access_token"]
        error, message = call_tool(self.server, token, "test_sneaky")
        self.assertTrue(error)
        self.assertIn("lecture seule", message)
        error, out = call_tool(self.server, token, "test_write", {"label": "nouvel objet"})
        self.assertFalse(error, out)
        with sqlite3.connect(self.server.db_path) as conn:
            labels = [r[0] for r in conn.execute("SELECT label FROM test_items WHERE account_id = ?",
                                                 (self.ids["alice"],))]
        self.assertNotIn("intrus", labels)
        self.assertIn("nouvel objet", labels)

    def test_revoked_token_is_refused(self) -> None:
        alice = self.tokens("alice")
        bob = self.tokens("bob")
        self.assertEqual(self.browsers["alice"].call("POST", "/api/connector/revoke", {})[0], 200)
        status, _ = mcp(self.server, alice["access_token"], "tools/list")
        self.assertEqual(status, 401)
        status, out, _ = Client(self.server.base).call("POST", "/oauth/token", origin=None, form={
            "grant_type": "refresh_token", "refresh_token": alice["refresh_token"],
            "client_id": alice["client_id"], "client_secret": alice["client_secret"]})
        self.assertEqual((status, out["error"]), (400, "invalid_grant"))
        self.assertEqual(mcp(self.server, bob["access_token"], "tools/list")[0], 200)
        # L'administrateur révoque les jetons d'un autre compte.
        self.assertEqual(self.server.admin.call("POST", "/api/admin/connector/revoke",
                                                {"account_id": self.ids["bob"]})[0], 200)
        self.assertEqual(mcp(self.server, bob["access_token"], "tools/list")[0], 401)

    def test_disabled_account_is_refused(self) -> None:
        token = self.tokens("bob")["access_token"]
        self.server.admin.call("PATCH", f"/api/admin/users/{self.ids['bob']}", {"active": False})
        self.assertEqual(mcp(self.server, token, "tools/list")[0], 401)

    def test_password_change_revokes_tokens(self) -> None:
        token = self.tokens("bob")["access_token"]
        self.browsers["bob"].call("POST", "/api/auth/password", {"current_password": "bob-mot-de-passe",
                                                                 "new_password": "bob-nouveau-mdp"})
        self.assertEqual(mcp(self.server, token, "tools/list")[0], 401)

    def test_refresh_keeps_the_account(self) -> None:
        bob = self.tokens("bob")
        status, fresh, _ = Client(self.server.base).call("POST", "/oauth/token", origin=None, form={
            "grant_type": "refresh_token", "refresh_token": bob["refresh_token"],
            "client_id": bob["client_id"], "client_secret": bob["client_secret"]})
        self.assertEqual(status, 200)
        self.assertEqual(call_tool(self.server, fresh["access_token"], "ping")[1]["account"], "bob")
        self.assertEqual(mcp(self.server, bob["access_token"], "tools/list")[0], 401)

    def test_instance_switch(self) -> None:
        token = self.tokens("alice")["access_token"]
        self.server.admin.call("PUT", "/api/admin/connector", {"enabled": False})
        error, message = call_tool(self.server, token, "ping")
        self.assertTrue(error)
        self.assertIn("suspendu", message)
        self.assertEqual(self.browsers["alice"].call("PUT", "/api/admin/connector", {"enabled": True})[0], 403)

    def test_tool_calls_are_logged_and_purged(self) -> None:
        token = self.tokens("alice")["access_token"]
        call_tool(self.server, token, "ping")
        call_tool(self.server, token, "get", {"kind": "test_item", "id": 999})
        status, state, _ = self.browsers["alice"].call("GET", "/api/connector")
        self.assertEqual(status, 200)
        self.assertEqual([(e["tool"], e["ok"]) for e in state["log"][:2]], [("get", False), ("ping", True)])
        status, admin_state, _ = self.server.admin.call("GET", "/api/admin/connector")
        self.assertEqual(status, 200)
        self.assertTrue(any(t["username"] == "alice" for t in admin_state["tokens"]))
        with sqlite3.connect(self.server.db_path) as conn:
            conn.executemany("INSERT INTO mcp_log (account_id, tool) VALUES (?, 'x')",
                             [(self.ids["alice"],)] * connector.KEEP_LOG)
        call_tool(self.server, token, "ping")
        with sqlite3.connect(self.server.db_path) as conn:
            self.assertLessEqual(conn.execute("SELECT COUNT(*) FROM mcp_log").fetchone()[0], connector.KEEP_LOG)

    def test_user_does_not_see_other_accounts_in_connector_state(self) -> None:
        self.tokens("alice")
        self.tokens("bob")
        state = self.browsers["bob"].call("GET", "/api/connector")[1]
        self.assertEqual({t["account_id"] for t in state["tokens"]}, {self.ids["bob"]})


class OAuthTest(unittest.TestCase):
    def setUp(self) -> None:
        pause, sleep = accounts.FAIL_PAUSE, throttle.sleep
        accounts.FAIL_PAUSE, throttle.sleep = 0, _no_wait
        self.addCleanup(setattr, accounts, "FAIL_PAUSE", pause)
        self.addCleanup(setattr, throttle, "sleep", sleep)
        self.server = Server()
        self.addCleanup(self.server.stop)
        self.server.add_user("alice", "alice-mot-de-passe")
        self.server.add_user("bob", "bob-mot-de-passe")
        self.alice = self.server.client()
        self.alice.login("alice", "alice-mot-de-passe")
        self.creds = self.alice.call("POST", "/api/connector/credentials", {})[1]

    def authorize(self, username: str, password: str, **overrides) -> tuple[int, dict, str]:
        verifier, challenge = pkce_pair()
        params = {"response_type": "code", "client_id": self.creds["client_id"], "redirect_uri": CALLBACK,
                  "state": "s", "code_challenge": challenge, "code_challenge_method": "S256", **overrides}
        status, page, headers = self.server.client().call(
            "POST", "/oauth/authorize", form={**params, "username": username, "password": password,
                                              "action": "allow"})
        query = urllib.parse.parse_qs(urllib.parse.urlparse(headers.get("Location", "")).query)
        return status, {k: v[0] for k, v in query.items()} | {"verifier": verifier}, page

    def exchange(self, code: str, verifier: str) -> tuple[int, dict]:
        status, out, _ = Client(self.server.base).call("POST", "/oauth/token", origin=None, form={
            "grant_type": "authorization_code", "code": code, "redirect_uri": CALLBACK, "code_verifier": verifier,
            "client_id": self.creds["client_id"], "client_secret": self.creds["client_secret"]})
        return status, out

    def test_metadata(self) -> None:
        status, meta, _ = self.server.client().call("GET", "/.well-known/oauth-authorization-server")
        self.assertEqual(status, 200)
        self.assertEqual(meta["code_challenge_methods_supported"], ["S256"])
        status, res, _ = self.server.client().call("GET", "/.well-known/oauth-protected-resource/mcp")
        self.assertEqual(res["resource"], self.server.base + "/mcp")
        status, _, headers = self.server.client().call("POST", "/mcp", {"jsonrpc": "2.0", "id": 1,
                                                                         "method": "tools/list"}, origin=None)
        self.assertEqual(status, 401)
        self.assertIn("resource_metadata", headers["WWW-Authenticate"])

    def test_wrong_verifier_and_code_reuse(self) -> None:
        status, got, _ = self.authorize("alice", "alice-mot-de-passe")
        self.assertEqual(status, 303)
        self.assertEqual(self.exchange(got["code"], pkce_pair()[0])[0], 400)
        status, got, _ = self.authorize("alice", "alice-mot-de-passe")
        self.assertEqual(self.exchange(got["code"], got["verifier"])[0], 200)
        self.assertEqual(self.exchange(got["code"], got["verifier"])[0], 400)

    def test_pkce_required_and_redirect_checked(self) -> None:
        status, got, _ = self.authorize("alice", "alice-mot-de-passe", code_challenge="")
        self.assertEqual((status, got.get("error")), (303, "invalid_request"))
        status, _, page = self.authorize("alice", "alice-mot-de-passe", redirect_uri="https://site-tiers.example/cb")
        self.assertEqual(status, 400)
        status, _, _ = self.authorize("alice", "alice-mot-de-passe", client_id="inconnu")
        self.assertEqual(status, 400)

    def test_wrong_password_and_other_account(self) -> None:
        status, _, page = self.authorize("alice", "mauvais-mot-de-passe")
        self.assertEqual(status, 401)
        self.assertIn("incorrect", page)
        status, _, page = self.authorize("bob", "bob-mot-de-passe")
        self.assertEqual(status, 403)
        self.assertIn("autre compte", page)

    def test_consent_form_requires_origin(self) -> None:
        verifier, challenge = pkce_pair()
        status, _, _ = self.server.client().call("POST", "/oauth/authorize", origin="https://site-tiers.example",
                                                 form={"client_id": self.creds["client_id"], "redirect_uri": CALLBACK,
                                                       "code_challenge": challenge, "code_challenge_method": "S256",
                                                       "username": "alice", "password": "alice-mot-de-passe",
                                                       "action": "allow"})
        self.assertEqual(status, 403)

    def test_new_credentials_disconnect_previous_client(self) -> None:
        status, got, _ = self.authorize("alice", "alice-mot-de-passe")
        _, tokens = self.exchange(got["code"], got["verifier"])
        new = self.alice.call("POST", "/api/connector/credentials", {})[1]
        self.assertNotEqual(new["client_id"], self.creds["client_id"])
        self.assertEqual(mcp(self.server, tokens["access_token"], "tools/list")[0], 401)
        state = self.alice.call("GET", "/api/connector")[1]
        self.assertEqual(state["client_id"], new["client_id"])
        self.assertNotIn("client_secret", state)

    def test_user_without_session_cannot_get_credentials(self) -> None:
        self.assertEqual(self.server.client().call("POST", "/api/connector/credentials", {})[0], 401)


if __name__ == "__main__":
    unittest.main()
