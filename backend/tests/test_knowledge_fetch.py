"""Récupération automatique des textes de référence (paddock.knowledge.fetch et sources) : règles d'adresse,
suivi de la seule redirection d'export de Google Docs, contrôles du contenu, import, état « inchangé », alertes,
échéances.
Aucun test n'appelle le réseau : les transports sont factices."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest import mock

from paddock.core import db
from paddock.knowledge import fetch, model, sources
from paddock.watch import alerts, http
from paddock.watch.settings import WatchSettings
from tests.support import DbTestCase
from tests.test_knowledge_docs import FAKE_DOC

DOC_ID = "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"
EXPORT = f"https://docs.google.com/document/d/{DOC_ID}/export?format=txt"
CONTENT = "https://doc-0c-1k-docstext.googleusercontent.com/export/abc/def?format=txt"
NOW = datetime(2026, 12, 12, 20, 0, tzinfo=timezone.utc)
HOSTS = frozenset({"docs.google.com"})


def reply(status: int = 200, body: bytes | str = b"", **headers: str) -> http.Response:
    if isinstance(body, str):
        body = body.encode("utf-8")
    return http.Response(status, {k.replace("_", "-"): v for k, v in headers.items()}, body)


def text_reply(text: str) -> http.Response:
    return reply(200, text, Content_Type="text/plain; charset=UTF-8")


class FakeTransport:
    """Rejoue des réponses (ou des exceptions) dans l'ordre et note chaque appel."""

    def __init__(self, *replies: http.Response | Exception) -> None:
        self.replies = list(replies)
        self.calls: list[dict[str, Any]] = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append({"method": method, "url": url, "headers": dict(headers), "body": body})
        if not self.replies:
            raise AssertionError(f"appel inattendu : {url}")
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def google(text: str) -> FakeTransport:
    """Chemin réel observé : 302 de docs.google.com vers googleusercontent.com, puis 200 en texte brut."""
    return FakeTransport(reply(302, Location=CONTENT), text_reply(text))


class NormalizeUrlTest(unittest.TestCase):
    def test_google_docs_forms(self) -> None:
        for url in (f"https://docs.google.com/document/d/{DOC_ID}/edit",
                    f"https://docs.google.com/document/d/{DOC_ID}/edit?usp=sharing#heading=h.abc",
                    f"https://docs.google.com/document/d/{DOC_ID}/edit?tab=t.0",
                    f"https://docs.google.com/document/d/{DOC_ID}/view",
                    f"https://docs.google.com/document/d/{DOC_ID}",
                    f"https://docs.google.com/document/d/{DOC_ID}/",
                    f"https://docs.google.com/document/u/0/d/{DOC_ID}/edit",
                    f"https://docs.google.com/document/d/{DOC_ID}/export?format=pdf",
                    f"https://DOCS.Google.com/document/d/{DOC_ID}/export?format=txt",
                    f"  https://docs.google.com:443/document/d/{DOC_ID}/edit  "):
            with self.subTest(url=url):
                self.assertEqual(fetch.normalize_url(url, HOSTS), EXPORT)

    def test_refused(self) -> None:
        refused = {
            "http": f"http://docs.google.com/document/d/{DOC_ID}/edit",
            "ftp": f"ftp://docs.google.com/document/d/{DOC_ID}/edit",
            "file": "file:///etc/passwd",
            "sans schéma": f"docs.google.com/document/d/{DOC_ID}/edit",
            "autre hôte": "https://example.com/doc.txt",
            "hôte voisin": f"https://docs.google.com.evil.example/document/d/{DOC_ID}/edit",
            "sous-domaine": f"https://x.docs.google.com/document/d/{DOC_ID}/edit",
            "point final": f"https://docs.google.com./document/d/{DOC_ID}/edit",
            "localhost": "https://localhost/document/d/x/edit",
            "ip v4": "https://127.0.0.1/doc.txt",
            "ip v4 décimale": "https://2130706433/doc.txt",
            "ip v6": "https://[::1]/doc.txt",
            "métadonnées": "https://169.254.169.254/latest/meta-data/",
            "port": f"https://docs.google.com:8443/document/d/{DOC_ID}/edit",
            "port 80": f"https://docs.google.com:80/document/d/{DOC_ID}/edit",
            "port invalide": f"https://docs.google.com:99999/document/d/{DOC_ID}/edit",
            "identifiants": f"https://user:pw@docs.google.com/document/d/{DOC_ID}/edit",
            "utilisateur": f"https://user@docs.google.com/document/d/{DOC_ID}/edit",
            "faux hôte arobase": f"https://docs.google.com@127.0.0.1/document/d/{DOC_ID}/edit",
            "fragment arobase": f"https://127.0.0.1#@docs.google.com/document/d/{DOC_ID}/edit",
            "barre inverse": f"https://127.0.0.1\\@docs.google.com/document/d/{DOC_ID}/edit",
            "tableur": f"https://docs.google.com/spreadsheets/d/{DOC_ID}/edit",
            "publié": "https://docs.google.com/document/d/e/2PACX-1vabc/pub",
            "chemin libre": "https://docs.google.com/a/b",
            "identifiant court": "https://docs.google.com/document/d/abc/edit",
            "espace interne": f"https://docs.google.com/document/d/{DOC_ID} x/edit",
            "retour ligne": f"https://docs.google.com/document/d/{DOC_ID}/edit\r\nX: y",
            "vide": "",
            "trop longue": "https://docs.google.com/document/d/" + "a" * 3000,
        }
        for name, url in refused.items():
            with self.subTest(name):
                with self.assertRaises(fetch.SourceError):
                    fetch.normalize_url(url, HOSTS)

    def test_extra_hosts_from_environment(self) -> None:
        hosts = fetch.allowed_hosts({"PADDOCK_DOC_HOSTS": " Raw.Example.org , ,docs.example.net"})
        self.assertEqual(hosts, {"docs.google.com", "raw.example.org", "docs.example.net"})
        self.assertEqual(fetch.normalize_url("https://raw.example.org/guide.txt?x=1#f", hosts),
                         "https://raw.example.org/guide.txt?x=1")
        with self.assertRaises(fetch.SourceError):
            fetch.normalize_url("https://other.example.org/guide.txt", hosts)

    def test_environment_cannot_allow_internal_names(self) -> None:
        hosts = fetch.allowed_hosts({"PADDOCK_DOC_HOSTS": "localhost,127.0.0.1,[::1],intranet,a.localhost,"
                                                          "x.internal,b.local,10.0.0.1,ok.example.org"})
        self.assertEqual(hosts, {"docs.google.com", "ok.example.org"})
        self.assertEqual(fetch.allowed_hosts({}), {"docs.google.com"})

    def test_public_address_check(self) -> None:
        def resolver(addresses):
            return lambda host, port, *a, **k: [(2, 1, 6, "", (ip, port)) for ip in addresses]
        fetch.check_public_host("docs.google.com", resolver(["142.250.75.238"]))
        for addresses in (["127.0.0.1"], ["10.1.2.3"], ["192.168.1.10"], ["169.254.169.254"], ["::1"],
                          ["142.250.75.238", "172.16.0.5"], ["fd00::1"], ["100.64.0.1"], ["0.0.0.0"]):
            with self.subTest(addresses=addresses):
                with self.assertRaises(http.TransportError):
                    fetch.check_public_host("docs.google.com", resolver(addresses))

        def broken(*_args, **_kwargs):
            raise OSError("pas de DNS")
        with self.assertRaises(http.TransportError):
            fetch.check_public_host("docs.google.com", broken)


class RealTransportTest(unittest.TestCase):
    def test_internal_name_refused_before_connecting(self) -> None:
        """Le transport réel résout le nom et refuse une adresse interne sans ouvrir de connexion."""
        env = {k: v for k, v in __import__("os").environ.items() if k.lower() != "https_proxy"}
        with mock.patch.dict("os.environ", env, clear=True), \
                mock.patch.object(fetch._OPENER, "open", side_effect=AssertionError("connexion ouverte")):
            with self.assertRaises(http.TransportError):
                fetch.doc_transport("GET", "https://localhost/x", {}, None, 1.0)

    def test_general_transport_still_refuses_redirects(self) -> None:
        self.assertIsNone(http._RefuseRedirects().redirect_request(None, None, 302, "", {}, CONTENT))


class RedirectTest(unittest.TestCase):
    def test_allowed(self) -> None:
        self.assertEqual(fetch.check_redirect(CONTENT, EXPORT, HOSTS), CONTENT)
        same = f"https://docs.google.com/document/d/{DOC_ID}/export?format=txt&x=1"
        self.assertEqual(fetch.check_redirect(same, EXPORT, HOSTS), same)
        self.assertEqual(fetch.check_redirect("/document/x", EXPORT, HOSTS), "https://docs.google.com/document/x")

    def test_refused(self) -> None:
        for location in ("http://doc-0c.googleusercontent.com/export", "https://googleusercontent.com/export",
                         "https://evil.example/googleusercontent.com", "https://x.googleusercontent.com.evil.example/",
                         "https://127.0.0.1/", "https://localhost/", "https://[::1]/",
                         "https://u:p@doc-0c.googleusercontent.com/export",
                         "https://doc-0c.googleusercontent.com:8443/export", "ftp://doc.googleusercontent.com/",
                         "https://accounts.google.com/ServiceLogin?continue=x", "//127.0.0.1/x", ""):
            with self.subTest(location=location):
                with self.assertRaises(fetch.FetchError):
                    fetch.check_redirect(location, EXPORT, HOSTS)

    def test_googleusercontent_only_from_google_docs(self) -> None:
        hosts = frozenset({"docs.google.com", "raw.example.org"})
        with self.assertRaises(fetch.FetchError):
            fetch.check_redirect(CONTENT, "https://raw.example.org/a.txt", hosts)
        self.assertEqual(fetch.check_redirect("https://raw.example.org/b.txt", "https://raw.example.org/a.txt",
                                              hosts), "https://raw.example.org/b.txt")

    def test_login_page_message(self) -> None:
        with self.assertRaises(fetch.FetchError) as ctx:
            fetch.check_redirect("https://accounts.google.com/v3/signin/identifier?continue=x", EXPORT, HOSTS)
        self.assertIn("pas accessible publiquement", str(ctx.exception))


class FetchTextTest(unittest.TestCase):
    def test_follows_export_redirect(self) -> None:
        transport = google("Hello\nWorld\n")
        result = fetch.fetch_text(EXPORT, transport, HOSTS)
        self.assertEqual(result.text, "Hello\nWorld\n")
        self.assertEqual(result.sha256, hashlib.sha256("Hello\nWorld\n".encode()).hexdigest())
        self.assertEqual([c["url"] for c in transport.calls], [EXPORT, CONTENT])
        for call in transport.calls:
            self.assertEqual(call["method"], "GET")
            self.assertIsNone(call["body"])
            names = {k.lower() for k in call["headers"]}
            self.assertEqual(names, {"user-agent", "accept"})
            self.assertTrue(call["headers"]["User-Agent"].startswith("Paddock/"))
        self.assertEqual([c["status"] for c in result.calls], [302, 200])

    def test_bom_removed(self) -> None:
        result = fetch.fetch_text(EXPORT, FakeTransport(text_reply("﻿Texte é")), HOSTS)
        self.assertEqual(result.text, "Texte é")

    def test_at_most_three_redirects(self) -> None:
        loop = [reply(302, Location=f"https://docs.google.com/document/d/{DOC_ID}/export?n={i}") for i in range(4)]
        with self.assertRaises(fetch.FetchError) as ctx:
            fetch.fetch_text(EXPORT, FakeTransport(*loop), HOSTS)
        self.assertIn("redirections", str(ctx.exception))
        ok = FakeTransport(*loop[:3], text_reply("ok"))
        self.assertEqual(fetch.fetch_text(EXPORT, ok, HOSTS).text, "ok")

    def test_redirect_to_internal_host_never_called(self) -> None:
        for location in ("https://127.0.0.1/x", "https://localhost/x", "http://doc.googleusercontent.com/x",
                         "https://metadata.google.internal/computeMetadata/v1/"):
            with self.subTest(location=location):
                transport = FakeTransport(reply(302, Location=location))
                with self.assertRaises(fetch.FetchError):
                    fetch.fetch_text(EXPORT, transport, HOSTS)
                self.assertEqual(len(transport.calls), 1)

    def test_redirect_without_location(self) -> None:
        with self.assertRaises(fetch.FetchError):
            fetch.fetch_text(EXPORT, FakeTransport(reply(302)), HOSTS)

    def test_refuses_url_outside_whitelist(self) -> None:
        transport = FakeTransport()
        for url in ("https://127.0.0.1/x", "http://docs.google.com/document/d/x/export", "https://example.com/"):
            with self.assertRaises(fetch.FetchError):
                fetch.fetch_text(url, transport, HOSTS)
        self.assertEqual(transport.calls, [])

    def test_html_is_not_public(self) -> None:
        for response in (reply(200, "<!DOCTYPE html><html>Sign in</html>", Content_Type="text/html; charset=utf-8"),
                         reply(200, "  <html><body>Connexion</body></html>", Content_Type="text/plain"),
                         reply(401, "x"), reply(403, "x")):
            with self.subTest(status=response.status):
                with self.assertRaises(fetch.FetchError) as ctx:
                    fetch.fetch_text(EXPORT, FakeTransport(response), HOSTS)
                self.assertIn("le document n'est pas accessible publiquement", str(ctx.exception))

    def test_content_checks(self) -> None:
        cases = {
            "type": reply(200, "x", Content_Type="application/pdf"),
            "sans type": reply(200, "x"),
            "latin-1": reply(200, "é".encode("latin-1"), Content_Type="text/plain"),
            "binaire": reply(200, b"abc\x00def", Content_Type="text/plain"),
            "vide": reply(200, b"   \n", Content_Type="text/plain"),
            "404": reply(404, "x"),
            "500": reply(500, "x"),
            "trop gros": reply(200, b"a" * (fetch.MAX_DOC_BYTES + 1), Content_Type="text/plain"),
        }
        for name, response in cases.items():
            with self.subTest(name):
                with self.assertRaises(fetch.FetchError) as ctx:
                    fetch.fetch_text(EXPORT, FakeTransport(response), HOSTS)
                self.assertLessEqual(len(str(ctx.exception)), fetch.ERROR_MAX)

    def test_transport_errors(self) -> None:
        for exc in (http.TransportError("x"), fetch.TooLarge("x"), RuntimeError("bogue")):
            with self.subTest(exc=type(exc).__name__):
                with self.assertRaises(fetch.FetchError):
                    fetch.fetch_text(EXPORT, FakeTransport(exc), HOSTS)

    def test_retry_after(self) -> None:
        for status in (429, 503):
            with self.subTest(status=status):
                with self.assertRaises(fetch.FetchError) as ctx:
                    fetch.fetch_text(EXPORT, FakeTransport(reply(status, Retry_After="7200")), HOSTS, now=NOW)
                self.assertEqual(ctx.exception.retry_until, NOW + timedelta(hours=2))


class ChangelogTest(unittest.TestCase):
    def test_most_recent_date(self) -> None:
        text = "\n".join(["Intro", "Table Of Contents", "Changelog", "Other", "", "Changelog",
                          "11/14/2025", "Author", "* change", "09/16/2025", "Author", "* x", "", "",
                          "07/21/2025:", "Author", "* y", "", "Other", "Something 12/30/2025 in text"])
        self.assertEqual(fetch.changelog_date(text), "2025-11-14")

    def test_unreliable_cases(self) -> None:
        self.assertIsNone(fetch.changelog_date("No changelog here 11/14/2025"))
        self.assertIsNone(fetch.changelog_date("Changelog\nSome text\n11/14/2025"))
        self.assertIsNone(fetch.changelog_date("Changelog\n13/45/2025\n"))
        self.assertIsNone(fetch.changelog_date("Changelog\n02/30/2025\n"))

    def test_day_first_when_unambiguous(self) -> None:
        self.assertEqual(fetch.changelog_date("Changelog\n25/11/2025\n03/11/2025\n"), "2025-11-25")


class SourcesTest(DbTestCase):
    def test_create_and_defaults(self) -> None:
        with db.transaction(self.db_path) as conn:
            source = sources.create_source(conn, "Reference", f"https://docs.google.com/document/d/{DOC_ID}/edit",
                                           created_by=self.account_id, hosts=HOSTS, now=NOW)
        self.assertEqual(source["fetch_url"], EXPORT)
        self.assertEqual(source["interval_days"], 7)
        self.assertTrue(source["enabled"])
        self.assertIsNone(source["last_checked_at"])
        self.assertEqual(source["next_due_at"], "2026-12-12T20:00:00Z")
        self.assertEqual(source["last_status_label"], "jamais vérifiée")

    def test_validation(self) -> None:
        with db.transaction(self.db_path) as conn:
            with self.assertRaises(fetch.SourceError):
                sources.create_source(conn, "X", "https://127.0.0.1/doc", hosts=HOSTS)
            with self.assertRaises(ValueError):
                sources.create_source(conn, "  ", EXPORT, hosts=HOSTS)
            with self.assertRaises(ValueError):
                sources.create_source(conn, "x" * 201, EXPORT, hosts=HOSTS)
            first = sources.create_source(conn, "Doc", EXPORT, interval_days=0, hosts=HOSTS)
            self.assertEqual(first["interval_days"], 1)   # plancher codé en dur
            with self.assertRaises(sources.SourceExists):
                sources.create_source(conn, "Doc", EXPORT, hosts=HOSTS)
            with self.assertRaises(ValueError):
                sources.create_source(conn, "Autre", EXPORT, interval_days="abc", hosts=HOSTS)
            updated = sources.update_source(conn, first["id"], enabled=False, interval_days=400)
            self.assertFalse(updated["enabled"])
            self.assertEqual(updated["interval_days"], sources.MAX_INTERVAL_DAYS)
            self.assertTrue(sources.delete_source(conn, first["id"]))
            self.assertFalse(sources.delete_source(conn, first["id"]))

    def test_floor_enforced_by_schema(self) -> None:
        with db.transaction(self.db_path) as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO doc_sources (title, url, fetch_url, interval_days) VALUES ('a', 'b', 'c', 0)")


class CheckSourceTestCase(DbTestCase):
    def setUp(self) -> None:
        super().setUp()
        with db.transaction(self.db_path) as conn:
            self.source = sources.create_source(conn, "Fake Reference", f"https://docs.google.com/document/d/"
                                                f"{DOC_ID}/edit", hosts=HOSTS, now=NOW)
        self.notified: list[str] = []
        self.settings = WatchSettings(notify_url="https://ntfy.example/sujet")

    def notify(self, method, url, headers, body, timeout):
        self.notified.append(body.decode())
        return http.Response(200)

    def check(self, transport, now=NOW, manual=False, notify=None):
        return fetch.check_source(self.db_path, self.source["id"], transport, now, manual=manual, hosts=HOSTS,
                                  notify_transport=notify or self.notify, watch_settings=self.settings)

    def row(self) -> dict[str, Any]:
        with db.transaction(self.db_path, write=False) as conn:
            return dict(conn.execute("SELECT * FROM doc_sources WHERE id = ?", (self.source["id"],)).fetchone())

    def query(self, sql: str, params: tuple = ()) -> list:
        with db.transaction(self.db_path, write=False) as conn:
            return [tuple(r) for r in conn.execute(sql, params)]


class CheckSourceTest(CheckSourceTestCase):
    def test_first_import_then_unchanged(self) -> None:
        result = self.check(google(FAKE_DOC))
        self.assertEqual(result["status"], "ok", result)
        self.assertGreater(result["summary"]["added"], 3)
        row = self.row()
        self.assertEqual(row["last_status"], "ok")
        self.assertEqual(row["doc_version"], "2026-12-12")
        self.assertEqual(row["last_checked_at"], "2026-12-12T20:00:00Z")
        self.assertEqual(row["last_changed_at"], "2026-12-12T20:00:00Z")
        self.assertEqual(row["next_due_at"], "2026-12-19T20:00:00Z")
        self.assertEqual(row["content_size"], len(FAKE_DOC.lstrip("﻿").encode()))
        self.assertEqual(len(row["content_sha256"]), 64)
        sections = self.query("SELECT doc_title, doc_version, source_url, status, author FROM knowledge_notes"
                              " WHERE level = 'source'")
        self.assertEqual({s[0] for s in sections}, {"Fake Reference"})
        self.assertEqual({s[1] for s in sections}, {"2026-12-12"})
        self.assertEqual({s[2] for s in sections}, {self.source["url"]})
        # Premier chargement : pas d'alerte de modification.
        self.assertEqual(self.query("SELECT COUNT(*) FROM watch_alerts"), [(0,)])
        # Journal des appels sortants : chemin masqué, ni identifiant du document ni paramètre.
        logged = self.query("SELECT service, route, status FROM outbound_calls ORDER BY id")
        self.assertEqual([r[2] for r in logged], [302, 200])
        for _service, route, _status in logged:
            self.assertNotIn(DOC_ID, route)
            self.assertNotIn("?", route)

        later = NOW + timedelta(days=8)
        again = self.check(google(FAKE_DOC), now=later)
        self.assertEqual(again["status"], "unchanged")
        self.assertIsNone(again.get("summary"))
        row = self.row()
        self.assertEqual(row["last_status"], "unchanged")
        self.assertEqual(row["doc_version"], "2026-12-12")
        self.assertEqual(row["last_changed_at"], "2026-12-12T20:00:00Z")
        self.assertEqual(row["last_checked_at"], fetch.http.iso(later))

    def test_change_imports_flags_and_alerts(self) -> None:
        self.check(google(FAKE_DOC))
        with db.transaction(self.db_path) as conn:
            section = conn.execute("SELECT id FROM knowledge_notes WHERE level = 'source' AND title = 'Speed Things'"
                                   ).fetchone()[0]
            fact = model.create_note(conn, level="fact", account_id=self.account_id, body="Vitesse", status="document",
                                     author="player", source_label="Doc", source_note_id=section)
        changed = FAKE_DOC.replace("Speed is simple.", "Speed is subtle.").replace("Beta text", "Gamma text")
        later = NOW + timedelta(days=8)
        result = self.check(google(changed), now=later)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["summary"]["modified"], 2)
        self.assertEqual(result["summary"]["flagged_facts"], 1)
        self.assertEqual(self.row()["doc_version"], "2026-12-20")
        self.assertIsNotNone(self.query("SELECT review_reason FROM knowledge_notes WHERE id = ?", (fact,))[0][0])
        rows = self.query("SELECT kind, detail FROM watch_alerts")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], "reference_doc_changed")
        detail = json.loads(rows[0][1])
        self.assertEqual((detail["added"], detail["modified"], detail["removed"]), (0, 2, 0))
        self.assertEqual(detail["title"], "Fake Reference")
        self.assertEqual(result["alert_id"] is not None, True)
        self.assertEqual(len(self.notified), 1)
        self.assertIn("Sections : 0 ajoutée(s), 2 modifiée(s), 0 disparue(s)", self.notified[0])
        with db.transaction(self.db_path, write=False) as conn:
            self.assertEqual(alerts.get_alert(conn, result["alert_id"])["label"], "Document de référence modifié")

    def test_notification_failure_does_not_fail(self) -> None:
        self.check(google(FAKE_DOC))

        def broken(*_args):
            raise http.TransportError("panne")
        result = self.check(google(FAKE_DOC + "\nNew Topic Here\nNew text.\n"), now=NOW + timedelta(days=8),
                            notify=broken)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(self.row()["last_status"], "ok")

    def test_changelog_date_used(self) -> None:
        text = FAKE_DOC.replace("A small guide for tests.", "A small guide.\r\n\r\nChangelog\r\n10/02/2025\r\n"
                                                             "Someone\r\n* Fixed things.\r\n08/01/2025\r\n* Older.")
        result = self.check(google(text))
        self.assertEqual(result["status"], "ok", result)
        row = self.row()
        self.assertEqual(row["changelog_date"], "2025-10-02")
        dates = self.query("SELECT DISTINCT source_date FROM knowledge_notes WHERE level = 'source'")
        self.assertEqual(dates, [("2025-10-02",)])

    def test_errors_keep_normal_schedule(self) -> None:
        cases = [
            (FakeTransport(http.TransportError("x")), "injoignable"),
            (FakeTransport(reply(302, Location="https://accounts.google.com/ServiceLogin")),
             "pas accessible publiquement"),
        ]
        moment = NOW
        for transport, expected in cases:
            with self.subTest(expected=expected):
                result = self.check(transport, now=moment)
                row = self.row()
                self.assertEqual(result["status"], "error")
                self.assertEqual(row["last_status"], "error")
                self.assertIn(expected, row["last_error"])
                self.assertEqual(row["next_due_at"], http.iso(moment + timedelta(days=7)))
                self.assertEqual(len(transport.calls), 1)   # aucune relance
                moment += timedelta(days=8)

    def test_error_keeps_last_import(self) -> None:
        self.check(google(FAKE_DOC))
        self.check(FakeTransport(reply(500)), now=NOW + timedelta(days=8))
        row = self.row()
        self.assertEqual(row["last_status"], "error")
        self.assertEqual(row["doc_version"], "2026-12-12")
        self.assertIsNotNone(row["content_sha256"])

    def test_retry_after_pushes_due_date(self) -> None:
        result = self.check(FakeTransport(reply(429, Retry_After=str(10 * 86400))))
        self.assertEqual(result["status"], "error")
        row = self.row()
        self.assertEqual(row["next_due_at"], http.iso(NOW + http.MAX_RETRY_AFTER))
        self.assertEqual(row["retry_after_until"], http.iso(NOW + http.MAX_RETRY_AFTER))
        # Vérification manuelle refusée tant que le délai demandé court : aucun appel.
        transport = FakeTransport()
        deferred = self.check(transport, now=NOW + timedelta(days=1), manual=True)
        self.assertEqual(deferred["status"], "deferred")
        self.assertEqual(transport.calls, [])

    def test_not_due_and_disabled(self) -> None:
        self.check(google(FAKE_DOC))
        transport = FakeTransport()
        self.assertEqual(self.check(transport, now=NOW + timedelta(days=1))["status"], "not_due")
        with db.transaction(self.db_path) as conn:
            sources.update_source(conn, self.source["id"], enabled=False)
        self.assertEqual(self.check(transport, now=NOW + timedelta(days=30))["status"], "not_due")
        self.assertEqual(transport.calls, [])

    def test_manual_check_ignores_schedule_but_not_spacing(self) -> None:
        self.check(google(FAKE_DOC))
        transport = FakeTransport()
        too_soon = self.check(transport, now=NOW + timedelta(seconds=10), manual=True)
        self.assertEqual(too_soon["status"], "deferred")
        self.assertEqual(transport.calls, [])
        later = self.check(google(FAKE_DOC), now=NOW + timedelta(hours=1), manual=True)
        self.assertEqual(later["status"], "unchanged")

    def test_disabled_source_can_be_checked_manually(self) -> None:
        with db.transaction(self.db_path) as conn:
            sources.update_source(conn, self.source["id"], enabled=False)
        self.assertEqual(self.check(google(FAKE_DOC), manual=True)["status"], "ok")

    def test_source_whitelist_rechecked_at_fetch(self) -> None:
        with db.transaction(self.db_path) as conn:
            conn.execute("UPDATE doc_sources SET fetch_url = 'https://127.0.0.1/x' WHERE id = ?", (self.source["id"],))
        transport = FakeTransport()
        result = self.check(transport)
        self.assertEqual(result["status"], "error")
        self.assertEqual(transport.calls, [])

    def test_unknown_source(self) -> None:
        with self.assertRaises(LookupError):
            fetch.check_source(self.db_path, 999, FakeTransport(), NOW, hosts=HOSTS)

    def test_due_cycle_and_next_due(self) -> None:
        with db.transaction(self.db_path) as conn:
            other = sources.create_source(conn, "Other Doc", "https://docs.google.com/document/d/"
                                          "ZZZZZZZZZZZZZZZZZZZZZZZZZZ/edit", hosts=HOSTS, now=NOW)
            sources.update_source(conn, other["id"], enabled=False)
        results = fetch.check_due(self.db_path, google(FAKE_DOC), NOW, hosts=HOSTS,
                                  notify_transport=self.notify, watch_settings=self.settings)
        self.assertEqual([r["source_id"] for r in results], [self.source["id"]])
        self.assertEqual(fetch.next_due(self.db_path), NOW + timedelta(days=7))
        self.assertEqual(fetch.check_due(self.db_path, FakeTransport(), NOW + timedelta(days=1), hosts=HOSTS), [])
        with db.transaction(self.db_path) as conn:
            sources.update_source(conn, self.source["id"], enabled=False)
        self.assertIsNone(fetch.next_due(self.db_path))


class ImportUploadTest(CheckSourceTestCase):
    def test_import_text_alerts_on_change_only(self) -> None:
        with db.transaction(self.db_path) as conn:
            first = fetch.import_text(conn, FAKE_DOC, title="Manual Doc", version="v1", now=NOW)
            self.assertIsNone(first["alert_id"])
            same = fetch.import_text(conn, FAKE_DOC, title="Manual Doc", version="v2", now=NOW)
            self.assertIsNone(same["alert_id"])
            changed = fetch.import_text(conn, FAKE_DOC.replace("Speed is simple.", "Speed."), title="Manual Doc",
                                        version="v3", now=NOW)
            self.assertIsNotNone(changed["alert_id"])
        self.assertEqual(self.query("SELECT COUNT(*) FROM watch_alerts WHERE kind = 'reference_doc_changed'"), [(1,)])


class LoopTest(DbTestCase):
    def test_loop_checks_due_sources_and_sleeps(self) -> None:
        with db.transaction(self.db_path) as conn:
            sources.create_source(conn, "Fake Reference", EXPORT, hosts=HOSTS)
        delays: list[float] = []

        async def sleep(seconds: float) -> None:
            delays.append(seconds)
            if len(delays) >= 3:
                raise asyncio.CancelledError

        transport = google(FAKE_DOC)
        with mock.patch.object(fetch, "allowed_hosts", return_value=HOSTS), \
                mock.patch.dict("os.environ", {"PADDOCK_NOTIFY_URL": ""}):
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(fetch.run_forever(self.db_path, transport=transport, sleep=sleep))
        self.assertEqual(len(transport.calls), 2)   # un seul passage dû : redirection puis texte
        self.assertTrue(60 <= delays[0] <= fetch.START_DELAY_MAX)
        # Ensuite : réveil au plus tard après IDLE_POLL, plus le décalage aléatoire.
        for delay in delays[1:]:
            self.assertTrue(60 <= delay <= fetch.IDLE_POLL_SECONDS + fetch.JITTER_SECONDS, delay)

    def test_loop_survives_errors(self) -> None:
        delays: list[float] = []

        async def sleep(seconds: float) -> None:
            delays.append(seconds)
            if len(delays) >= 2:
                raise asyncio.CancelledError

        with mock.patch.object(fetch, "check_due", side_effect=sqlite3.OperationalError("panne")):
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(fetch.run_forever(self.db_path, transport=FakeTransport(), sleep=sleep))
        self.assertEqual(len(delays), 2)


if __name__ == "__main__":
    unittest.main()
