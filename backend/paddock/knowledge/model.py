"""Notes de connaissance : vocabulaire, création, lecture, mise à jour et recherche plein texte.

Visibilité : un compte voit les notes communes (account_id NULL) et les siennes, jamais celles d'un autre compte.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any

from paddock.core import db
from paddock.core.vocab import STATUSES  # noqa: F401  (statut d'une note, vocabulaire commun)

LEVELS = {"source": "source", "fact": "fait", "rule": "règle"}
STATES = {"to_validate": "à valider", "validated": "validée", "to_fix": "à corriger", "stale": "périmée"}
AUTHORS = {"player": "joueur", "claude": "claude", "import": "import"}
OBJECT_TYPES = {
    "skill": "skill",
    "uma": "uma",
    "support_card": "carte support",
    "track": "piste",
    "cm": "Champions Meeting",
    "general": "général",
}
MAX_BODY = 20000
MAX_LINKS = 50
# Bornes des champs courts, mêmes à la création et en mise à jour (revue de sécurité, A7).
MAX_TITLE = 300
MAX_URL = 2000
MAX_DATE = 40
SHORT_FIELDS = {"title": MAX_TITLE, "source_label": MAX_TITLE, "source_url": MAX_URL, "source_date": MAX_DATE}

NOW_SQL = "strftime('%Y-%m-%dT%H:%M:%SZ', 'now')"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_date(value: str | None) -> datetime | None:
    """Date ISO 8601 (jour seul ou date et heure) en UTC, ou None si absente ou illisible."""
    if not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def age_days(value: str | None, now: datetime | None = None) -> int | None:
    moment = parse_date(value)
    if moment is None:
        return None
    return max(0, ((now or utc_now()) - moment).days)


# Portée d'une note : valeur interne stable (anglais) -> libellé français.
SCOPES = {"shared": "commune", "account": "compte"}


def visible_clause(alias: str = "n") -> str:
    """Condition SQL de visibilité (un paramètre : le compte)."""
    return f"({alias}.account_id IS NULL OR {alias}.account_id = ?)"


def normalize_links(links: Iterable[Any]) -> list[tuple[str, str]]:
    """Rattachements sous forme (type, clé) ou {"type", "key"} ; clés en texte, doublons retirés."""
    out: list[tuple[str, str]] = []
    for link in links or ():
        if isinstance(link, dict):
            object_type, key = link.get("type"), link.get("key")
        else:
            object_type, key = link
        if object_type not in OBJECT_TYPES:
            raise ValueError(f"Type d'objet inconnu : {object_type!r} (attendu : {', '.join(OBJECT_TYPES)})")
        key = str(key if key is not None else "").strip()
        if not key:
            raise ValueError(f"Rattachement {object_type} sans identifiant")
        if len(key) > 200:
            raise ValueError("Identifiant de rattachement trop long (200 caractères au plus)")
        if (object_type, key) not in out:
            out.append((object_type, key))
    if len(out) > MAX_LINKS:
        raise ValueError(f"Trop de rattachements ({MAX_LINKS} au plus)")
    return out


def _check(value: str, allowed: dict[str, str], what: str) -> None:
    if value not in allowed:
        raise ValueError(f"{what} inconnu : {value!r} (attendu : {', '.join(allowed)})")


def _short(name: str, value: Any) -> str | None:
    """Champ court : texte sans blancs autour, tronqué à sa borne ; None reste None (URL, date facultatives)."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{name} : texte attendu")
    return value.strip()[:SHORT_FIELDS[name]]


def _check_body(body: str) -> str:
    if body is not None and not isinstance(body, str):
        raise ValueError("Texte attendu")
    body = (body or "").strip()
    if not body:
        raise ValueError("Texte de la note vide")
    if len(body) > MAX_BODY:
        raise ValueError(f"Texte trop long ({MAX_BODY} caractères au plus)")
    return body


def create_note(conn: sqlite3.Connection, *, level: str, account_id: int | None, body: str, source_label: str,
                status: str, author: str, state: str = "validated", title: str = "",
                source_url: str | None = None, source_date: str | None = None, links: Iterable[Any] = (),
                source_note_id: int | None = None, extra: dict[str, Any] | None = None) -> int:
    """Crée une note et ses rattachements ; renvoie son identifiant. extra : colonnes des sections de source."""
    _check(level, LEVELS, "Niveau")
    _check(status, STATUSES, "Statut")
    _check(state, STATES, "État")
    _check(author, AUTHORS, "Auteur")
    pairs = normalize_links(links)
    data: dict[str, Any] = {
        "level": level, "account_id": account_id, "title": _short("title", title or ""), "body": _check_body(body),
        "source_label": _short("source_label", source_label or ""), "source_url": _short("source_url", source_url),
        "source_date": _short("source_date", source_date),
        "status": status, "state": state, "author": author, "source_note_id": source_note_id,
    }
    data.update(extra or {})
    note_id = db.insert(conn, "knowledge_notes", data)
    conn.execute("UPDATE knowledge_notes SET reviewed_at = created_at WHERE id = ?", (note_id,))
    set_links(conn, note_id, pairs)
    return note_id


def set_links(conn: sqlite3.Connection, note_id: int, links: Iterable[Any]) -> None:
    pairs = normalize_links(links)
    conn.execute("DELETE FROM knowledge_links WHERE note_id = ?", (note_id,))
    conn.executemany("INSERT INTO knowledge_links (note_id, object_type, object_key) VALUES (?, ?, ?)",
                     [(note_id, t, k) for t, k in pairs])


UPDATABLE = {"title", "body", "source_label", "source_url", "source_date", "status", "state"}


def update_note(conn: sqlite3.Connection, note_id: int, fields: dict[str, Any]) -> None:
    """Met à jour les champs autorisés (UPDATABLE) et, si « links » est donné, remplace les rattachements."""
    data = {k: v for k, v in fields.items() if k in UPDATABLE}
    unknown = set(fields) - UPDATABLE - {"links"}
    if unknown:
        raise ValueError(f"Champs non modifiables : {', '.join(sorted(unknown))}")
    if "status" in data:
        _check(data["status"], STATUSES, "Statut")
    if "state" in data:
        _check(data["state"], STATES, "État")
    if "body" in data:
        data["body"] = _check_body(data["body"])
    for name in SHORT_FIELDS.keys() & data.keys():
        data[name] = _short(name, data[name] if data[name] is not None or name in ("source_url", "source_date")
                            else "")
    db.update(conn, "knowledge_notes", note_id, data)
    if "links" in fields:
        set_links(conn, note_id, fields["links"])
    elif not data:
        conn.execute(f"UPDATE knowledge_notes SET updated_at = {NOW_SQL} WHERE id = ?", (note_id,))


def links_of(conn: sqlite3.Connection, note_ids: list[int]) -> dict[int, list[dict[str, str]]]:
    out: dict[int, list[dict[str, str]]] = {i: [] for i in note_ids}
    for start in range(0, len(note_ids), 500):
        chunk = note_ids[start:start + 500]
        marks = ", ".join("?" for _ in chunk)
        rows = conn.execute(f"SELECT note_id, object_type, object_key FROM knowledge_links WHERE note_id IN ({marks}) "
                            "ORDER BY object_type, object_key", chunk)
        for row in rows:
            out[row["note_id"]].append({"type": row["object_type"], "key": row["object_key"]})
    return out


def note_dict(row: sqlite3.Row, links: list[dict[str, str]] | None = None,
              now: datetime | None = None) -> dict[str, Any]:
    """Note sous forme de dict, avec libellés français et âge en jours (depuis la dernière revue)."""
    data = dict(row)
    data["section_path"] = json.loads(data["section_path"]) if data.get("section_path") else []
    data["level_label"] = LEVELS[data["level"]]
    data["status_label"] = STATUSES[data["status"]]
    data["state_label"] = STATES[data["state"]]
    data["author_label"] = AUTHORS[data["author"]]
    data["scope"] = "shared" if data["account_id"] is None else "account"
    data["scope_label"] = SCOPES[data["scope"]]
    data["age_days"] = age_days(data.get("reviewed_at") or data.get("created_at"), now)
    if links is not None:
        data["links"] = links
    for key in ("content_hash", "section_key", "position"):
        data.pop(key, None)
    return data


def get_note(conn: sqlite3.Connection, note_id: Any, account_id: int | None,
             now: datetime | None = None) -> dict[str, Any] | None:
    """Note visible par le compte, avec ses rattachements, ou None."""
    try:
        note_id = int(note_id)
    except (TypeError, ValueError):
        return None
    row = conn.execute(f"SELECT n.* FROM knowledge_notes n WHERE n.id = ? AND {visible_clause()}",
                       (note_id, account_id)).fetchone()
    if row is None:
        return None
    return note_dict(row, links_of(conn, [note_id])[note_id], now)


def fts_query(text: str) -> str | None:
    """« alpha run » -> "alpha"* "run"* : chaque mot (début de mot) doit apparaître. Repris de Maze."""
    words = re.findall(r"\w+", text or "")[:12]
    if not words or sum(len(w) for w in words) < 2:
        return None
    return " ".join(f'"{w}"*' for w in words)


def search_notes(conn: sqlite3.Connection, query: str, account_id: int | None,
                 levels: Iterable[str] = ("fact", "rule"), limit: int = 25,
                 extra_where: str = "", extra_params: Iterable[Any] = ()) -> list[dict[str, Any]]:
    """Recherche plein texte (FTS5, ordre bm25, sections périmées en dernier). Renvoie les lignes avec un extrait
    borné (snippet, environ 40 mots)."""
    match = fts_query(query)
    if match is None:
        return []
    levels = [lv for lv in levels if lv in LEVELS]
    marks = ", ".join("?" for _ in levels)
    rows = conn.execute(
        f"""SELECT n.*, snippet(knowledge_notes_fts, 2, '[', ']', '…', 40) AS snippet
              FROM knowledge_notes_fts f JOIN knowledge_notes n ON n.id = f.rowid
             WHERE knowledge_notes_fts MATCH ? AND n.level IN ({marks}) AND {visible_clause()} {extra_where}
             ORDER BY n.state = 'stale', bm25(knowledge_notes_fts, 5.0, 3.0, 1.0)
             LIMIT ?""",
        [match, *levels, account_id, *extra_params, limit]).fetchall()
    return [dict(r) for r in rows]


def flag_for_review(conn: sqlite3.Connection, note_ids: Iterable[int], reason: str) -> int:
    """Signale des notes « à revoir » (raison, date). Ne touche ni aux règles ni aux notes périmées. Renvoie le
    nombre de notes signalées."""
    ids = sorted(set(note_ids))
    count = 0
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        marks = ", ".join("?" for _ in chunk)
        cur = conn.execute(
            f"UPDATE knowledge_notes SET review_reason = ?, review_flagged_at = {NOW_SQL} "
            f"WHERE id IN ({marks}) AND level = 'fact' AND state <> 'stale'", [reason[:300], *chunk])
        count += cur.rowcount
    return count
