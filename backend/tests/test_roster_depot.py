"""Lien de dépôt à usage unique demandé par Claude (outil request_upload, page /depot/<jeton>). Vrai serveur."""

from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing
from urllib.parse import urlsplit

from paddock.core import accounts, throttle
from tests.test_core_harness import Client, Server, call_tool, mcp, oauth_tokens
from tests.test_roster_api import send
from tests.test_roster_support import base_export, export, uma


async def _no_wait(_seconds: float) -> None:
    return None


class DepotTest(unittest.TestCase):
    def setUp(self) -> None:
        pause, sleep = accounts.FAIL_PAUSE, throttle.sleep
        accounts.FAIL_PAUSE, throttle.sleep = 0, _no_wait
        self.addCleanup(setattr, accounts, "FAIL_PAUSE", pause)
        self.addCleanup(setattr, throttle, "sleep", sleep)
        self.server = Server()
        self.addCleanup(self.server.stop)
        self.assertEqual(self.server.admin.call("PUT", "/api/admin/connector", {"enabled": True})[0], 200)
        self.ids, self.tokens = {}, {}
        for name in ("alice", "bob"):
            self.ids[name] = self.server.add_user(name, f"{name}-mot-de-passe")
            browser = self.server.client()
            self.assertEqual(browser.login(name, f"{name}-mot-de-passe"), 200)
            self.tokens[name] = oauth_tokens(self.server, browser, name, f"{name}-mot-de-passe")["access_token"]

    def ask(self, name: str = "alice") -> dict:
        error, out = call_tool(self.server, self.tokens[name], "request_upload")
        self.assertFalse(error, out)
        return out

    def path_of(self, url: str) -> str:
        parts = urlsplit(url)
        self.assertEqual(f"{parts.scheme}://{parts.netloc}", self.server.base)
        return parts.path

    def query(self, sql: str, params: tuple = ()) -> list:
        with closing(sqlite3.connect(self.server.db_path)) as conn:
            return conn.execute(sql, params).fetchall()

    def test_tool_is_published_as_write(self) -> None:
        tools = {t["name"]: t for t in mcp(self.server, self.tokens["alice"], "tools/list")[1]["result"]["tools"]}
        self.assertFalse(tools["request_upload"]["annotations"]["readOnlyHint"])

    def test_full_flow(self) -> None:
        made = self.ask()
        self.assertEqual(made["valid_minutes"], 10)
        path = self.path_of(made["url"])
        browser = Client(self.server.base)   # aucune session : le lien suffit
        status, page, headers = browser.call("GET", path)
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertIn('src="/depot/depot.js"', page)
        self.assertIn("<form", page)
        self.assertEqual(browser.call("GET", "/depot/depot.js")[0], 200)

        status, out = send(browser, path + "/preview", base_export())
        self.assertEqual(status, 200, out)
        self.assertEqual(len(out["umas"]["new"]), 3)
        self.assertEqual(self.query("SELECT COUNT(*) FROM roster_imports"), [(0,)])
        self.assertEqual(call_tool(self.server, self.tokens["alice"], "request_upload",
                                   {"ticket": made["ticket"]})[1]["state"], "pending")

        self.assertEqual(send(browser, path, base_export(), origin=None)[0], 403)
        status, out = send(browser, path, base_export())
        self.assertEqual(status, 200, out)
        self.assertEqual(out["origin"], "manual")
        self.assertEqual(self.query("SELECT DISTINCT account_id FROM roster_umas"), [(self.ids["alice"],)])
        self.assertEqual(send(browser, path, base_export())[0], 409)
        self.assertEqual(browser.call("GET", path)[0], 409)

        error, status_out = call_tool(self.server, self.tokens["alice"], "request_upload", {"ticket": made["ticket"]})
        self.assertFalse(error)
        self.assertEqual(status_out["state"], "used")
        self.assertEqual(status_out["result"]["umas"]["total"], 3)
        error, message = call_tool(self.server, self.tokens["bob"], "request_upload", {"ticket": made["ticket"]})
        self.assertTrue(error)
        self.assertIn("introuvable", message)

    def test_bad_file_keeps_the_ticket(self) -> None:
        path = self.path_of(self.ask()["url"])
        status, out = send(Client(self.server.base), path, {"card_data.json": b"[1"})
        self.assertEqual(status, 400)
        self.assertIn("card_data.json", out["detail"])
        self.assertEqual(send(Client(self.server.base), path, export(umas=[uma(900101)]))[0], 200)

    def test_expired_and_unknown(self) -> None:
        made = self.ask()
        with closing(sqlite3.connect(self.server.db_path)) as conn, conn:
            conn.execute("UPDATE upload_tickets SET expires_at = expires_at - 3600 WHERE id = ?", (made["ticket"],))
        path = self.path_of(made["url"])
        self.assertEqual(Client(self.server.base).call("GET", path)[0], 410)
        self.assertEqual(send(Client(self.server.base), path, base_export())[0], 410)
        self.assertEqual(call_tool(self.server, self.tokens["alice"], "request_upload",
                                   {"ticket": made["ticket"]})[1]["state"], "expired")
        self.assertEqual(Client(self.server.base).call("GET", "/depot/inconnu")[0], 404)
        self.assertEqual(send(Client(self.server.base), "/depot/inconnu", base_export())[0], 404)

    def test_ticket_argument_alone(self) -> None:
        error, message = call_tool(self.server, self.tokens["alice"], "request_upload", {"ticket": "x"})
        self.assertTrue(error)
        self.assertIn("ticket", message)

    def test_disabled_account_link_is_dead(self) -> None:
        path = self.path_of(self.ask("bob")["url"])
        self.server.admin.call("PATCH", f"/api/admin/users/{self.ids['bob']}", {"active": False})
        self.assertEqual(Client(self.server.base).call("GET", path)[0], 404)


if __name__ == "__main__":
    unittest.main()
