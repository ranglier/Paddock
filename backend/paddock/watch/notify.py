"""Notification facultative d'une alerte : POST de texte vers PADDOCK_NOTIFY_URL, titre dans l'en-tête Title
(forme acceptée par un service de type ntfy). Jeton facultatif lu dans PADDOCK_NOTIFY_TOKEN_FILE, envoyé en
Authorization: Bearer. Rien n'est envoyé sans adresse. Un échec est journalisé, jamais remonté ni relancé.
Ni l'adresse (qui peut porter un sujet privé) ni le jeton n'apparaissent dans le journal."""

from __future__ import annotations

import logging
import sqlite3
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from paddock.watch import http
from paddock.watch.http import Transport
from paddock.watch.settings import WatchSettings

log = logging.getLogger("paddock.watch")

SERVICE = "notify"
TITLE_MAX = 120
BODY_MAX = 3000


def _ascii(text: str) -> str:
    """En-tête HTTP en ASCII : accents retirés (le corps, lui, reste en UTF-8)."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return " ".join(plain.split())[:TITLE_MAX]


def _read_token(path: str) -> str | None:
    try:
        token = Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not token or any(c in token for c in "\r\n") or not token.isprintable():
        return None
    return token


def alert_text(alert: dict[str, Any]) -> tuple[str, str]:
    """(titre, corps) d'une alerte."""
    detail = alert.get("detail") or {}
    title = f"Paddock : {alert.get('label') or alert.get('kind')}"
    lines: list[str] = []
    if alert.get("kind") == "game_version_changed":
        prev, cur = detail.get("previous") or {}, detail.get("current") or {}
        lines.append(f"Application : {prev.get('app_version')} > {cur.get('app_version')}")
        lines.append(f"Ressources : {prev.get('resource_version')} > {cur.get('resource_version')}")
    elif alert.get("kind") == "reference_changed":
        counts = detail.get("objects_count") or {}
        lines.append("Objets touchés : " + (", ".join(f"{k} : {v}" for k, v in sorted(counts.items())) or "aucun"))
    elif alert.get("kind") == "reference_doc_changed":
        lines.append(f"{detail.get('title')} (version {detail.get('version')})")
        lines.append(f"Sections : {detail.get('added', 0)} ajoutée(s), {detail.get('modified', 0)} modifiée(s), "
                     f"{detail.get('removed', 0)} disparue(s) ; {detail.get('flagged_facts', 0)} fait(s) à revoir.")
    if detail.get("message"):
        lines.append(str(detail["message"]))
    if detail.get("announcements_url"):
        lines.append(f"Annonces : {detail['announcements_url']}")
    lines.append(f"Alerte n° {alert.get('id')} (outil watch_status).")
    return title, "\n".join(lines)[:BODY_MAX]


def send_text(settings: WatchSettings, title: str, text: str, transport: Transport,
              conn: sqlite3.Connection | None = None) -> bool:
    """Envoie la notification ; renvoie True si le service a répondu 2xx. Ne lève jamais d'exception."""
    return _deliver(settings, title, text, transport, conn)[0] is None


TEST_MESSAGES = {
    "no_url": "Aucune adresse de notification réglée.",
    "bad_url": "Adresse de notification invalide : http:// ou https:// attendu.",
    "token": "Jeton de notification illisible ou mal formé : le ressaisir.",
    "unreachable": "Service de notification injoignable (réseau, nom ou délai dépassé).",
}


def send_test(settings: WatchSettings, transport: Transport,
              conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    """Notification d'essai (Administration > Réglages). Renvoie {"outcome": ok | no_url | bad_url | token |
    refused | unreachable | error, "message", "status"}, sans l'adresse ni le jeton."""
    error, status = _deliver(settings, "Paddock : notification d'essai",
                             "Notification d'essai envoyée depuis Administration > Réglages.", transport, conn)
    if error is None:
        return {"outcome": "ok", "message": f"Notification d'essai acceptée par le service (statut {status}).",
                "status": status}
    if error in TEST_MESSAGES:
        return {"outcome": error, "message": TEST_MESSAGES[error], "status": status}
    if status in (401, 403):
        return {"outcome": "refused", "message": f"Le service a refusé l'envoi ({status}) : vérifier le jeton.",
                "status": status}
    if status is not None:
        return {"outcome": "error", "message": f"Le service a répondu avec le statut {status}.", "status": status}
    return {"outcome": "error", "message": "Envoi impossible (erreur du transport).", "status": None}


def _deliver(settings: WatchSettings, title: str, text: str, transport: Transport,
             conn: sqlite3.Connection | None) -> tuple[str | None, int | None]:
    """(erreur, statut) : erreur None si le service a répondu 2xx."""
    url = settings.notify_url
    if not url:
        return "no_url", None
    if urlsplit(url).scheme not in ("http", "https"):
        log.warning("Notification non envoyée : l'adresse doit commencer par http:// ou https://")
        return "bad_url", None
    headers = {"User-Agent": http.user_agent(), "Content-Type": "text/plain; charset=utf-8", "Title": _ascii(title)}
    if settings.notify_token_file:
        token = _read_token(settings.notify_token_file)
        if token is None:
            log.warning("Notification non envoyée : jeton illisible")
            return "token", None
        headers["Authorization"] = f"Bearer {token}"
    started = time.monotonic()
    status: int | None = None
    error: str | None = None
    try:
        status = transport("POST", url, headers, text.encode("utf-8"), http.DEFAULT_TIMEOUT).status
        if not 200 <= status < 300:
            error = f"http_{status}"
    except http.TransportError:
        error = "unreachable"
    except Exception:  # noqa: BLE001 : une notification ne doit jamais interrompre la veille
        error = "transport"
    duration = int((time.monotonic() - started) * 1000)
    if error:
        log.warning("Notification non envoyée (%s)", error)
    if conn is not None:
        try:
            with http.atomic(conn):
                http.log_call(conn, SERVICE, "POST", status, duration, datetime.now(timezone.utc), error)
        except sqlite3.Error:
            log.warning("Notification : journal des appels indisponible")
    return error, status


def send_alert(settings: WatchSettings, alert: dict[str, Any], transport: Transport,
               conn: sqlite3.Connection | None = None) -> bool:
    title, text = alert_text(alert)
    return send_text(settings, title, text, transport, conn)


PENDING_MAX = 5


def notify_pending(conn: sqlite3.Connection, settings: WatchSettings, transport: Transport) -> int:
    """Notifie les alertes nouvelles pas encore notifiées (au plus PENDING_MAX par passage, sans relance : une
    alerte est marquée même si l'envoi échoue). Renvoie le nombre d'envois réussis. Sans adresse : rien."""
    if not settings.notify_url:
        return 0
    from paddock.watch.alerts import alert_to_dict
    rows = conn.execute("SELECT * FROM watch_alerts WHERE state = 'new' AND notified_at IS NULL ORDER BY id"
                        " LIMIT ?", (PENDING_MAX,)).fetchall()
    sent = 0
    for row in rows:
        with http.atomic(conn):
            conn.execute("UPDATE watch_alerts SET notified_at = ? WHERE id = ?",
                         (http.iso(datetime.now(timezone.utc)), row["id"]))
        sent += send_alert(settings, alert_to_dict(row), transport, conn)
    return sent
