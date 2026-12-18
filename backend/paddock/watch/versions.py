"""Relevé de la version publiée du jeu (serveur Global) sur la route publique de uma.moe.

Route : GET https://uma.moe/api/ver?region=global, documentée sans authentification dans la définition d'API
publique de uma.moe (réponse : app_version, resource_version, updated_at). Règles de bon usage :
- une fois par jour par défaut, jamais plus d'une fois par heure (plancher codé en dur) ;
- l'échéance suivante est réservée avant l'appel : un arrêt brutal ne provoque pas de second appel ;
- aucune relance : toute erreur attend l'échéance normale ; sur 429 ou 503, Retry-After est respecté ;
- relevé manuel (Administration > Réglages) : échéance ignorée, mais pas Retry-After ni MANUAL_SPACING.

Réglages relus à chaque réveil de la boucle (watch.settings.load) : activer ou couper la veille, ou changer son
intervalle, prend effet sans redémarrage, au plus tard au réveil suivant (une minute quand elle est coupée).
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
from paddock.watch import http, notify
from paddock.watch.alerts import ANNOUNCEMENTS_URL, create_alert
from paddock.watch.http import Response, Transport, TransportError, iso, parse_iso
from paddock.watch.settings import DEFAULT_INTERVAL_HOURS, MIN_INTERVAL_HOURS, WatchSettings, effective_interval
from paddock.watch.settings import load as load_settings

log = logging.getLogger("paddock.watch")

SERVICE = "uma.moe"
ROUTE = "/api/ver"
REGION = "global"
VERSION_URL = f"https://uma.moe{ROUTE}?region={REGION}"
TASK = f"version:{REGION}"
FIELD_MAX = 64
# Relevé manuel : pas deux relevés à moins de dix minutes d'intervalle.
MANUAL_SPACING = timedelta(minutes=10)
# Boucle : veille coupée, relecture du réglage chaque minute ; activée, réveil au plus tard toutes les 5 minutes.
DISABLED_POLL_SECONDS = 60.0
MAX_SLEEP_SECONDS = 300.0
# Transport des relevés ; None : watch.http.urllib_transport, résolu à chaque appel (remplaçable dans les tests).
TRANSPORT: Transport | None = None


def _transport(transport: Transport | None = None) -> Transport:
    return transport or TRANSPORT or http.urllib_transport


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
               interval_hours: float = DEFAULT_INTERVAL_HOURS, *, manual: bool = False,
               jitter_minutes: float = 0.0) -> dict[str, Any]:
    """Un relevé de version s'il est dû (manual : échéance ignorée, mais pas Retry-After ni MANUAL_SPACING).
    Renvoie {"status": "ok" | "not_due" | "deferred" | "error", "alert_id", "error", "next_due_at", "message"}.
    conn : connexion hors transaction (chaque étape est validée à part, l'appel réseau se fait hors verrou) ou dans
    une transaction de l'appelant. jitter_minutes : décalage aléatoire ajouté à l'échéance réservée."""
    interval = timedelta(hours=effective_interval(interval_hours))
    with http.atomic(conn):
        state = schedule_state(conn)
        if manual:
            retry = parse_iso(state["retry_after_until"])
            last = parse_iso(state["last_attempt_at"])
            message = None
            if retry and now < retry:
                message = f"uma.moe a demandé d'attendre jusqu'au {iso(retry)}"
            elif last and now - last < MANUAL_SPACING:
                message = (f"Relevé fait il y a moins de {int(MANUAL_SPACING.total_seconds() // 60)} minutes : "
                           f"réessayer après {iso(last + MANUAL_SPACING)}")
            if message:
                return {"status": "deferred", "alert_id": None, "error": None, "message": message,
                        "next_due_at": state["next_due_at"]}
        elif _not_due(state, now):
            return {"status": "not_due", "alert_id": None, "error": None, "message": None,
                    "next_due_at": max(filter(None, (state["next_due_at"], state["retry_after_until"])))}
        next_due = now + interval
        if jitter_minutes > 0:
            next_due += timedelta(seconds=random.uniform(0, jitter_minutes * 60))  # noqa: S311 (étalement)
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
    if error:
        message = {"network": "uma.moe injoignable (réseau, délai dépassé)",
                   "invalid_response": "réponse illisible de uma.moe"}.get(error, f"uma.moe a répondu {error[5:]}"
                                                                         if error.startswith("http_") else error)
    else:
        message = None
    return {"status": "error" if error else "ok", "alert_id": alert_id, "error": error, "message": message,
            "next_due_at": iso(next_due)}


def reschedule(conn: sqlite3.Connection, interval_hours: float) -> None:
    """Nouvel intervalle : prochaine échéance recalculée depuis le dernier relevé (Retry-After reste respecté à
    part). Sans relevé antérieur, rien à faire."""
    interval = timedelta(hours=effective_interval(interval_hours))
    with http.atomic(conn):
        last = parse_iso(schedule_state(conn)["last_attempt_at"])
        if last is not None:
            conn.execute("UPDATE watch_schedule SET next_due_at = ? WHERE task = ?", (iso(last + interval), TASK))


def check_now(db_path: Path, transport: Transport | None = None, notify_transport: Transport | None = None,
              now: datetime | None = None) -> dict[str, Any]:
    """Relevé demandé par un administrateur (« Vérifier maintenant »), veille activée ou non."""
    settings = load_settings(db_path)
    now = now or datetime.now(timezone.utc)
    conn = db.connect(db_path)
    try:
        result = check_once(conn, _transport(transport), now, settings.interval_hours, manual=True,
                            jitter_minutes=settings.jitter_minutes)
        if result["alert_id"] is not None:
            try:
                notify.notify_pending(conn, settings, notify_transport or _transport(transport))
            except Exception:  # noqa: BLE001 : une notification ne fait jamais échouer le relevé
                log.warning("Veille : notification impossible")
    finally:
        conn.close()
    return result


def _cycle(db_path: Path, settings: WatchSettings, transport: Transport,
           notify_transport: Transport | None, jitter: bool = False) -> datetime:
    """Un passage de la boucle ; renvoie la prochaine échéance."""
    now = datetime.now(timezone.utc)
    conn = db.connect(db_path)
    try:
        result = check_once(conn, transport, now, settings.interval_hours,
                            jitter_minutes=settings.jitter_minutes if jitter else 0.0)
        if result["status"] != "not_due":
            # Alertes nouvelles de toute origine (version, import du référentiel) pas encore notifiées.
            notify.notify_pending(conn, settings, notify_transport or transport)
    finally:
        conn.close()
    return parse_iso(result["next_due_at"]) or now + timedelta(hours=settings.interval_hours)


async def run_forever(db_path: Path, settings: WatchSettings | None = None, transport: Transport | None = None,
                      sleep: Callable[[float], Awaitable[Any]] | None = None,
                      notify_transport: Transport | None = None,
                      loader: Callable[[Path], WatchSettings] | None = None) -> None:
    """Boucle de fond lancée au démarrage de l'application.

    Sans `settings` (cas du serveur) : réglages relus à chaque réveil (loader, watch.settings.load par défaut) ;
    veille coupée, réveil chaque minute sans appel ; activée, relevé quand il est dû et réveil au plus tard toutes
    les cinq minutes. Avec `settings` fixés (tests, ancien usage) : rien si la veille n'est pas activée, sinon
    sommeil jusqu'à l'échéance, décalage aléatoire compris."""
    if settings is not None and not settings.enabled:
        log.info("Veille désactivée")
        return
    loader = loader or load_settings
    sleep = sleep or anyio.sleep
    while True:
        try:
            current = settings or await anyio.to_thread.run_sync(loader, db_path)
            if current.enabled:
                due = await anyio.to_thread.run_sync(_cycle, db_path, current, _transport(transport),
                                                     notify_transport, settings is None)
                delay = max(60.0, (due - datetime.now(timezone.utc)).total_seconds())
                if settings is None:
                    delay = min(MAX_SLEEP_SECONDS, delay)
                else:
                    delay += random.uniform(0, settings.jitter_minutes * 60)  # noqa: S311 (étalement)
            else:
                delay = DISABLED_POLL_SECONDS
        except Exception:  # noqa: BLE001 : la boucle survit à une erreur de base, de réglage ou de code
            log.exception("Veille : passage en échec")
            delay = MIN_INTERVAL_HOURS * 3600 if settings is not None else MAX_SLEEP_SECONDS
        await sleep(delay)
