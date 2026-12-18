"""Vétéranes saisies par capture, de bout en bout : connecteur MCP (jeton OAuth) et pont HTTP de l'interface, deux
comptes, import par la route d'envoi. Vrai serveur uvicorn (tests/test_core_harness.py)."""

from __future__ import annotations

import unittest
from pathlib import Path

from paddock.core import accounts, throttle
from paddock.ref.importer import import_master
from tests.test_core_harness import Server, call_tool, mcp, oauth_tokens
from tests.test_ref_fixtures import write_master
from tests.test_roster_api import send
from tests.test_roster_captures import capture_args, real, with_veterans


async def _no_wait(_seconds: float) -> None:
    return None


class CaptureApiTest(unittest.TestCase):
    def setUp(self) -> None:
        pause, sleep = accounts.FAIL_PAUSE, throttle.sleep
        accounts.FAIL_PAUSE, throttle.sleep = 0, _no_wait
        self.addCleanup(setattr, accounts, "FAIL_PAUSE", pause)
        self.addCleanup(setattr, throttle, "sleep", sleep)
        self.server = Server()
        self.addCleanup(self.server.stop)
        import_master(self.server.db_path, write_master(Path(self.server.tmp.name) / "master.mdb"))
        self.users = {}
        for name in ("alice", "bob"):
            self.server.add_user(name, f"{name}-mot-de-passe")
            browser = self.server.client()
            self.assertEqual(browser.login(name, f"{name}-mot-de-passe"), 200)
            self.users[name] = browser
        self.assertEqual(self.server.admin.call("PUT", "/api/admin/connector", {"enabled": True})[0], 200)
        self.token = oauth_tokens(self.server, self.users["alice"], "alice", "alice-mot-de-passe")["access_token"]

    def test_connector_and_bridge(self) -> None:
        status, out = mcp(self.server, self.token, "tools/list")
        self.assertEqual(status, 200)
        tools = {t["name"]: t for t in out["result"]["tools"]}
        for name in ("capture_create", "capture_update", "capture_delete", "capture_list", "capture_confirm"):
            self.assertIn(name, tools)
        self.assertTrue(tools["capture_list"]["annotations"]["readOnlyHint"])
        self.assertFalse(tools["capture_create"]["annotations"]["readOnlyHint"])

        error, created = call_tool(self.server, self.token, "capture_create", capture_args())
        self.assertFalse(error, created)
        cap = created["item"]["id"]
        self.assertLess(cap, 0)
        self.assertEqual(created["item"]["provenance"], "capture")
        self.assertIn("Relire", created["check"])

        error, listed = call_tool(self.server, self.token, "list", {"kind": "veteran",
                                                                    "filters": {"provenance": "capture"}})
        self.assertFalse(error, listed)
        self.assertEqual([i["id"] for i in listed["items"]], [cap])

        # Pont HTTP : alice la voit, bob non.
        alice, bob = self.users["alice"], self.users["bob"]
        status, item, _ = alice.call("GET", f"/api/k/veteran/{cap}")
        self.assertEqual(status, 200, item)
        self.assertEqual(item["capture"]["captured_at"], "2026-12-18")
        self.assertIsNone(item["ancestors"])
        self.assertEqual(bob.call("GET", f"/api/k/veteran/{cap}")[0], 404)
        status, out, _ = bob.call("POST", "/api/t/capture_list", {})
        self.assertEqual((status, out["total"]), (200, 0))
        status, out, _ = bob.call("POST", "/api/t/capture_delete", {"id": cap, "base_revision": 1})
        self.assertEqual(status, 404)
        status, out, _ = alice.call("POST", "/api/t/capture_delete", {"id": 5001, "base_revision": 1})
        self.assertEqual(status, 404)

        # Import par l'interface : aperçu puis envoi ; la vraie remplace la saisie.
        status, preview = send(alice, "/api/roster/preview", with_veterans(real(5004)))
        self.assertEqual(status, 200, preview)
        self.assertEqual(preview["captures"]["replaced"][0]["veteran_id"], 5004)
        status, summary = send(alice, "/api/roster/upload", with_veterans(real(5004)))
        self.assertEqual(status, 200, summary)
        self.assertIn("remplacée", summary["captures"]["message"])
        error, state = call_tool(self.server, self.token, "roster_status")
        self.assertFalse(error)
        self.assertEqual(state["captures"]["count"], 0)
        self.assertEqual(state["captures"]["last_check"]["replaced"], [{"id": cap, "veteran_id": 5004}])
        self.assertEqual(alice.call("GET", f"/api/k/veteran/{cap}")[0], 404)

    def test_tool_errors_are_reported(self) -> None:
        error, text = call_tool(self.server, self.token, "capture_create", capture_args(card_id=1))
        self.assertTrue(error)
        self.assertIn("card_id", str(text))
        status, out, _ = self.users["alice"].call("POST", "/api/t/capture_create", capture_args(skills=[999999]))
        self.assertEqual(status, 400)
        self.assertIn("999999", out["detail"])
