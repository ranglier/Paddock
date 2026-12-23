"""Parent partagé d'un prêteur relevé sur uma.moe : lecture validée du profil public, gardée par compte.

Route : GET /api/v4/user/profile/{account_id} (documentée, openapi.yaml, operationId getProfile). Le schéma
Inheritance documenté donne la carte du parent partagé (main_parent_id) et celles de ses deux parents
(parent_left_id, parent_right_id) ; les victoires des trois (main_win_saddles, left_win_saddles, right_win_saddles)
sont sérialisées par le service d'après son code (modèle Inheritance, commit cca2aad du 17 décembre 2026) mais ne
figurent pas dans le schéma : champs non documentés, susceptibles de changer. Correspondance déduite du code du
site : left = position 10, right = position 20 de la lignée du parent partagé ; identifiants = card_id.

Relevé tiré d'une recherche (keep_search_records) : chaque résultat de /api/v3/search porte le même schéma
Inheritance (cartes du parent et de ses deux parents, victoires non documentées) ; il est gardé dans la même table,
par compte, avec route = /api/v3/search et la date de la recherche, et sert ensuite sans appel (fiche de run, calc
affinity). Il ne remplace pas un relevé conforme du même parent qui connaît plus de victoires.

Sobriété : un appel par prêteur et par compte au plus ; la réponse (conforme ou non) est gardée ; nouvel appel
seulement sur demande explicite (refresh). Plafonds et garde-fous : ceux du client (paddock.umamoe.client).
Une liste de victoires vide ou absente est traitée comme inconnue : le service la renvoie vide quand sa base de
secours répond (code de la recherche) ou pour un enregistrement ancien.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from paddock.core import db
from paddock.core.vocab import STATUSES
from paddock.settings import store
from paddock.umamoe import client as umamoe
from paddock.watch import http

log = logging.getLogger("paddock.umamoe")

TRANSPORT: http.Transport = http.urllib_transport
SOURCE_LABEL = "uma.moe, profil public du prêteur (données communautaires, à citer)"
SEARCH_LABEL = "uma.moe, résultat de la recherche de parents (données communautaires, à citer)"
LENDER_MAX_DIGITS = 20
STATUS = "guide"
FRESH_FOR = timedelta(days=7)
RETRY_AFTER_FAILURE = timedelta(days=1)
UNDOCUMENTED = ("Victoires lues dans des champs non documentés (inheritance.main_win_saddles, left_win_saddles, "
                "right_win_saddles) de la route documentée GET /api/v4/user/profile/{account_id} : peuvent "
                "changer sans préavis.")
CARD_MAX = 10_000_000
SADDLE_MAX = 1_000_000
WINS_MAX = 200
NAME_MAX = 40
RANK_MAX = 1_000_000
WIN_KEYS = {"main": "main_win_saddles", "left": "left_win_saddles", "right": "right_win_saddles"}
# Statuts gardés comme « inexploitable » : réponse reçue et définitive pour ce prêteur. Les autres (429, 5xx, 401,
# 403, réseau) ne sont pas gardés : ils tiennent au service ou à la clé, pas au prêteur.
KEPT_FAILURES = (200, 404)


class ShapeError(ValueError):
    """Réponse de forme inattendue : rien n'en est retenu."""


def _int(value: Any, name: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value < maximum:
        raise ShapeError(f"{name} : entier attendu")
    return value


def _wins(inheritance: dict[str, Any], key: str) -> list[int] | None:
    raw = inheritance.get(key)
    if raw is None:
        return None
    if not isinstance(raw, list) or len(raw) > WINS_MAX:
        raise ShapeError(f"{key} : liste attendue")
    values = [_int(v, key, 1, SADDLE_MAX) for v in raw]
    return list(dict.fromkeys(values)) or None


def _name(value: Any) -> str | None:
    """Pseudonyme affichable (caractères de contrôle retirés, NAME_MAX au plus) ; None si absent ou hors forme."""
    if not isinstance(value, str):
        return None
    text = "".join(ch for ch in value if ch.isprintable()).strip()
    return text[:NAME_MAX] or None


def _rank(value: Any) -> int | None:
    """Score du parent partagé ; None si absent ou hors forme : il n'entre dans aucun calcul."""
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value < RANK_MAX:
        return None
    return value


def parse_inheritance(inheritance: Any, account: str | None = None) -> dict[str, Any]:
    """Parent partagé d'un enregistrement Inheritance (profil ou recherche) : cartes et victoires (None si
    inconnues). Lève ShapeError à la moindre valeur hors forme."""
    if not isinstance(inheritance, dict):
        raise ShapeError("inheritance : objet attendu")
    if account is not None and "account_id" in inheritance and str(inheritance["account_id"]) != account:
        raise ShapeError("inheritance.account_id : autre joueur que celui demandé")
    card = _int(inheritance.get("main_parent_id"), "main_parent_id", 1, CARD_MAX)
    left = _int(inheritance.get("parent_left_id", 0), "parent_left_id", 0, CARD_MAX)
    right = _int(inheritance.get("parent_right_id", 0), "parent_right_id", 0, CARD_MAX)
    return {"card_id": card, "left_card_id": left or None, "right_card_id": right or None,
            "wins": {name: _wins(inheritance, key) for name, key in WIN_KEYS.items()},
            "parent_rank": _rank(inheritance.get("parent_rank"))}


def parse_profile(data: Any, lender: str) -> dict[str, Any] | None:
    """Parent partagé d'une réponse ProfileResponse ; None si le profil n'en montre aucun (absent ou masqué)."""
    if not isinstance(data, dict) or not isinstance(data.get("trainer"), dict):
        raise ShapeError("trainer : objet attendu")
    if str(data["trainer"].get("account_id")) != lender:
        raise ShapeError("trainer.account_id : autre joueur que celui demandé")
    if data.get("inheritance") is None:
        return None
    return {**parse_inheritance(data["inheritance"], lender), "trainer_name": _name(data["trainer"].get("name"))}


def _settings(db_path: Path) -> tuple[dict[str, Any], str | None]:
    """Réglages de l'instance et clé uma.moe (Administration > Réglages, ou configuration du serveur qui prime)."""
    data_dir = Path(db_path).parent
    return store.resolve(data_dir), store.read_secret(data_dir, "umamoe_api_key")


def remote_enabled(db_path: Path) -> bool:
    """Relevé sur uma.moe utilisable : recherche uma.moe activée dans les réglages et clé présente."""
    values, key = _settings(db_path)
    return bool(values["umamoe_search_enabled"]["value"]) and bool(key)


def _record(row: sqlite3.Row) -> dict[str, Any]:
    return {"lender_id": row["lender_id"], "outcome": row["outcome"], "card_id": row["card_id"],
            "left_card_id": row["left_card_id"], "right_card_id": row["right_card_id"],
            "wins": json.loads(row["wins_json"] or "{}"), "message": row["message"], "route": row["route"],
            "http_status": row["http_status"], "fetched_at": row["fetched_at"],
            "trainer_name": row["trainer_name"], "parent_rank": row["parent_rank"]}


def read_cached(conn: sqlite3.Connection, account_id: int, lender: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM umamoe_lender_parents WHERE account_id = ? AND lender_id = ?",
                       (account_id, lender)).fetchone()
    return _record(row) if row is not None else None


def source_label(record: dict[str, Any]) -> str:
    """Libellé de la source d'un relevé : profil public, ou résultat d'une recherche de parents."""
    return SEARCH_LABEL if record.get("route") == umamoe.SEARCH_ROUTE else SOURCE_LABEL


def identity(record: dict[str, Any] | None, card_id: int | None = None) -> dict[str, Any] | None:
    """Nom du prêteur et score de son parent partagé, tirés d'un relevé gardé, avec source, statut et date.
    None sans relevé conforme, sans l'une ni l'autre valeur, ou si le prêteur partage une autre carte que card_id
    (le score serait celui d'un autre parent)."""
    if record is None or record["outcome"] != "ok":
        return None
    if card_id is not None and record["card_id"] != card_id:
        return None
    if record.get("trainer_name") is None and record.get("parent_rank") is None:
        return None
    return {"name": record.get("trainer_name"), "parent_rank": record.get("parent_rank"), "source": "umamoe",
            "source_label": source_label(record), "status": STATUS, "status_label": STATUSES[STATUS],
            "date": record["fetched_at"]}


def is_stale(record: dict[str, Any], now: datetime | None = None) -> bool:
    fetched = http.parse_iso(record.get("fetched_at"))
    return fetched is None or (now or datetime.now(timezone.utc)) - fetched > FRESH_FOR


def retry_allowed(record: dict[str, Any], now: datetime | None = None) -> bool:
    """Un relevé inexploitable bloque un nouvel appel automatique pendant RETRY_AFTER_FAILURE ; un relevé conforme
    ne déclenche jamais de nouvel appel automatique."""
    if record["outcome"] == "ok":
        return False
    fetched = http.parse_iso(record.get("fetched_at"))
    return fetched is None or (now or datetime.now(timezone.utc)) - fetched > RETRY_AFTER_FAILURE


def _store(db_path: Path, account_id: int, record: dict[str, Any]) -> None:
    with db.transaction(db_path) as conn:
        _write(conn, account_id, record)


def _write(conn: sqlite3.Connection, account_id: int, record: dict[str, Any]) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO umamoe_lender_parents (account_id, lender_id, outcome, card_id, left_card_id, "
        "right_card_id, wins_json, message, route, http_status, fetched_at, trainer_name, parent_rank) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (account_id, record["lender_id"], record["outcome"], record["card_id"], record["left_card_id"],
         record["right_card_id"], json.dumps(record["wins"]), record["message"], record["route"],
         record["http_status"], record["fetched_at"], record.get("trainer_name"), record.get("parent_rank")))


def fetch(db_path: Path, account_id: int, lender: str, *, transport: http.Transport | None = None,
          quota: umamoe.HourlyQuota | None = None, clock: Callable[[], datetime] | None = None) -> dict[str, Any]:
    """Un appel au profil du prêteur, réponse validée et gardée. Lève UmamoeError sans rien garder si l'appel n'a
    pas lieu (clé absente, plafond) ou si l'échec ne tient pas au prêteur (réseau, 429, 5xx, clé refusée)."""
    values, key = _settings(db_path)
    if not values["umamoe_search_enabled"]["value"]:
        raise umamoe.UmamoeError("Recherche uma.moe coupée (Administration > Réglages)")
    if not key:
        raise umamoe.UmamoeError("Recherche uma.moe non configurée (clé absente : Administration > Réglages)")
    now = (clock or (lambda: datetime.now(timezone.utc)))()
    # Mêmes plafonds que parent_search (par 24 h et par minute, comptés en base) : le garde journalise l'appel.
    guard = umamoe.UsageGuard(Path(db_path), values["umamoe_max_per_day"]["value"],
                              values["umamoe_max_per_minute"]["value"])
    try:
        api = umamoe.UmamoeClient(key, transport or TRANSPORT, quota or umamoe.QUOTA, clock=clock,
                                  account_id=account_id, guard=guard)
    except ValueError:
        raise umamoe.UmamoeError("Clé API uma.moe mal formée dans la configuration du serveur") from None
    record: dict[str, Any] = {"lender_id": lender, "outcome": "unavailable", "card_id": None, "left_card_id": None,
                              "right_card_id": None, "wins": {}, "message": "", "route": umamoe.PROFILE_ROUTE,
                              "http_status": 200, "fetched_at": http.iso(now)}
    try:
        data = api.profile(lender)
    except umamoe.UmamoeError as exc:
        if exc.status not in KEPT_FAILURES:
            raise
        record.update(http_status=exc.status, message="profil introuvable sur uma.moe" if exc.status == 404
                      else "réponse illisible")
    else:
        try:
            parsed = parse_profile(data, lender)
        except ShapeError as exc:
            record["message"] = f"réponse de forme inattendue ({exc}) : ignorée"
        else:
            if parsed is None:
                record["message"] = "aucun parent partagé visible sur le profil (absent ou masqué)"
            else:
                record.update(parsed, outcome="ok")
    _store(db_path, account_id, record)
    return record


def _known_wins(wins: dict[str, Any] | None) -> int:
    return sum(1 for value in (wins or {}).values() if value is not None)


def _search_record(item: Any, fetched_at: str) -> dict[str, Any] | None:
    """Relevé d'un résultat de recherche, ou None si le résultat est hors forme (rien n'en est gardé)."""
    if not isinstance(item, dict):
        return None
    lender = str(item.get("account_id") or "").strip()
    if not (lender.isascii() and lender.isdigit() and len(lender) <= LENDER_MAX_DIGITS):
        return None
    try:
        parsed = parse_inheritance(item.get("inheritance"), lender)
    except ShapeError:
        return None
    return {"lender_id": lender, "outcome": "ok", **parsed, "trainer_name": _name(item.get("trainer_name")),
            "message": "", "route": umamoe.SEARCH_ROUTE, "http_status": 200, "fetched_at": fetched_at}


def keep_search_records(db_path: Path, account_id: int, items: list[Any], fetched_at: str) -> int:
    """Garde, pour ce compte, le relevé de lignée de chaque prêteur d'une recherche ; renvoie le nombre gardé.
    Un relevé conforme existant du même parent (mêmes trois cartes) qui connaît plus de victoires est conservé."""
    kept = 0
    with db.transaction(db_path) as conn:
        for item in items:
            record = _search_record(item, fetched_at)
            if record is None:
                continue
            current = read_cached(conn, account_id, record["lender_id"])
            same = current is not None and current["outcome"] == "ok" and all(
                current[k] == record[k] for k in ("card_id", "left_card_id", "right_card_id"))
            if same and _known_wins(current["wins"]) > _known_wins(record["wins"]):
                continue
            _write(conn, account_id, record)
            kept += 1
    return kept
