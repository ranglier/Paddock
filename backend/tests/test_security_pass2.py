"""Seconde passe de sécurité (code venu après la revue) : jeton d'envoi, contrôle d'origine, page de dépôt, écriture
de master.mdb, pont HTTP, préparations et dossier. Vrai serveur uvicorn (tests/test_core_harness.py)."""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import closing
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

from paddock.core import accounts, throttle
from tests.test_core_harness import Client, Server, call_tool, mcp, oauth_tokens
from tests.test_roster_api import multipart, send
from tests.test_roster_support import base_export


async def _no_wait(_seconds: float) -> None:
    return None


class PassTwoCase(unittest.TestCase):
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
        self.assertEqual(self.server.admin.call("PUT", "/api/admin/connector", {"enabled": True})[0], 200)
        self.ids, self.browsers = {}, {}
        for name in ("alice", "bob"):
            self.ids[name] = self.server.add_user(name, f"{name}-mot-de-passe")
            browser = self.server.client()
            self.assertEqual(browser.login(name, f"{name}-mot-de-passe"), 200)
            self.browsers[name] = browser

    def query(self, sql: str, params: tuple = ()) -> list:
        with closing(sqlite3.connect(self.server.db_path)) as conn:
            return conn.execute(sql, params).fetchall()

    def upload_token(self, name: str = "alice") -> str:
        status, out, _ = self.browsers[name].call("POST", "/api/roster/token", {})
        self.assertEqual(status, 201, out)
        return out["token"]

    def raw(self, method: str, path: str, headers: dict[str, str], body: bytes | None = None) -> int:
        request = urllib.request.Request(self.server.base + path, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request) as resp:
                return resp.status
        except urllib.error.HTTPError as err:
            return err.code


class UploadTokenScopeTest(PassTwoCase):
    """Le jeton d'envoi ne donne accès à rien d'autre que les deux routes d'envoi, quelle que soit la méthode ou la
    casse du chemin."""

    def test_token_opens_nothing_else(self) -> None:
        token = self.upload_token()
        bearer = {"Authorization": f"Bearer {token}"}
        body, ctype = multipart(base_export())
        paths = ["/api/roster/token", "/api/k/owned_uma", "/api/k/veteran/1", "/api/registry", "/api/overview",
                 "/api/search?q=a", "/api/t/annotate_veteran", "/api/t/request_upload", "/api/connector",
                 "/api/connector/credentials", "/api/auth/me", "/api/auth/password", "/api/admin/users",
                 "/api/roster/upload/", "/api/roster//upload", "/API/roster/upload", "/api/Roster/upload",
                 "/api/roster/UPLOAD", "/api/roster/preview/", "/api/roster/upload/x", "/mcp"]
        for path in paths:
            for method in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                data = body if method in ("POST", "PUT", "PATCH") else None
                status = self.raw(method, path, {**bearer, "Content-Type": ctype}, data)
                with self.subTest(path=path, method=method):
                    if method == "GET" and not path.startswith(("/api/", "/mcp")):
                        self.assertEqual(status, 200)   # coquille de l'interface (index.html), sans donnée
                    else:
                        self.assertIn(status, (401, 403, 404, 405, 307), (path, method, status))
        for method in ("GET", "PUT", "DELETE", "PATCH"):
            with self.subTest(method=method):
                self.assertIn(self.raw(method, "/api/roster/upload", bearer), (404, 405))
        self.assertEqual(self.query("SELECT COUNT(*) FROM roster_imports"), [(0,)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM roster_upload_tokens"), [(1,)])

    def test_bad_bearer_never_falls_back_to_session(self) -> None:
        alice = self.browsers["alice"]
        for header in ("Bearer faux", "bearer pdk_up_faux", "BEARER pdk_up_faux", "Bearer pdk_up_", "Bearer  x"):
            body, ctype = multipart(base_export())
            request = urllib.request.Request(self.server.base + "/api/roster/upload", data=body, method="POST",
                                             headers={"Content-Type": ctype, "Authorization": header,
                                                      "Origin": self.server.base})
            try:
                with alice.opener.open(request) as resp:
                    status = resp.status
            except urllib.error.HTTPError as err:
                status = err.code
            with self.subTest(header=header):
                self.assertEqual(status, 401)
        self.assertEqual(self.query("SELECT COUNT(*) FROM roster_imports"), [(0,)])

    def test_origin_exemption_needs_bearer_on_upload_routes_only(self) -> None:
        alice = self.browsers["alice"]
        status, _ = send(alice, "/api/roster/upload", base_export(), origin=None)
        self.assertEqual(status, 403)
        status, _ = send(alice, "/api/roster/upload", base_export(), origin="https://ailleurs.example")
        self.assertEqual(status, 403)
        status, _, _ = alice.call("POST", "/api/t/annotate_veteran", {"id": 1, "note": "x"},
                                  headers={"Authorization": "Bearer pdk_up_faux"}, origin=None)
        self.assertEqual(status, 403)


class DepotLinkTest(PassTwoCase):
    def ask(self, name: str = "alice") -> tuple[dict, str]:
        token = oauth_tokens(self.server, self.browsers[name], name, f"{name}-mot-de-passe")["access_token"]
        error, out = call_tool(self.server, token, "request_upload")
        self.assertFalse(error, out)
        return out, urlsplit(out["url"]).path

    def test_link_dies_with_password_change(self) -> None:
        _, path = self.ask()
        status, _, _ = self.browsers["alice"].call("POST", "/api/auth/password", {
            "current_password": "alice-mot-de-passe", "new_password": "alice-nouveau-mdp"})
        self.assertEqual(status, 200)
        self.assertNotEqual(send(Client(self.server.base), path, base_export())[0], 200)
        self.assertEqual(self.query("SELECT COUNT(*) FROM roster_imports"), [(0,)])

    def test_link_dies_with_deactivation(self) -> None:
        _, path = self.ask()
        self.server.admin.call("PATCH", f"/api/admin/users/{self.ids['alice']}", {"active": False})
        self.assertEqual(send(Client(self.server.base), path, base_export())[0], 404)
        self.assertEqual(Client(self.server.base).call("GET", path)[0], 404)

    def test_token_not_in_access_log(self) -> None:
        from paddock.roster import depot
        made, path = self.ask()
        token = path.rsplit("/", 1)[1]
        record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                                   ("127.0.0.1:5000", "POST", path + "/preview?x=1", "1.1", 200), None)
        self.assertTrue(depot.AccessLogFilter().filter(record))
        self.assertNotIn(token, record.getMessage())
        self.assertIn("/depot/", record.getMessage())
        self.assertIn(depot.AccessLogFilter, [type(f) for f in logging.getLogger("uvicorn.access").filters])

    def test_page_headers_and_escaping(self) -> None:
        self.server.admin.call("PATCH", f"/api/admin/users/{self.ids['alice']}",
                               {"display_name": "<script>alert(1)</script>"})
        _, path = self.ask()
        status, page, headers = Client(self.server.base).call("GET", path)
        self.assertEqual(status, 200)
        self.assertNotIn("<script>alert", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_concurrent_deposits_import_once(self) -> None:
        _, path = self.ask()
        results: list[int] = []
        barrier = threading.Barrier(4)

        def deposit() -> None:
            barrier.wait()
            results.append(send(Client(self.server.base), path, base_export())[0])
        threads = [threading.Thread(target=deposit) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(sorted(results).count(200), 1, results)
        self.assertEqual(self.query("SELECT COUNT(*) FROM roster_imports"), [(1,)])


class MasterFileTest(PassTwoCase):
    def test_regular_account_master_is_never_opened(self) -> None:
        token = self.upload_token()
        from paddock.ref import pipeline
        with mock.patch.object(pipeline, "check_master", side_effect=AssertionError("ouvert")):
            status, out = send(Client(self.server.base), "/api/roster/upload",
                               {**base_export(), "master.mdb": b"pas une base"}, token=token)
        self.assertEqual(status, 200, out)
        self.assertEqual(out["reference"]["status"], "refused")
        self.assertEqual(out["umas"]["total"], 3)
        leftovers = list((self.server.cfg.data_dir / "reference").glob("master*"))
        self.assertEqual(leftovers, [])

    def test_leftover_partial_files_removed_at_startup(self) -> None:
        import tempfile
        from paddock.app import create_app
        from paddock.core.config import load_settings
        from paddock.ref import pipeline
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = Path(tmp.name)
        folder = pipeline.reference_dir(data)
        stale = [folder / "master.abc123.part", folder / pipeline.INCOMING]
        for path in stale:
            path.write_bytes(b"reste")
        (folder / pipeline.CURRENT).write_bytes(b"copie courante")
        with pipeline.import_lock(data):   # un import en cours (commande import-ref) : rien n'est retiré
            self.assertEqual(pipeline.clean_leftovers(data), 0)
        self.assertEqual([p.exists() for p in stale], [True, True])
        app = create_app(load_settings({"PADDOCK_DATA_DIR": str(data), "PADDOCK_TEST_MODE": "1"}))
        app.state.data_lock.close()
        self.assertEqual([p.exists() for p in stale], [False, False])
        self.assertTrue((folder / pipeline.CURRENT).exists())


class CrossAccountTest(PassTwoCase):
    """Pont HTTP : aucun identifiant d'objet d'un autre compte n'est servi, quel que soit le kind."""

    def test_bob_reads_nothing_of_alice(self) -> None:
        alice, bob = self.browsers["alice"], self.browsers["bob"]
        self.assertEqual(send(alice, "/api/roster/upload", base_export())[0], 200)
        status, note, _ = alice.call("POST", "/api/t/note_create", {
            "level": "fact", "text": "Fait factice d'alice", "source_label": "essai", "status": "guide"})
        self.assertEqual(status, 200, note)
        status, prep, _ = alice.call("POST", "/api/t/prep_create", {"title": "Prépa d'alice"})
        self.assertEqual(status, 200, prep)
        owned = {"owned_uma": [u for (u,) in self.query("SELECT card_id FROM roster_umas")],
                 "owned_support": [s for (s,) in self.query("SELECT support_card_id FROM roster_supports")],
                 "veteran": [v for (v,) in self.query("SELECT trained_chara_id FROM roster_veterans")],
                 "note": [note["note"]["id"]], "preparation": [prep["preparation"]["id"]]}
        for kind, idents in owned.items():
            self.assertEqual(alice.call("GET", f"/api/k/{kind}/{idents[0]}")[0], 200, kind)
            for ident in idents:
                status, out, _ = bob.call("GET", f"/api/k/{kind}/{ident}")
                with self.subTest(kind=kind, ident=ident):
                    self.assertIn(status, (400, 404), out)
            listed = bob.call("GET", f"/api/k/{kind}")[1]
            self.assertEqual(listed["total"], 0, kind)
        status, out, _ = bob.call("POST", "/api/t/prep_add", {"node": "candidate",
                                                              "parent_id": prep["preparation"]["id"],
                                                              "fields": {"card_id": 900101}})
        self.assertEqual(status, 404, out)
        status, out, _ = bob.call("POST", "/api/t/annotate_veteran", {"id": owned["veteran"][0], "note": "x"})
        self.assertEqual(status, 404, out)
        status, out, _ = bob.call("POST", "/api/t/request_upload", {"ticket": 1})
        self.assertEqual(status, 400, out)
        status, out, _ = bob.call("POST", "/api/t/watch_ack", {"alert_id": 1})
        self.assertEqual(status, 403, out)
        brief = bob.call("POST", "/api/t/cm_brief", {"target": {"surface": "turf", "distance": 2000}})[1]
        self.assertEqual((brief["umas"]["total"], brief["veterans"]["total"], brief["supports"]["total"]),
                         (0, 0, 0))


if __name__ == "__main__":
    unittest.main()
