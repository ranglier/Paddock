"""Relevé des skills que les événements d'une carte support peuvent donner en indice, dans le jeu de données public
« support-cards » de GameTora (docs/fr/referentiel.md, section « Skills d'événements »).

master.mdb ne relie pas ces skills à la carte ; GameTora est une source tierce, statut « guide », sans conditions
d'utilisation publiées et au format interne : le relevé reste très léger et un échec garde la table précédente.

Règles :
- deux adresses fixes en https sur gametora.com : le manifeste, puis le jeu de données si son empreinte a changé ;
  aucune redirection suivie ; garde-fou des adresses et transport borné des documents de référence (knowledge.fetch) ;
- une requête à la fois (verrou commun avec les documents de référence), aucune relance, Retry-After respecté ;
- une fois par semaine dans la boucle des documents de référence si le réglage event_skills_enabled est activé ; à la
  demande d'un administrateur sinon ;
- attente tenue en base : 24 h après tout essai ; une heure si GameTora n'a rien répondu (nom, pare-feu) ; un seul essai
  anticipé si le dernier a échoué sur le format et que READER_VERSION a augmenté depuis ;
- ne sont servis que les couples dont la carte et le skill sont au référentiel (master.mdb du serveur Global).
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from paddock.core import db
from paddock.knowledge import fetch
from paddock.knowledge.fetch import FetchError
from paddock.ref.queries import EVENT_SKILLS_TASK
from paddock.settings import store
from paddock.watch import alerts, http, versions
from paddock.watch.http import Response, Transport, TransportError, iso, parse_iso
from paddock.watch.settings import WatchSettings

log = logging.getLogger("paddock.ref")

HOST = "gametora.com"
HOSTS = frozenset({HOST})
MANIFEST_URL = f"https://{HOST}/data/manifests/umamusume.json"
DATASET = "support-cards"
DATASET_URL = f"https://{HOST}/data/umamusume/{DATASET}.{{digest}}.json"
SERVICE = "gametora"
SETTING = "event_skills_enabled"
ALERT_KIND = "event_skills_failed"
INTERVAL = timedelta(days=7)
# Règles de lecture (read_digest, read_pairs) : à augmenter à chaque changement, pour relire des données inchangées et
# permettre un essai anticipé après un échec de format.
READER_VERSION = 1
# Un relevé par 24 h au plus, même demandé à la main, même après un échec ; moins si rien n'a répondu.
SPACING = timedelta(hours=24)
NO_ANSWER_SPACING = timedelta(hours=1)
MAX_BYTES = 5 * 1024 * 1024
TIMEOUT = 30.0
# Empreinte reprise dans l'adresse : lettres, chiffres, tiret et souligné seulement.
DIGEST = re.compile(r"[A-Za-z0-9_-]{4,64}")
# Au-delà de cette part de cartes illisibles, le format a changé : rien n'est remplacé.
UNREADABLE_MAX = 0.1
# Sous cette part des couples du relevé précédent, un champ a sans doute été renommé : rien n'est remplacé.
SHRINK_MIN = 0.5
ID_MAX = 2 ** 53

Pairs = dict[tuple[int, int], str]


@dataclass
class Dataset:
    """Jeu de données lu : couples (carte, skill) avec le champ qui a servi, couples de la liste remplacée par
    event_skills_en, cartes illisibles."""

    pairs: Pairs = field(default_factory=dict)
    replaced: set[tuple[int, int]] = field(default_factory=set)
    unreadable: int = 0


class ReadError(FetchError):
    """Relevé en échec ; outcome : format, http, network ou database (ref_event_skill_attempt)."""

    def __init__(self, message: str, outcome: str = "format", retry_until: datetime | None = None) -> None:
        super().__init__(message, retry_until=retry_until)
        self.outcome = outcome


def gametora_transport(method: str, url: str, headers: dict[str, str], body: bytes | None,
                       timeout: float) -> Response:
    """Transport réel : celui des documents de référence (adresse publique, aucune redirection), borné à MAX_BYTES."""
    return fetch.bounded_transport(method, url, headers, body, timeout, max_bytes=MAX_BYTES)


# Transport par défaut (remplacé par les tests : aucun test n'appelle le réseau).
TRANSPORT: Transport = gametora_transport


# --- lecture ---

def _get_json(url: str, route: str, transport: Transport, now: datetime, calls: list[dict[str, Any]]) -> Any:
    """Un appel, sans relance ; ReadError (message court en français) si la réponse n'est pas du JSON lisible."""
    url = fetch.normalize_url(url, HOSTS)
    headers = {"User-Agent": http.user_agent(), "Accept": "application/json"}
    started = time.monotonic()
    response: Response | None = None
    error: str | None = None
    try:
        response = transport("GET", url, headers, None, TIMEOUT)
    except fetch.TooLarge:
        error = "too_large"
    except TransportError:
        error = "network"
    except Exception:  # noqa: BLE001 : un transport défaillant ne doit pas arrêter la boucle
        log.exception("Skills d'événements : transport en échec")
        error = "network"
    if response is not None and response.status != 200:
        error = f"http_{response.status}"
    calls.append({"route": route, "status": response.status if response else None, "error": error,
                  "duration_ms": int((time.monotonic() - started) * 1000)})
    if error == "too_large" or (response is not None and len(response.body) > MAX_BYTES):
        raise ReadError(f"fichier trop volumineux (plus de {MAX_BYTES // (1024 * 1024)} Mio)", "http")
    if response is None:
        answered = any(call["status"] is not None for call in calls)
        raise ReadError("GameTora injoignable (réseau, délai dépassé ou adresse refusée)",
                        "http" if answered else "network")
    if 300 <= response.status < 400:
        raise ReadError(f"redirection refusée (HTTP {response.status})", "http")
    if response.status in (429, 503):
        until = http.retry_after(response, now)
        raise ReadError(f"service saturé (HTTP {response.status})", "http", until)
    if response.status != 200:
        raise ReadError(f"réponse HTTP {response.status} inattendue", "http")
    try:
        return json.loads(response.body.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        raise ReadError("réponse illisible : JSON attendu") from None


def read_digest(manifest: Any) -> str:
    """Empreinte du jeu de données dans le manifeste (objet clé > empreinte)."""
    digest = manifest.get(DATASET) if isinstance(manifest, dict) else None
    if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
        raise ReadError(f"format inattendu : empreinte « {DATASET} » absente ou invalide dans le manifeste")
    return digest


def _identifier(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value < ID_MAX


def _skills(card: dict[str, Any], name: str) -> list[int] | None:
    """Liste d'un champ, vide s'il est absent ; None si elle n'est pas lisible."""
    skills = card.get(name)
    if skills is None:
        return []
    return skills if isinstance(skills, list) and all(_identifier(s) for s in skills) else None


def read_pairs(cards: Any) -> Dataset:
    """Contenu utile du jeu de données ; ReadError si le format a changé. event_skills_en, s'il n'est pas vide,
    remplace event_skills : hypothèse (liste du serveur Global) non vérifiée. Changer ces règles : augmenter
    READER_VERSION."""
    if not isinstance(cards, list) or not cards:
        raise ReadError("format inattendu : liste de cartes attendue")
    out = Dataset()
    for card in cards:
        card = card if isinstance(card, dict) else {}
        card_id = card.get("support_id")
        common, english = _skills(card, "event_skills"), _skills(card, "event_skills_en")
        if not _identifier(card_id) or common is None or english is None:
            out.unreadable += 1
            continue
        out.pairs.update({(card_id, s): "event_skills_en" if english else "event_skills" for s in english or common})
        if english:
            out.replaced.update((card_id, s) for s in common)
    if out.unreadable > len(cards) * UNREADABLE_MAX:
        raise ReadError(f"format inattendu : {out.unreadable} carte(s) illisible(s) sur {len(cards)}")
    if not out.pairs:
        raise ReadError("format inattendu : aucun skill d'événement lu")
    return out


# --- base ---

KNOWN = ("EXISTS (SELECT 1 FROM ref_support_cards c WHERE c.id = support_card_id AND c.retired_at IS NULL) "
         "AND EXISTS (SELECT 1 FROM ref_skills s WHERE s.id = skill_id AND s.retired_at IS NULL)")


def promote(conn: sqlite3.Connection) -> int:
    """Fait entrer les couples écartés dont la carte et le skill sont désormais au référentiel, et met à jour les
    comptes du dernier relevé. Aucun appel. Dans la transaction de l'appelant."""
    columns = "support_card_id, skill_id, source_field"
    moved = conn.execute(f"INSERT OR REPLACE INTO ref_support_card_event_skills ({columns}) SELECT {columns}"
                         f" FROM ref_support_card_event_skills_unknown WHERE {KNOWN}").rowcount
    conn.execute(f"DELETE FROM ref_support_card_event_skills_unknown WHERE {KNOWN}")
    conn.execute("UPDATE ref_event_skill_reads SET kept = (SELECT COUNT(*) FROM ref_support_card_event_skills),"
                 " discarded = unreadable + (SELECT COUNT(*) FROM ref_support_card_event_skills_unknown)"
                 " WHERE id = (SELECT MAX(id) FROM ref_event_skill_reads)")
    return moved


def _replace(conn: sqlite3.Connection, data: Dataset, digest: str, now: datetime) -> None:
    """Remplace les tables dans la transaction de l'appelant ; ReadError (à annuler) si trop peu de couples sont lus,
    ou si aucun n'est connu alors que le référentiel est chargé."""
    before = _last_read(conn)["pairs"] or 0
    if len(data.pairs) < before * SHRINK_MIN:
        raise ReadError(f"format inattendu : {len(data.pairs)} couple(s) lu(s), contre {before} au relevé précédent")
    for table in ("", "_unknown", "_replaced"):
        conn.execute(f"DELETE FROM ref_support_card_event_skills{table}")
    conn.executemany("INSERT INTO ref_support_card_event_skills_unknown (support_card_id, skill_id, source_field)"
                     " VALUES (?, ?, ?)", [(card, skill, name) for (card, skill), name in data.pairs.items()])
    conn.executemany("INSERT INTO ref_support_card_event_skills_replaced (support_card_id, skill_id) VALUES (?, ?)",
                     sorted(data.replaced))
    conn.execute("INSERT INTO ref_event_skill_reads (read_at, manifest_hash, reader_version, pairs, unreadable)"
                 " VALUES (?, ?, ?, ?, ?)", (iso(now), digest, READER_VERSION, len(data.pairs), data.unreadable))
    if not promote(conn) and conn.execute("SELECT 1 FROM ref_support_cards LIMIT 1").fetchone():
        raise ReadError("format inattendu : aucune carte ni aucun skill connu du référentiel")


def _last_read(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM ref_event_skill_reads ORDER BY id DESC LIMIT 1").fetchone()
    return dict(row) if row else dict.fromkeys(("read_at", "manifest_hash", "reader_version", "pairs", "kept",
                                                "discarded"))


def _set_attempt(conn: sqlite3.Connection, outcome: str) -> None:
    conn.execute("INSERT OR REPLACE INTO ref_event_skill_attempt (id, reader_version, outcome) VALUES (1, ?, ?)",
                 (READER_VERSION, outcome))


def state(conn: sqlite3.Connection) -> dict[str, Any]:
    """État du relevé pour l'administration : dates, empreinte, comptes, dernière erreur, échéance."""
    schedule = versions.schedule_state(conn, EVENT_SKILLS_TASK)
    read = _last_read(conn)
    return {**{k: read[k] for k in ("read_at", "manifest_hash", "kept", "discarded")},
            "checked_at": schedule["last_success_at"],
            **{k: schedule[k] for k in ("last_attempt_at", "next_due_at", "last_error", "retry_after_until")}}


# --- relevé ---

def check(db_path: Path, transport: Transport | None = None, now: datetime | None = None, *, manual: bool = False,
          notify_transport: Transport | None = None, watch_settings: WatchSettings | None = None) -> dict[str, Any]:
    """Un relevé s'il est permis. manual : à la demande d'un administrateur (réglage et échéance ignorés, mais ni
    Retry-After ni l'attente entre deux essais). Hors des transactions de l'appelant : l'appel réseau se fait sans
    verrou de la base. Renvoie {"status": ok | unchanged | error | deferred | not_due | disabled, "message", "kept",
    "discarded", "alert_id", "next_due_at"}."""
    now = now or datetime.now(timezone.utc)
    if not manual and not store.value(Path(db_path).parent, SETTING):
        return {"status": "disabled", "message": None, "kept": None, "discarded": None, "alert_id": None,
                "next_due_at": None}
    with fetch.CHECK_LOCK:
        conn = db.connect(db_path)
        try:
            return _check(conn, transport or TRANSPORT, now, manual, notify_transport, watch_settings)
        finally:
            conn.close()


def _wait(conn: sqlite3.Connection, schedule: dict[str, Any], now: datetime,
          manual: bool) -> tuple[str, str | None] | None:
    """(état, message) si le relevé doit attendre, None s'il est permis."""
    retry, last, due = (parse_iso(schedule[k]) for k in ("retry_after_until", "last_attempt_at", "next_due_at"))
    attempt = conn.execute("SELECT reader_version, outcome FROM ref_event_skill_attempt").fetchone()
    outcome = attempt["outcome"] if attempt else None
    message = None
    if retry and now < retry:
        message = f"GameTora a demandé d'attendre jusqu'au {iso(retry)}"
    elif outcome == "format" and attempt["reader_version"] < READER_VERSION:
        # Lecture corrigée depuis l'échec : un essai anticipé, un seul (il note la nouvelle version avant l'appel).
        return None
    elif last and outcome == "network" and now - last < NO_ANSWER_SPACING:
        message = f"GameTora n'a pas répondu au dernier essai : réessayer après {iso(last + NO_ANSWER_SPACING)}"
    elif last and outcome != "network" and now - last < SPACING:
        message = f"Un relevé par 24 h au plus : réessayer après {iso(last + SPACING)}"
    if manual:
        return ("deferred", message) if message else None
    return ("not_due", None) if message or (due and now < due) else None


def _save(conn: sqlite3.Connection, data: Dataset | None, digest: str, now: datetime) -> None:
    """Enregistre un relevé réussi (data None : données inchangées), en une transaction."""
    try:
        with http.atomic(conn):
            if data is not None:
                _replace(conn, data, digest, now)
            else:
                promote(conn)
            conn.execute("UPDATE watch_schedule SET last_success_at = ?, last_error = NULL,"
                         " retry_after_until = NULL WHERE task = ?", (iso(now), EVENT_SKILLS_TASK))
    except sqlite3.Error:
        log.exception("Skills d'événements : enregistrement en échec")
        raise ReadError("erreur de la base pendant l'enregistrement (voir le journal du serveur)",
                        "database") from None


def _check(conn: sqlite3.Connection, transport: Transport, now: datetime, manual: bool,
           notify_transport: Transport | None, watch_settings: WatchSettings | None) -> dict[str, Any]:
    with http.atomic(conn):
        schedule = versions.schedule_state(conn, EVENT_SKILLS_TASK)
        known = _last_read(conn)
        wait = _wait(conn, schedule, now, manual)
        if wait:
            return {"status": wait[0], "message": wait[1], "kept": known["kept"], "discarded": known["discarded"],
                    "alert_id": None, "next_due_at": schedule["next_due_at"]}
        next_due = now + INTERVAL
        # Essai et échéance suivante réservés avant l'appel : un arrêt brutal ne provoque pas de second appel.
        conn.execute("INSERT INTO watch_schedule (task, last_attempt_at, next_due_at) VALUES (?, ?, ?)"
                     " ON CONFLICT (task) DO UPDATE SET last_attempt_at = excluded.last_attempt_at,"
                     " next_due_at = excluded.next_due_at", (EVENT_SKILLS_TASK, iso(now), iso(next_due)))
        _set_attempt(conn, "started")

    calls: list[dict[str, Any]] = []
    data: Dataset | None = None
    error: ReadError | None = None
    alert_id = None
    try:
        digest = read_digest(_get_json(MANIFEST_URL, f"{HOST}/manifest", transport, now, calls))
        if (digest, READER_VERSION) != (known["manifest_hash"], known["reader_version"]):
            data = read_pairs(_get_json(DATASET_URL.format(digest=digest), f"{HOST}/{DATASET}", transport, now, calls))
        _save(conn, data, digest, now)
    except ReadError as exc:
        error = exc
    status = "error" if error else "ok" if data else "unchanged"
    with http.atomic(conn):
        for call in calls:
            http.log_call(conn, SERVICE, call["route"], call["status"], call["duration_ms"], now, call["error"])
        _set_attempt(conn, error.outcome if error else "ok")
        if error is not None:
            retry = error.retry_until
            next_due = max(next_due, retry) if retry else next_due
            conn.execute("UPDATE watch_schedule SET last_error = ?, retry_after_until = ?, next_due_at = ?"
                         " WHERE task = ?", (str(error), iso(retry) if retry else None, iso(next_due),
                                             EVENT_SKILLS_TASK))
            # Une alerte par série d'échecs, pas une par semaine.
            if schedule["last_error"] is None:
                alert_id = alerts.create_alert(conn, ALERT_KIND, {
                    "source": "GameTora", "error": str(error),
                    "message": f"Skills d'événements des cartes support : relevé de GameTora en échec ({error}). Les "
                               "données du relevé précédent, s'il y en a un, restent servies avec leur date.",
                }, now)
        known = _last_read(conn)
    if error is not None:
        log.warning("Skills d'événements : relevé en échec (%s), prochain essai à %s", error, iso(next_due))
    if alert_id is not None:
        fetch.notify_changes(conn, notify_transport, watch_settings)
    return {"status": status, "message": str(error) if error else None, "kept": known["kept"],
            "discarded": known["discarded"], "alert_id": alert_id, "next_due_at": iso(next_due)}
