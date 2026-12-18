"""Veille : notification facultative d'une alerte (faux transport)."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from paddock.watch import notify, versions
from paddock.watch.alerts import create_alert, get_alert
from paddock.watch.http import Response, TransportError
from paddock.watch.settings import WatchSettings
from tests.support import DbTestCase
from tests.test_watch_versions import FakeTransport, version_answer

URL = "https://notify.example.invalid/paddock"
T0 = datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc)


class NotifyTest(DbTestCase):
    def alert(self):
        conn = self.conn()
        alert_id = create_alert(conn, "game_version_changed", {
            "previous": {"app_version": "1.0.0", "resource_version": "1"},
            "current": {"app_version": "1.0.1", "resource_version": "2"},
            "announcements_url": "https://umamusume.com/news/"})
        return get_alert(conn, alert_id)

    def test_nothing_sent_without_url(self):
        transport = FakeTransport()
        self.assertFalse(notify.send_alert(WatchSettings(), self.alert(), transport))
        self.assertEqual(transport.requests, [])

    def test_post_text_with_title(self):
        transport = FakeTransport(Response(200))
        self.assertTrue(notify.send_alert(WatchSettings(notify_url=URL), self.alert(), transport, conn=self.conn()))
        request = transport.requests[0]
        self.assertEqual((request["method"], request["url"]), ("POST", URL))
        title = request["headers"]["Title"]
        title.encode("ascii")
        self.assertIn("Version du jeu changee", title)
        body = request["body"].decode("utf-8")
        self.assertIn("1.0.1", body)
        self.assertIn("https://umamusume.com/news/", body)
        self.assertNotIn("Authorization", request["headers"])
        row = self.conn().execute("SELECT * FROM outbound_calls").fetchone()
        self.assertEqual((row["service"], row["route"], row["status"]), ("notify", "POST", 200))

    def test_token_read_from_file_and_never_logged(self):
        token_file = self.data_dir / "token"
        token_file.write_text("secret-jeton-123\n", encoding="utf-8")
        settings = WatchSettings(notify_url=URL, notify_token_file=str(token_file))
        transport = FakeTransport(Response(500))
        with self.assertLogs("paddock.watch", level="WARNING") as logs:
            self.assertFalse(notify.send_alert(settings, self.alert(), transport, conn=self.conn()))
        self.assertEqual(transport.requests[0]["headers"]["Authorization"], "Bearer secret-jeton-123")
        self.assertNotIn("secret-jeton-123", "\n".join(logs.output))
        self.assertNotIn(URL, "\n".join(logs.output))
        rows = [tuple(r) for r in self.conn().execute("SELECT * FROM outbound_calls")]
        self.assertNotIn("secret-jeton-123", repr(rows))
        self.assertNotIn("example", repr(rows))

    def test_missing_token_file_sends_nothing(self):
        settings = WatchSettings(notify_url=URL, notify_token_file=str(self.data_dir / "absent"))
        transport = FakeTransport()
        with self.assertLogs("paddock.watch", level="WARNING"):
            self.assertFalse(notify.send_alert(settings, self.alert(), transport))
        self.assertEqual(transport.requests, [])

    def test_network_failure_is_silent(self):
        transport = FakeTransport(TransportError("boom"))
        with self.assertLogs("paddock.watch", level="WARNING"):
            self.assertFalse(notify.send_alert(WatchSettings(notify_url=URL), self.alert(), transport))
        self.assertEqual(len(transport.requests), 1)

    def test_bad_scheme_refused(self):
        transport = FakeTransport()
        with self.assertLogs("paddock.watch", level="WARNING"):
            self.assertFalse(notify.send_alert(WatchSettings(notify_url="file:///tmp/x"), self.alert(), transport))
        self.assertEqual(transport.requests, [])

    def test_reference_change_text(self):
        conn = self.conn()
        alert_id = create_alert(conn, "reference_changed", {"objects_count": {"skill": 3, "uma": 1}})
        transport = FakeTransport(Response(200))
        notify.send_alert(WatchSettings(notify_url=URL), get_alert(conn, alert_id), transport)
        body = transport.requests[0]["body"].decode("utf-8")
        self.assertIn("skill : 3", body)

    def test_cycle_notifies_new_alert(self):
        conn = self.conn()
        versions.check_once(conn, FakeTransport(version_answer()), T0)
        conn.execute("UPDATE watch_schedule SET next_due_at = NULL")
        notifier = FakeTransport(Response(200))
        settings = WatchSettings(enabled=True, notify_url=URL)
        versions._cycle(self.db_path, settings, FakeTransport(version_answer(app="2.0.0")), notifier)
        self.assertEqual(len(notifier.requests), 1)
        self.assertIn("2.0.0", notifier.requests[0]["body"].decode("utf-8"))
        alert = json.loads(conn.execute("SELECT detail FROM watch_alerts").fetchone()[0])
        self.assertEqual(alert["current"]["app_version"], "2.0.0")

    def test_pending_notified_once(self):
        conn = self.conn()
        create_alert(conn, "reference_changed", {"objects_count": {"skill": 1}})
        create_alert(conn, "reference_changed", {"objects_count": {"skill": 2}})
        transport = FakeTransport(Response(200), TransportError("x"))
        settings = WatchSettings(notify_url=URL)
        with self.assertLogs("paddock.watch", level="WARNING"):
            self.assertEqual(notify.notify_pending(conn, settings, transport), 1)
        self.assertEqual(notify.notify_pending(conn, settings, transport), 0)
        self.assertEqual(len(transport.requests), 2)

    def test_pending_without_url(self):
        conn = self.conn()
        create_alert(conn, "reference_changed", {})
        self.assertEqual(notify.notify_pending(conn, WatchSettings(), FakeTransport()), 0)
        self.assertIsNone(conn.execute("SELECT notified_at FROM watch_alerts").fetchone()[0])


class SettingsNotifyTest(DbTestCase):
    """Notification réglée dans l'administration : essai lisible, adresse et jeton relus sans redémarrage."""

    def test_send_test_outcomes(self):
        token_file = self.data_dir / "jeton"
        token_file.write_text("jeton-factice-55\n", encoding="utf-8")
        settings = WatchSettings(notify_url=URL, notify_token_file=str(token_file))
        transport = FakeTransport(Response(200))
        result = notify.send_test(settings, transport, self.conn())
        self.assertEqual(result["outcome"], "ok")
        self.assertEqual(transport.requests[0]["headers"]["Authorization"], "Bearer jeton-factice-55")
        self.assertIn("essai", transport.requests[0]["body"].decode("utf-8"))
        cases = [
            (WatchSettings(), None, "no_url", "Aucune adresse"),
            (settings, Response(401), "refused", "401"),
            (settings, Response(500), "error", "500"),
            (settings, TransportError("x"), "unreachable", "injoignable"),
            (WatchSettings(notify_url=URL, notify_token_file=str(self.data_dir / "absent")), None, "token", "Jeton"),
        ]
        for current, answer, outcome, words in cases:
            with self.subTest(outcome=outcome):
                result = notify.send_test(current, FakeTransport(*([answer] if answer else [])), self.conn())
                self.assertEqual(result["outcome"], outcome)
                self.assertIn(words, result["message"])
                self.assertNotIn("jeton-factice-55", json.dumps(result))
                self.assertNotIn(URL, result["message"])

    def test_reference_import_uses_admin_settings(self):
        from paddock.settings import store
        from paddock.watch import settings as watch_settings
        store.update(self.data_dir, {"notify_url": URL}, env={})
        loaded = watch_settings.load_for(self.conn(), env={})
        self.assertEqual(loaded.notify_url, URL)
