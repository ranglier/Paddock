"""Hygiène de la base de connaissance (cadrage, section 4.3).

Une note ancienne n'est ni supprimée ni cachée : elle descend dans les résultats et son âge est indiqué.

Péremption (une note « due » entre dans la file de revue) :
- règle du joueur : jamais ;
- fait « vérifié en jeu » : quand les tables du référentiel qui concernent un objet rattaché ont changé
  (flag_after_reference_change, appelée par l'import du référentiel) ;
- fait « document », « guide » ou « heuristique » : quand un objet rattaché a changé (même fonction), quand la
  section de source dont il est tiré a changé (réimport du document), ou après six mois sans revue ;
- méta (fait rattaché à un CM) : à la fin du CM (date fournie par le chargeur set_cm_end_loader) ou après deux
  mois sans revue.
S'y ajoutent les notes proposées par Claude (« à valider ») et celles marquées « à corriger ».

Tri : état, puis statut, puis échéance, puis âge. Le statut prime donc sur l'âge.

La file de revue et la revue ne portent que sur les notes du compte ; les notes communes à l'instance (import)
ne se revoient pas depuis un compte.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any

from paddock.core.vocab import STATUSES
from paddock.knowledge import model

DOCUMENT_MAX_DAYS = 182
META_MAX_DAYS = 61
STATE_RANK = {"validated": 0, "to_validate": 1, "to_fix": 2, "stale": 3}
STATUS_RANK = {status: rank for rank, status in enumerate(STATUSES)}
VERDICTS = {"still_true": "toujours vrai", "to_fix": "à corriger", "stale": "périmée"}

CmEndLoader = Callable[[sqlite3.Connection, list[str]], dict[str, str]]
_cm_end_loader: CmEndLoader | None = None


def set_cm_end_loader(fn: CmEndLoader | None) -> None:
    """Branche la lecture des dates de fin des CM : fn(conn, clés de CM) -> {clé: date ISO de fin}. Les clés sont
    celles des rattachements de type « cm ». Sans chargeur, seule la règle des deux mois s'applique."""
    global _cm_end_loader
    _cm_end_loader = fn


def cm_end_loader() -> CmEndLoader | None:
    return _cm_end_loader


def _cm_ends(conn: sqlite3.Connection, notes: Iterable[dict[str, Any]]) -> dict[str, str]:
    keys = sorted({link["key"] for note in notes for link in note.get("links", []) if link["type"] == "cm"})
    if not keys or _cm_end_loader is None:
        return {}
    return _cm_end_loader(conn, keys) or {}


def due_reasons(note: dict[str, Any], now: datetime, cm_ends: dict[str, str] | None = None) -> list[str]:
    """Raisons pour lesquelles une note est à revoir (liste vide : rien à faire)."""
    state = note["state"]
    if state == "stale" or note["level"] == "source":
        return []
    reasons: list[str] = []
    if state == "to_validate":
        reasons.append("proposée par Claude, à valider")
    elif state == "to_fix":
        reasons.append("marquée à corriger")
    if note["level"] == "rule":
        return reasons
    if note.get("review_reason"):
        reasons.append(note["review_reason"])
    age = model.age_days(note.get("reviewed_at") or note.get("created_at"), now) or 0
    if note["status"] != "verified_in_game" and age > DOCUMENT_MAX_DAYS:
        reasons.append(f"plus de six mois sans revue ({age} jours)")
    cms = [link["key"] for link in note.get("links", []) if link["type"] == "cm"]
    if cms:
        if age > META_MAX_DAYS:
            reasons.append(f"méta de plus de deux mois ({age} jours)")
        for key in cms:
            end = model.parse_date((cm_ends or {}).get(key))
            if end is not None and end < now:
                reasons.append(f"CM {key} terminé le {end.date().isoformat()}")
    return reasons


def _decorate(notes: list[dict[str, Any]], now: datetime, cm_ends: dict[str, str]) -> None:
    for note in notes:
        note["age_days"] = model.age_days(note.get("reviewed_at") or note.get("created_at"), now)
        note["due_reasons"] = due_reasons(note, now, cm_ends)
        note["due"] = bool(note["due_reasons"])


def sort_key(note: dict[str, Any]) -> tuple:
    return (STATE_RANK.get(note["state"], 9), STATUS_RANK.get(note["status"], 9), note.get("due", False),
            note.get("age_days") or 0, note["id"])


def order_notes(conn: sqlite3.Connection, notes: list[dict[str, Any]],
                now: datetime | None = None) -> list[dict[str, Any]]:
    """Ajoute âge, échéance et raisons à chaque note (avec ses rattachements) et les trie selon l'hygiène."""
    now = now or model.utc_now()
    _decorate(notes, now, _cm_ends(conn, notes))
    return sorted(notes, key=sort_key)


def flag_after_reference_change(conn: sqlite3.Connection, changed: dict[str, Iterable[Any]]) -> int:
    """Signale « à revoir » les faits rattachés aux objets modifiés par un import du référentiel.
    changed : type d'objet (skill, uma, support_card, track, cm) -> identifiants modifiés. Les règles du joueur
    ne sont jamais touchées. Renvoie le nombre de faits signalés."""
    total = 0
    for object_type, keys in changed.items():
        if object_type not in model.OBJECT_TYPES:
            raise ValueError(f"Type d'objet inconnu : {object_type!r}")
        keys = sorted({str(k) for k in keys})
        for start in range(0, len(keys), 500):
            chunk = keys[start:start + 500]
            marks = ", ".join("?" for _ in chunk)
            rows = conn.execute(
                f"SELECT DISTINCT l.note_id, l.object_key FROM knowledge_links l "
                f"JOIN knowledge_notes n ON n.id = l.note_id "
                f"WHERE l.object_type = ? AND l.object_key IN ({marks}) AND n.level = 'fact' AND n.state <> 'stale'",
                [object_type, *chunk]).fetchall()
            by_note: dict[int, list[str]] = {}
            for row in rows:
                by_note.setdefault(row["note_id"], []).append(row["object_key"])
            for note_id, objects in by_note.items():
                label = model.OBJECT_TYPES[object_type]
                reason = f"{label} {', '.join(objects[:5])} modifié(e) par l'import du référentiel"
                total += model.flag_for_review(conn, [note_id], reason)
    return total


def _context_keys(context: dict[str, Any] | None) -> set[tuple[str, str]]:
    if not context:
        return set()
    keys = set(model.normalize_links(context.get("objects") or []))
    if context.get("cm") is not None:
        keys.add(("cm", str(context["cm"])))
    return keys


def _account_notes(conn: sqlite3.Connection, account_id: int) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM knowledge_notes WHERE account_id = ? AND level IN ('fact', 'rule') "
                        "AND state <> 'stale'", (account_id,)).fetchall()
    links = model.links_of(conn, [r["id"] for r in rows])
    return [model.note_dict(r, links[r["id"]]) for r in rows]


def review_queue(conn: sqlite3.Connection, account_id: int, context: dict[str, Any] | None = None,
                 now: datetime | None = None, limit: int | None = None) -> list[dict[str, Any]]:
    """Notes du compte à revoir. D'abord celles liées au contexte ({"cm": clé, "objects": [{type, key}]}), puis
    les autres ; dans chaque groupe, les plus anciennes d'abord."""
    now = now or model.utc_now()
    notes = _account_notes(conn, account_id)
    _decorate(notes, now, _cm_ends(conn, notes))
    wanted = _context_keys(context)
    due = [n for n in notes if n["due"]]
    for note in due:
        note["in_context"] = bool(wanted & {(l["type"], l["key"]) for l in note["links"]})
    due.sort(key=lambda n: (not n["in_context"], -(n["age_days"] or 0), n["id"]))
    return due[:limit] if limit else due


def count_due(conn: sqlite3.Connection, account_id: int, now: datetime | None = None) -> int:
    """Nombre de notes à revoir (compteur de l'accueil, outil overview)."""
    return len(review_queue(conn, account_id, now=now))


def review_note(conn: sqlite3.Connection, account_id: int, note_id: Any, verdict: str,
                now: datetime | None = None) -> dict[str, Any]:
    """Revue en un geste. still_true : date de revue mise à jour, signalement effacé, note validée ; to_fix :
    note « à corriger » ; stale : note « périmée » (elle reste consultable, en bas des résultats)."""
    if verdict not in VERDICTS:
        raise ValueError(f"Verdict inconnu : {verdict!r} (attendu : {', '.join(VERDICTS)})")
    try:
        note_id = int(note_id)
    except (TypeError, ValueError):
        raise LookupError("Note introuvable") from None
    row = conn.execute("SELECT id FROM knowledge_notes WHERE id = ? AND account_id = ? AND level <> 'source'",
                       (note_id, account_id)).fetchone()
    if row is None:
        raise LookupError("Note introuvable ou commune à l'instance (non révisable depuis un compte)")
    state = {"still_true": "validated", "to_fix": "to_fix", "stale": "stale"}[verdict]
    stamp = model.iso(now or model.utc_now())
    conn.execute("UPDATE knowledge_notes SET state = ?, reviewed_at = ?, review_reason = NULL, "
                 "review_flagged_at = NULL WHERE id = ?", (state, stamp, note_id))
    note = model.get_note(conn, note_id, account_id, now)
    assert note is not None
    return note
