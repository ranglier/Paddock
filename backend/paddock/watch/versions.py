"""Relevé de la version publiée du jeu (serveur Global) sur la route publique de uma.moe.

Route : GET https://uma.moe/api/ver?region=global, documentée sans authentification dans la définition d'API
publique de uma.moe (réponse : app_version, resource_version, updated_at). Règles de bon usage :
- une fois par jour par défaut, jamais plus d'une fois par heure (plancher codé en dur) ;
- l'échéance suivante est réservée avant l'appel : un arrêt brutal ne provoque pas de second appel ;
- aucune relance : toute erreur attend l'échéance normale ; sur 429 ou 503, Retry-After est respecté.
"""

from __future__ import annotations

import json
import logging
import random
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from collections.abc import Awaitable, Callable

import anyio
import anyio.to_thread

from paddock.core import db
from paddock.watch import http
from paddock.watch.alerts import ANNOUNCEMENTS_URL, create_alert, get_alert
from paddock.watch.http import Response, Transport, TransportError, iso, parse_iso
from paddock.watch.settings import DEFAULT_INTERVAL_HOURS, MIN_INTERVAL_HOURS, WatchSettings, effective_interval

log = logging.getLogger("paddock.watch")

SERVICE = "uma.moe"
ROUTE = "/api/ver"
REGION = "global"
VERSION_URL = f"https://uma.moe{ROUTE}?region={REGION}"
TASK = f"version:{REGION}"
FIELD_MAX = 64


def schedule_state(conn: sqlite3.Connection, task: str = TASK) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM watch_schedule WHERE task = ?", (task,)).fetchone()
    return dict(row) if row else {"task": task, "last_attempt_at": None, "last_success_at": None,
                                  "next_due_at": None, "last_error": None, "retry_after_until": None}


def latest_version(conn: sqlite3.Connection, region: str = REGION) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM watch_versions WHERE region = ? ORDER BY id DESC LIMIT 1",
                       (region,)).fetchone()
    return dict(row) if row else None


def _not_due(state: dict[str, Any], now: datetime) -> bool:
    for key in ("next_due_at", "retry_after_until"):
        moment = parse_iso(state[key])
        if moment and now < moment:
            return True
    return False


def _parse_version(response: Response) -> dict[str, Any] | None:
    try:
        data = json.loads(response.body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    app, res = data.get("app_version"), data.get("resource_version")
    if not isinstance(app, str) or not isinstance(res, str) or not app or not res:
        return None
    if len(app) > FIELD_MAX or len(res) > FIELD_MAX:
        return None
    updated = data.get("updated_at")
    return {"app_version": app, "resource_version": res,
            "announced_at": updated[:FIELD_MAX] if isinstance(updated, str) else None}


def _record(conn: sqlite3.Connection, version: dict[str, Any], now: datetime) -> int | None:
    """Enregistre la version ; renvoie l'identifiant de l'alerte créée si elle diffère de la précédente."""
    previous = latest_version(conn)
    same = previous and (previous["app_version"], previous["resource_version"]) == (
        version["app_version"], version["resource_version"])
    if same:
        conn.execute("UPDATE watch_versions SET last_seen_at = ?, announced_at = COALESCE(?, announced_at)"
                     " WHERE id = ?", (iso(now), version["announced_at"], previous["id"]))
        return None
    conn.execute("INSERT INTO watch_versions (region, app_version, resource_version, announced_at, observed_at,"
                 " last_seen_at) VALUES (?, ?, ?, ?, ?, ?)",
                 (REGION, version["app_version"], version["resource_version"], version["announced_at"],
                  iso(now), iso(now)))
    if previous is None:
        return None
    keys = ("app_version", "resource_version", "announced_at", "observed_at")
    detail = {
        "region": REGION,
        "previous": {k: previous[k] for k in keys},
        "current": {**{k: version[k] for k in keys if k in version}, "observed_at": iso(now)},
        "source": VERSION_URL,
        "announcements_url": ANNOUNCEMENTS_URL,
        "message": "Version du jeu changée : lire les annonces officielles et vérifier les connaissances "
                   "touchées ; comparer les master.mdb après le prochain import du référentiel.",
    }
    return create_alert(conn, "game_version_changed", detail, now)


def check_once(conn: sqlite3.Connection, transport: Transport, now: datetime,
               interval_hours: float = DEFAULT_INTERVAL_HOURS) -> dict[str, Any]:
    """Un relevé de version s'il est dû. Renvoie {"status": "ok" | "not_due" | "error", "alert_id", "error",
    "next_due_at"}. conn : connexion hors transaction (chaque étape est validée à part, l'appel réseau se fait
    hors verrou) ou dans une transaction de l'appelant."""
    interval = timedelta(hours=effective_interval(interval_hours))
    with http.atomic(conn):
        state = schedule_state(conn)
        if _not_due(state, now):
            return {"status": "not_due", "alert_id": None, "error": None,
                    "next_due_at": max(filter(None, (state["next_due_at"], state["retry_after_until"])))}
        next_due = now + interval
        conn.execute(
            "INSERT INTO watch_schedule (task, last_attempt_at, next_due_at) VALUES (?, ?, ?)"
            " ON CONFLICT (task) DO UPDATE SET last_attempt_at = excluded.last_attempt_at,"
            " next_due_at = excluded.next_due_at", (TASK, iso(now), iso(next_due)))

    headers = {"User-Agent": http.user_agent(), "Accept": "application/json"}
    started = datetime.now(timezone.utc)
    response: Response | None = None
    error: str | None = None
    try:
        response = transport("GET", VERSION_URL, headers, None, http.DEFAULT_TIMEOUT)
    except TransportError:
        error = "network"
    except Exception:  # noqa: BLE001 : un transport défaillant ne doit pas arrêter la veille
        log.exception("Veille : transport en échec")
        error = "network"
    duration = int((datetime.now(timezone.utc) - started).total_seconds() * 1000)

    alert_id = None
    retry_until: datetime | None = None
    version = None
    if response is not None:
        if response.status == 200:
            version = _parse_version(response)
            if version is None:
                error = "invalid_response"
        else:
            error = f"http_{response.status}"
            if response.status in (429, 503):
                retry_until = http.retry_after(response, now)

    with http.atomic(conn):
        http.log_call(conn, SERVICE, ROUTE, response.status if response else None, duration, now, error)
        if version is not None:
            alert_id = _record(conn, version, now)
            conn.execute("UPDATE watch_schedule SET last_success_at = ?, last_error = NULL,"
                         " retry_after_until = NULL WHERE task = ?", (iso(now), TASK))
        else:
            if retry_until and retry_until > next_due:
                next_due = retry_until
            conn.execute("UPDATE watch_schedule SET last_error = ?, retry_after_until = ?, next_due_at = ?"
                         " WHERE task = ?", (error, iso(retry_until) if retry_until else None, iso(next_due), TASK))
    if error:
        log.warning("Veille : relevé de version en échec (%s), prochain essai à %s", error, iso(next_due))
    return {"status": "error" if error else "ok", "alert_id": alert_id, "error": error,
            "next_due_at": iso(next_due)}


def _cycle(db_path: Path, settings: WatchSettings, transport: Transport,
           notify_transport: Transport | None) -> datetime:
    """Un passage de la boucle ; renvoie la prochaine échéance."""
    now = datetime.now(timezone.utc)
    conn = db.connect(db_path)
    try:
        result = check_once(conn, transport, now, settings.interval_hours)
        if result["alert_id"] is not None and settings.notify_url:
            from paddock.watch import notify  # import tardif : module facultatif à l'exécution
            alert = get_alert(conn, result["alert_id"])
            if alert:
                notify.send_alert(settings, alert, notify_transport or transport, conn=conn)
    finally:
        conn.close()
    return parse_iso(result["next_due_at"]) or now + timedelta(hours=settings.interval_hours)


async def run_forever(db_path: Path, settings: WatchSettings | None = None, transport: Transport | None = None,
                      sleep: Callable[[float], Awaitable[Any]] | None = None,
                      notify_transport: Transport | None = None) -> None:
    """Boucle de fond lancée au démarrage de l'application. Ne fait rien si la veille n'est pas activée
    (PADDOCK_WATCH_ENABLED). Dort jusqu'à l'échéance, plus un décalage aléatoire de quelques minutes."""
    settings = settings or WatchSettings.from_env()
    if not settings.enabled:
        log.info("Veille désactivée (PADDOCK_WATCH_ENABLED)")
        return
    transport = transport or http.urllib_transport
    sleep = sleep or anyio.sleep
    while True:
        try:
            due = await anyio.to_thread.run_sync(_cycle, db_path, settings, transport, notify_transport)
        except Exception:  # noqa: BLE001 : la boucle survit à une erreur de base ou de code
            log.exception("Veille : passage en échec")
            due = datetime.now(timezone.utc) + timedelta(hours=MIN_INTERVAL_HOURS)
        delay = max(60.0, (due - datetime.now(timezone.utc)).total_seconds())
        delay += random.uniform(0, settings.jitter_minutes * 60)  # noqa: S311 (étalement, pas de sécurité)
        await sleep(delay)
