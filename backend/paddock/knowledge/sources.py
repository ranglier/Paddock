"""Sources des textes de référence : adresses déclarées par un administrateur, communes à l'instance (table
doc_sources, migration 013). La récupération elle-même est dans knowledge/fetch.py."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any

from paddock.core import db
from paddock.knowledge import fetch
from paddock.watch.http import iso, parse_iso

DEFAULT_INTERVAL_DAYS = 7
# Plancher codé en dur : jamais plus d'une vérification automatique par jour et par source.
MIN_INTERVAL_DAYS = 1
MAX_INTERVAL_DAYS = 365
TITLE_MAX = 200
STATUS_LABELS = {"ok": "réussie (document importé)", "unchanged": "inchangé", "error": "erreur",
                 None: "jamais vérifiée"}


class SourceExists(ValueError):
    """Une source porte déjà ce titre (le titre identifie le document importé)."""


def effective_interval(value: Any) -> int:
    if value is None or value == "":
        return DEFAULT_INTERVAL_DAYS
    if isinstance(value, bool):
        raise ValueError("Intervalle de vérification : nombre de jours entier")
    try:
        days = int(value)
    except (TypeError, ValueError):
        raise ValueError("Intervalle de vérification : nombre de jours entier") from None
    return min(MAX_INTERVAL_DAYS, max(MIN_INTERVAL_DAYS, days))


def _clean_title(title: Any) -> str:
    text = " ".join(str(title or "").split())
    if not text:
        raise ValueError("Titre du document obligatoire")
    if len(text) > TITLE_MAX:
        raise ValueError(f"Titre trop long ({TITLE_MAX} caractères au plus)")
    return text


def _days_since(value: str | None, now: datetime) -> int | None:
    moment = parse_iso(value)
    return None if moment is None else max(0, (now - moment).days)


def source_out(row: sqlite3.Row | dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    data = dict(row)
    now = now or datetime.now(timezone.utc)
    data["enabled"] = bool(data["enabled"])
    data["last_status_label"] = STATUS_LABELS.get(data["last_status"], data["last_status"])
    data["days_since_check"] = _days_since(data["last_checked_at"], now)
    data["days_since_change"] = _days_since(data["last_changed_at"], now)
    data.pop("created_by", None)
    return data


def get_source(conn: sqlite3.Connection, source_id: Any) -> dict[str, Any] | None:
    try:
        row = conn.execute("SELECT * FROM doc_sources WHERE id = ?", (int(source_id),)).fetchone()
    except (TypeError, ValueError):
        return None
    return source_out(row) if row else None


def list_sources(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    return [source_out(r, now) for r in conn.execute("SELECT * FROM doc_sources ORDER BY title COLLATE NOCASE")]


def create_source(conn: sqlite3.Connection, title: Any, url: Any, *, interval_days: Any = None, enabled: bool = True,
                  created_by: int | None = None, hosts: Iterable[str] | None = None,
                  now: datetime | None = None) -> dict[str, Any]:
    """Déclare une source. fetch.SourceError si l'adresse est refusée, SourceExists si le titre est pris,
    ValueError pour un autre champ invalide. La source est due tout de suite."""
    title = _clean_title(title)
    raw_url = str(url or "").strip()
    fetch_url = fetch.normalize_url(raw_url, hosts)
    interval = effective_interval(interval_days)
    if conn.execute("SELECT 1 FROM doc_sources WHERE title = ?", (title,)).fetchone():
        raise SourceExists(f"Une source porte déjà le titre « {title} »")
    stamp = iso(now or datetime.now(timezone.utc))
    source_id = db.insert(conn, "doc_sources", {
        "title": title, "url": raw_url, "fetch_url": fetch_url, "interval_days": interval,
        "enabled": 1 if enabled else 0, "next_due_at": stamp, "created_by": created_by})
    return get_source(conn, source_id)


def update_source(conn: sqlite3.Connection, source_id: Any, *, enabled: bool | None = None,
                  interval_days: Any = None) -> dict[str, Any]:
    """Active, désactive ou change l'intervalle. LookupError si la source n'existe pas."""
    source = get_source(conn, source_id)
    if source is None:
        raise LookupError("Source introuvable")
    values: dict[str, Any] = {}
    if enabled is not None:
        values["enabled"] = 1 if enabled else 0
    if interval_days is not None:
        values["interval_days"] = effective_interval(interval_days)
    if values:
        db.update(conn, "doc_sources", source["id"], values)
    return get_source(conn, source["id"])


def delete_source(conn: sqlite3.Connection, source_id: Any) -> bool:
    """Retire la source ; les sections déjà importées restent."""
    try:
        cur = conn.execute("DELETE FROM doc_sources WHERE id = ?", (int(source_id),))
    except (TypeError, ValueError):
        return False
    return cur.rowcount > 0
