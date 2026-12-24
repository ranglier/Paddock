"""Alertes de la veille, communes à l'instance."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from paddock.watch.http import iso

ANNOUNCEMENTS_URL = "https://umamusume.com/news/"
STATES = ("new", "seen", "done")
KIND_LABELS = {
    "game_version_changed": "Version du jeu changée",
    "reference_changed": "Référentiel modifié",
    "reference_doc_changed": "Document de référence modifié",
    "event_skills_failed": "Relevé des skills d'événements en échec",
}


def create_alert(conn: sqlite3.Connection, kind: str, detail: dict[str, Any], now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    cur = conn.execute("INSERT INTO watch_alerts (kind, created_at, detail) VALUES (?, ?, ?)",
                       (kind, iso(now), json.dumps(detail, ensure_ascii=False, default=str)))
    return int(cur.lastrowid)


def alert_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["detail"] = json.loads(data["detail"] or "{}")
    data["label"] = KIND_LABELS.get(data["kind"], data["kind"])
    return data


def get_alert(conn: sqlite3.Connection, alert_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM watch_alerts WHERE id = ?", (alert_id,)).fetchone()
    return alert_to_dict(row) if row else None
