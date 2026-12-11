"""Appels sortants : transport injectable, en-têtes de bon usage, Retry-After, journal des appels.

Un transport est une fonction (method, url, headers, body, timeout) -> Response, qui lève TransportError quand
aucune réponse HTTP n'est obtenue. Les tests fournissent un faux transport : aucun test n'appelle le réseau.
Aucun transport ne relance une requête : une erreur attend la prochaine échéance de l'appelant.
Aucun transport ne suit de redirection (revue de sécurité, A1) : urllib recopierait X-API-Key et Authorization vers
l'hôte de destination, même de https vers http. Une réponse 3xx est rendue telle quelle à l'appelant, qui la traite
comme un échec (tout statut hors 2xx).
"""

from __future__ import annotations

import sqlite3
import urllib.error
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from collections.abc import Callable, Iterator

from paddock import __version__

REPOSITORY_URL = "https://github.com/ranglier/paddock"
# Délai d'attente court : un service lent ne bloque ni la veille ni un outil du connecteur.
DEFAULT_TIMEOUT = 10.0
# Réponse lue au plus (octets) : la version tient en quelques dizaines d'octets, une page de recherche en quelques
# dizaines de kilo-octets.
MAX_BODY = 2 * 1024 * 1024
# Doit rester égal au seuil du déclencheur trg_outbound_calls_purge (migration 007).
OUTBOUND_LOG_MAX = 2000
# Retry-After au-delà : borné, pour qu'une valeur aberrante ne coupe pas la veille indéfiniment.
MAX_RETRY_AFTER = timedelta(days=7)


class TransportError(Exception):
    """Aucune réponse HTTP (réseau, délai dépassé, TLS…). Le message ne contient jamais d'en-tête."""


@dataclass
class Response:
    status: int
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""

    def header(self, name: str) -> str | None:
        wanted = name.lower()
        for key, value in self.headers.items():
            if key.lower() == wanted:
                return value
        return None


Transport = Callable[[str, str, dict[str, str], bytes | None, float], Response]


def user_agent() -> str:
    return f"Paddock/{__version__} (+{REPOSITORY_URL})"


class _RefuseRedirects(urllib.request.HTTPRedirectHandler):
    """Ne suit aucune redirection : la réponse 3xx remonte en HTTPError, rendue comme une réponse."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102
        return None


# Opener de tous les appels sortants (veille, notification, uma.moe) : redirections refusées.
_OPENER = urllib.request.build_opener(_RefuseRedirects())


def urllib_transport(method: str, url: str, headers: dict[str, str], body: bytes | None,
                     timeout: float) -> Response:
    """Transport réel (bibliothèque standard). Les statuts 3xx, 4xx et 5xx sont des réponses, pas des exceptions ;
    une redirection n'est jamais suivie."""
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with _OPENER.open(request, timeout=timeout) as reply:  # noqa: S310 (adresses en https fixes)
            return Response(reply.status, dict(reply.headers.items()), reply.read(MAX_BODY))
    except urllib.error.HTTPError as exc:
        with exc:
            return Response(exc.code, dict(exc.headers.items()) if exc.headers else {}, exc.read(MAX_BODY))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        # Le texte de l'exception d'origine n'est pas repris : il pourrait citer l'adresse appelée.
        raise TransportError(type(exc).__name__) from None


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def retry_after(response: Response, now: datetime) -> datetime | None:
    """Date avant laquelle ne pas réessayer d'après l'en-tête Retry-After (secondes ou date HTTP), ou None."""
    raw = (response.header("Retry-After") or "").strip()
    if not raw:
        return None
    if raw.isdigit():
        until = now + timedelta(seconds=int(raw))
    else:
        try:
            until = parsedate_to_datetime(raw)
        except (TypeError, ValueError):
            return None
        if until.tzinfo is None:
            until = until.replace(tzinfo=timezone.utc)
    return min(until, now + MAX_RETRY_AFTER)


def log_call(conn: sqlite3.Connection, service: str, route: str, status: int | None, duration_ms: int,
             now: datetime, error: str | None = None) -> None:
    """Note un appel sortant. route : chemin seul, sans paramètre ni secret."""
    conn.execute("INSERT INTO outbound_calls (called_at, service, route, status, duration_ms, error)"
                 " VALUES (?, ?, ?, ?, ?, ?)", (iso(now), service, route, status, int(duration_ms), error))


@contextmanager
def atomic(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Bloc atomique : dans la transaction de l'appelant s'il en a ouvert une, sinon dans une transaction
    courte (BEGIN IMMEDIATE) validée à la sortie."""
    if conn.in_transaction:
        yield conn
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
