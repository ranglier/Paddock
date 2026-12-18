"""Client des routes /api/v3/search, /api/v3/count et /api/v4/user/profile/{account_id} de uma.moe, d'après sa
définition d'API publique (openapi.yaml du dépôt du service), et des deux routes des CM Data
(/api/simdata/manifest, /api/simdata/snapshots/{snapshot_id}/summary), absentes de cette définition et lues dans
le code public du site (paddock.umamoe.cm_data). Aucune autre route n'est appelée.

Règles de bon usage d'un service communautaire tiers :
- clé du joueur dans l'en-tête X-API-Key, lue dans un fichier de secret ou l'environnement ; jamais journalisée,
  jamais renvoyée, jamais dans une URL ni dans un message d'erreur ;
- appels à la demande seulement, plafond codé en dur de MAX_CALLS_PER_HOUR par heure et par instance, dont
  MAX_CALLS_PER_ACCOUNT_PER_HOUR au plus pour un même compte (un compte n'épuise pas seul le plafond commun) ;
- plafonds réglés dans l'administration, par 24 h glissantes et par minute, comptés dans le journal des appels
  (outbound_calls, donc gardés au redémarrage) et bornés par HARD_MAX_PER_DAY et HARD_MAX_PER_MINUTE (UsageGuard) ;
- un seul appel à la fois pour toute l'instance (CALL_LOCK) : un second est refusé, pas mis en file ;
- aucune relance ; sur 429 ou 503, plus aucun appel avant Retry-After (une heure s'il manque), blocage gardé en
  base (watch_schedule, tâche « umamoe:api »).

Repères lus dans le code public de uma.moe (commit du 17 décembre 2026, non vérifiés par un appel) : une clé passe
en mode leurre, sans erreur, au-delà d'environ 10 000 recherches ou 40 000 requêtes par 24 h, 12 000 profils
distincts par 24 h, ou d'un pic de dix fois son usage habituel au-delà de 10 000 requêtes. Les plafonds de Paddock
restent deux ordres de grandeur en dessous.
"""

from __future__ import annotations

import json
import os
import zlib
import sqlite3
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from collections.abc import Callable, Mapping
from urllib.parse import urlencode

import logging

from paddock.knowledge.fetch import TooLarge
from paddock.watch import http
from paddock.watch.http import Response, Transport, TransportError, iso

BASE_URL = "https://uma.moe"
SERVICE = "uma.moe"
SEARCH_ROUTE = "/api/v3/search"
COUNT_ROUTE = "/api/v3/count"
# openapi.yaml, operationId getProfile : « Trainer account ID (9-12 digits) ». Route documentée ; les victoires du
# parent partagé (inheritance.main_win_saddles…) sont renvoyées d'après le code du service mais absentes du schéma.
PROFILE_ROUTE = "/api/v4/user/profile/{account_id}"
PROFILE_ID_DIGITS = (9, 12)
MAX_CALLS_PER_HOUR = 30
MAX_CALLS_PER_ACCOUNT_PER_HOUR = 10
DEFAULT_BLOCK = timedelta(hours=1)
KEY_MAX = 256
# Maxima codés en dur des plafonds réglables (l'écran de réglages ne peut pas les dépasser).
HARD_MAX_PER_DAY = 100
HARD_MAX_PER_MINUTE = 5
# Motifs LIKE des routes appelées avec la clé (/api/v3/..., /api/v4/..., /api/simdata/...), comptées dans les
# plafonds ; /api/ver, publique, n'en fait pas partie.
KEY_ROUTE_PREFIX = "/api/v_/"
SIMDATA_ROUTE_PREFIX = "/api/simdata/"
KEY_ROUTE_PATTERNS = (KEY_ROUTE_PREFIX + "%", SIMDATA_ROUTE_PREFIX + "%")
# CM Data (frontend de uma.moe, cm-data.ts : CM_API, loadCmManifest, loadCmSummary ; non documentées).
SIMDATA_MANIFEST_ROUTE = "/api/simdata/manifest"
SIMDATA_SUMMARY_ROUTE = "/api/simdata/snapshots/{snapshot_id}/summary"
# Corps compressé (gzip) : taille décompressée lue au plus.
GUNZIP_MAX = 16 * 1024 * 1024
# Un seul appel vers uma.moe à la fois pour toute l'instance (un serveur par dossier de données).
CALL_LOCK = threading.Lock()

# Paramètres de /api/v3/search (openapi.yaml, operationId search). Type : int, bool, str, int[], str[], ou tuple
# des valeurs permises (enum). Tableaux : forme par défaut d'OpenAPI pour une requête (clé répétée).
SEARCH_PARAMS: dict[str, Any] = {
    "page": "int", "limit": "int", "search_type": ("inheritance", "support_cards", "all"),
    "trainer_id": "str", "trainer_name": "str", "max_follower_num": "int",
    "main_parent_id": "int[]", "exclude_main_parent_id": "int[]", "parent_id": "int[]", "parent_left_id": "int[]",
    "parent_right_id": "int[]", "exclude_parent_id": "int[]", "parent_rank": "int", "parent_rarity": "int",
    "blue_sparks": "str[]", "pink_sparks": "str[]", "green_sparks": "str[]", "white_sparks": "str[]",
    "blue_sparks_9star": "bool", "pink_sparks_9star": "bool", "green_sparks_9star": "bool",
    "main_parent_blue_sparks": "str[]", "main_parent_pink_sparks": "str[]", "main_parent_green_sparks": "str[]",
    "main_parent_white_sparks": "str[]", "min_main_blue_factors": "int", "min_main_pink_factors": "int",
    "min_main_green_factors": "int", "main_white_factors": "str[]", "min_main_white_count": "int",
    "min_blue_stars_sum": "int", "max_blue_stars_sum": "int", "min_pink_stars_sum": "int",
    "max_pink_stars_sum": "int", "min_green_stars_sum": "int", "max_green_stars_sum": "int",
    "min_white_stars_sum": "int", "max_white_stars_sum": "int", "min_win_count": "int", "min_white_count": "int",
    "optional_white_sparks": "str[]", "optional_main_white_factors": "str[]", "support_card_id": "int",
    "min_limit_break": "int", "max_limit_break": "int", "min_experience": "int", "sort_by": "str",
    "sort_order": ("asc", "desc"), "player_chara_id": "int", "player_chara_id_2": "int",
    "desired_main_chara_id": "int",
}
SEARCH_LIMIT_MAX = 100   # openapi.yaml : limit, maximum 100
# /api/v3/count : la définition ne référence que ces trois paramètres de search (parameters/2 à 4).
COUNT_PARAMS = ("search_type", "trainer_id", "trainer_name")
LIST_MAX = 50
TEXT_MAX = 64


class UmamoeError(Exception):
    """Erreur présentable telle quelle : message fixe, jamais de clé ni de contenu de réponse.
    kind : refused (clé refusée), limited (uma.moe demande d'attendre), unreachable, cap (plafond de Paddock),
    busy (appel déjà en cours), error (autre)."""

    def __init__(self, message: str, kind: str = "error", status: int | None = None,
                 until: datetime | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.status = status
        self.until = until


def load_api_key(env: Mapping[str, str] | None = None) -> str | None:
    """Clé lue dans PADDOCK_UMAMOE_API_KEY_FILE (prioritaire) ou PADDOCK_UMAMOE_API_KEY ; None si absente."""
    env = os.environ if env is None else env
    path = env.get("PADDOCK_UMAMOE_API_KEY_FILE", "").strip()
    if path:
        try:
            key = Path(path).read_text(encoding="utf-8").strip()
        except OSError:
            return None
    else:
        key = env.get("PADDOCK_UMAMOE_API_KEY", "").strip()
    return key or None


def _valid_key(key: str) -> bool:
    return 0 < len(key) <= KEY_MAX and key.isascii() and key.isprintable() and not any(c.isspace() for c in key)


class HourlyQuota:
    """Plafond d'appels sur une heure glissante et blocage après un 429, communs à toute l'instance ; sous-plafond
    par compte (revue de sécurité, B5)."""

    def __init__(self, max_calls: int = MAX_CALLS_PER_HOUR,
                 max_per_account: int = MAX_CALLS_PER_ACCOUNT_PER_HOUR) -> None:
        self.max_calls = max_calls
        self.max_per_account = max_per_account
        self._lock = threading.Lock()
        self._calls: deque[tuple[datetime, int | None]] = deque()
        self.blocked_until: datetime | None = None

    def reset(self) -> None:
        with self._lock:
            self._calls.clear()
            self.blocked_until = None

    def _prune(self, now: datetime) -> None:
        while self._calls and self._calls[0][0] <= now - timedelta(hours=1):
            self._calls.popleft()

    def _used_by(self, account: int | None) -> int:
        return sum(1 for _, who in self._calls if who == account) if account is not None else 0

    def acquire(self, now: datetime, account: int | None = None) -> None:
        with self._lock:
            if self.blocked_until and now < self.blocked_until:
                raise UmamoeError(f"uma.moe a demandé de ralentir : recherche suspendue jusqu'à "
                                  f"{iso(self.blocked_until)}", "limited", until=self.blocked_until)
            self._prune(now)
            if len(self._calls) >= self.max_calls:
                free = self._calls[0][0] + timedelta(hours=1)
                raise UmamoeError(f"Plafond de {self.max_calls} requêtes par heure vers uma.moe atteint : "
                                  f"prochaine requête possible à {iso(free)}", "cap", until=free)
            if account is not None and self._used_by(account) >= self.max_per_account:
                free = next(at for at, who in self._calls if who == account) + timedelta(hours=1)
                raise UmamoeError(f"Plafond de {self.max_per_account} requêtes par heure vers uma.moe atteint pour "
                                  f"ce compte : prochaine requête possible à {iso(free)}", "cap", until=free)
            self._calls.append((now, account))

    def remaining(self, now: datetime, account: int | None = None) -> int:
        with self._lock:
            recent = [(at, who) for at, who in self._calls if at > now - timedelta(hours=1)]
            left = max(0, self.max_calls - len(recent))
            if account is not None:
                left = min(left, max(0, self.max_per_account - sum(1 for _, who in recent if who == account)))
            return left

    def block(self, until: datetime) -> None:
        with self._lock:
            if self.blocked_until is None or until > self.blocked_until:
                self.blocked_until = until


QUOTA = HourlyQuota()


class UsageGuard:
    """Plafonds réglés (24 h glissantes, minute), bornés par les maxima durs, et blocage après 429 ou 503, tenus en
    base : comptés dans outbound_calls (appels portant la clé, routes /api/v3/, /api/v4/ et /api/simdata/), état dans
    watch_schedule.
    Journalise lui-même chaque appel, à la date de son horloge."""

    TASK = "umamoe:api"

    def __init__(self, db_path: Path, per_day: int, per_minute: int) -> None:
        self.db_path = db_path
        self.per_day = min(HARD_MAX_PER_DAY, max(1, int(per_day)))
        self.per_minute = min(HARD_MAX_PER_MINUTE, max(1, int(per_minute)))

    def _count(self, conn: sqlite3.Connection, since: datetime) -> int:
        return conn.execute("SELECT COUNT(*) FROM outbound_calls WHERE service = ? AND (route LIKE ? OR route LIKE ?)"
                            " AND called_at > ?", (SERVICE, *KEY_ROUTE_PATTERNS, iso(since))).fetchone()[0]

    def state(self) -> dict[str, Any]:
        from paddock.core import db
        with db.transaction(self.db_path, write=False) as conn:
            row = conn.execute("SELECT * FROM watch_schedule WHERE task = ?", (self.TASK,)).fetchone()
        keys = ("last_attempt_at", "last_success_at", "last_error", "retry_after_until")
        return {k: (row[k] if row else None) for k in keys}

    def usage(self, now: datetime) -> dict[str, Any]:
        from paddock.core import db
        with db.transaction(self.db_path, write=False) as conn:
            day = self._count(conn, now - timedelta(hours=24))
            week = self._count(conn, now - timedelta(days=7))
            version = conn.execute("SELECT COUNT(*) FROM outbound_calls WHERE service = ? AND route = '/api/ver'"
                                   " AND called_at > ?", (SERVICE, iso(now - timedelta(days=7)))).fetchone()[0]
        return {"last_24h": day, "last_7d": week, "version_7d": version, "max_per_day": self.per_day,
                "max_per_minute": self.per_minute, "remaining_today": max(0, self.per_day - day)}

    def check(self, now: datetime) -> None:
        from paddock.core import db
        with db.transaction(self.db_path, write=False) as conn:
            row = conn.execute("SELECT retry_after_until FROM watch_schedule WHERE task = ?",
                               (self.TASK,)).fetchone()
            until = http.parse_iso(row[0]) if row else None
            if until and now < until:
                raise UmamoeError(f"uma.moe a demandé d'attendre : aucun appel avant {iso(until)}", "limited",
                                  until=until)
            if self._count(conn, now - timedelta(hours=24)) >= self.per_day:
                raise UmamoeError(f"Plafond de {self.per_day} appels vers uma.moe par 24 h atteint (réglage de "
                                  "l'administration) : réessayer plus tard", "cap")
            if self._count(conn, now - timedelta(minutes=1)) >= self.per_minute:
                raise UmamoeError(f"Plafond de {self.per_minute} appel(s) vers uma.moe par minute atteint : "
                                  "réessayer dans une minute", "cap")

    def after_call(self, now: datetime, route: str, status: int | None, duration_ms: int, error: str | None,
                   until: datetime | None) -> None:
        from paddock.core import db
        try:
            with db.transaction(self.db_path) as conn:
                http.log_call(conn, SERVICE, route, status, duration_ms, now, error)
                conn.execute("INSERT INTO watch_schedule (task, last_attempt_at) VALUES (?, ?)"
                             " ON CONFLICT (task) DO UPDATE SET last_attempt_at = excluded.last_attempt_at",
                             (self.TASK, iso(now)))
                if error is None:
                    conn.execute("UPDATE watch_schedule SET last_success_at = ?, last_error = NULL WHERE task = ?",
                                 (iso(now), self.TASK))
                else:
                    conn.execute("UPDATE watch_schedule SET last_error = ? WHERE task = ?", (error, self.TASK))
                if until is not None:
                    conn.execute("UPDATE watch_schedule SET retry_after_until = ? WHERE task = ?",
                                 (iso(until), self.TASK))
        except sqlite3.Error:
            logging.getLogger("paddock.umamoe").warning("Journal des appels sortants indisponible")


def _encode(params: Mapping[str, Any], allowed: Mapping[str, Any]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for name, value in params.items():
        if value is None:
            continue
        kind = allowed.get(name)
        if kind is None:
            raise UmamoeError(f"Paramètre non documenté par uma.moe : {name}")
        try:
            if isinstance(kind, tuple):
                if value not in kind:
                    raise ValueError
                pairs.append((name, value))
            elif kind == "bool":
                if not isinstance(value, bool):
                    raise ValueError
                pairs.append((name, "true" if value else "false"))
            elif kind == "int":
                if isinstance(value, bool):
                    raise ValueError
                pairs.append((name, str(int(value))))
            elif kind == "str":
                text = str(value)
                if not text or len(text) > TEXT_MAX:
                    raise ValueError
                pairs.append((name, text))
            else:
                values = value if isinstance(value, (list, tuple)) else [value]
                if len(values) > LIST_MAX:
                    raise ValueError
                for item in values:
                    if kind == "int[]":
                        if isinstance(item, bool):
                            raise ValueError
                        pairs.append((name, str(int(item))))
                    else:
                        text = str(item)
                        if not text or len(text) > TEXT_MAX:
                            raise ValueError
                        pairs.append((name, text))
        except (TypeError, ValueError):
            raise UmamoeError(f"Valeur invalide pour {name}") from None
    for name, value in pairs:
        if name == "limit" and not 1 <= int(value) <= SEARCH_LIMIT_MAX:
            raise UmamoeError(f"limit doit être compris entre 1 et {SEARCH_LIMIT_MAX}")
        if name == "page" and int(value) < 0:
            raise UmamoeError("page doit être positif ou nul")
    return pairs


class _Oversized(ValueError):
    """Corps compressé dont la taille décompressée dépasse GUNZIP_MAX."""


def _decode(body: bytes) -> bytes:
    """Corps tel quel, ou décompressé s'il commence par la signature gzip (le site sert parfois des fichiers .gz
    sans en-tête Content-Encoding : cm-data.ts teste les deux premiers octets)."""
    if body[:2] != b"\x1f\x8b":
        return body
    inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
    data = inflater.decompress(body, GUNZIP_MAX + 1)
    if len(data) > GUNZIP_MAX or inflater.unconsumed_tail:
        raise _Oversized("trop gros")
    return data


def is_gzip(body: bytes) -> bool:
    return body[:2] == b"\x1f\x8b"


@dataclass
class _Exchange:
    response: Response | None
    data: Any
    error: str | None
    until: datetime | None


Journal = Callable[[str, str, int | None, int, str | None], None]


class UmamoeClient:
    """journal(service, route, status, duration_ms, error) : appelé après chaque requête, route sans paramètre
    (sans objet quand un UsageGuard est fourni : il journalise lui-même)."""

    def __init__(self, api_key: str, transport: Transport, quota: HourlyQuota | None = None,
                 journal: Journal | None = None, clock: Callable[[], datetime] | None = None,
                 account_id: int | None = None, guard: UsageGuard | None = None) -> None:
        if not _valid_key(api_key):
            raise ValueError("Clé uma.moe mal formée")
        self.__key = api_key
        self._transport = transport
        self._quota = quota or QUOTA
        self._journal = journal
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._account = account_id
        self._guard = guard

    def __repr__(self) -> str:
        return "UmamoeClient(clé masquée)"

    @staticmethod
    def url(route: str, pairs: list[tuple[str, str]]) -> str:
        return f"{BASE_URL}{route}" + (f"?{urlencode(pairs)}" if pairs else "")

    def _get(self, route: str, pairs: list[tuple[str, str]], journal_route: str | None = None,
             max_bytes: int | None = None) -> Any:
        """journal_route : route notée au journal (gabarit sans paramètre de chemin), route par défaut.
        max_bytes : taille de réponse acceptée au plus (au-delà : erreur, réponse ignorée)."""
        exchange = self._locked(route, pairs, journal_route or route, max_bytes)
        return self._result(exchange)

    def _locked(self, route: str, pairs: list[tuple[str, str]], journal_route: str,
                max_bytes: int | None) -> _Exchange:
        if not CALL_LOCK.acquire(blocking=False):
            raise UmamoeError("Une requête vers uma.moe est déjà en cours : réessayer dans quelques secondes",
                              "busy")
        try:
            return self._exchange(route, pairs, journal_route, max_bytes)
        finally:
            CALL_LOCK.release()

    def _exchange(self, route: str, pairs: list[tuple[str, str]], journal_route: str,
                  max_bytes: int | None) -> _Exchange:
        """Un appel : plafonds contrôlés avant, journal et blocage (429, 503) après ; jamais de relance."""
        now = self._clock()
        if self._guard:
            self._guard.check(now)
        self._quota.acquire(now, self._account)
        headers = {"User-Agent": http.user_agent(), "Accept": "application/json", "X-API-Key": self.__key}
        started = time.monotonic()
        response: Response | None = None
        error: str | None = None
        until: datetime | None = None
        try:
            response = self._transport("GET", self.url(route, pairs), headers, None, http.DEFAULT_TIMEOUT)
        except TooLarge:
            error = "too_large"
        except TransportError:
            error = "network"
        except Exception:  # noqa: BLE001 : le détail d'un transport défaillant pourrait citer la requête
            error = "transport"
        duration = int((time.monotonic() - started) * 1000)
        data: Any = None
        if response is not None:
            if response.status == 200:
                if max_bytes is not None and len(response.body) > max_bytes:
                    error = "too_large"
                else:
                    try:
                        data = json.loads(_decode(response.body).decode("utf-8"))
                    except _Oversized:
                        error = "too_large"
                    except (UnicodeDecodeError, ValueError, zlib.error):
                        error = "invalid_response"
            else:
                error = f"http_{response.status}"
                if response.status in (429, 503):
                    until = http.retry_after(response, now) or now + DEFAULT_BLOCK
                    self._quota.block(until)
        status = response.status if response else None
        if self._guard:
            self._guard.after_call(now, journal_route, status, duration, error, until)
        elif self._journal:
            self._journal(SERVICE, journal_route, status, duration, error)
        return _Exchange(response, data, error, until)

    @staticmethod
    def _result(exchange: _Exchange) -> Any:
        response, error, until = exchange.response, exchange.error, exchange.until
        if error is None:
            return exchange.data
        if error == "too_large":
            raise UmamoeError("Réponse de uma.moe trop volumineuse : ignorée", "error",
                              response.status if response else None)
        if response is None:
            raise UmamoeError("uma.moe injoignable (réseau, nom ou délai dépassé) : réessayer plus tard",
                              "unreachable")
        if until is not None:
            what = "a demandé de ralentir" if response.status == 429 else "est indisponible (503)"
            raise UmamoeError(f"uma.moe {what} : attendre jusqu'au {iso(until)} avant tout nouvel appel", "limited",
                              response.status, until)
        if response.status in (401, 403):
            raise UmamoeError(f"uma.moe a refusé la clé ({response.status}) : la vérifier dans Administration > "
                              "Réglages (ou dans la configuration du serveur si elle y est fixée)", "refused",
                              response.status)
        if error == "invalid_response":
            raise UmamoeError("Réponse illisible de uma.moe", "error", response.status)
        raise UmamoeError(f"uma.moe a répondu avec le statut {response.status}", "error", response.status)

    def test_key(self) -> dict[str, Any]:
        """Essai de la clé : UN appel documenté et peu coûteux (/api/v3/search, un seul résultat). Renvoie
        {"outcome": ok | refused | limited | unreachable | cap | busy | error, "message", "status", "until"},
        jamais la clé. Une clé passée en mode leurre par uma.moe répond normalement : l'essai ne le voit pas."""
        try:
            self.search({"search_type": "inheritance", "limit": 1})
        except UmamoeError as exc:
            return {"outcome": exc.kind, "message": str(exc), "status": exc.status,
                    "until": iso(exc.until) if exc.until else None}
        return {"outcome": "ok", "message": "Clé acceptée par uma.moe (réponse lisible reçue).", "status": 200,
                "until": None}

    def search(self, params: Mapping[str, Any]) -> dict[str, Any]:
        """Réponse SearchResponse (items, total, page, limit, total_pages), telle que renvoyée."""
        data = self._get(SEARCH_ROUTE, _encode(params, SEARCH_PARAMS))
        if not isinstance(data, dict) or not isinstance(data.get("items", []), list):
            raise UmamoeError("Réponse illisible de uma.moe", "error", 200)
        return data

    def count(self, params: Mapping[str, Any]) -> int:
        data = self._get(COUNT_ROUTE, _encode(params, {k: SEARCH_PARAMS[k] for k in COUNT_PARAMS}))
        if not isinstance(data, dict) or not isinstance(data.get("count"), int):
            raise UmamoeError("Réponse illisible de uma.moe")
        return data["count"]

    def profile(self, account_id: str) -> dict[str, Any]:
        """Profil public d'un joueur (ProfileResponse), tel que renvoyé. account_id : 9 à 12 chiffres."""
        text = str(account_id).strip()
        low, high = PROFILE_ID_DIGITS
        if not (text.isascii() and text.isdigit() and low <= len(text) <= high):
            raise UmamoeError(f"Identifiant de joueur invalide : {low} à {high} chiffres attendus")
        data = self._get(PROFILE_ROUTE.format(account_id=text), [], journal_route=PROFILE_ROUTE)
        if not isinstance(data, dict):
            raise UmamoeError("Réponse illisible de uma.moe", "error", 200)
        return data

    def simdata(self, route: str, journal_route: str, max_bytes: int) -> Any:
        """Réponse JSON d'une route des CM Data (route sous SIMDATA_ROUTE_PREFIX), telle que renvoyée ; la forme est
        validée par l'appelant (paddock.umamoe.cm_data)."""
        if not route.startswith(SIMDATA_ROUTE_PREFIX) or not journal_route.startswith(SIMDATA_ROUTE_PREFIX):
            raise UmamoeError("Route des CM Data inattendue")
        return self._get(route, [], journal_route=journal_route, max_bytes=max_bytes)

    def probe(self, route: str, journal_route: str, max_bytes: int) -> tuple[Response | None, str | None]:
        """Un appel de diagnostic d'une route des CM Data : (réponse brute ou None, erreur notée au journal ou None).
        Mêmes plafonds, même journal, même blocage sur 429 ou 503 ; aucune erreur HTTP n'est levée."""
        if not route.startswith(SIMDATA_ROUTE_PREFIX) or not journal_route.startswith(SIMDATA_ROUTE_PREFIX):
            raise UmamoeError("Route des CM Data inattendue")
        exchange = self._locked(route, [], journal_route, max_bytes)
        return exchange.response, exchange.error
