"""Cache des illustrations : téléchargement à la demande depuis la source, contrôles, stockage, état, préchargement.

Règles (docs/fr/images.md), sur le modèle des documents de référence (knowledge/fetch.py) :
- seuls les identifiants présents dans le référentiel (ref_uma_cards, ref_support_cards) sont demandés ; le chemin
  de l'adresse et celui du fichier sont construits à partir d'un entier validé et de listes fermées ;
- HTTPS seulement, port 443, hôte de la liste blanche (assets.uma.moe, plus PADDOCK_ART_HOSTS) ; une redirection
  n'est suivie que vers un hôte de la liste, en HTTPS (au plus MAX_REDIRECTS) ; transport réel commun avec les
  documents (knowledge.fetch.bounded_transport) : nom résolu vers des adresses publiques, lecture bornée à MAX_BYTES ;
- seuls User-Agent et Accept sont envoyés : ni clé d'API, ni cookie, ni en-tête d'authentification ;
- image exigée : Content-Type image/webp ET signature RIFF....WEBP cohérente ;
- 404 ou 410 : absence mémorisée MISSING_RETRY ; autre échec : nouvel essai de cette image après FAILED_RETRY ;
  429 ou 503 : pause de tous les téléchargements (Retry-After respecté) ; FAILURE_PAUSE_AFTER échecs consécutifs :
  pause FAILURE_PAUSE, signalée à l'administrateur ;
- plafonds de l'instance par minute et par jour ; un seul téléchargement à la fois pour une même image, au plus
  MAX_PARALLEL en tout ; aucune relance automatique ;
- l'appel réseau se fait hors de toute transaction ; chaque appel est noté dans outbound_calls (service « art »,
  route sans identifiant) ;
- interrupteur de l'instance (administration) et PADDOCK_ART_ENABLED : plus aucun appel, le cache reste servi.
"""

from __future__ import annotations

import logging
import os
import random
import re
import sqlite3
import tempfile
import threading
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import anyio
import anyio.to_thread

from paddock.core import db
from paddock.core.config import _bool, _int
from paddock.knowledge import fetch as doc_fetch
from paddock.watch import http
from paddock.watch.http import Response, Transport, TransportError, iso, parse_iso

log = logging.getLogger("paddock.art")

SOURCE_HOST = "assets.uma.moe"
DEFAULT_HOSTS = frozenset({SOURCE_HOST})
HOSTS_ENV = "PADDOCK_ART_HOSTS"
# Serveur Global seulement : jamais de repli vers /jp/.
SOURCE_PREFIX = f"https://{SOURCE_HOST}/en/art"
# kind -> (table du référentiel, segment de l'adresse, fichiers publiés par variante).
KINDS: dict[str, tuple[str, str, dict[str, str]]] = {
    "uma": ("ref_uma_cards", "umas", {"thumb": "portrait.webp", "full": "stand.webp"}),
    "support_card": ("ref_support_cards", "support-cards", {"thumb": "half.webp", "full": "card.webp"}),
}
VARIANTS = ("thumb", "full")
ID_PATTERN = re.compile(r"[1-9][0-9]{0,9}")
MAX_ID = 2**31 - 1
MAX_BYTES = 2 * 1024 * 1024
TIMEOUT = 10.0
MAX_REDIRECTS = 2
ERROR_MAX = 200
SERVICE = "art"
MISSING_RETRY = timedelta(days=7)
FAILED_RETRY = timedelta(hours=1)
DEFAULT_PAUSE = timedelta(minutes=10)
MIN_PAUSE = timedelta(seconds=60)
FAILURE_PAUSE_AFTER = 5
FAILURE_PAUSE = timedelta(minutes=30)
MAX_PARALLEL = 2
LOCK_WAIT = 20.0
DEFAULT_PER_MINUTE = 20
DEFAULT_PER_DAY = 1000
DEFAULT_PRELOAD_INTERVAL = 20
MIN_PRELOAD_INTERVAL = 5
# Part du plafond quotidien laissée aux demandes de l'interface : le préchargement s'arrête avant.
PRELOAD_DAY_SHARE = 0.8
START_DELAY = (120.0, 600.0)
IDLE_DELAY = 3600.0
FAILED_DELAY = 300.0
TEMP_PREFIX = ".part-"


class ArtError(Exception):
    """Erreur du domaine (message court en français, sans adresse complète)."""

    def __init__(self, message: str = "", retry_until: datetime | None = None) -> None:
        super().__init__(message[:ERROR_MAX])
        self.retry_until = retry_until
        self.calls: list[dict[str, Any]] = []


class BadRequest(ArtError):
    """Paramètre hors des listes fermées ou identifiant mal formé."""


class UnknownId(ArtError):
    """Identifiant absent du référentiel : jamais demandé à la source."""


class Missing(ArtError):
    """Image absente de la source (404), mémorisée."""


class FetchFailed(ArtError):
    """Téléchargement en échec. throttled : la source a demandé d'attendre (429, 503)."""

    def __init__(self, message: str = "", retry_until: datetime | None = None, throttled: bool = False,
                 status: int | None = None) -> None:
        super().__init__(message, retry_until)
        self.throttled = throttled
        self.status = status


class Unavailable(ArtError):
    """Image pas en cache et pas récupérable maintenant (coupure, pause, plafond, échec)."""


@dataclass(frozen=True)
class ArtConfig:
    enabled: bool = True
    preload: bool = True
    per_minute: int = DEFAULT_PER_MINUTE
    per_day: int = DEFAULT_PER_DAY
    preload_interval: int = DEFAULT_PRELOAD_INTERVAL

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> ArtConfig:
        env = os.environ if env is None else env
        return cls(enabled=_bool(env, "PADDOCK_ART_ENABLED", default=True),
                   preload=_bool(env, "PADDOCK_ART_PRELOAD", default=True),
                   per_minute=_int(env, "PADDOCK_ART_PER_MINUTE", DEFAULT_PER_MINUTE),
                   per_day=_int(env, "PADDOCK_ART_PER_DAY", DEFAULT_PER_DAY),
                   preload_interval=max(MIN_PRELOAD_INTERVAL, _int(env, "PADDOCK_ART_PRELOAD_INTERVAL",
                                                                   DEFAULT_PRELOAD_INTERVAL)))


@dataclass(frozen=True)
class Served:
    path: Path
    etag: str
    size: int
    fallback: bool = False


@dataclass
class Downloaded:
    body: bytes
    calls: list[dict[str, Any]] = field(default_factory=list)


def art_transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float) -> Response:
    """Transport réel : celui des documents (adresse résolue publique, aucune redirection suivie), borné à MAX_BYTES."""
    return doc_fetch.bounded_transport(method, url, headers, body, timeout, max_bytes=MAX_BYTES)


# Transport par défaut (remplacé par les tests : aucun test n'appelle le réseau).
TRANSPORT: Transport = art_transport

_LOCKS: dict[tuple[str, int, str], threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()
_SLOTS = threading.BoundedSemaphore(MAX_PARALLEL)


def reset_runtime() -> None:
    """Remet à zéro les verrous en mémoire (tests)."""
    global _SLOTS
    with _LOCKS_GUARD:
        _LOCKS.clear()
    _SLOTS = threading.BoundedSemaphore(MAX_PARALLEL)


# --- paramètres et chemins ---

def check_params(kind: str, raw_id: str, variant: str) -> tuple[str, int, str]:
    """Paramètres d'une route : kind et variant dans les listes fermées, identifiant entier positif (chiffres ASCII)."""
    if kind not in KINDS:
        raise BadRequest(f"Famille inconnue (permises : {', '.join(KINDS)})")
    if variant not in VARIANTS:
        raise BadRequest(f"Variante inconnue (permises : {', '.join(VARIANTS)})")
    if not isinstance(raw_id, str) or not ID_PATTERN.fullmatch(raw_id) or int(raw_id) > MAX_ID:
        raise BadRequest("Identifiant invalide : entier positif attendu")
    return kind, int(raw_id), variant


def _check(kind: str, ref_id: int, variant: str) -> None:
    if kind not in KINDS or variant not in VARIANTS:
        raise BadRequest("Famille ou variante inconnue")
    if isinstance(ref_id, bool) or not isinstance(ref_id, int) or not 0 < ref_id <= MAX_ID:
        raise BadRequest("Identifiant invalide : entier positif attendu")


def source_url(kind: str, ref_id: int, variant: str) -> str:
    _check(kind, ref_id, variant)
    _table, segment, files = KINDS[kind]
    return f"{SOURCE_PREFIX}/{segment}/{ref_id}/{files[variant]}"


def art_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "art"


def cache_path(data_dir: Path, kind: str, ref_id: int, variant: str) -> Path:
    """<données>/art/<kind>/<id>/<variant>.webp, construit à partir de valeurs validées seulement."""
    _check(kind, ref_id, variant)
    return art_dir(data_dir) / kind / str(ref_id) / f"{variant}.webp"


def allowed_hosts(env: Mapping[str, str] | None = None) -> frozenset[str]:
    """Liste blanche : assets.uma.moe et les hôtes de PADDOCK_ART_HOSTS (noms publics seulement)."""
    env = os.environ if env is None else env
    hosts = set(DEFAULT_HOSTS)
    for raw in env.get(HOSTS_ENV, "").split(","):
        host = raw.strip().lower()
        if not host:
            continue
        if doc_fetch._valid_public_name(host):
            hosts.add(host)
        else:
            log.warning("%s : hôte ignoré (adresse IP ou nom local) : %r", HOSTS_ENV, host[:80])
    return frozenset(hosts)


# --- téléchargement ---

def _route(url: str) -> str:
    """Chemin noté au journal : hôte, famille et nom du fichier, sans identifiant."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    segments = [s for s in parts.path.split("/") if s]
    if len(segments) >= 5 and segments[:2] == ["en", "art"]:
        return f"{host}/{segments[2][:40]}/{segments[-1][:40]}"
    return f"{host}/{segments[-1][:40] if segments else ''}"


def _checked_url(url: str, hosts: frozenset[str], what: str) -> str:
    try:
        _parts, host = doc_fetch._split(url, FetchFailed)
    except FetchFailed as exc:
        raise FetchFailed(f"{what} refusée ({exc})") from None
    if host not in hosts:
        raise FetchFailed(f"{what} refusée : hôte non autorisé ({host[:80]})")
    return url


def _status_error(response: Response, now: datetime) -> ArtError:
    status = response.status
    if status in (404, 410):
        return Missing(f"image absente de la source (HTTP {status})")
    if status in (429, 503):
        until = http.retry_after(response, now)
        when = f", nouvel essai après {iso(until)}" if until else ""
        return FetchFailed(f"source saturée (HTTP {status}){when}", retry_until=until, throttled=True, status=status)
    if status in (401, 403):
        return FetchFailed(f"accès refusé par la source (HTTP {status}) : adresse changée ou client refusé",
                           status=status)
    return FetchFailed(f"réponse HTTP {status} inattendue", status=status)


def is_webp(body: bytes) -> bool:
    """Signature RIFF....WEBP et taille RIFF égale à celle du fichier."""
    return (len(body) >= 16 and body[:4] == b"RIFF" and body[8:12] == b"WEBP"
            and int.from_bytes(body[4:8], "little") + 8 == len(body))


def _check_image(response: Response) -> bytes:
    body = response.body
    ctype = (response.header("Content-Type") or "").split(";")[0].strip().lower()
    if len(body) > MAX_BYTES:
        raise FetchFailed(f"image trop volumineuse (plus de {MAX_BYTES // (1024 * 1024)} Mio)")
    if ctype != "image/webp":
        raise FetchFailed(f"type de contenu inattendu ({ctype[:40] or 'absent'}) : image/webp attendu")
    if not is_webp(body):
        raise FetchFailed("signature WebP invalide : le fichier reçu n'est pas une image WebP")
    return body


def fetch_image(url: str, transport: Transport, hosts: Iterable[str], now: datetime) -> Downloaded:
    """Télécharge une image (adresse contrôlée de nouveau ici). Missing ou FetchFailed en cas d'échec ; les appels
    faits sont dans .calls du résultat ou de l'exception."""
    hosts = frozenset(hosts)
    calls: list[dict[str, Any]] = []
    try:
        return _fetch(url, transport, hosts, now, calls)
    except ArtError as exc:
        exc.calls = calls
        raise


def _fetch(url: str, transport: Transport, hosts: frozenset[str], now: datetime,
           calls: list[dict[str, Any]]) -> Downloaded:
    current = _checked_url(url, hosts, "adresse")
    headers = {"User-Agent": http.user_agent(), "Accept": "image/webp"}
    redirects = 0
    while True:
        started = time.monotonic()
        response: Response | None = None
        error: str | None = None
        try:
            response = transport("GET", current, dict(headers), None, TIMEOUT)
        except doc_fetch.TooLarge:
            error = "too_large"
        except TransportError:
            error = "network"
        except Exception:  # noqa: BLE001 : un transport défaillant ne doit rien arrêter
            log.exception("Illustrations : transport en échec")
            error = "network"
        calls.append({"route": _route(current), "status": response.status if response else None,
                      "duration_ms": int((time.monotonic() - started) * 1000), "error": error})
        if error == "too_large":
            raise FetchFailed(f"image trop volumineuse (plus de {MAX_BYTES // (1024 * 1024)} Mio)")
        if response is None:
            raise FetchFailed("source injoignable (réseau, délai dépassé ou adresse refusée)")
        if response.status in (301, 302, 303, 307, 308):
            calls[-1]["error"] = "redirect"
            if redirects >= MAX_REDIRECTS:
                raise FetchFailed(f"trop de redirections (plus de {MAX_REDIRECTS})")
            location = (response.header("Location") or "").strip()
            if not location:
                raise FetchFailed("redirection sans destination")
            current = _checked_url(urljoin(current, location), hosts, "redirection")
            redirects += 1
            continue
        if response.status != 200:
            calls[-1]["error"] = f"http_{response.status}"
            raise _status_error(response, now)
        try:
            body = _check_image(response)
        except FetchFailed:
            calls[-1]["error"] = "invalid"
            raise
        return Downloaded(body=body, calls=calls)


# --- cache ---

def _served(path: Path, fallback: bool = False) -> Served:
    stat = path.stat()
    return Served(path=path, etag=f'"{stat.st_size:x}-{stat.st_mtime_ns:x}"', size=stat.st_size, fallback=fallback)


def _write_atomic(path: Path, body: bytes) -> None:
    root = path.parents[2]
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=TEMP_PREFIX, dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def clean_leftovers(data_dir: Path) -> int:
    """Retire les fichiers provisoires laissés par un arrêt brutal."""
    removed = 0
    root = art_dir(data_dir)
    if not root.is_dir():
        return 0
    for path in root.glob(f"*/*/{TEMP_PREFIX}*"):
        if path.is_file() and not path.is_symlink():
            path.unlink(missing_ok=True)
            removed += 1
    return removed


def _known(conn: sqlite3.Connection, kind: str, ref_id: int) -> bool:
    table = KINDS[kind][0]
    return conn.execute(f"SELECT 1 FROM {table} WHERE id = ?", (ref_id,)).fetchone() is not None


def _lock_for(key: tuple[str, int, str]) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = _LOCKS[key] = threading.Lock()
        return lock


def _settings(conn: sqlite3.Connection) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM art_settings WHERE id = 1").fetchone())


def _paused(row: dict[str, Any], now: datetime) -> datetime | None:
    until = parse_iso(row["paused_until"])
    return until if until and until > now else None


def _counts(conn: sqlite3.Connection, now: datetime) -> tuple[int, int]:
    minute = conn.execute("SELECT COUNT(*) FROM art_downloads WHERE at > ?",
                          (iso(now - timedelta(minutes=1)),)).fetchone()[0]
    day = conn.execute("SELECT COUNT(*) FROM art_downloads WHERE at > ?", (iso(now - timedelta(days=1)),)).fetchone()[0]
    return minute, day


def _reserve(db_path: Path, kind: str, ref_id: int, variant: str, now: datetime, config: ArtConfig) -> None:
    """Contrôles avant un appel (interrupteurs, pause, absence ou échec récents, plafonds), puis réservation d'un
    téléchargement : transaction courte, relâchée avant l'appel réseau."""
    with db.transaction(db_path) as conn:
        if not config.enabled:
            raise Unavailable("récupération des illustrations coupée (PADDOCK_ART_ENABLED)")
        row = _settings(conn)
        if not row["enabled"]:
            raise Unavailable("récupération des illustrations coupée par l'administrateur")
        paused = _paused(row, now)
        if paused:
            raise Unavailable(f"source en pause jusqu'au {iso(paused)}", retry_until=paused)
        entry = conn.execute("SELECT status, retry_at, error FROM art_images WHERE kind = ? AND ref_id = ?"
                             " AND variant = ?", (kind, ref_id, variant)).fetchone()
        retry = parse_iso(entry["retry_at"]) if entry else None
        if entry and retry and retry > now:
            if entry["status"] == "missing":
                raise Missing("image absente de la source")
            if entry["status"] == "failed":
                raise Unavailable(f"échec récent ({entry['error'] or 'erreur'}), nouvel essai après {iso(retry)}",
                                  retry_until=retry)
        conn.execute("DELETE FROM art_downloads WHERE at <= ?", (iso(now - timedelta(days=1)),))
        minute, day = _counts(conn, now)
        if minute >= config.per_minute:
            raise Unavailable(f"plafond de {config.per_minute} téléchargements par minute atteint",
                              retry_until=now + timedelta(minutes=1))
        if day >= config.per_day:
            oldest = conn.execute("SELECT MIN(at) FROM art_downloads").fetchone()[0]
            until = (parse_iso(oldest) or now) + timedelta(days=1)
            raise Unavailable(f"plafond de {config.per_day} téléchargements par jour atteint", retry_until=until)
        conn.execute("INSERT INTO art_downloads (at) VALUES (?)", (iso(now),))


def _record(db_path: Path, kind: str, ref_id: int, variant: str, now: datetime, calls: list[dict[str, Any]],
            status: str, size: int | None = None, error: ArtError | None = None) -> None:
    message = str(error) if error else None
    retry_at = None
    if status == "missing":
        retry_at = now + MISSING_RETRY
    elif status == "failed":
        retry_at = now + FAILED_RETRY
        if error is not None and error.retry_until and error.retry_until > retry_at:
            retry_at = error.retry_until
    with db.transaction(db_path) as conn:
        for call in calls:
            http.log_call(conn, SERVICE, call["route"], call["status"], call["duration_ms"], now, call["error"])
        conn.execute(
            "INSERT INTO art_images (kind, ref_id, variant, status, size, checked_at, retry_at, error, attempts)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)"
            " ON CONFLICT (kind, ref_id, variant) DO UPDATE SET status = excluded.status, size = excluded.size,"
            " checked_at = excluded.checked_at, retry_at = excluded.retry_at, error = excluded.error,"
            " attempts = art_images.attempts + 1",
            (kind, ref_id, variant, status, size, iso(now), iso(retry_at) if retry_at else None, message))
        stamp = iso(now)
        if status in ("ok", "missing"):
            conn.execute("UPDATE art_settings SET consecutive_failures = 0, last_success_at = ?, updated_at = ?"
                         " WHERE id = 1", (stamp, stamp))
            return
        row = _settings(conn)
        failures = int(row["consecutive_failures"]) + 1
        paused_until, reason = row["paused_until"], row["pause_reason"]
        if isinstance(error, FetchFailed) and error.throttled:
            until = max(error.retry_until or now + DEFAULT_PAUSE, now + MIN_PAUSE)
            paused_until, reason = iso(until), "retry_after"
        elif failures >= FAILURE_PAUSE_AFTER:
            paused_until, reason = iso(now + FAILURE_PAUSE), "failures"
        conn.execute("UPDATE art_settings SET consecutive_failures = ?, last_error = ?, last_error_at = ?,"
                     " paused_until = ?, pause_reason = ?, updated_at = ? WHERE id = 1",
                     (failures, message, stamp, paused_until, reason, stamp))
    if status == "failed":
        log.warning("Illustration %s %s (%s) : échec (%s)", kind, ref_id, variant, message)


def _get_one(db_path: Path, data_dir: Path, kind: str, ref_id: int, variant: str, transport: Transport,
             now: datetime, config: ArtConfig, hosts: frozenset[str]) -> Served:
    path = cache_path(data_dir, kind, ref_id, variant)
    with db.transaction(db_path, write=False) as conn:
        if not _known(conn, kind, ref_id):
            raise UnknownId("Identifiant inconnu du référentiel")
    if path.is_file():
        return _served(path)
    lock = _lock_for((kind, ref_id, variant))
    if not lock.acquire(timeout=LOCK_WAIT):
        raise Unavailable("image en cours de récupération : réessayer dans un instant")
    try:
        if path.is_file():
            return _served(path)
        if not _SLOTS.acquire(timeout=LOCK_WAIT):
            raise Unavailable("trop de téléchargements en cours : réessayer dans un instant")
        try:
            _reserve(db_path, kind, ref_id, variant, now, config)
            try:
                got = fetch_image(source_url(kind, ref_id, variant), transport, hosts, now)
            except Missing as exc:
                _record(db_path, kind, ref_id, variant, now, exc.calls, "missing", error=exc)
                raise
            except FetchFailed as exc:
                _record(db_path, kind, ref_id, variant, now, exc.calls, "failed", error=exc)
                raise Unavailable(str(exc), retry_until=exc.retry_until) from None
            try:
                _write_atomic(path, got.body)
            except OSError as exc:
                failure = FetchFailed(f"écriture impossible dans le dossier de données ({type(exc).__name__})")
                _record(db_path, kind, ref_id, variant, now, got.calls, "failed", error=failure)
                raise Unavailable(str(failure)) from None
            _record(db_path, kind, ref_id, variant, now, got.calls, "ok", size=len(got.body))
            return _served(path)
        finally:
            _SLOTS.release()
    finally:
        lock.release()


def get_image(db_path: Path, data_dir: Path, kind: str, ref_id: int, variant: str, *,
              transport: Transport | None = None, now: datetime | None = None, config: ArtConfig | None = None,
              hosts: Iterable[str] | None = None) -> Served:
    """Image en cache, ou téléchargée puis mise en cache. Variante full absente de la source : la vignette est
    servie (fallback vrai). UnknownId, Missing, Unavailable ; BadRequest si un paramètre est hors des listes."""
    _check(kind, ref_id, variant)
    args = (transport or TRANSPORT, now or datetime.now(timezone.utc), config or ArtConfig.from_env(),
            frozenset(hosts) if hosts is not None else allowed_hosts())
    try:
        return _get_one(db_path, data_dir, kind, ref_id, variant, *args)
    except Missing:
        if variant != "full":
            raise
        return replace(_get_one(db_path, data_dir, kind, ref_id, "thumb", *args), fallback=True)


# --- administration ---

def set_enabled(db_path: Path, enabled: bool) -> None:
    with db.transaction(db_path) as conn:
        conn.execute("UPDATE art_settings SET enabled = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')"
                     " WHERE id = 1", (int(bool(enabled)),))


def reset(db_path: Path, missing: bool = False) -> None:
    """Oublie les échecs (et les absences si missing) ; lève la pause due aux échecs répétés, pas celle demandée
    par la source (Retry-After)."""
    with db.transaction(db_path) as conn:
        statuses = ("failed", "missing") if missing else ("failed",)
        conn.execute(f"DELETE FROM art_images WHERE status IN ({','.join('?' * len(statuses))})", statuses)
        conn.execute("UPDATE art_settings SET consecutive_failures = 0,"
                     " paused_until = CASE WHEN pause_reason = 'failures' THEN NULL ELSE paused_until END,"
                     " pause_reason = CASE WHEN pause_reason = 'failures' THEN NULL ELSE pause_reason END,"
                     " updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = 1")


def _disk(data_dir: Path) -> tuple[int, int]:
    files = size = 0
    root = art_dir(data_dir)
    if root.is_dir():
        for path in root.glob("*/*/*.webp"):
            try:
                size += path.stat().st_size
                files += 1
            except OSError:
                continue
    return files, size


def state(db_path: Path, data_dir: Path, now: datetime | None = None, config: ArtConfig | None = None,
          hosts: Iterable[str] | None = None) -> dict[str, Any]:
    """État pour l'administrateur : compteurs, pause, dernière erreur, plafonds, taille sur disque. Aucune donnée
    de compte."""
    now = now or datetime.now(timezone.utc)
    config = config or ArtConfig.from_env()
    hosts = frozenset(hosts) if hosts is not None else allowed_hosts()
    with db.transaction(db_path, write=False) as conn:
        row = _settings(conn)
        counts = dict(conn.execute("SELECT status, COUNT(*) FROM art_images GROUP BY status").fetchall())
        minute, day = _counts(conn, now)
        failures = [dict(r) for r in conn.execute(
            "SELECT kind, ref_id, variant, error, checked_at, retry_at FROM art_images WHERE status = 'failed'"
            " ORDER BY checked_at DESC LIMIT 10")]
    paused = _paused(row, now)
    files, size = _disk(data_dir)
    return {
        "enabled": bool(row["enabled"]), "env_enabled": config.enabled,
        "fetch_allowed": bool(row["enabled"]) and config.enabled and paused is None,
        "paused_until": iso(paused) if paused else None, "pause_reason": row["pause_reason"] if paused else None,
        "consecutive_failures": int(row["consecutive_failures"]),
        "degraded": int(row["consecutive_failures"]) >= FAILURE_PAUSE_AFTER,
        "last_error": row["last_error"], "last_error_at": row["last_error_at"],
        "last_success_at": row["last_success_at"],
        "cached": counts.get("ok", 0), "missing": counts.get("missing", 0), "failed": counts.get("failed", 0),
        "files": files, "disk_bytes": size, "failures": failures,
        "downloads_last_minute": minute, "downloads_last_day": day,
        "per_minute": config.per_minute, "per_day": config.per_day, "max_bytes": MAX_BYTES,
        "preload": config.preload, "preload_interval": config.preload_interval,
        "allowed_hosts": sorted(hosts), "source": f"{SOURCE_PREFIX}/",
    }


# --- préchargement ---

def preload_candidates(db_path: Path, data_dir: Path, now: datetime) -> list[tuple[str, int, str]]:
    """Images à précharger, dans l'ordre : umas et cartes possédées par un compte (vignette et grande image), puis
    les vignettes du reste du référentiel. Sans les images en cache ni celles dont l'absence ou l'échec est
    récent."""
    with db.transaction(db_path, write=False) as conn:
        owned_umas = [r[0] for r in conn.execute(
            "SELECT DISTINCT r.card_id FROM roster_umas r JOIN ref_uma_cards c ON c.id = r.card_id ORDER BY 1")]
        owned_supports = [r[0] for r in conn.execute(
            "SELECT DISTINCT r.support_card_id FROM roster_supports r JOIN ref_support_cards c"
            " ON c.id = r.support_card_id ORDER BY 1")]
        umas = [r[0] for r in conn.execute("SELECT id FROM ref_uma_cards WHERE retired_at IS NULL ORDER BY id")]
        supports = [r[0] for r in conn.execute(
            "SELECT id FROM ref_support_cards WHERE retired_at IS NULL ORDER BY id")]
        blocked = {(r[0], r[1], r[2]) for r in conn.execute(
            "SELECT kind, ref_id, variant FROM art_images WHERE status IN ('missing', 'failed') AND retry_at > ?",
            (iso(now),))}
    wanted: list[tuple[str, int, str]] = []
    for kind, ids in (("uma", owned_umas), ("support_card", owned_supports)):
        for ref_id in ids:
            wanted += [(kind, ref_id, "thumb"), (kind, ref_id, "full")]
    wanted += [("uma", i, "thumb") for i in umas] + [("support_card", i, "thumb") for i in supports]
    seen: set[tuple[str, int, str]] = set()
    out = []
    for key in wanted:
        if key in seen or key in blocked or not 0 < key[1] <= MAX_ID:
            continue
        seen.add(key)
        if not cache_path(data_dir, *key).is_file():
            out.append(key)
    return out


def preload_step(db_path: Path, data_dir: Path, *, transport: Transport | None = None, now: datetime | None = None,
                 config: ArtConfig | None = None, hosts: Iterable[str] | None = None) -> str:
    """Précharge une image au plus. Renvoie ok, missing, failed, idle (rien à faire), off (coupé), paused, quota."""
    now = now or datetime.now(timezone.utc)
    config = config or ArtConfig.from_env()
    if not config.enabled:
        return "off"
    with db.transaction(db_path, write=False) as conn:
        row = _settings(conn)
        _minute, day = _counts(conn, now)
    if not row["enabled"]:
        return "off"
    if _paused(row, now):
        return "paused"
    if day >= int(config.per_day * PRELOAD_DAY_SHARE):
        return "quota"
    candidates = preload_candidates(db_path, data_dir, now)
    if not candidates:
        return "idle"
    kind, ref_id, variant = candidates[0]
    try:
        _get_one(db_path, data_dir, kind, ref_id, variant, transport or TRANSPORT, now, config,
                 frozenset(hosts) if hosts is not None else allowed_hosts())
    except Missing:
        return "missing"
    except (Unavailable, UnknownId):
        return "failed"
    return "ok"


async def run_preload(db_path: Path, data_dir: Path, *, transport: Transport | None = None,
                      sleep: Callable[[float], Awaitable[Any]] | None = None, config: ArtConfig | None = None,
                      hosts: Iterable[str] | None = None) -> None:
    """Boucle de fond lancée au démarrage : une image toutes les preload_interval secondes au plus, une heure de
    repos quand il n'y a rien à faire, la récupération est coupée ou le plafond atteint. Sans effet avec
    PADDOCK_ART_PRELOAD=false. Annulée à l'arrêt de l'application."""
    config = config or ArtConfig.from_env()
    removed = await anyio.to_thread.run_sync(clean_leftovers, data_dir)
    if removed:
        log.warning("Illustrations : %s fichier(s) provisoire(s) retiré(s) (arrêt pendant un téléchargement)", removed)
    if not config.preload:
        return
    sleep = sleep or anyio.sleep
    await sleep(random.uniform(*START_DELAY))  # noqa: S311 (étalement, pas de sécurité)
    while True:
        try:
            outcome = await anyio.to_thread.run_sync(
                lambda: preload_step(db_path, data_dir, transport=transport, config=config, hosts=hosts))
        except Exception:  # noqa: BLE001 : la boucle survit à une erreur de base ou de code
            log.exception("Illustrations : préchargement en échec")
            outcome = "failed"
        if outcome in ("ok", "missing"):
            delay = float(config.preload_interval)
        elif outcome == "failed":
            delay = FAILED_DELAY
        else:
            delay = IDLE_DELAY
        await sleep(delay)
