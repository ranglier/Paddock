"""Récupération automatique des textes de référence déclarés par un administrateur (table doc_sources).

Règles (docs/fr/connaissance.md, section « Sources ») :
- HTTPS seulement, port 443, sans identifiants dans l'adresse, hôte de la liste blanche : docs.google.com, plus
  PADDOCK_DOC_HOSTS (liste séparée par des virgules ; ni adresse IP, ni nom local). Contrôlé à la déclaration et
  de nouveau à chaque récupération ;
- un lien Google Docs, sous toutes ses formes, est ramené à son export texte (/export?format=txt). Cet export répond
  par une redirection vers un hôte *.googleusercontent.com : elle est suivie ici, et seulement elle (au plus
  MAX_REDIRECTS, en HTTPS, vers *.googleusercontent.com depuis docs.google.com ou vers le même hôte), par un chemin
  propre à ce module. Le transport commun (watch/http.py) continue de refuser toute redirection ;
- seuls User-Agent et Accept sont envoyés : jamais d'en-tête d'authentification ni de cookie ;
- transport réel (doc_transport) : nom résolu vers des adresses publiques seulement, lecture interrompue au-delà
  de MAX_DOC_BYTES ;
- texte exigé (Content-Type text/*, UTF-8, sans octet nul) ; une page HTML (page de connexion Google) veut dire
  que le document n'est pas public ;
- aucune relance ; sur 429 ou 503, Retry-After est respecté ; toute erreur attend l'échéance normale ;
- empreinte SHA-256 identique à la dernière : « inchangé », rien n'est réimporté ; sinon import par sections
  (knowledge.docs.import_document), alerte « document de référence modifié » et notification.
"""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import os
import random
import re
import socket
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

import anyio
import anyio.to_thread

from paddock.core import db
from paddock.knowledge import docs
from paddock.watch import alerts, http, notify
from paddock.watch.http import Response, Transport, TransportError, iso, parse_iso
from paddock.watch.settings import WatchSettings
from paddock.watch.settings import load_for as load_watch_settings

log = logging.getLogger("paddock.knowledge")

GOOGLE_DOCS_HOST = "docs.google.com"
GOOGLE_CONTENT_SUFFIX = ".googleusercontent.com"
DEFAULT_HOSTS = frozenset({GOOGLE_DOCS_HOST})
HOSTS_ENV = "PADDOCK_DOC_HOSTS"
MAX_DOC_BYTES = 8 * 1024 * 1024
MAX_URL = 2048
MAX_REDIRECTS = 3
DOC_TIMEOUT = 30.0
ERROR_MAX = 200
SERVICE = "doc_source"
ALERT_KIND = "reference_doc_changed"
# Vérification manuelle : pas deux appels à moins d'une minute d'intervalle pour une même source.
MANUAL_SPACING = timedelta(seconds=60)
# Boucle de fond : premier passage entre 1 et 5 minutes après le démarrage, puis réveil au plus tard tous les
# quarts d'heure, plus un décalage aléatoire (étalement des appels).
START_DELAY_MAX = 300.0
IDLE_POLL_SECONDS = 900.0
JITTER_SECONDS = 300.0
NOT_PUBLIC = "le document n'est pas accessible publiquement"

GOOGLE_DOC_PATH = re.compile(r"/document/(?:u/\d+/)?d/([A-Za-z0-9_-]{20,})(?:/[^?#]*)?")
LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa", ".localdomain")
HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
DATE_LINE = re.compile(r"^\s*(\d{1,2})/(\d{1,2})/(\d{4}):?\s*$")
CHANGELOG_GAP = 30
CHANGELOG_SPAN = 400


class SourceError(ValueError):
    """Adresse de source refusée (message en français, sans l'adresse complète)."""


class FetchError(Exception):
    """Récupération en échec : message court en français ; retry_until si le service a demandé d'attendre."""

    def __init__(self, message: str, retry_until: datetime | None = None, status: int | None = None) -> None:
        super().__init__(message[:ERROR_MAX])
        self.retry_until = retry_until
        self.status = status


class TooLarge(TransportError):
    """Réponse plus grosse que MAX_DOC_BYTES : lecture interrompue."""


# --- adresses ---

def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return host.isdigit() or bool(re.fullmatch(r"0x[0-9a-f]+", host))


def _valid_public_name(host: str) -> bool:
    """Nom d'hôte public plausible : au moins deux libellés, ni adresse IP, ni nom local."""
    if not host or len(host) > 253 or _is_ip_literal(host) or host == "localhost" or host.endswith(LOCAL_SUFFIXES):
        return False
    labels = host.split(".")
    return len(labels) >= 2 and all(HOST_LABEL.fullmatch(label) for label in labels) and not labels[-1].isdigit()


def allowed_hosts(env: Mapping[str, str] | None = None) -> frozenset[str]:
    """Liste blanche : docs.google.com et les hôtes de PADDOCK_DOC_HOSTS (noms publics seulement)."""
    env = os.environ if env is None else env
    hosts = set(DEFAULT_HOSTS)
    for raw in env.get(HOSTS_ENV, "").split(","):
        host = raw.strip().lower()
        if not host:
            continue
        if _valid_public_name(host):
            hosts.add(host)
        else:
            log.warning("%s : hôte ignoré (adresse IP ou nom local) : %r", HOSTS_ENV, host[:80])
    return frozenset(hosts)


def _split(url: str, error: type[Exception]) -> tuple[Any, str]:
    """Découpe et contrôle commun : https, port 443, pas d'identifiants, pas de caractère douteux, hôte nommé."""
    if not url or len(url) > MAX_URL:
        raise error("Adresse vide ou trop longue")
    if any(c.isspace() or ord(c) < 32 or c == "\\" for c in url):
        raise error("Adresse invalide (espace ou caractère de contrôle)")
    parts = urlsplit(url)
    if parts.scheme.lower() != "https":
        raise error("Adresse refusée : https seulement")
    try:
        port = parts.port
    except ValueError:
        raise error("Adresse refusée : port invalide") from None
    if port not in (None, 443):
        raise error("Adresse refusée : port 443 seulement")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise error("Adresse refusée : identifiants interdits dans l'adresse")
    host = (parts.hostname or "").lower()
    if not host or _is_ip_literal(host) or host == "localhost" or host.endswith(LOCAL_SUFFIXES):
        raise error("Adresse refusée : nom d'hôte public exigé (ni adresse IP, ni nom local)")
    return parts, host


def normalize_url(url: str, hosts: Iterable[str] | None = None) -> str:
    """Adresse à appeler pour une adresse déclarée ; SourceError si elle est refusée."""
    hosts = frozenset(hosts) if hosts is not None else allowed_hosts()
    parts, host = _split(str(url or "").strip(), SourceError)
    if host not in hosts:
        raise SourceError(f"Hôte non autorisé : {host[:80]} (autorisés : {', '.join(sorted(hosts))})")
    if host == GOOGLE_DOCS_HOST:
        match = GOOGLE_DOC_PATH.fullmatch(parts.path)
        if match is None:
            raise SourceError("Lien Google Docs attendu : https://docs.google.com/document/d/<identifiant>/…")
        return f"https://{GOOGLE_DOCS_HOST}/document/d/{match.group(1)}/export?format=txt"
    return urlunsplit(("https", host, parts.path or "/", parts.query, ""))


def check_redirect(location: str | None, current: str, hosts: Iterable[str] | None = None) -> str:
    """Adresse de destination d'une redirection, si elle est permise ; FetchError sinon. Permis : même hôte que
    l'adresse courante, ou *.googleusercontent.com depuis docs.google.com ; toujours https, port 443."""
    hosts = frozenset(hosts) if hosts is not None else allowed_hosts()
    if not location or not location.strip():
        raise FetchError("redirection sans destination")
    target = urljoin(current, location.strip())
    current_host = (urlsplit(current).hostname or "").lower()
    target_host = (urlsplit(target).hostname or "").lower()
    if target_host == "accounts.google.com" or target_host.endswith(".accounts.google.com"):
        raise FetchError(f"{NOT_PUBLIC} (redirection vers la connexion Google)")
    try:
        _parts, host = _split(target, FetchError)
    except FetchError as exc:
        raise FetchError(f"redirection refusée ({exc})") from None
    from_google = current_host == GOOGLE_DOCS_HOST or current_host.endswith(GOOGLE_CONTENT_SUFFIX)
    google_content = from_google and host.endswith(GOOGLE_CONTENT_SUFFIX) and len(host) > len(GOOGLE_CONTENT_SUFFIX)
    same_host = host == current_host and (host in hosts or host.endswith(GOOGLE_CONTENT_SUFFIX))
    if not (same_host or google_content):
        raise FetchError(f"redirection refusée vers un hôte non autorisé ({host[:80]})")
    return target


def check_public_host(host: str, resolver: Callable[..., Any] = socket.getaddrinfo) -> None:
    """Refuse un nom qui se résout vers une adresse non publique (boucle locale, réseau privé, lien local,
    métadonnées d'un hébergeur…). TransportError si le nom ne se résout pas ou s'il vise une adresse interne."""
    try:
        infos = resolver(host, 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise TransportError("nom introuvable") from None
    if not infos:
        raise TransportError("nom introuvable")
    for info in infos:
        address = ipaddress.ip_address(str(info[4][0]).split("%")[0])
        if not address.is_global or address.is_multicast:
            raise TransportError("adresse interne refusée")


_OPENER = urllib.request.build_opener(http._RefuseRedirects())


def bounded_transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float, *,
                      max_bytes: int) -> Response:
    """Transport réel borné, commun aux documents et aux illustrations (art/images.py) : comme
    watch.http.urllib_transport (aucune redirection suivie, 3xx rendus comme réponses), plus le contrôle de l'adresse
    résolue et une lecture bornée à max_bytes (TooLarge)."""
    host = urlsplit(url).hostname or ""
    if not os.environ.get("HTTPS_PROXY") and not os.environ.get("https_proxy"):
        # Derrière un mandataire, la résolution du nom est faite par lui.
        check_public_host(host)
    request = urllib.request.Request(url, data=body, headers=headers, method=method)

    def read(stream) -> bytes:
        declared = stream.headers.get("Content-Length") if stream.headers else None
        if declared and declared.isdigit() and int(declared) > max_bytes:
            raise TooLarge("trop gros")
        data = stream.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise TooLarge("trop gros")
        return data

    try:
        with _OPENER.open(request, timeout=timeout) as reply:  # noqa: S310 (adresse contrôlée par l'appelant)
            return Response(reply.status, dict(reply.headers.items()), read(reply))
    except urllib.error.HTTPError as exc:
        with exc:
            return Response(exc.code, dict(exc.headers.items()) if exc.headers else {}, exc.read(64 * 1024))
    except TransportError:
        raise
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise TransportError(type(exc).__name__) from None


def doc_transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float) -> Response:
    """Transport réel des documents : bounded_transport borné à MAX_DOC_BYTES."""
    return bounded_transport(method, url, headers, body, timeout, max_bytes=MAX_DOC_BYTES)


# Transport par défaut (remplacé par les tests : aucun test n'appelle le réseau).
TRANSPORT: Transport = doc_transport
NOTIFY_TRANSPORT: Transport = http.urllib_transport


# --- récupération ---

@dataclass
class Fetched:
    text: str
    size: int
    sha256: str
    calls: list[dict[str, Any]] = field(default_factory=list)


def _route(url: str) -> str:
    """Chemin noté au journal : hôte et premier segment, sans identifiant de document ni paramètre."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host.endswith(GOOGLE_CONTENT_SUFFIX):
        host = "googleusercontent.com"
    segments = [s for s in parts.path.split("/") if s]
    first = segments[0][:40] if segments else ""
    return f"{host}/{first}" + ("/…" if len(segments) > 1 else "")


def _looks_like_html(body: bytes) -> bool:
    head = body[:1024].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    return head.startswith((b"<!doctype html", b"<html", b"<head", b"<body"))


def _status_error(response: Response, now: datetime) -> FetchError:
    status = response.status
    if status in (401, 403):
        return FetchError(f"{NOT_PUBLIC} (HTTP {status})", status=status)
    if status == 404:
        return FetchError("document introuvable (HTTP 404) : vérifier l'adresse", status=status)
    if status in (429, 503):
        until = http.retry_after(response, now)
        when = f", nouvel essai après {iso(until)}" if until else ""
        return FetchError(f"service saturé (HTTP {status}){when}", retry_until=until, status=status)
    return FetchError(f"réponse HTTP {status} inattendue", status=status)


def fetch_text(url: str, transport: Transport, hosts: Iterable[str] | None = None,
               now: datetime | None = None) -> Fetched:
    """Récupère le texte d'une source (adresse déjà normalisée, contrôlée de nouveau ici). FetchError en cas
    d'échec ; les appels faits sont dans .calls du résultat ou de l'exception (attribut calls)."""
    hosts = frozenset(hosts) if hosts is not None else allowed_hosts()
    now = now or datetime.now(timezone.utc)
    calls: list[dict[str, Any]] = []
    try:
        return _fetch(url, transport, hosts, now, calls)
    except FetchError as exc:
        exc.calls = calls  # type: ignore[attr-defined]
        raise


def _fetch(url: str, transport: Transport, hosts: frozenset[str], now: datetime,
           calls: list[dict[str, Any]]) -> Fetched:
    try:
        _parts, host = _split(url, FetchError)
    except FetchError as exc:
        raise FetchError(f"adresse refusée ({exc})") from None
    if host not in hosts:
        raise FetchError(f"adresse refusée : hôte non autorisé ({host[:80]})")
    headers = {"User-Agent": http.user_agent(), "Accept": "text/plain"}
    current = url
    redirects = 0
    while True:
        started = time.monotonic()
        response: Response | None = None
        error: str | None = None
        try:
            response = transport("GET", current, dict(headers), None, DOC_TIMEOUT)
        except TooLarge:
            error = "too_large"
        except TransportError:
            error = "network"
        except Exception:  # noqa: BLE001 : un transport défaillant ne doit pas arrêter la boucle
            log.exception("Document de référence : transport en échec")
            error = "network"
        calls.append({"route": _route(current), "status": response.status if response else None,
                      "duration_ms": int((time.monotonic() - started) * 1000), "error": error})
        if error == "too_large":
            raise FetchError(f"document trop volumineux (plus de {MAX_DOC_BYTES // (1024 * 1024)} Mio)")
        if response is None:
            raise FetchError("service injoignable (réseau, délai dépassé ou adresse refusée)")
        if response.status in (301, 302, 303, 307, 308):
            calls[-1]["error"] = "redirect"
            if redirects >= MAX_REDIRECTS:
                raise FetchError(f"trop de redirections (plus de {MAX_REDIRECTS})")
            current = check_redirect(response.header("Location"), current, hosts)
            redirects += 1
            continue
        if response.status != 200:
            calls[-1]["error"] = f"http_{response.status}"
            raise _status_error(response, now)
        return _decode(response, calls)


def _decode(response: Response, calls: list[dict[str, Any]]) -> Fetched:
    body = response.body
    ctype = (response.header("Content-Type") or "").split(";")[0].strip().lower()
    if len(body) > MAX_DOC_BYTES:
        raise FetchError(f"document trop volumineux (plus de {MAX_DOC_BYTES // (1024 * 1024)} Mio)")
    if ctype == "text/html" or ctype == "application/xhtml+xml" or _looks_like_html(body):
        raise FetchError(f"{NOT_PUBLIC} (page HTML reçue au lieu du texte)")
    if not ctype.startswith("text/"):
        raise FetchError(f"type de contenu inattendu ({ctype[:40] or 'absent'}) : texte attendu")
    try:
        text = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise FetchError("texte non UTF-8") from None
    if "\x00" in text:
        raise FetchError("contenu binaire (octet nul) : texte attendu")
    if not text.strip():
        raise FetchError("document vide")
    encoded = text.encode("utf-8")
    return Fetched(text=text, size=len(encoded), sha256=hashlib.sha256(encoded).hexdigest(), calls=calls)


def changelog_date(text: str) -> str | None:
    """Date la plus récente du journal des modifications du document, ou None si elle ne se lit pas de façon sûre.

    Forme reconnue (celle du Reference Document) : une ligne « Changelog » suivie (lignes vides permises) d'une
    ligne qui n'est qu'une date « MM/JJ/AAAA » (deux-points final permis), puis d'autres lignes de date de même
    forme, jusqu'à CHANGELOG_GAP lignes sans date. Jour en premier seulement si une date l'impose (premier nombre
    au-delà de 12) ; une date impossible annule tout."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.strip().lower() != "changelog":
            continue
        following = next((other for other in lines[index + 1:index + 4] if other.strip()), "")
        if not DATE_LINE.match(following):
            continue
        found: list[tuple[int, int, int]] = []
        gap = 0
        for other in lines[index + 1:index + 1 + CHANGELOG_SPAN]:
            match = DATE_LINE.match(other)
            if match:
                found.append((int(match.group(1)), int(match.group(2)), int(match.group(3))))
                gap = 0
            else:
                gap += 1
                if gap > CHANGELOG_GAP:
                    break
        day_first = any(a > 12 for a, _b, _y in found)
        if day_first and any(b > 12 for _a, b, _y in found):
            return None
        dates = []
        for a, b, year in found:
            month, day = (b, a) if day_first else (a, b)
            try:
                dates.append(date(year, month, day))
            except ValueError:
                return None
        return max(dates).isoformat() if dates else None
    return None


# --- import et alerte ---

def import_text(conn: sqlite3.Connection, text: str, *, title: str, version: str, source_date: str | None = None,
                source_url: str | None = None, now: datetime | None = None) -> dict[str, Any]:
    """Import par sections dans la transaction de l'appelant, plus l'alerte « document de référence modifié » si
    le document avait déjà des sections et que l'import en a ajouté, modifié ou retiré. Renvoie le bilan et
    alert_id. ValueError si le texte n'a aucune section."""
    now = now or datetime.now(timezone.utc)
    known = conn.execute("SELECT COUNT(*) FROM knowledge_notes WHERE level = 'source' AND doc_title = ?",
                         (title.strip(),)).fetchone()[0]
    summary = docs.import_document(conn, text, title=title, version=version, source_date=source_date,
                                   source_url=source_url)
    alert_id = None
    if known and (summary["added"] or summary["modified"] or summary["removed"]):
        alert_id = alerts.create_alert(conn, ALERT_KIND, {
            "title": title.strip(), "version": version, "source_date": source_date,
            "added": summary["added"], "modified": summary["modified"], "removed": summary["removed"],
            "flagged_facts": summary["flagged_facts"],
            "message": "Document de référence modifié : les faits tirés des sections modifiées ou disparues sont "
                       "signalés à revoir (outil notes_to_review).",
        }, now)
    return {"summary": summary, "alert_id": alert_id}


def notify_changes(conn: sqlite3.Connection, transport: Transport | None = None,
                   settings: WatchSettings | None = None) -> None:
    """Notifie les alertes en attente (watch.notify) ; un échec ne remonte jamais."""
    try:
        notify.notify_pending(conn, settings or load_watch_settings(conn), transport or NOTIFY_TRANSPORT)
    except Exception:  # noqa: BLE001 : un échec de notification ne fait jamais échouer la vérification
        log.warning("Document de référence : notification impossible", exc_info=True)


# Un relevé à la fois ; partagé avec les skills d'événements (ref/event_skills.py).
CHECK_LOCK = threading.Lock()


def check_source(db_path: Path, source_id: Any, transport: Transport | None = None, now: datetime | None = None, *,
                 manual: bool = False, hosts: Iterable[str] | None = None, notify_transport: Transport | None = None,
                 watch_settings: WatchSettings | None = None) -> dict[str, Any]:
    """Vérifie une source. manual : à la demande d'un administrateur (échéance ignorée, mais pas Retry-After ni
    l'espacement d'une minute ; une source désactivée peut être vérifiée). Hors des transactions de l'appelant :
    chaque étape est validée à part, l'appel réseau se fait sans verrou de la base.
    Renvoie {"source_id", "title", "status": ok | unchanged | error | not_due | deferred, "message", "summary",
    "alert_id", "next_due_at"}. LookupError si la source n'existe pas."""
    transport = transport or TRANSPORT
    hosts = frozenset(hosts) if hosts is not None else allowed_hosts()
    now = now or datetime.now(timezone.utc)
    with CHECK_LOCK:
        conn = db.connect(db_path)
        try:
            return _check(conn, int(source_id), transport, now, manual, hosts, notify_transport, watch_settings)
        finally:
            conn.close()


def _check(conn: sqlite3.Connection, source_id: int, transport: Transport, now: datetime, manual: bool,
           hosts: frozenset[str], notify_transport: Transport | None,
           watch_settings: WatchSettings | None) -> dict[str, Any]:
    with http.atomic(conn):
        row = conn.execute("SELECT * FROM doc_sources WHERE id = ?", (source_id,)).fetchone()
        if row is None:
            raise LookupError("Source introuvable")
        source = dict(row)
        out = {"source_id": source_id, "title": source["title"], "summary": None, "alert_id": None}
        retry = parse_iso(source["retry_after_until"])
        last = parse_iso(source["last_checked_at"])
        due = parse_iso(source["next_due_at"])
        if manual:
            if retry and now < retry:
                return {**out, "status": "deferred", "next_due_at": source["next_due_at"],
                        "message": f"Le service a demandé d'attendre jusqu'au {iso(retry)}"}
            if last and now - last < MANUAL_SPACING:
                return {**out, "status": "deferred", "next_due_at": source["next_due_at"],
                        "message": "Vérification faite il y a moins d'une minute : réessayer plus tard"}
        elif not source["enabled"] or (due and now < due) or (retry and now < retry):
            return {**out, "status": "not_due", "next_due_at": source["next_due_at"], "message": None}
        next_due = now + timedelta(days=max(1, int(source["interval_days"])))
        # Échéance suivante réservée avant l'appel : un arrêt brutal ne provoque pas de second appel.
        conn.execute("UPDATE doc_sources SET last_checked_at = ?, next_due_at = ? WHERE id = ?",
                     (iso(now), iso(next_due), source_id))

    fetched: Fetched | None = None
    error: FetchError | None = None
    try:
        fetched = fetch_text(source["fetch_url"], transport, hosts, now)
    except FetchError as exc:
        error = exc
    calls = fetched.calls if fetched else getattr(error, "calls", [])

    status = "error"
    message = str(error) if error else None
    with http.atomic(conn):
        for call in calls:
            http.log_call(conn, SERVICE, call["route"], call["status"], call["duration_ms"], now, call["error"])
        if fetched is not None:
            current = conn.execute("SELECT content_sha256 FROM doc_sources WHERE id = ?", (source_id,)).fetchone()
            if current is not None and current[0] == fetched.sha256:
                status = "unchanged"
                conn.execute("UPDATE doc_sources SET last_status = 'unchanged', last_error = NULL,"
                             " retry_after_until = NULL, content_size = ? WHERE id = ?", (fetched.size, source_id))
            else:
                version = now.date().isoformat()
                changed_on = changelog_date(fetched.text)
                try:
                    result = import_text(conn, fetched.text, title=source["title"], version=version,
                                         source_date=changed_on or version, source_url=source["url"], now=now)
                except ValueError as exc:
                    message = f"import impossible : {exc}"[:ERROR_MAX]
                else:
                    status = "ok"
                    out["summary"], out["alert_id"] = result["summary"], result["alert_id"]
                    conn.execute(
                        "UPDATE doc_sources SET last_status = 'ok', last_error = NULL, retry_after_until = NULL,"
                        " last_changed_at = ?, content_sha256 = ?, content_size = ?, doc_version = ?,"
                        " changelog_date = ?, updated_at = ? WHERE id = ?",
                        (iso(now), fetched.sha256, fetched.size, version, changed_on, iso(now), source_id))
        if status == "error":
            retry_until = error.retry_until if error else None
            if retry_until and retry_until > next_due:
                next_due = retry_until
            conn.execute("UPDATE doc_sources SET last_status = 'error', last_error = ?, retry_after_until = ?,"
                         " next_due_at = ? WHERE id = ?",
                         (message, iso(retry_until) if retry_until else None, iso(next_due), source_id))
    if status == "error":
        log.warning("Document de référence « %s » : vérification en échec (%s), prochain essai à %s",
                    source["title"], message, iso(next_due))
    if out["alert_id"] is not None:
        notify_changes(conn, notify_transport, watch_settings)
    return {**out, "status": status, "message": message, "next_due_at": iso(next_due)}


def check_due(db_path: Path, transport: Transport | None = None, now: datetime | None = None, *,
              hosts: Iterable[str] | None = None, notify_transport: Transport | None = None,
              watch_settings: WatchSettings | None = None) -> list[dict[str, Any]]:
    """Vérifie les sources activées arrivées à échéance ; renvoie leurs résultats."""
    now = now or datetime.now(timezone.utc)
    with db.transaction(db_path, write=False) as conn:
        ids = [r[0] for r in conn.execute(
            "SELECT id FROM doc_sources WHERE enabled = 1 AND (next_due_at IS NULL OR next_due_at <= ?)"
            " AND (retry_after_until IS NULL OR retry_after_until <= ?) ORDER BY id", (iso(now), iso(now)))]
    results = []
    for source_id in ids:
        try:
            result = check_source(db_path, source_id, transport, now, hosts=hosts, notify_transport=notify_transport,
                                  watch_settings=watch_settings)
        except LookupError:
            continue
        if result["status"] != "not_due":
            results.append(result)
    return results


def check_all(db_path: Path, transport: Transport | None = None, now: datetime | None = None, *,
              hosts: Iterable[str] | None = None, notify_transport: Transport | None = None,
              watch_settings: WatchSettings | None = None) -> list[dict[str, Any]]:
    """Vérification manuelle de toutes les sources activées (outil doc_refresh, commande doc-source check)."""
    with db.transaction(db_path, write=False) as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM doc_sources WHERE enabled = 1 ORDER BY id")]
    results = []
    for source_id in ids:
        try:
            results.append(check_source(db_path, source_id, transport, now, manual=True, hosts=hosts,
                                        notify_transport=notify_transport, watch_settings=watch_settings))
        except LookupError:
            continue
    return results


def next_due(db_path: Path) -> datetime | None:
    """Prochaine échéance parmi les sources activées, ou None s'il n'y en a aucune."""
    with db.transaction(db_path, write=False) as conn:
        row = conn.execute("SELECT MIN(MAX(COALESCE(next_due_at, ''), COALESCE(retry_after_until, '')))"
                           " FROM doc_sources WHERE enabled = 1").fetchone()
        count = conn.execute("SELECT COUNT(*) FROM doc_sources WHERE enabled = 1").fetchone()[0]
    if not count:
        return None
    return parse_iso(row[0]) or datetime.now(timezone.utc)


def _cycle(db_path: Path, transport: Transport | None, notify_transport: Transport | None) -> datetime | None:
    # Skills d'événements des cartes support : même boucle, même verrou, son propre transport et sa propre échéance.
    from paddock.ref import event_skills  # import tardif : ce module se sert de celui-ci
    try:
        event_skills.check(db_path, notify_transport=notify_transport)
    except Exception:  # noqa: BLE001 : ce relevé n'empêche pas la vérification des documents
        log.exception("Skills d'événements : relevé en échec")
    check_due(db_path, transport, notify_transport=notify_transport)
    return next_due(db_path)


async def run_forever(db_path: Path, transport: Transport | None = None,
                      sleep: Callable[[float], Awaitable[Any]] | None = None,
                      notify_transport: Transport | None = None) -> None:
    """Boucle de fond lancée au démarrage de l'application. Sans source activée, elle ne fait qu'une lecture de
    la base par quart d'heure : la déclaration d'une source par un administrateur suffit à la mettre en route."""
    sleep = sleep or anyio.sleep
    await sleep(random.uniform(60.0, START_DELAY_MAX))  # noqa: S311 (étalement, pas de sécurité)
    while True:
        try:
            due = await anyio.to_thread.run_sync(_cycle, db_path, transport, notify_transport)
        except Exception:  # noqa: BLE001 : la boucle survit à une erreur de base ou de code
            log.exception("Documents de référence : passage en échec")
            due = None
        now = datetime.now(timezone.utc)
        delay = IDLE_POLL_SECONDS if due is None else (due - now).total_seconds()
        delay = min(IDLE_POLL_SECONDS, max(60.0, delay))
        await sleep(delay + random.uniform(0, JITTER_SECONDS))  # noqa: S311
