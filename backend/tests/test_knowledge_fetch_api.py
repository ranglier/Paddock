"""Documents de référence chargés sans accès au serveur : routes /api/admin/docs…, outils doc_sources et
doc_refresh (connecteur et pont), fraîcheur (overview, doc_search, doc_section), commande doc-source, boucle lancée
par l'application. Vrai serveur uvicorn ; transports factices (aucun appel réseau)."""

from __future__ import annotations

import io
import json
import os
import secrets
import sqlite3
import tempfile
import unittest
import urllib.error
import urllib.request
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

from paddock import __main__ as cli
from paddock.core import accounts, db, throttle
from paddock.core.config import load_settings
from paddock.knowledge import fetch
from tests.test_core_harness import Client, Server, call_tool, mcp, oauth_tokens
from tests.test_knowledge_docs import FAKE_DOC
from tests.test_knowledge_fetch import CONTENT, DOC_ID, FakeTransport, google, reply

EDIT = f"https://docs.google.com/document/d/{DOC_ID}/edit?usp=sharing"


async def _no_wait(_seconds: float) -> None:
    return None


def multipart(fields: dict[str, str], files: dict[str, tuple[str, bytes]]) -> tuple[bytes, str]:
    boundary = "----paddock" + secrets.token_hex(8)
    chunks = []
    for name, value in fields.items():
        chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode())
    for name, (filename, content) in files.items():
        chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{filename}\"\r\n"
                      "Content-Type: text/plain\r\n\r\n".encode() + content + b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def upload(client: Client, fields: dict[str, str], content: bytes, origin: str | None = "same") -> tuple[int, Any]:
    body, ctype = multipart(fields, {"file": ("doc.txt", content)})
    headers = {"Content-Type": ctype}
    if origin is not None:
        headers["Origin"] = client.base
    request = urllib.request.Request(client.base + "/api/admin/docs/upload", data=body, method="POST",
                                     headers=headers)
    try:
        with client.opener.open(request) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        payload = err.read()
        try:
            return err.code, json.loads(payload)
        except ValueError:
            return err.code, payload.decode()


class DocsApiTestCase(unittest.TestCase):
    def setUp(self) -> None:
        pause, sleep = accounts.FAIL_PAUSE, throttle.sleep
        accounts.FAIL_PAUSE, throttle.sleep = 0, _no_wait
        self.addCleanup(setattr, accounts, "FAIL_PAUSE", pause)
        self.addCleanup(setattr, throttle, "sleep", sleep)
        env = mock.patch.dict(os.environ, {"PADDOCK_NOTIFY_URL": "", "PADDOCK_DOC_HOSTS": ""})
        env.start()
        self.addCleanup(env.stop)
        self.transport = FakeTransport()
        for name, value in (("TRANSPORT", self.transport), ("NOTIFY_TRANSPORT", FakeTransport())):
            patcher = mock.patch.object(fetch, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.server = Server()
        self.addCleanup(self.server.stop)
        self.server.add_user("alice", "alice-mot-de-passe")
        self.alice = self.server.client()
        self.assertEqual(self.alice.login("alice", "alice-mot-de-passe"), 200)
        self.admin = self.server.admin

    def respond(self, *replies) -> None:
        self.transport.replies.extend(replies)

    def query(self, sql: str, params: tuple = ()) -> list:
        with closing(sqlite3.connect(self.server.db_path)) as conn:
            return conn.execute(sql, params).fetchall()

    def declare(self, title: str = "Fake Reference", url: str = EDIT, **extra) -> tuple[int, Any]:
        status, out, _ = self.admin.call("POST", "/api/admin/docs/sources", {"title": title, "url": url, **extra})
        return status, out


class AdminRoutesTest(DocsApiTestCase):
    def test_declare_checks_immediately(self) -> None:
        self.respond(reply(302, Location=CONTENT), reply(200, FAKE_DOC, Content_Type="text/plain"))
        status, out = self.declare()
        self.assertEqual(status, 201, out)
        self.assertEqual(out["check"]["status"], "ok")
        self.assertEqual(out["source"]["last_status"], "ok")
        self.assertEqual(out["source"]["interval_days"], 7)
        self.assertNotIn("content_sha256", out["source"])
        self.assertEqual([c["url"] for c in self.transport.calls],
                         [f"https://docs.google.com/document/d/{DOC_ID}/export?format=txt", CONTENT])
        status, listing, _ = self.admin.call("GET", "/api/admin/docs")
        self.assertEqual(status, 200)
        self.assertEqual([s["title"] for s in listing["sources"]], ["Fake Reference"])
        self.assertEqual(listing["allowed_hosts"], ["docs.google.com"])
        doc = listing["documents"][0]
        self.assertEqual(doc["title"], "Fake Reference")
        self.assertIsNotNone(doc["last_checked_at"])
        self.assertEqual(doc["version"], out["source"]["doc_version"])

    def test_declare_without_check(self) -> None:
        status, out = self.declare(check=False)
        self.assertEqual(status, 201, out)
        self.assertIsNone(out["check"])
        self.assertEqual(self.transport.calls, [])

    def test_declare_refuses_internal_addresses(self) -> None:
        for url in ("https://127.0.0.1/x", "http://docs.google.com/document/d/x/edit", "https://localhost/doc",
                    "https://example.com/doc.txt", f"https://docs.google.com:8443/document/d/{DOC_ID}/edit",
                    f"https://u:p@docs.google.com/document/d/{DOC_ID}/edit", "file:///etc/passwd",
                    "https://[::1]/", "https://169.254.169.254/latest/meta-data/"):
            with self.subTest(url=url):
                status, out = self.declare(title=f"T {secrets.token_hex(3)}", url=url)
                self.assertEqual(status, 400, out)
        self.assertEqual(self.query("SELECT COUNT(*) FROM doc_sources"), [(0,)])
        self.assertEqual(self.transport.calls, [])

    def test_duplicate_title(self) -> None:
        self.assertEqual(self.declare(check=False)[0], 201)
        self.assertEqual(self.declare(check=False)[0], 409)

    def test_toggle_interval_check_delete(self) -> None:
        _status, out = self.declare(check=False)
        sid = out["source"]["id"]
        status, source, _ = self.admin.call("PATCH", f"/api/admin/docs/sources/{sid}",
                                            {"enabled": False, "interval_days": 0})
        self.assertEqual(status, 200, source)
        self.assertFalse(source["enabled"])
        self.assertEqual(source["interval_days"], 1)
        self.respond(reply(302, Location=CONTENT), reply(200, FAKE_DOC, Content_Type="text/plain"))
        status, out, _ = self.admin.call("POST", f"/api/admin/docs/sources/{sid}/check", {})
        self.assertEqual(status, 200, out)
        self.assertEqual(out["check"]["status"], "ok")
        sections = self.query("SELECT COUNT(*) FROM knowledge_notes WHERE level = 'source'")[0][0]
        self.assertGreater(sections, 3)
        status, out, _ = self.admin.call("DELETE", f"/api/admin/docs/sources/{sid}")
        self.assertEqual(status, 200, out)
        # Les sections déjà importées restent.
        self.assertEqual(self.query("SELECT COUNT(*) FROM knowledge_notes WHERE level = 'source'")[0][0], sections)
        self.assertEqual(self.admin.call("DELETE", f"/api/admin/docs/sources/{sid}")[0], 404)
        self.assertEqual(self.admin.call("POST", f"/api/admin/docs/sources/{sid}/check", {})[0], 404)
        self.assertEqual(self.admin.call("PATCH", f"/api/admin/docs/sources/{sid}", {"enabled": True})[0], 404)

    def test_check_error_is_reported(self) -> None:
        self.respond(reply(302, Location="https://accounts.google.com/ServiceLogin?x=1"))
        status, out = self.declare()
        self.assertEqual(status, 201, out)
        self.assertEqual(out["check"]["status"], "error")
        self.assertIn("pas accessible publiquement", out["source"]["last_error"])

    def test_upload_text_file(self) -> None:
        status, out = upload(self.admin, {"title": "Manual Doc", "version": "2025-11-14", "date": "2025-11-14"},
                             FAKE_DOC.encode("utf-8"))
        self.assertEqual(status, 200, out)
        self.assertGreater(out["summary"]["added"], 3)
        rows = self.query("SELECT DISTINCT doc_version, source_date FROM knowledge_notes"
                          " WHERE doc_title = 'Manual Doc'")
        self.assertEqual(rows, [("2025-11-14", "2025-11-14")])
        changed = FAKE_DOC.replace("Speed is simple.", "Speed changed.").encode("utf-8")
        status, out = upload(self.admin, {"title": "Manual Doc", "version": "v2"}, changed)
        self.assertEqual(status, 200, out)
        self.assertEqual(out["summary"]["modified"], 1)
        self.assertIsNotNone(out["alert_id"])

    def test_upload_refusals(self) -> None:
        cases = [
            ({"title": "", "version": "v1"}, b"Text", 400),
            ({"title": "T", "version": ""}, b"Text", 400),
            ({"title": "T", "version": "v1", "date": "14/11/2025"}, b"Text", 400),
            ({"title": "T", "version": "v1"}, "é".encode("latin-1"), 400),
            ({"title": "T", "version": "v1"}, b"a\x00b", 400),
            ({"title": "T", "version": "v1"}, b"  ", 400),
            ({"title": "T", "version": "v1"}, b"a" * (fetch.MAX_DOC_BYTES + 1), 413),
        ]
        for fields, content, expected in cases:
            with self.subTest(fields=fields, size=len(content)):
                status, out = upload(self.admin, fields, content)
                self.assertEqual(status, expected, out)
        self.assertEqual(self.query("SELECT COUNT(*) FROM knowledge_notes WHERE level = 'source'"), [(0,)])

    def test_origin_required(self) -> None:
        status, _, _ = self.admin.call("POST", "/api/admin/docs/sources", {"title": "T", "url": EDIT}, origin=None)
        self.assertEqual(status, 403)
        status, _ = upload(self.admin, {"title": "T", "version": "v1"}, b"Text", origin=None)
        self.assertEqual(status, 403)
        self.assertEqual(self.query("SELECT COUNT(*) FROM doc_sources"), [(0,)])

    def test_ordinary_account_refused_everywhere(self) -> None:
        _status, out = self.declare(check=False)
        sid = out["source"]["id"]
        self.assertEqual(self.alice.call("GET", "/api/admin/docs")[0], 403)
        self.assertEqual(self.alice.call("POST", "/api/admin/docs/sources", {"title": "X", "url": EDIT})[0], 403)
        self.assertEqual(self.alice.call("PATCH", f"/api/admin/docs/sources/{sid}", {"enabled": False})[0], 403)
        self.assertEqual(self.alice.call("DELETE", f"/api/admin/docs/sources/{sid}")[0], 403)
        self.assertEqual(self.alice.call("POST", f"/api/admin/docs/sources/{sid}/check", {})[0], 403)
        self.assertEqual(self.alice.call("POST", "/api/admin/docs/check", {})[0], 403)
        self.assertEqual(upload(self.alice, {"title": "X", "version": "v1"}, b"Text")[0], 403)
        self.assertEqual(self.alice.call("POST", "/api/t/doc_refresh", {})[0], 403)
        self.assertEqual(Client(self.server.base).call("GET", "/api/admin/docs")[0], 401)
        self.assertEqual(self.transport.calls, [])
        self.assertEqual(self.query("SELECT COUNT(*), MIN(enabled) FROM doc_sources"), [(1, 1)])
        # Lecture de l'état : permise à tous les comptes.
        status, out, _ = self.alice.call("POST", "/api/t/doc_sources", {})
        self.assertEqual(status, 200, out)
        self.assertEqual([s["title"] for s in out["sources"]], ["Fake Reference"])


class ConnectorToolsTest(DocsApiTestCase):
    def tool(self, token: str, name: str, arguments: dict[str, Any] | None = None) -> tuple[bool, Any]:
        is_error, data = call_tool(self.server, token, name, arguments)
        return not is_error, data

    def test_tools_and_freshness(self) -> None:
        self.declare(check=False)
        self.assertEqual(self.admin.call("PUT", "/api/admin/connector", {"enabled": True})[0], 200)
        admin_token = oauth_tokens(self.server, self.admin, "admin", "admin-mot-de-passe")["access_token"]
        user_token = oauth_tokens(self.server, self.alice, "alice", "alice-mot-de-passe")["access_token"]
        _status, listed = mcp(self.server, user_token, "tools/list")
        names = {t["name"] for t in listed["result"]["tools"]}
        self.assertIn("doc_sources", names)
        self.assertNotIn("doc_refresh", names)
        ok, out = self.tool(user_token, "doc_refresh", {})
        self.assertFalse(ok)
        _status, listed = mcp(self.server, admin_token, "tools/list")
        refresh = next(t for t in listed["result"]["tools"] if t["name"] == "doc_refresh")
        self.assertFalse(refresh["annotations"]["readOnlyHint"])

        self.respond(reply(302, Location=CONTENT), reply(200, FAKE_DOC, Content_Type="text/plain"))
        ok, out = self.tool(admin_token, "doc_refresh", {})
        self.assertTrue(ok, out)
        self.assertEqual([r["status"] for r in out["results"]], ["ok"])
        self.assertEqual(out["sources"][0]["last_status"], "ok")
        ok, out = self.tool(admin_token, "doc_refresh", {"source_id": 999})
        self.assertFalse(ok)

        ok, out = self.tool(user_token, "doc_sources", {})
        self.assertTrue(ok, out)
        source = out["sources"][0]
        self.assertEqual(source["days_since_check"], 0)
        self.assertIsNotNone(source["doc_version"])
        self.assertNotIn("content_sha256", source)
        self.assertEqual(out["documents"][0]["last_checked_at"], source["last_checked_at"])

        ok, overview = self.tool(user_token, "overview", {})
        self.assertTrue(ok, overview)
        docs_block = overview["status"]["reference_documents"]
        self.assertEqual(docs_block[0]["title"], "Fake Reference")
        self.assertEqual(docs_block[0]["version"], source["doc_version"])
        self.assertEqual(docs_block[0]["last_checked_at"], source["last_checked_at"])

        ok, found = self.tool(user_token, "doc_search", {"query": "speed"})
        self.assertTrue(ok, found)
        self.assertEqual(found["results"][0]["source_checked_at"], source["last_checked_at"])
        self.assertEqual(found["documents"][0]["last_checked_at"], source["last_checked_at"])
        ok, section = self.tool(user_token, "get", {"kind": "doc_section",
                                                                  "id": found["results"][0]["id"]})
        self.assertTrue(ok, section)
        self.assertEqual(section["source_checked_at"], source["last_checked_at"])
        self.assertEqual(section["doc_version"], source["doc_version"])


class OutboundLockTest(DocsApiTestCase):
    def test_refresh_does_not_hold_the_write_lock(self) -> None:
        """Pendant l'appel réseau de doc_refresh, une autre écriture passe tout de suite (Tool.outbound)."""
        self.declare(check=False)
        written: list[bool] = []

        def transport(method, url, headers, body, timeout):
            with db.transaction(self.server.db_path, write=True, timeout=0.2) as conn:
                conn.execute("UPDATE users SET display_name = 'pendant' WHERE username = 'alice'")
            written.append(True)
            return reply(200, FAKE_DOC, Content_Type="text/plain")
        with mock.patch.object(fetch, "TRANSPORT", transport):
            status, out, _ = self.admin.call("POST", "/api/t/doc_refresh", {})
        self.assertEqual(status, 200, out)
        self.assertEqual(written, [True])
        self.assertEqual(out["results"][0]["status"], "ok")


class AppLoopTest(DocsApiTestCase):
    def test_application_starts_the_loop(self) -> None:
        tasks = getattr(self.server.app.state, "background_tasks", {})
        self.assertIn("paddock-documents", tasks)


class CliTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        patcher = mock.patch.dict("os.environ", {"PADDOCK_DATA_DIR": str(self.dir / "donnees"),
                                                 "PADDOCK_NOTIFY_URL": "", "PADDOCK_DOC_HOSTS": ""})
        patcher.start()
        self.addCleanup(patcher.stop)
        db.migrate(load_settings().db_path)

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = cli.main(list(args))
            except SystemExit as exc:
                code = int(exc.code or 0)
        return code, out.getvalue(), err.getvalue()

    def test_add_list_check(self) -> None:
        transport = google(FAKE_DOC)
        with mock.patch.object(fetch, "TRANSPORT", transport):
            code, out, err = self.run_cli("doc-source", "add", "--title", "Fake Reference", "--url", EDIT)
            self.assertEqual(code, 0, err)
            self.assertIn("réussie", out)
            code, out, err = self.run_cli("doc-source", "list")
            self.assertEqual(code, 0, err)
            self.assertIn("Fake Reference", out)
            self.assertNotIn(DOC_ID, out.replace(EDIT, ""))
            transport.replies.extend([reply(302, Location=CONTENT), reply(200, FAKE_DOC, Content_Type="text/plain")])
            with mock.patch.object(fetch, "MANUAL_SPACING", fetch.timedelta(0)):
                code, out, err = self.run_cli("doc-source", "check")
            self.assertEqual(code, 0, err)
            self.assertIn("inchangé", out)
        code, _out, err = self.run_cli("doc-source", "add", "--title", "Bad", "--url", "https://127.0.0.1/x")
        self.assertEqual(code, 2)
        self.assertIn("refusée", err)
        code, _out, err = self.run_cli("doc-source", "check", "--id", "999")
        self.assertNotEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
