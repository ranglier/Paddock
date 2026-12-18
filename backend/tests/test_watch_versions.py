"""Veille : relevé de la version du jeu sur uma.moe (faux transport, aucun appel réseau)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import anyio

from paddock.core import db
from paddock.watch import versions
from paddock.watch.http import Response, TransportError
from paddock.watch.settings import WatchSettings
from tests.support import DbTestCase

T0 = datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc)


class FakeTransport:
    """Rejoue des réponses préparées et garde la trace des requêtes."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests: list[dict] = []

    def __call__(self, method, url, headers, body, timeout):
        self.requests.append({"method": method, "url": url, "headers": dict(headers), "body": body,
                              "timeout": timeout})
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


def version_answer(app="1.0.0", res="10001", updated="2026-11-30T12:00:00Z", status=200, headers=None):
    body = json.dumps({"app_version": app, "resource_version": res, "updated_at": updated}).encode()
    return Response(status=status, headers=headers or {}, body=body)


class CheckOnceTest(DbTestCase):
    def check(self, transport, now, **kwargs):
        conn = self.conn()
        return versions.check_once(conn, transport, now, **kwargs)

    def alerts(self):
        return self.conn().execute("SELECT * FROM watch_alerts ORDER BY id").fetchall()

    def test_first_observation_records_without_alert(self):
        transport = FakeTransport(version_answer())
        result = self.check(transport, T0)
        self.assertEqual(result["status"], "ok")
        self.assertIsNone(result["alert_id"])
        self.assertEqual(len(transport.requests), 1)
        request = transport.requests[0]
        self.assertEqual(request["method"], "GET")
        self.assertEqual(request["url"], "https://uma.moe/api/ver?region=global")
        self.assertTrue(request["headers"]["User-Agent"].startswith("Paddock/"))
        self.assertIn("+https://", request["headers"]["User-Agent"])
        self.assertLessEqual(request["timeout"], 15)
        rows = self.conn().execute("SELECT * FROM watch_versions").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["app_version"], rows[0]["resource_version"]), ("1.0.0", "10001"))
        self.assertEqual(rows[0]["announced_at"], "2026-11-30T12:00:00Z")
        self.assertEqual(self.alerts(), [])

    def test_change_creates_alert(self):
        self.check(FakeTransport(version_answer()), T0)
        result = self.check(FakeTransport(version_answer(res="10002")), T0 + timedelta(days=1))
        self.assertIsNotNone(result["alert_id"])
        alerts = self.alerts()
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["kind"], "game_version_changed")
        self.assertEqual(alerts[0]["state"], "new")
        detail = json.loads(alerts[0]["detail"])
        self.assertEqual(detail["previous"]["resource_version"], "10001")
        self.assertEqual(detail["current"]["resource_version"], "10002")
        self.assertEqual(detail["announcements_url"], "https://umamusume.com/news/")

    def test_same_version_updates_last_seen_without_alert(self):
        self.check(FakeTransport(version_answer()), T0)
        self.check(FakeTransport(version_answer()), T0 + timedelta(days=1))
        rows = self.conn().execute("SELECT * FROM watch_versions").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["last_seen_at"], "2026-12-02T03:00:00Z")
        self.assertEqual(self.alerts(), [])

    def test_no_second_call_before_due(self):
        transport = FakeTransport(version_answer())
        self.check(transport, T0)
        result = self.check(transport, T0 + timedelta(hours=23))
        self.assertEqual(result["status"], "not_due")
        self.assertEqual(len(transport.requests), 1)

    def test_one_hour_floor(self):
        transport = FakeTransport(version_answer(), version_answer())
        self.check(transport, T0, interval_hours=0.01)
        self.assertEqual(self.check(transport, T0 + timedelta(minutes=59), interval_hours=0)["status"], "not_due")
        self.assertEqual(len(transport.requests), 1)
        self.assertEqual(self.check(transport, T0 + timedelta(hours=1), interval_hours=0)["status"], "ok")
        self.assertEqual(len(transport.requests), 2)

    def test_429_retry_after_respected(self):
        transport = FakeTransport(version_answer(status=429, headers={"retry-after": str(3 * 86400)}),
                                  version_answer())
        result = self.check(transport, T0)
        self.assertEqual(result["status"], "error")
        state = versions.schedule_state(self.conn())
        self.assertEqual(state["last_error"], "http_429")
        self.assertEqual(state["retry_after_until"], "2026-12-04T03:00:00Z")
        # L'échéance normale (24 h) est passée, mais Retry-After court encore.
        self.assertEqual(self.check(transport, T0 + timedelta(days=2))["status"], "not_due")
        self.assertEqual(len(transport.requests), 1)
        self.assertEqual(self.check(transport, T0 + timedelta(days=3))["status"], "ok")
        self.assertEqual(len(transport.requests), 2)

    def test_503_retry_after_http_date(self):
        transport = FakeTransport(version_answer(status=503, headers={"Retry-After": "Fri, 04 Dec 2026 03:00:00 GMT"}))
        self.check(transport, T0)
        self.assertEqual(versions.schedule_state(self.conn())["retry_after_until"], "2026-12-04T03:00:00Z")

    def test_short_retry_after_does_not_advance_normal_due(self):
        transport = FakeTransport(version_answer(status=429, headers={"Retry-After": "60"}))
        self.check(transport, T0)
        self.assertEqual(self.check(transport, T0 + timedelta(minutes=5))["status"], "not_due")
        self.assertEqual(len(transport.requests), 1)

    def test_network_error_no_retry(self):
        transport = FakeTransport(TransportError("connexion refusée"))
        result = self.check(transport, T0)
        self.assertEqual(result["status"], "error")
        self.assertEqual(len(transport.requests), 1)
        state = versions.schedule_state(self.conn())
        self.assertEqual(state["last_error"], "network")
        self.assertEqual(state["next_due_at"], "2026-12-02T03:00:00Z")
        self.assertEqual(self.check(transport, T0 + timedelta(hours=2))["status"], "not_due")
        self.assertEqual(len(transport.requests), 1)

    def test_invalid_body_is_an_error(self):
        transport = FakeTransport(Response(status=200, headers={}, body=b"<html>"))
        result = self.check(transport, T0)
        self.assertEqual(result["status"], "error")
        self.assertEqual(versions.schedule_state(self.conn())["last_error"], "invalid_response")
        self.assertEqual(self.conn().execute("SELECT COUNT(*) FROM watch_versions").fetchone()[0], 0)

    def test_outbound_call_logged(self):
        self.check(FakeTransport(version_answer()), T0)
        rows = self.conn().execute("SELECT * FROM outbound_calls").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["service"], rows[0]["route"], rows[0]["status"]), ("uma.moe", "/api/ver", 200))

    def test_outbound_log_is_purged(self):
        conn = self.conn()
        for _ in range(versions.http.OUTBOUND_LOG_MAX + 10):
            versions.http.log_call(conn, "test", "/x", 200, 1, T0)
        count = conn.execute("SELECT COUNT(*) FROM outbound_calls").fetchone()[0]
        self.assertEqual(count, versions.http.OUTBOUND_LOG_MAX)

    def test_works_inside_caller_transaction(self):
        with db.transaction(self.db_path) as conn:
            versions.check_once(conn, FakeTransport(version_answer()), T0)
        self.assertEqual(self.conn().execute("SELECT COUNT(*) FROM watch_versions").fetchone()[0], 1)


class SettingsTest(DbTestCase):
    def test_disabled_by_default(self):
        self.assertFalse(WatchSettings.from_env({}).enabled)
        self.assertTrue(WatchSettings.from_env({"PADDOCK_WATCH_ENABLED": "true"}).enabled)

    def test_interval_floor(self):
        settings = WatchSettings.from_env({"PADDOCK_WATCH_INTERVAL_HOURS": "0.1"})
        self.assertEqual(settings.interval_hours, 1.0)
        self.assertEqual(WatchSettings.from_env({"PADDOCK_WATCH_INTERVAL_HOURS": "x"}).interval_hours, 24.0)

    def test_run_forever_disabled_returns_at_once(self):
        transport = FakeTransport()
        anyio.run(versions.run_forever, self.db_path, WatchSettings(enabled=False), transport)
        self.assertEqual(transport.requests, [])

    def test_run_forever_one_cycle(self):
        transport = FakeTransport(version_answer())
        sleeps: list[float] = []

        class Stop(Exception):
            pass

        async def fake_sleep(seconds):
            sleeps.append(seconds)
            raise Stop

        settings = WatchSettings(enabled=True, interval_hours=24, jitter_minutes=5)
        with self.assertRaises(Stop):
            anyio.run(lambda: versions.run_forever(self.db_path, settings, transport, sleep=fake_sleep))
        self.assertEqual(len(transport.requests), 1)
        self.assertGreaterEqual(sleeps[0], 24 * 3600 - 60)
        self.assertLessEqual(sleeps[0], 24 * 3600 + 5 * 60 + 60)
