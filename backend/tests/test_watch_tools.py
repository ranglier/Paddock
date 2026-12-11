"""Veille : outils watch_status et watch_ack."""

from __future__ import annotations

from datetime import datetime, timezone

from paddock.core import db
from paddock.core.toolkit import TOOLS, ToolContext, ToolError
from paddock.watch import tools as watch_tools, versions
from paddock.watch.alerts import create_alert
from tests.support import DbTestCase
from tests.test_watch_versions import FakeTransport, version_answer

T0 = datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc)


class WatchToolsTest(DbTestCase):
    def setUp(self):
        super().setUp()
        self.admin_id = self.add_account("admin", role="admin")

    def call(self, name, args, account_id=None):
        tool = TOOLS[name]
        with db.transaction(self.db_path, write=tool.write) as conn:
            account = account_id or self.account_id
            return tool.handler(ToolContext(conn, account, is_admin=account == self.admin_id), args)

    def test_registered(self):
        self.assertIs(TOOLS["watch_status"], watch_tools.WATCH_STATUS)
        self.assertFalse(TOOLS["watch_status"].write)
        self.assertTrue(TOOLS["watch_ack"].write)
        self.assertTrue(TOOLS["watch_ack"].admin_only)

    def test_status_empty(self):
        result = self.call("watch_status", {})
        self.assertIsNone(result["version"])
        self.assertEqual(result["alerts"], {"items": [], "total": 0})
        self.assertEqual(result["announcements_url"], "https://umamusume.com/news/")
        self.assertIn("enabled", result)

    def test_status_lists_version_and_open_alerts(self):
        conn = self.conn()
        versions.check_once(conn, FakeTransport(version_answer()), T0)
        first = create_alert(conn, "reference_changed", {"objects": {"skill": [1]}})
        done = create_alert(conn, "reference_changed", {})
        conn.execute("UPDATE watch_alerts SET state = 'done' WHERE id = ?", (done,))
        result = self.call("watch_status", {})
        self.assertEqual(result["version"]["resource_version"], "10001")
        self.assertEqual(result["version"]["last_seen_at"], "2026-12-01T03:00:00Z")
        self.assertEqual(result["schedule"]["next_due_at"], "2026-12-02T03:00:00Z")
        self.assertEqual(result["alerts"]["total"], 1)
        self.assertEqual(result["alerts"]["items"][0]["id"], first)
        self.assertEqual(result["alerts"]["items"][0]["detail"]["objects"]["skill"], [1])
        self.assertEqual(self.call("watch_status", {"include_done": True})["alerts"]["total"], 2)

    def test_status_paginated(self):
        conn = self.conn()
        for _ in range(5):
            create_alert(conn, "reference_changed", {})
        result = self.call("watch_status", {"limit": 2, "offset": 4})
        self.assertEqual(result["alerts"]["total"], 5)
        self.assertEqual(len(result["alerts"]["items"]), 1)

    def test_ack_by_admin(self):
        alert_id = create_alert(self.conn(), "reference_changed", {})
        result = self.call("watch_ack", {"id": alert_id, "state": "done"}, account_id=self.admin_id)
        self.assertEqual(result["alert"]["state"], "done")
        row = self.conn().execute("SELECT * FROM watch_alerts").fetchone()
        self.assertEqual((row["state"], row["state_by"]), ("done", self.admin_id))
        self.assertIsNotNone(row["state_at"])

    def test_ack_refused_to_regular_user(self):
        alert_id = create_alert(self.conn(), "reference_changed", {})
        with self.assertRaises(ToolError):
            self.call("watch_ack", {"id": alert_id, "state": "seen"})
        self.assertEqual(self.conn().execute("SELECT state FROM watch_alerts").fetchone()[0], "new")

    def test_ack_validation(self):
        alert_id = create_alert(self.conn(), "reference_changed", {})
        with self.assertRaises(ToolError):
            self.call("watch_ack", {"id": alert_id, "state": "new"}, account_id=self.admin_id)
        with self.assertRaises(ToolError):
            self.call("watch_ack", {"id": 999, "state": "seen"}, account_id=self.admin_id)
        with self.assertRaises(ToolError):
            self.call("watch_ack", {"id": "x", "state": "seen"}, account_id=self.admin_id)
