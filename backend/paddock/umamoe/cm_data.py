"""CM Data de uma.moe : méta mesurée d'un Champions Meeting (parts et taux de victoire par style et par uma × style),
lue à la demande par le client de l'instance (paddock.umamoe.client), validée et gardée dans umamoe_cm_data.

Ce qui est connu, par lecture du code public du site (dépôt umamoe-frontend, commit 6e3f8e3 du 18 décembre 2026) et
de la fixture de ses tests de bout en bout ; AUCUN appel réel n'a été fait :
- base https://uma.moe/api/simdata (cm-data.ts, CM_API) ; GET /manifest (loadCmManifest) et
  GET /snapshots/{snapshotId}/summary (loadCmSummary) ; routes absentes de openapi.yaml ;
- le site les lit sans clé, sans cookie (credentials: 'omit'), et accepte un corps gzip sans Content-Encoding (il
  teste les deux premiers octets) ; il rejette un résumé dont snapshotId diffère de celui demandé ;
- manifest : {schemaVersion, snapshots: [Snapshot]}, « les plus récents d'abord » (commentaire de loadCmManifest) ;
  Snapshot : snapshotId, cmId, label, raceInstanceId, meta (hakuraku-types.ts : SnapshotMeta) ;
- summary : {snapshotId, meta, cards: {card_id: {chara, name, outfit}}, styles: [RunnerRate & {style}],
  pairs: [Pair], archetypes: [TeamRate], saturation, fieldSaturation, rooms} ;
- styles d'analyse 1 à 6 : Front Runner, Pace Chaser, Late Surger, End Closer, Runaway, Debuffer (cm-data.ts,
  styleNames) ; pop = part du terrain simulé, winShare = part des victoires (CmOverview.svelte : « a style's win
  share exceeding its simulated field share means its win rate is above average ») ; individual = taux de victoire
  de l'uma, team = taux de victoire de l'équipe (victoires des coéquipières comprises), intervalles de Wilson à 95 %
  (*CI) ; taux neutres 11,1 % par uma et 33,3 % par équipe (CmIntroduction.svelte) ;
- dans la fixture (CM20), les parts pop des styles, des paires et des archétypes somment à 1 et les paires sont
  rangées par clé « carte:style » ; un résumé y pèse environ 260 Ko.

Ce qui est supposé : que le service réponde de la même façon à un client hors navigateur portant la clé ; que la
forme de la fixture soit encore celle servie ; que les snapshots publiés ne changent plus (« a published snapshot
never changes », commentaire de cm-data.ts) ; qu'aucune limite propre au service simdata ne soit plus stricte que
les plafonds de Paddock. Le mode diagnostic sert à vérifier la forme au premier appel réel.

Parseur tolérant : un champ absent ou hors forme donne null ; seule l'absence de la structure d'ensemble (liste des
snapshots, listes styles et pairs, snapshotId conforme) est une erreur, et rien n'est alors gardé. Aucun tri n'est
inventé : listes dans l'ordre de la source.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from paddock.core import db
from paddock.core.toolkit import STATUSES, ToolError
from paddock.settings import store
from paddock.umamoe import client as umamoe
from paddock.watch import http

MAX_BYTES = 4 * 1024 * 1024
FRESH_CURRENT = timedelta(hours=12)
FRESH_PAST = timedelta(days=30)
CACHE_SUMMARIES_MAX = 40
LIST_DEFAULT, LIST_MAX = 30, 100
UMAS_DEFAULT, UMAS_MAX = 50, 100
PAIRS_MAX = 3000
STYLES_MAX = 20
COMPOSITIONS_MAX = 100
CMS_MAX = 50
TEXT_MAX = 200
SHAPE_DEPTH = 5
SHAPE_KEYS = 60
SHARE_TOLERANCE = 0.02
SOURCE_STATUS = "guide"
SNAPSHOT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
CM_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")
FIELD_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,40}$")
STYLE_KEYS = {1: "front", 2: "pace", 3: "late", 4: "end", 5: "runaway", 6: "debuffer"}
ARGS = {"snapshot_id", "cm_id", "style", "card_id", "offset", "limit", "refresh", "diagnostic"}

WARNING = ("Données simulées par uma.moe (CM Data) : équipes relevées en Room Matches aux conditions du CM, puis "
           "simulées entre elles ; ce ne sont pas des résultats de CM réels. Sans ligue, chaque joueur pèse le même "
           "poids. Statut « guide ». Une clé jugée abusive peut recevoir des données leurres sans erreur : une "
           "réponse vide ou incohérente est signalée dans warnings.")
FIELD_NOTES = {
    "field_share": "part du terrain simulé (pop)",
    "win_share": "part des victoires (winShare) ; supérieure à field_share = taux au-dessus de la moyenne",
    "win_rate": "taux de victoire de l'uma (individual), neutre 11,1 % ; *_ci : intervalle de Wilson à 95 %",
    "team_win_rate": "taux de victoire de l'équipe, coéquipières comprises (team), neutre 33,3 %",
    "team_share": "part des équipes (teamPop)",
    "share_within_style": "part de ce style parmi les entrées de cette uma (stylePop, lu dans le code, non vérifié)",
    "owners, runners": "joueurs et entrées distincts relevés",
    "style": "style d'analyse de uma.moe : 1 front, 2 pace, 3 late, 4 end, 5 runaway, 6 debuffer",
}
NOT_CONFIGURED = ("CM Data non configurées : clé d'API uma.moe absente ou mal formée. Un administrateur la saisit "
                  "dans Paddock, Administration > Réglages (section uma.moe).")
DISABLED = ("Appels à uma.moe coupés par un administrateur : à régler dans Paddock, Administration > Réglages "
            "(section uma.moe).")
SHAPE_HINT = ("rien n'est gardé ; un administrateur peut relever la forme reçue avec cm_data et diagnostic: true")


def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float) -> http.Response:
    """Transport réel : celui des documents (aucune redirection suivie, adresse publique), borné à MAX_BYTES."""
    from paddock.knowledge import fetch
    return fetch.bounded_transport(method, url, headers, body, timeout, max_bytes=MAX_BYTES)


# Transport par défaut (remplacé par les tests : aucun test n'appelle le réseau).
TRANSPORT: http.Transport = _transport


class ShapeError(ValueError):
    """Structure d'ensemble absente : réponse inexploitable, rien n'en est gardé."""


# --- Lecture tolérante -----------------------------------------------------------------------------------------

class _Reader:
    """Compte les valeurs écartées (hors bornes) pour les signaler."""

    def __init__(self) -> None:
        self.out_of_range = 0

    @staticmethod
    def text(value: Any) -> str | None:
        return value if isinstance(value, str) and 0 < len(value) <= TEXT_MAX else None

    @staticmethod
    def count(value: Any) -> int | None:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return None
        return value

    @staticmethod
    def number(value: Any) -> float | None:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            return None
        return value

    def rate(self, value: Any) -> float | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            self.out_of_range += 1
            return None
        if not -1e-9 <= value <= 1 + 1e-9:
            self.out_of_range += 1
            return None
        return value

    def interval(self, value: Any) -> list[float] | None:
        if value is None:
            return None
        if not isinstance(value, list) or len(value) != 2:
            self.out_of_range += 1
            return None
        low, high = self.rate(value[0]), self.rate(value[1])
        return [low, high] if low is not None and high is not None else None

    def style(self, value: Any) -> int | None:
        return value if isinstance(value, int) and not isinstance(value, bool) and value in STYLE_KEYS else None


def parse_manifest(data: Any) -> dict[str, Any]:
    """{"snapshots": [...], "warnings": [...]} ; ShapeError sans liste de snapshots exploitable."""
    if not isinstance(data, dict) or not isinstance(data.get("snapshots"), list):
        raise ShapeError("liste snapshots attendue")
    read = _Reader()
    snapshots, dropped = [], 0
    for item in data["snapshots"]:
        ident = item.get("snapshotId") if isinstance(item, dict) else None
        if not isinstance(ident, str) or not SNAPSHOT_ID.match(ident):
            dropped += 1
            continue
        meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
        cm_id = item.get("cmId")
        snapshots.append({
            "snapshot_id": ident,
            "cm_id": cm_id if isinstance(cm_id, str) and CM_ID.match(cm_id) else None,
            "label": read.text(item.get("label")),
            "race_instance_id": read.count(item.get("raceInstanceId")),
            "course": read.text(meta.get("course")),
            "conditions": read.text(meta.get("conditions")),
            "window": read.text(meta.get("window")),
            "captured_through": read.text(meta.get("capturedThrough")),
            "course_surface": read.text(meta.get("courseSurface")),
            "course_distance": read.text(meta.get("courseDistance")),
            "evaluated_owners": read.count(meta.get("evaluatedOwners")),
            "evaluated_teams": read.count(meta.get("evaluatedTeams")),
            "population_races": read.count(meta.get("populationRaces")),
        })
    if data["snapshots"] and not snapshots:
        raise ShapeError("aucun snapshot avec un identifiant lisible")
    warnings = []
    if dropped:
        warnings.append(f"{dropped} snapshot(s) sans identifiant lisible écarté(s)")
    if not snapshots:
        warnings.append("liste des snapshots vide : aucun jeu de données publié, ou réponse leurre")
    return {"snapshots": snapshots, "warnings": warnings}


def _meta(read: _Reader, meta: Any) -> dict[str, Any]:
    meta = meta if isinstance(meta, dict) else {}
    texts = {"course": "course", "conditions": "conditions", "window": "window", "captured_through": "capturedThrough",
             "course_surface": "courseSurface", "course_distance": "courseDistance",
             "analysis_corpus": "analysisCorpus"}
    counts = {"population_owners": "populationOwners", "population_races": "populationRaces",
              "evaluated_owners": "evaluatedOwners", "evaluated_teams": "evaluatedTeams",
              "cumulative_simulations": "cumulativeSimulations", "debuffer_threshold": "debufferThreshold"}
    out: dict[str, Any] = {k: read.text(meta.get(v)) for k, v in texts.items()}
    out.update({k: read.count(meta.get(v)) for k, v in counts.items()})
    out["appearances_per_owner"] = read.number(meta.get("appearancesPerOwner"))
    return out


def _rates(read: _Reader, row: dict[str, Any]) -> dict[str, Any]:
    return {
        "field_share": read.rate(row.get("pop")),
        "win_share": read.rate(row.get("winShare")),
        "win_rate": read.rate(row.get("individual")),
        "win_rate_ci": read.interval(row.get("individualCI")),
        "team_win_rate": read.rate(row.get("team")),
        "team_win_rate_ci": read.interval(row.get("teamCI")),
        "team_share": read.rate(row.get("teamPop")),
        "owners": read.count(row.get("owners")),
        "runners": read.count(row.get("runners")),
    }


def _share_sum(rows: list[dict[str, Any]], field: str) -> float | None:
    values = [r[field] for r in rows if r[field] is not None]
    return sum(values) if values else None


def parse_summary(data: Any, snapshot_id: str) -> dict[str, Any]:
    """Résumé d'un snapshot : meta, styles, umas (paires uma × style), compositions, warnings ; ShapeError si la
    structure d'ensemble manque ou si le snapshot n'est pas celui demandé."""
    if not isinstance(data, dict):
        raise ShapeError("objet attendu")
    if data.get("snapshotId") != snapshot_id:
        raise ShapeError("snapshotId différent de celui demandé")
    if not isinstance(data.get("styles"), list) or not isinstance(data.get("pairs"), list):
        raise ShapeError("listes styles et pairs attendues")
    read = _Reader()
    warnings: list[str] = []
    cards = data.get("cards") if isinstance(data.get("cards"), dict) else {}
    styles = []
    for row in data["styles"][:STYLES_MAX]:
        if not isinstance(row, dict):
            continue
        style = read.style(row.get("style"))
        styles.append({"style": style, "style_key": STYLE_KEYS.get(style or 0),
                       "source_name": read.text(row.get("name")), **_rates(read, row)})
    umas, seen, duplicates = [], set(), 0
    for row in data["pairs"][:PAIRS_MAX]:
        if not isinstance(row, dict):
            continue
        card = read.count(row.get("card"))
        style = read.style(row.get("style"))
        known = cards.get(str(card)) if card is not None and isinstance(cards.get(str(card)), dict) else {}
        if (card, style) in seen:
            duplicates += 1
        seen.add((card, style))
        umas.append({
            "card_id": card, "chara_id": read.count(row.get("chara")),
            "name": read.text(row.get("name")) or read.text(known.get("name")),
            "outfit": read.text(row.get("outfit")) or read.text(known.get("outfit")),
            "style": style, "style_key": STYLE_KEYS.get(style or 0),
            **_rates(read, row), "share_within_style": read.rate(row.get("stylePop")),
        })
    compositions = []
    archetypes = data.get("archetypes") if isinstance(data.get("archetypes"), list) else []
    for row in archetypes[:COMPOSITIONS_MAX]:
        if isinstance(row, dict):
            compositions.append({"key": read.text(row.get("key")), "source_name": read.text(row.get("name")),
                                 "team_share": read.rate(row.get("teamPop")),
                                 "team_win_rate": read.rate(row.get("team")),
                                 "team_win_rate_ci": read.interval(row.get("teamCI")),
                                 "owners": read.count(row.get("owners"))})
    meta = _meta(read, data.get("meta"))
    if not styles or not umas:
        warnings.append("réponse vide (aucun style ou aucune uma) : snapshot non calculé, ou réponse leurre")
    if len(data["pairs"]) > PAIRS_MAX:
        warnings.append(f"plus de {PAIRS_MAX} paires uma × style : liste tronquée")
    if read.out_of_range:
        warnings.append(f"{read.out_of_range} taux hors de [0, 1] ou illisible(s), remplacé(s) par null")
    if duplicates:
        warnings.append(f"{duplicates} paire(s) uma × style en double")
    checks = [("styles", styles, "field_share"), ("styles", styles, "win_share")]
    if len(data["pairs"]) <= PAIRS_MAX:
        checks.append(("umas", umas, "field_share"))
    for label, rows, field in checks:
        total = _share_sum(rows, field)
        if total is not None and abs(total - 1) > SHARE_TOLERANCE:
            warnings.append(f"somme des {field} des {label} = {total:.3f} (1 attendu) : données incohérentes")
    owners = meta["evaluated_owners"]
    if owners is not None and any((u["owners"] or 0) > owners for u in umas):
        warnings.append("une uma compte plus de joueurs que l'échantillon (evaluated_owners) : incohérent")
    return {"meta": meta, "styles": styles, "umas": umas, "compositions": compositions, "warnings": warnings}


def describe_shape(value: Any, depth: int = 0) -> dict[str, Any]:
    """Forme d'une valeur JSON, sans les valeurs : types, nombre de clés, longueur des listes ; noms de champs
    gardés seulement s'ils ont l'allure d'un nom (sinon : clés-données, par exemple des identifiants)."""
    if isinstance(value, dict):
        out: dict[str, Any] = {"type": "object", "keys": len(value)}
        if depth >= SHAPE_DEPTH:
            return {**out, "truncated": True}
        names = list(value)
        if names and not all(FIELD_NAME.match(str(k)) for k in names):
            pattern = "numeric" if all(str(k).isdigit() for k in names) else "other"
            return {**out, "key_pattern": pattern, "item": describe_shape(value[names[0]], depth + 1)}
        out["fields"] = {k: describe_shape(value[k], depth + 1) for k in names[:SHAPE_KEYS]}
        if len(names) > SHAPE_KEYS:
            out["more_keys"] = len(names) - SHAPE_KEYS
        return out
    if isinstance(value, list):
        out = {"type": "array", "length": len(value)}
        if value and depth < SHAPE_DEPTH:
            out["item"] = describe_shape(value[0], depth + 1)
        return out
    if isinstance(value, bool):
        return {"type": "boolean"}
    if isinstance(value, (int, float)):
        return {"type": "number"}
    if isinstance(value, str):
        return {"type": "string"}
    return {"type": "null"}


# --- Cache -----------------------------------------------------------------------------------------------------

def _read(db_path: Path, dataset: str) -> dict[str, Any] | None:
    with db.transaction(db_path, write=False) as conn:
        row = conn.execute("SELECT * FROM umamoe_cm_data WHERE dataset = ?", (dataset,)).fetchone()
    if row is None:
        return None
    return {"payload": json.loads(row["payload_json"]), "warnings": json.loads(row["warnings_json"]),
            "route": row["route"], "fetched_at": row["fetched_at"], "expires_at": row["expires_at"]}


def _write(db_path: Path, dataset: str, route: str, payload: Any, warnings: list[str], fetched: datetime,
           expires: datetime) -> None:
    with db.transaction(db_path) as conn:
        conn.execute("INSERT OR REPLACE INTO umamoe_cm_data (dataset, route, payload_json, warnings_json, fetched_at, "
                     "expires_at) VALUES (?, ?, ?, ?, ?, ?)",
                     (dataset, route, json.dumps(payload, ensure_ascii=False), json.dumps(warnings, ensure_ascii=False),
                      http.iso(fetched), http.iso(expires)))
        conn.execute("DELETE FROM umamoe_cm_data WHERE dataset LIKE 'summary:%' AND dataset NOT IN (SELECT dataset "
                     "FROM umamoe_cm_data WHERE dataset LIKE 'summary:%' ORDER BY fetched_at DESC, dataset LIMIT ?)",
                     (CACHE_SUMMARIES_MAX,))


def cache_state(db_path: Path) -> dict[str, Any]:
    """Pour l'écran des réglages : jeux gardés, date de la dernière réponse gardée et du dernier appel."""
    with db.transaction(db_path, write=False) as conn:
        row = conn.execute("SELECT COUNT(*), SUM(dataset LIKE 'summary:%'), MAX(fetched_at) FROM umamoe_cm_data"
                           ).fetchone()
        call = conn.execute("SELECT MAX(called_at) FROM outbound_calls WHERE service = ? AND route LIKE ?",
                            (umamoe.SERVICE, umamoe.SIMDATA_ROUTE_PREFIX + "%")).fetchone()
    return {"datasets": row[0], "snapshots": row[1] or 0, "last_fetched_at": row[2], "last_call_at": call[0]}


# --- Consultation ----------------------------------------------------------------------------------------------

def _int_arg(args: dict[str, Any], name: str, low: int, high: int | None, default: int | None) -> int | None:
    value = args.get(name)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or value < low or (high is not None and value > high):
        bound = f"entre {low} et {high}" if high is not None else f"au moins {low}"
        raise ToolError(f"{name} : entier {bound} attendu")
    return value


def _validate(args: dict[str, Any]) -> dict[str, Any]:
    unknown = sorted(set(args) - ARGS)
    if unknown:
        raise ToolError(f"Argument inconnu : {', '.join(unknown)}")
    out: dict[str, Any] = {}
    for name, pattern in (("snapshot_id", SNAPSHOT_ID), ("cm_id", CM_ID)):
        value = args.get(name)
        if value is not None and (not isinstance(value, str) or not pattern.match(value)):
            raise ToolError(f"{name} : identifiant de la forme donnée par la liste attendu")
        out[name] = value
    for name in ("refresh", "diagnostic"):
        if not isinstance(args.get(name, False), bool):
            raise ToolError(f"{name} : booléen attendu")
        out[name] = args.get(name, False)
    if out["snapshot_id"] and out["cm_id"]:
        raise ToolError("snapshot_id ou cm_id, pas les deux")
    detail = bool(out["snapshot_id"] or out["cm_id"])
    out["style"] = _int_arg(args, "style", 1, 6, None)
    out["card_id"] = _int_arg(args, "card_id", 1, None, None)
    if not detail and (out["style"] is not None or out["card_id"] is not None):
        raise ToolError("style et card_id filtrent le détail d'un snapshot (snapshot_id ou cm_id)")
    if out["diagnostic"] and out["cm_id"]:
        raise ToolError("diagnostic : sans argument (manifest) ou avec snapshot_id (résumé)")
    out["offset"] = _int_arg(args, "offset", 0, None, 0)
    out["limit"] = _int_arg(args, "limit", 1, UMAS_MAX if detail else LIST_MAX, UMAS_DEFAULT if detail else
                            LIST_DEFAULT)
    return out


def _summary_route(snapshot_id: str) -> str:
    return umamoe.SIMDATA_SUMMARY_ROUTE.format(snapshot_id=quote(snapshot_id, safe=""))


def latest_by_cm(snapshots: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Snapshot le plus récent de chaque CM : date de capture (captured_through, sinon window) la plus grande, puis
    identifiant ; l'ordre de la source n'est pas pris pour acquis."""
    latest: dict[str, dict[str, Any]] = {}
    for snap in snapshots:
        cm_id = snap.get("cm_id")
        if not cm_id:
            continue
        key = (snap.get("captured_through") or snap.get("window") or "", snap["snapshot_id"])
        best = latest.get(cm_id)
        if best is None or key > (best.get("captured_through") or best.get("window") or "", best["snapshot_id"]):
            latest[cm_id] = snap
    return latest


class _Session:
    """Une consultation : réglages lus une fois, client créé au premier appel réel."""

    def __init__(self, db_path: Path, account_id: int, transport: http.Transport | None,
                 quota: umamoe.HourlyQuota | None, clock: Callable[[], datetime]) -> None:
        self.db_path = db_path
        self.account_id = account_id
        self.transport = transport or TRANSPORT
        self.quota = quota or umamoe.QUOTA
        self.clock = clock
        values = store.resolve(db_path.parent)
        if not values["umamoe_search_enabled"]["value"]:
            raise ToolError(DISABLED)
        self.key = store.read_secret(db_path.parent, "umamoe_api_key")
        if not self.key:
            raise ToolError(NOT_CONFIGURED)
        self.guard = umamoe.UsageGuard(db_path, values["umamoe_max_per_day"]["value"],
                                       values["umamoe_max_per_minute"]["value"])
        self._api: umamoe.UmamoeClient | None = None

    @property
    def api(self) -> umamoe.UmamoeClient:
        if self._api is None:
            try:
                self._api = umamoe.UmamoeClient(self.key, self.transport, self.quota, clock=self.clock,
                                                account_id=self.account_id, guard=self.guard)
            except ValueError:
                raise ToolError(NOT_CONFIGURED) from None
        return self._api

    def dataset(self, name: str, route: str, journal_route: str, parse: Callable[[Any], dict[str, Any]],
                ttl: Callable[[dict[str, Any]], timedelta], empty: Callable[[dict[str, Any]], bool],
                refresh: bool) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
        """(données normalisées, anomalies, état de la source) : cache s'il est valide, sinon un appel."""
        now = self.clock()
        cached = _read(self.db_path, name)
        source = {"route": journal_route, "url": umamoe.UmamoeClient.url(route, []), "from_cache": True,
                  "stale": False, "fetch_error": None}
        if cached and not refresh and now < (http.parse_iso(cached["expires_at"]) or now):
            return cached["payload"], cached["warnings"], {**source, "fetched_at": cached["fetched_at"],
                                                          "expires_at": cached["expires_at"]}
        try:
            data = self.api.simdata(route, journal_route, MAX_BYTES)
        except umamoe.UmamoeError as exc:
            if cached is None:
                raise ToolError(str(exc)) from None
            return cached["payload"], cached["warnings"], {**source, "fetched_at": cached["fetched_at"],
                                                          "expires_at": cached["expires_at"], "stale": True,
                                                          "fetch_error": str(exc)}
        try:
            parsed = parse(data)
        except ShapeError as exc:
            raise ToolError(f"Réponse de uma.moe de forme inattendue ({exc}) : {SHAPE_HINT}") from None
        warnings = parsed.pop("warnings")
        expires = now + ttl(parsed)
        if empty(parsed):
            warnings = [*warnings, "réponse vide non gardée : un nouvel appel la relira"]
        else:
            _write(self.db_path, name, journal_route, parsed, warnings, now, expires)
        return parsed, warnings, {**source, "from_cache": False, "fetched_at": http.iso(now),
                                  "expires_at": None if empty(parsed) else http.iso(expires)}

    def manifest(self, refresh: bool) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
        return self.dataset("manifest", umamoe.SIMDATA_MANIFEST_ROUTE, umamoe.SIMDATA_MANIFEST_ROUTE, parse_manifest,
                            lambda _: FRESH_CURRENT, lambda p: not p["snapshots"], refresh)

    def summary(self, snapshot_id: str, refresh: bool) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
        def ttl(_: dict[str, Any]) -> timedelta:
            known = _read(self.db_path, "manifest")
            snapshots = known["payload"]["snapshots"] if known else []
            snap = next((s for s in snapshots if s["snapshot_id"] == snapshot_id), None)
            if snap is None or not snap.get("cm_id"):
                return FRESH_CURRENT
            latest = latest_by_cm(snapshots).get(snap["cm_id"])
            return FRESH_CURRENT if latest is None or latest["snapshot_id"] == snapshot_id else FRESH_PAST

        return self.dataset(f"summary:{snapshot_id}", _summary_route(snapshot_id), umamoe.SIMDATA_SUMMARY_ROUTE,
                            lambda data: parse_summary(data, snapshot_id), ttl,
                            lambda p: not p["styles"] or not p["umas"], refresh)


def _source(state: dict[str, Any]) -> dict[str, Any]:
    return {"service": "uma.moe, CM Data (données communautaires, à citer)", "site": umamoe.BASE_URL, **state,
            "status": SOURCE_STATUS, "status_label": STATUSES[SOURCE_STATUS]}


def _list(session: _Session, args: dict[str, Any]) -> dict[str, Any]:
    payload, warnings, state = session.manifest(args["refresh"])
    snapshots = payload["snapshots"]
    latest = latest_by_cm(snapshots)
    cms: list[dict[str, Any]] = []
    for snap in snapshots:
        cm_id = snap["cm_id"]
        if cm_id and cm_id not in {c["cm_id"] for c in cms} and len(cms) < CMS_MAX:
            best = latest[cm_id]
            cms.append({"cm_id": cm_id, "course": best["course"], "latest_snapshot_id": best["snapshot_id"],
                        "latest_captured_through": best["captured_through"] or best["window"],
                        "snapshots": sum(1 for s in snapshots if s["cm_id"] == cm_id)})
    offset, limit = args["offset"], args["limit"]
    return {"source": _source(state), "warning": WARNING, "warnings": warnings, "total": len(snapshots),
            "offset": offset, "limit": limit, "items": snapshots[offset:offset + limit], "cms": cms,
            "note": "Ordre de la source. Détail d'un snapshot : cm_data avec snapshot_id, ou cm_id pour le plus "
                    "récent d'un CM."}


def _detail(session: _Session, args: dict[str, Any]) -> dict[str, Any]:
    snapshot_id = args["snapshot_id"]
    extra_warnings: list[str] = []
    cm_id = args["cm_id"]
    if cm_id:
        payload, extra_warnings, _ = session.manifest(False)
        latest = latest_by_cm(payload["snapshots"]).get(cm_id)
        if latest is None:
            raise ToolError(f"CM {cm_id} absent de la liste de uma.moe : cm_data sans argument donne la liste "
                            "(refresh: true pour la relire)")
        snapshot_id = latest["snapshot_id"]
    payload, warnings, state = session.summary(snapshot_id, args["refresh"])
    known = _read(session.db_path, "manifest")
    snap = next((s for s in (known["payload"]["snapshots"] if known else []) if s["snapshot_id"] == snapshot_id),
                None)
    umas = [u for u in payload["umas"] if (args["style"] is None or u["style"] == args["style"])
            and (args["card_id"] is None or u["card_id"] == args["card_id"])]
    offset, limit = args["offset"], args["limit"]
    return {
        "source": _source(state), "warning": WARNING, "warnings": [*extra_warnings, *warnings],
        "snapshot_id": snapshot_id, "cm_id": cm_id or (snap or {}).get("cm_id"),
        "meta": payload["meta"], "styles": payload["styles"],
        "umas": {"total": len(umas), "offset": offset, "limit": limit,
                 "filters": {"style": args["style"], "card_id": args["card_id"]},
                 "items": umas[offset:offset + limit]},
        "compositions": {"total": len(payload["compositions"]), "items": payload["compositions"][:50]},
        "fields": FIELD_NOTES,
        "note": "Ordre de la source (paires rangées par carte puis style dans les données observées) ; aucun tri "
                "ni score de Paddock. card_id : identifiant de carte du référentiel (get uma).",
    }


def _diagnostic(session: _Session, args: dict[str, Any]) -> dict[str, Any]:
    snapshot_id = args["snapshot_id"]
    route = _summary_route(snapshot_id) if snapshot_id else umamoe.SIMDATA_MANIFEST_ROUTE
    journal = umamoe.SIMDATA_SUMMARY_ROUTE if snapshot_id else umamoe.SIMDATA_MANIFEST_ROUTE
    requested = session.clock()
    try:
        response, error = session.api.probe(route, journal, MAX_BYTES)
    except umamoe.UmamoeError as exc:
        raise ToolError(str(exc)) from None
    diag: dict[str, Any] = {"status": None, "error": error, "content_type": None, "size_bytes": None,
                            "gzip": None, "json": False, "top_level_keys": None, "shape": None,
                            "retry_after": None}
    if response is not None:
        body = response.body
        diag.update(status=response.status, content_type=response.header("Content-Type"), size_bytes=len(body),
                    gzip=umamoe.is_gzip(body), retry_after=response.header("Retry-After"))
        if error not in ("too_large",) and len(body) <= MAX_BYTES:
            try:
                data = json.loads(umamoe._decode(body).decode("utf-8"))
            except Exception:  # noqa: BLE001 : seul le fait (JSON lisible ou non) est rendu
                data = None
            else:
                diag["json"] = True
                diag["shape"] = describe_shape(data)
                if isinstance(data, dict):
                    keys = [str(k) for k in data]
                    diag["top_level_keys"] = (keys[:SHAPE_KEYS] if all(FIELD_NAME.match(k) for k in keys)
                                              else f"{len(keys)} clés-données")
    return {"diagnostic": diag, "route": journal, "url": umamoe.UmamoeClient.url(route, []),
            "requested_at": http.iso(requested),
            "note": "Un seul appel, compté dans les plafonds ; rien n'est gardé ; aucune valeur reçue n'est rendue."}


def consult(db_path: Path, account_id: int, args: dict[str, Any], *, is_admin: bool = False,
            transport: http.Transport | None = None, quota: umamoe.HourlyQuota | None = None,
            clock: Callable[[], datetime] | None = None) -> dict[str, Any]:
    """Outil cm_data : liste (sans argument), détail (snapshot_id ou cm_id), diagnostic (administrateurs)."""
    args = _validate(dict(args or {}))
    if args["diagnostic"] and not is_admin:
        raise ToolError("diagnostic : réservé aux administrateurs")
    session = _Session(Path(db_path), account_id, transport, quota,
                       clock or (lambda: datetime.now(timezone.utc)))
    if args["diagnostic"]:
        return _diagnostic(session, args)
    if args["snapshot_id"] or args["cm_id"]:
        return _detail(session, args)
    return _list(session, args)
