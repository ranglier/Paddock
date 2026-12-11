"""Envoi des fichiers du roster par HTTP : jeton d'envoi du compte, aperçu, import, master.mdb transmis au
référentiel, à la veille et à la base de connaissance. Vrai serveur uvicorn (tests/test_core_harness.py)."""

from __future__ import annotations

import os
import secrets
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from typing import Any
from unittest import mock

from paddock.core import accounts, limits, throttle
from paddock.knowledge import model
from paddock.roster import api as roster_api
from paddock.watch import http as watch_http
from tests.test_core_harness import Client, Server, call_tool, mcp, oauth_tokens
from tests.test_ref_fixtures import master_data, write_master
from tests.test_roster_support import base_export, export, uma


async def _no_wait(_seconds: float) -> None:
    return None


def multipart(files: dict[str, bytes], field: str = "files") -> tuple[bytes, str]:
    boundary = "----paddock" + secrets.token_hex(8)
    chunks = []
    for name, content in files.items():
        chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{name}\"\r\n"
                      "Content-Type: application/octet-stream\r\n\r\n".encode() + content + b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def send(client: Client, path: str, files: dict[str, bytes], token: str | None = None,
         origin: str | None = "same") -> tuple[int, Any]:
    body, ctype = multipart(files)
    headers = {"Content-Type": ctype}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    req_origin = None if token is not None and origin == "same" else origin
    import urllib.error
    import urllib.request
    import json
    if req_origin is not None:
        headers["Origin"] = client.base if req_origin == "same" else req_origin
    request = urllib.request.Request(client.base + path, data=body, method="POST", headers=headers)
    try:
        with client.opener.open(request) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        payload = err.read()
        try:
            return err.code, json.loads(payload)
        except ValueError:
            return err.code, payload.decode()


class FakeNotify:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[dict] = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append({"url": url, "body": body.decode()})
        if self.fail:
            raise watch_http.TransportError("panne simulée")
        return watch_http.Response(200)


class RosterApiTestCase(unittest.TestCase):
    def setUp(self) -> None:
        pause, sleep = accounts.FAIL_PAUSE, throttle.sleep
        accounts.FAIL_PAUSE, throttle.sleep = 0, _no_wait
        self.addCleanup(setattr, accounts, "FAIL_PAUSE", pause)
        self.addCleanup(setattr, throttle, "sleep", sleep)
        env = mock.patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        for name in ("PADDOCK_REF_UPLOAD", "PADDOCK_NOTIFY_URL", "PADDOCK_NOTIFY_TOKEN_FILE"):
            os.environ.pop(name, None)
        self.server = Server()
        self.addCleanup(self.server.stop)
        self.ids = {name: self.server.add_user(name, f"{name}-mot-de-passe") for name in ("alice", "bob")}
        self.users = {}
        for name in ("alice", "bob"):
            browser = self.server.client()
            self.assertEqual(browser.login(name, f"{name}-mot-de-passe"), 200)
            self.users[name] = browser

    def new_token(self, client: Client) -> str:
        status, out, _ = client.call("POST", "/api/roster/token", {})
        self.assertEqual(status, 201, out)
        return out["token"]

    def query(self, sql: str, params: tuple = ()) -> list:
        with closing(sqlite3.connect(self.server.db_path)) as conn:
            return conn.execute(sql, params).fetchall()

    def master_bytes(self, data: dict | None = None) -> bytes:
        path = write_master(Path(self.server.tmp.name) / f"m-{secrets.token_hex(4)}.mdb", data,
                            primary_keys={"skill_data": "id"})
        return path.read_bytes()


class TokenTest(RosterApiTestCase):
    def test_lifecycle(self) -> None:
        alice = self.users["alice"]
        self.assertEqual(alice.call("GET", "/api/roster/token")[1], {"exists": False})
        token = self.new_token(alice)
        state = alice.call("GET", "/api/roster/token")[1]
        self.assertTrue(state["exists"])
        self.assertNotIn("token", state)
        self.assertEqual(self.query("SELECT COUNT(*) FROM roster_upload_tokens WHERE token_hash = ?", (token,)),
                         [(0,)])   # empreinte seulement
        status, out = send(Client(self.server.base), "/api/roster/upload", base_export(), token=token)
        self.assertEqual(status, 200, out)
        self.assertEqual(out["origin"], "sync")
        self.assertIsNotNone(alice.call("GET", "/api/roster/token")[1]["last_used_at"])
        replaced = self.new_token(alice)
        self.assertEqual(send(Client(self.server.base), "/api/roster/upload", base_export(), token=token)[0], 401)
        self.assertEqual(alice.call("DELETE", "/api/roster/token")[0], 200)
        self.assertEqual(send(Client(self.server.base), "/api/roster/upload", base_export(), token=replaced)[0],
                         401)

    def test_token_gives_access_to_nothing_else(self) -> None:
        token = self.new_token(self.users["alice"])
        anonymous = Client(self.server.base)
        bearer = {"Authorization": f"Bearer {token}"}
        for path in ("/api/roster/token", "/api/k/owned_uma", "/api/registry", "/api/auth/me",
                     "/api/connector"):
            self.assertEqual(anonymous.call("GET", path, headers=bearer)[0], 401, path)
        self.assertEqual(anonymous.call("POST", "/api/t/roster_status", {}, headers=bearer, origin=None)[0], 403)
        self.assertEqual(anonymous.call("POST", "/api/t/roster_status", {}, headers=bearer)[0], 401)
        self.assertEqual(mcp(self.server, token, "tools/list")[0], 401)

    def test_oauth_token_is_not_an_upload_token(self) -> None:
        self.assertEqual(self.server.admin.call("PUT", "/api/admin/connector", {"enabled": True})[0], 200)
        access = oauth_tokens(self.server, self.users["alice"], "alice", "alice-mot-de-passe")["access_token"]
        self.assertEqual(send(Client(self.server.base), "/api/roster/upload", base_export(), token=access)[0], 401)
        self.assertEqual(send(Client(self.server.base), "/api/roster/upload", base_export(), token="faux")[0], 401)
        self.assertFalse(call_tool(self.server, access, "roster_status")[0])

    def test_bearer_wins_over_session(self) -> None:
        # Une requête qui porte un jeton est jugée sur ce jeton seul, même avec une session ouverte.
        status, _ = send(self.users["alice"], "/api/roster/upload", base_export(), token="inconnu")
        self.assertEqual(status, 401)

    def test_revoked_with_the_account(self) -> None:
        token = self.new_token(self.users["bob"])
        self.users["bob"].call("POST", "/api/auth/password", {"current_password": "bob-mot-de-passe",
                                                              "new_password": "bob-nouveau-mdp"})
        self.assertEqual(send(Client(self.server.base), "/api/roster/upload", base_export(), token=token)[0], 401)
        browser = self.server.client()
        self.assertEqual(browser.login("bob", "bob-nouveau-mdp"), 200)
        token = self.new_token(browser)
        self.server.admin.call("PATCH", f"/api/admin/users/{self.ids['bob']}", {"active": False})
        self.assertEqual(send(Client(self.server.base), "/api/roster/upload", base_export(), token=token)[0], 401)
        self.server.admin.call("DELETE", f"/api/admin/users/{self.ids['bob']}")
        self.assertEqual(self.query("SELECT COUNT(*) FROM roster_upload_tokens"), [(0,)])


class UploadTest(RosterApiTestCase):
    def test_route_limit(self) -> None:
        for path in ("/api/roster/upload", "/api/roster/preview"):
            self.assertEqual(limits.limit_for(path), 64 * limits.MIB)

    def test_session_upload_needs_origin(self) -> None:
        alice = self.users["alice"]
        self.assertEqual(send(alice, "/api/roster/upload", base_export(), origin=None)[0], 403)
        self.assertEqual(send(Client(self.server.base), "/api/roster/upload", base_export())[0], 401)
        status, out = send(alice, "/api/roster/upload", base_export())
        self.assertEqual(status, 200, out)
        self.assertEqual(out["origin"], "manual")
        self.assertEqual(out["umas"]["total"], 3)
        self.assertIsNone(out["reference"])

    def test_preview_writes_nothing(self) -> None:
        status, out = send(self.users["alice"], "/api/roster/preview", base_export())
        self.assertEqual(status, 200, out)
        self.assertEqual(len(out["umas"]["new"]), 3)
        self.assertEqual(self.query("SELECT COUNT(*) FROM roster_imports"), [(0,)])

    def test_accounts_are_isolated(self) -> None:
        token = self.new_token(self.users["alice"])
        send(Client(self.server.base), "/api/roster/upload", base_export(), token=token)
        self.assertEqual(self.query("SELECT DISTINCT account_id FROM roster_umas"), [(self.ids["alice"],)])
        self.assertEqual(self.users["bob"].call("GET", "/api/k/owned_uma")[1]["total"], 0)
        self.assertEqual(self.users["alice"].call("GET", "/api/k/owned_uma")[1]["total"], 3)

    def test_bad_files(self) -> None:
        alice = self.users["alice"]
        status, out = send(alice, "/api/roster/upload", {"card_data.json": b"pas du json"})
        self.assertEqual(status, 400)
        self.assertIn("card_data.json", out["detail"])
        status, out = send(alice, "/api/roster/upload", {"autre.txt": b"x"})
        self.assertEqual(status, 400)
        self.assertIn("autre.txt", out["detail"])
        self.assertEqual(send(alice, "/api/roster/upload", {})[0], 400)
        status, out = send(self.server.admin, "/api/roster/upload",
                           {**export(umas=[uma(1)]), "master.mdb": b"pas une base"})
        self.assertEqual(status, 400)
        self.assertIn("master.mdb", out["detail"])
        self.assertEqual(self.query("SELECT COUNT(*) FROM roster_imports"), [(0,)])
        # Compte ordinaire : master.mdb n'est ni écrit ni ouvert, seulement signalé (seconde passe de sécurité).
        status, out = send(alice, "/api/roster/upload", {**export(umas=[uma(1)]), "master.mdb": b"pas une base"})
        self.assertEqual((status, out["reference"]["status"]), (200, "refused"))


class MasterUploadTest(RosterApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.notify = FakeNotify()
        patcher = mock.patch.object(roster_api, "NOTIFY_TRANSPORT", self.notify)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.admin_token = self.new_token(self.server.admin)

    def upload(self, files: dict[str, bytes], token: str | None = None) -> tuple[int, Any]:
        return send(Client(self.server.base), "/api/roster/upload", files, token=token or self.admin_token)

    def test_admin_master_upload_pipeline(self) -> None:
        status, out = self.upload({**base_export(), "master.mdb": self.master_bytes()})
        self.assertEqual(status, 200, out)
        self.assertEqual(out["reference"]["status"], "imported")
        self.assertIsNone(out["reference"]["comparison"])
        self.assertEqual(out["not_handled"], [])
        self.assertEqual(self.query("SELECT COUNT(*) FROM ref_imports"), [(1,)])
        reference_dir = self.server.cfg.data_dir / "reference"
        self.assertTrue((reference_dir / "master.mdb").is_file())

        with closing(sqlite3.connect(self.server.db_path)) as conn, conn:
            conn.row_factory = sqlite3.Row
            note = model.create_note(conn, level="fact", account_id=self.ids["alice"], body="fait sur un skill",
                                     source_label="essai", status="guide", author="player",
                                     links=[{"type": "skill", "key": "290001"}])
        changed = master_data()
        changed["skill_data"][2]["float_ability_time_1"] = 99999   # skill 290001
        os.environ["PADDOCK_NOTIFY_URL"] = "https://notifications.example/paddock"
        status, out = self.upload({"master.mdb": self.master_bytes(changed)})
        self.assertEqual(status, 200, out)
        reference = out["reference"]
        self.assertEqual(reference["status"], "imported")
        self.assertTrue(reference["comparison"]["changed"])
        self.assertIn(290001, reference["comparison"]["objects"]["skill"])
        self.assertIsNotNone(reference["alert_id"])
        self.assertEqual(reference["flagged_notes"], 1)
        self.assertEqual(reference["notified"], 1)
        self.assertTrue((reference_dir / "master.previous.mdb").is_file())
        self.assertEqual(self.query("SELECT kind FROM watch_alerts"), [("reference_changed",)])
        self.assertIsNotNone(self.query("SELECT review_reason FROM knowledge_notes WHERE id = ?", (note,))[0][0])
        self.assertEqual(len(self.notify.calls), 1)
        self.assertNotIn("umas", out)

    def test_notification_failure_does_not_fail_the_upload(self) -> None:
        self.notify.fail = True
        os.environ["PADDOCK_NOTIFY_URL"] = "https://notifications.example/paddock"
        self.upload({"master.mdb": self.master_bytes()})
        changed = master_data()
        changed["skill_data"][0]["float_ability_time_1"] = 12345
        status, out = self.upload({"master.mdb": self.master_bytes(changed)})
        self.assertEqual(status, 200, out)
        self.assertEqual(out["reference"]["notified"], 0)

    def test_regular_account_cannot_replace_the_reference(self) -> None:
        token = self.new_token(self.users["alice"])
        status, out = self.upload({**base_export(), "master.mdb": self.master_bytes()}, token=token)
        self.assertEqual(status, 200, out)
        self.assertEqual(out["reference"]["status"], "refused")
        self.assertIn("PADDOCK_REF_UPLOAD", out["reference"]["reason"])
        self.assertEqual(out["umas"]["total"], 3)
        self.assertEqual(self.query("SELECT COUNT(*) FROM ref_imports"), [(0,)])
        os.environ["PADDOCK_REF_UPLOAD"] = "any"
        status, out = self.upload({"master.mdb": self.master_bytes()}, token=token)
        self.assertEqual(out["reference"]["status"], "imported")

    def test_preview_announces_the_reference(self) -> None:
        status, out = send(self.server.admin, "/api/roster/preview",
                           {**base_export(), "master.mdb": self.master_bytes()})
        self.assertEqual(status, 200, out)
        self.assertEqual(out["reference"]["status"], "will_import")
        token = self.new_token(self.users["alice"])
        status, out = send(Client(self.server.base), "/api/roster/preview",
                           {"master.mdb": self.master_bytes()}, token=token)
        self.assertEqual(out["reference"]["status"], "refused")
        self.assertEqual(self.query("SELECT COUNT(*) FROM ref_imports"), [(0,)])


if __name__ == "__main__":
    unittest.main()
