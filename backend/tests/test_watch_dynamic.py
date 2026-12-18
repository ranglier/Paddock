"""Veille réglée dans l'administration : lecture des réglages sans redémarrage, vérification manuelle espacée,
nouvel intervalle pris en compte (faux transport, aucun appel réseau)."""

from __future__ import annotations

from datetime import timedelta

import anyio

from paddock.settings import store
from paddock.watch import settings as watch_settings, versions
from tests.support import DbTestCase
from tests.test_watch_versions import T0, FakeTransport, version_answer


class Stop(Exception):
    pass


class LoadTest(DbTestCase):
    def test_load_reads_admin_settings(self):
        settings = watch_settings.load(self.db_path, env={})
        self.assertFalse(settings.enabled)
        self.assertEqual(settings.source, "default")
        store.update(self.data_dir, {"watch_enabled": True, "watch_interval_hours": 6,
                                     "notify_url": "https://ntfy.example/sujet"}, env={})
        store.write_secret(self.data_dir, "notify_token", "jeton-factice-1", env={})
        settings = watch_settings.load(self.db_path, env={})
        self.assertTrue(settings.enabled)
        self.assertEqual(settings.source, "admin")
        self.assertEqual(settings.interval_hours, 6)
        self.assertEqual(settings.notify_url, "https://ntfy.example/sujet")
        self.assertEqual(settings.notify_token_file, str(store.secret_path(self.data_dir, "notify_token")))

    def test_environment_still_works(self):
        settings = watch_settings.load(self.db_path, env={"PADDOCK_WATCH_ENABLED": "oui"})
        self.assertTrue(settings.enabled)
        self.assertEqual(settings.source, "env")


class DynamicLoopTest(DbTestCase):
    def run_loop(self, transport, on_sleep, env=None):
        sleeps: list[float] = []

        async def fake_sleep(seconds):
            sleeps.append(seconds)
            on_sleep(len(sleeps))

        loader = lambda path: watch_settings.load(path, env=env or {})  # noqa: E731
        with self.assertRaises(Stop):
            anyio.run(lambda: versions.run_forever(self.db_path, transport=transport, sleep=fake_sleep,
                                                   loader=loader))
        return sleeps

    def test_enable_and_disable_without_restart(self):
        transport = FakeTransport(version_answer())

        def on_sleep(n):
            if n == 2:
                store.update(self.data_dir, {"watch_enabled": True}, env={})
            if n == 3:
                store.update(self.data_dir, {"watch_enabled": False}, env={})
            if n == 5:
                raise Stop

        sleeps = self.run_loop(transport, on_sleep)
        # Désactivée : aucun appel, relecture du réglage chaque minute.
        self.assertEqual(sleeps[0], versions.DISABLED_POLL_SECONDS)
        # Activée au deuxième réveil : un seul relevé ; puis réveils bornés pour relire le réglage.
        self.assertEqual(len(transport.requests), 1)
        self.assertLessEqual(sleeps[2], versions.MAX_SLEEP_SECONDS)
        self.assertEqual(sleeps[3:], [versions.DISABLED_POLL_SECONDS] * 2)

    def test_no_call_while_not_due(self):
        transport = FakeTransport(version_answer())
        store.update(self.data_dir, {"watch_enabled": True}, env={})

        def on_sleep(n):
            if n == 4:
                raise Stop

        self.run_loop(transport, on_sleep)
        self.assertEqual(len(transport.requests), 1)

    def test_error_in_loop_does_not_stop_it(self):
        calls = []

        def broken(path):
            calls.append(path)
            raise RuntimeError("réglages illisibles")

        async def fake_sleep(seconds):
            if len(calls) >= 2:
                raise Stop

        with self.assertRaises(Stop), self.assertLogs("paddock.watch", "ERROR"):
            anyio.run(lambda: versions.run_forever(self.db_path, transport=FakeTransport(), sleep=fake_sleep,
                                                   loader=broken))
        self.assertEqual(len(calls), 2)

    def test_cancellation_is_clean(self):
        store.update(self.data_dir, {"watch_enabled": False}, env={})

        async def main():
            with anyio.fail_after(5):
                async with anyio.create_task_group() as group:
                    group.start_soon(lambda: versions.run_forever(
                        self.db_path, transport=FakeTransport(), loader=lambda p: watch_settings.load(p, env={})))
                    await anyio.sleep(0.05)
                    group.cancel_scope.cancel()

        anyio.run(main)


class ManualCheckTest(DbTestCase):
    def test_manual_check_ignores_due_but_respects_spacing(self):
        transport = FakeTransport(version_answer(), version_answer(res="10002"))
        conn = self.conn()
        self.assertEqual(versions.check_once(conn, transport, T0)["status"], "ok")
        early = versions.check_once(conn, transport, T0 + timedelta(minutes=5), manual=True)
        self.assertEqual(early["status"], "deferred")
        self.assertIn("moins de", early["message"])
        later = versions.check_once(conn, transport, T0 + versions.MANUAL_SPACING, manual=True)
        self.assertEqual(later["status"], "ok")
        self.assertIsNotNone(later["alert_id"])
        self.assertEqual(len(transport.requests), 2)

    def test_manual_check_respects_retry_after(self):
        from paddock.watch.http import Response
        transport = FakeTransport(Response(429, {"Retry-After": "7200"}))
        conn = self.conn()
        versions.check_once(conn, transport, T0)
        result = versions.check_once(conn, transport, T0 + timedelta(hours=1), manual=True)
        self.assertEqual(result["status"], "deferred")
        self.assertIn("attendre", result["message"])
        self.assertEqual(len(transport.requests), 1)

    def test_reschedule_after_interval_change(self):
        conn = self.conn()
        versions.check_once(conn, FakeTransport(version_answer()), T0, interval_hours=24)
        versions.reschedule(conn, 2)
        self.assertEqual(versions.schedule_state(conn)["next_due_at"], "2026-12-01T05:00:00Z")
        transport = FakeTransport(version_answer())
        self.assertEqual(versions.check_once(conn, transport, T0 + timedelta(hours=2))["status"], "ok")
        # Sans relevé antérieur : rien à replanifier.
        other = self.conn()
        other.execute("DELETE FROM watch_schedule")
        versions.reschedule(other, 2)
        self.assertIsNone(versions.schedule_state(other)["next_due_at"])

    def test_reserved_jitter(self):
        conn = self.conn()
        result = versions.check_once(conn, FakeTransport(version_answer()), T0, interval_hours=24, jitter_minutes=10)
        due = versions.http.parse_iso(result["next_due_at"])
        self.assertGreaterEqual(due, T0 + timedelta(hours=24))
        self.assertLessEqual(due, T0 + timedelta(hours=24, minutes=10))
