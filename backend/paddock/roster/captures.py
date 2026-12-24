"""Vétéranes saisies depuis une capture d'écran, en attendant le prochain export umadump (docs/fr/roster.md).

Une vétérane provisoire est une ligne de roster_veterans du compte, source = 'capture', d'identifiant négatif
(-roster_veteran_captures.id) : jamais un identifiant du jeu, toujours positif. Elle se lit, se filtre, s'annote et se
rattache à une run comme un vétéran ; les champs qu'une capture ne montre pas (lignée, facteurs, deck, victoires,
fans, rang, style retenu, rareté, éveil, niveau des skills, scénario s'il n'est pas donné) sont lus « inconnus ».

Au prochain import du fichier des vétérans, rapprochement par signature exacte (carte, score, cinq stats, dix
aptitudes, ensemble des skills) :
- une seule vétérane importée de même signature : elle remplace la provisoire et hérite de son annotation et de ses
  rattachements (sans rien écraser de ce que la vraie a déjà) ; la provisoire disparaît ;
- aucune : la provisoire reste, état « unmatched » (non retrouvée dans l'export de cette date) ;
- plusieurs (ou une vraie visée par deux provisoires) : état « ambiguous », aucune fusion.
Jamais de fusion sur une ressemblance approximative : le joueur confirme à la main (confirm) ou supprime.

Le module touche aussi des tables des domaines prep et races (prep_run_veterans, prep_runs.parents_json,
race_runners) pour transmettre les rattachements et les places en course lors d'une fusion, par du SQL simple : pas
d'import de ces domaines (pas de dépendance circulaire).
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from paddock.core.toolkit import Conflict, NotFound, ToolError
from paddock.roster.parser import APTITUDE_KEYS, Veteran

SOURCE = "capture"
MAX_CAPTURES = 50
STATS = ("speed", "stamina", "power", "guts", "wiz")
STAT_MAX = 3000
SCORE_MAX = 1_000_000
SKILLS_MAX = 80
SKILL_LEVEL_MAX = 10
CANDIDATES_MAX = 5
STATES = ("pending", "unmatched", "ambiguous")
LETTERS = ("G", "F", "E", "D", "C", "B", "A", "S")
APTITUDE_ALIASES = {"sprint": "short", "medium": "middle"}
# Ce qu'une capture ne montre pas : affiché « inconnu », jamais « absent ».
UNKNOWN_FIELDS = ("ancestors", "factors", "win_saddles", "deck", "fans", "wins", "rank", "running_style",
                  "chara_grade", "rarity", "talent_level", "locked", "skill_levels")
NOW = "strftime('%Y-%m-%dT%H:%M:%SZ', 'now')"
FIELDS = ("card_id", "rank_score", "stats", "aptitudes", "skills", "scenario_id", "captured_at")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


# --- Signature ---------------------------------------------------------------------------------------------------

Signature = tuple[Any, ...]


def signature(card_id: int, rank_score: int, stats: dict[str, int], aptitudes: dict[str, int],
              skill_ids: set[int] | list[int]) -> Signature:
    """Carte, score, cinq stats, dix aptitudes (valeurs 1 à 8) et ensemble des skills (niveaux ignorés)."""
    return (card_id, rank_score, *(stats[k] for k in STATS), *(aptitudes[k] for k in APTITUDE_KEYS),
            tuple(sorted(set(skill_ids))))


def parsed_signature(vet: Veteran) -> Signature:
    stats = {"speed": vet.speed, "stamina": vet.stamina, "power": vet.power, "guts": vet.guts, "wiz": vet.wiz}
    return signature(vet.card_id, vet.rank_score, stats, vet.aptitudes, {s.skill_id for s in vet.skills})


def _row_parts(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    skills = {r[0] for r in conn.execute("SELECT skill_id FROM roster_veteran_skills WHERE account_id = ? "
                                         "AND trained_chara_id = ?", (row["account_id"], row["trained_chara_id"]))}
    return {"card_id": row["card_id"], "rank_score": row["rank_score"], "stats": {k: row[k] for k in STATS},
            "aptitudes": {k: row[f"apt_{k}"] for k in APTITUDE_KEYS}, "skills": skills}


def row_signature(conn: sqlite3.Connection, row: sqlite3.Row) -> Signature:
    p = _row_parts(conn, row)
    return signature(p["card_id"], p["rank_score"], p["stats"], p["aptitudes"], p["skills"])


def differences(capture: dict[str, Any], veteran: dict[str, Any]) -> dict[str, Any]:
    """Écarts champ par champ entre une saisie et une vétérane importée (parts de _row_parts). gap = vétérane -
    saisie. differing_fields : nombre de champs différents (score, chaque stat, chaque aptitude, chaque skill)."""
    out: dict[str, Any] = {}
    count = 0
    if capture["rank_score"] != veteran["rank_score"]:
        out["rank_score"] = {"capture": capture["rank_score"], "veteran": veteran["rank_score"],
                             "gap": veteran["rank_score"] - capture["rank_score"]}
        count += 1
    stats = {k: {"capture": capture["stats"][k], "veteran": veteran["stats"][k],
                 "gap": veteran["stats"][k] - capture["stats"][k]}
             for k in STATS if capture["stats"][k] != veteran["stats"][k]}
    if stats:
        out["stats"] = stats
        count += len(stats)
    apts = {k: {"capture": LETTERS[capture["aptitudes"][k] - 1], "veteran": LETTERS[veteran["aptitudes"][k] - 1]}
            for k in APTITUDE_KEYS if capture["aptitudes"][k] != veteran["aptitudes"][k]}
    if apts:
        out["aptitudes"] = apts
        count += len(apts)
    only_capture = sorted(capture["skills"] - veteran["skills"])
    only_veteran = sorted(veteran["skills"] - capture["skills"])
    if only_capture or only_veteran:
        out["skills"] = {"only_in_capture": only_capture, "only_in_veteran": only_veteran}
        count += len(only_capture) + len(only_veteran)
    return {"differences": out, "differing_fields": count}


# --- Validation --------------------------------------------------------------------------------------------------

def _int(value: Any, label: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        if isinstance(value, str) and value.strip().isdigit():
            value = int(value)
        else:
            raise ToolError(f"{label} : entier attendu")
    if not low <= value <= high:
        raise ToolError(f"{label} : entier de {low} à {high} attendu")
    return value


def _ident(value: Any, label: str = "id") -> int:
    if isinstance(value, bool):
        raise ToolError(f"{label} : identifiant entier attendu")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ToolError(f"{label} : identifiant entier attendu") from None


def _ref_loaded(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM ref_imports LIMIT 1").fetchone() is not None


def _card(conn: sqlite3.Connection, value: Any) -> int:
    card_id = _int(value, "card_id", 1, 10**9)
    if conn.execute("SELECT 1 FROM ref_uma_cards WHERE id = ?", (card_id,)).fetchone() is None:
        raise ToolError(f"card_id : carte d'uma {card_id} inconnue du référentiel")
    return card_id


def _stats(value: Any) -> dict[str, int]:
    if not isinstance(value, dict) or set(value) != set(STATS):
        raise ToolError(f"stats : objet attendu avec exactement {', '.join(STATS)}")
    return {k: _int(value[k], f"stats.{k}", 1, STAT_MAX) for k in STATS}


def _aptitudes(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        raise ToolError("aptitudes : objet attendu (turf, dirt, short, mile, middle, long, front, pace, late, end)")
    out: dict[str, int] = {}
    for key, letter in value.items():
        name = APTITUDE_ALIASES.get(str(key).strip().lower(), str(key).strip().lower())
        if name not in APTITUDE_KEYS or name in out:
            raise ToolError(f"aptitudes : clé inattendue ou répétée {str(key)[:20]!r} (attendues : "
                            f"{', '.join(APTITUDE_KEYS)})")
        text = str(letter or "").strip().upper()
        if not isinstance(letter, str) or text not in LETTERS:
            raise ToolError(f"aptitudes.{name} : lettre attendue parmi S, A, B, C, D, E, F, G")
        out[name] = LETTERS.index(text) + 1
    missing = [k for k in APTITUDE_KEYS if k not in out]
    if missing:
        raise ToolError(f"aptitudes : les dix sont obligatoires, manquent {', '.join(missing)}")
    return out


def _skills(conn: sqlite3.Connection, value: Any) -> list[tuple[int, int]]:
    """Liste d'identifiants (ou {skill_id, level}) -> [(skill_id, niveau ou 0 si inconnu)]."""
    if not isinstance(value, list) or not 1 <= len(value) <= SKILLS_MAX:
        raise ToolError(f"skills : liste de 1 à {SKILLS_MAX} identifiants de skills attendue")
    out: list[tuple[int, int]] = []
    groups: dict[int, int] = {}
    for n, item in enumerate(value, start=1):
        level = 0
        if isinstance(item, dict):
            extra = sorted(set(item) - {"skill_id", "level"})
            if extra:
                raise ToolError(f"skills, élément {n} : champs inconnus {', '.join(extra)}")
            skill_id = _int(item.get("skill_id"), f"skills, élément {n}, skill_id", 1, 10**9)
            if item.get("level") is not None:
                level = _int(item["level"], f"skills, élément {n}, level", 1, SKILL_LEVEL_MAX)
        else:
            skill_id = _int(item, f"skills, élément {n}", 1, 10**9)
        if any(s == skill_id for s, _ in out):
            raise ToolError(f"skills : skill {skill_id} donné deux fois")
        row = conn.execute("SELECT group_id FROM ref_skills WHERE id = ?", (skill_id,)).fetchone()
        if row is None:
            raise ToolError(f"skills : skill {skill_id} inconnu du référentiel")
        if row["group_id"] is not None:
            if row["group_id"] in groups:
                raise ToolError(f"skills : {groups[row['group_id']]} et {skill_id} sont deux niveaux du même skill "
                                "(un vétéran n'en porte qu'un : garder celui de la capture)")
            groups[row["group_id"]] = skill_id
        out.append((skill_id, level))
    return out


def _scenario(conn: sqlite3.Connection, value: Any) -> int:
    if value is None:
        return 0
    scenario_id = _int(value, "scenario_id", 1, 10**6)
    if conn.execute("SELECT 1 FROM ref_scenarios WHERE id = ?", (scenario_id,)).fetchone() is None:
        raise ToolError(f"scenario_id : scénario {scenario_id} inconnu du référentiel")
    return scenario_id


def _captured_at(value: Any) -> str:
    text = str(value or "").strip()
    try:
        day = date.fromisoformat(text) if DATE.fullmatch(text) else None
    except ValueError:
        day = None
    if day is None:
        raise ToolError("captured_at : date de la capture attendue au format AAAA-MM-JJ")
    if day > date.today() + timedelta(days=1) or day.year < 2020:
        raise ToolError("captured_at : date de capture invraisemblable")
    return day.isoformat()


def _validate(conn: sqlite3.Connection, args: dict[str, Any], partial: bool) -> dict[str, Any]:
    if not _ref_loaded(conn):
        raise ToolError("Référentiel jamais importé : impossible de vérifier la saisie (carte, skills). Envoyer "
                        "master.mdb d'abord.")
    out: dict[str, Any] = {}
    for key in FIELDS:
        if key not in args:
            if not partial and key != "scenario_id":
                raise ToolError(f"{key} obligatoire")
            continue
        value = args[key]
        if key == "card_id":
            out[key] = _card(conn, value)
        elif key == "rank_score":
            out[key] = _int(value, "rank_score", 1, SCORE_MAX)
        elif key == "stats":
            out[key] = _stats(value)
        elif key == "aptitudes":
            out[key] = _aptitudes(value)
        elif key == "skills":
            out[key] = _skills(conn, value)
        elif key == "scenario_id":
            out[key] = _scenario(conn, value)
        else:
            out[key] = _captured_at(value)
    return out


def _known(args: dict[str, Any], allowed: tuple[str, ...], tool: str) -> None:
    extra = sorted(set(args) - set(allowed))
    if extra:
        raise ToolError(f"{tool} : argument(s) inconnu(s) {', '.join(extra)} (attendus : {', '.join(allowed)})")


# --- Lectures ------------------------------------------------------------------------------------------------------

def capture_row(conn: sqlite3.Connection, account_id: int, ident: Any) -> sqlite3.Row:
    """Vétérane provisoire du compte (jointure roster_veterans et roster_veteran_captures), NotFound sinon."""
    trained_id = _ident(ident)
    row = conn.execute("SELECT v.*, c.id AS capture_seq, c.captured_at, c.state, c.checked_import_id, c.checked_at, "
                       "c.matches, c.revision, c.created_at AS capture_created_at, c.updated_at AS capture_updated_at "
                       "FROM roster_veterans v JOIN roster_veteran_captures c ON c.account_id = v.account_id "
                       "AND c.trained_chara_id = v.trained_chara_id "
                       "WHERE v.account_id = ? AND v.trained_chara_id = ? AND v.source = ?",
                       (account_id, trained_id, SOURCE)).fetchone()
    if row is None:
        raise NotFound(f"Vétérane saisie par capture {trained_id} introuvable dans ce compte (seules les saisies "
                       "par capture, d'identifiant négatif, sont concernées)")
    return row


def state_text(state: str, checked_at: str | None) -> str:
    if state == "unmatched":
        return f"non retrouvée dans l'export du {(checked_at or '')[:10]}"
    if state == "ambiguous":
        return f"plusieurs vétéranes de même signature dans l'export du {(checked_at or '')[:10]}"
    return "en attente du prochain import du fichier des vétérans"


def capture_block(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    """Marque de provenance d'une provisoire, reprise par toutes les lectures."""
    return {"captured_at": row["captured_at"], "state": row["state"],
            "state_text": state_text(row["state"], row["checked_at"]), "checked_at": row["checked_at"],
            "revision": row["revision"], "label": f"saisie depuis une capture du {row['captured_at']}"}


def unknown_fields(scenario_id: int | None) -> list[str]:
    return list(UNKNOWN_FIELDS) + (["scenario_id"] if not scenario_id else [])


def _candidates(conn: sqlite3.Connection, account_id: int, row: sqlite3.Row) -> list[dict[str, Any]]:
    """Vétéranes importées de la même carte, les moins différentes d'abord (nombre de champs différents, puis
    identifiant) ; CANDIDATES_MAX au plus. Un ordre de proximité de saisie, pas une note."""
    mine = _row_parts(conn, row)
    found = []
    for other in conn.execute("SELECT * FROM roster_veterans WHERE account_id = ? AND card_id = ? AND source <> ?",
                              (account_id, row["card_id"], SOURCE)):
        diff = differences(mine, _row_parts(conn, other))
        found.append({"veteran_id": other["trained_chara_id"], "created_at": other["created_at"],
                      "rank_score": other["rank_score"], "status": "left" if other["left_at"] else "in_game",
                      **diff})
    found.sort(key=lambda c: (c["differing_fields"], c["veteran_id"]))
    return found[:CANDIDATES_MAX]


def describe(conn: sqlite3.Connection, account_id: int, row: sqlite3.Row, with_candidates: bool) -> dict[str, Any]:
    skills = [{"skill_id": r[0], "level": r[1] or None} for r in conn.execute(
        "SELECT skill_id, level FROM roster_veteran_skills WHERE account_id = ? AND trained_chara_id = ? "
        "ORDER BY rowid", (account_id, row["trained_chara_id"]))]
    note = conn.execute("SELECT * FROM roster_veteran_notes WHERE account_id = ? AND trained_chara_id = ?",
                        (account_id, row["trained_chara_id"])).fetchone()
    item = {
        "id": row["trained_chara_id"], "card_id": row["card_id"], "provenance": SOURCE,
        "captured_at": row["captured_at"], "state": row["state"],
        "state_text": state_text(row["state"], row["checked_at"]), "checked_at": row["checked_at"],
        "revision": row["revision"], "rank_score": row["rank_score"],
        "stats": {k: row[k] for k in STATS},
        "aptitudes": {k: LETTERS[row[f"apt_{k}"] - 1] for k in APTITUDE_KEYS},
        "skills": skills, "scenario_id": row["scenario_id"] or None,
        "unknown": unknown_fields(row["scenario_id"]),
        "annotated": note is not None,
        "attached_runs": [r[0] for r in conn.execute(
            "SELECT run_id FROM prep_run_veterans WHERE account_id = ? AND trained_chara_id = ? ORDER BY run_id",
            (account_id, row["trained_chara_id"]))],
        "matches": json.loads(row["matches"] or "[]"),
        "created_at": row["capture_created_at"], "updated_at": row["capture_updated_at"],
    }
    if with_candidates:
        item["candidates"] = _candidates(conn, account_id, row) if row["state"] != "pending" else []
    return item


def list_captures(conn: sqlite3.Connection, account_id: int, state: Any, offset: int, limit: int) -> dict[str, Any]:
    where, args = ["v.account_id = ?", "v.source = ?"], [account_id, SOURCE]
    if state not in (None, ""):
        if state not in STATES:
            raise ToolError(f"state : valeur attendue parmi {', '.join(STATES)}")
        where.append("c.state = ?")
        args.append(state)
    base = ("FROM roster_veterans v JOIN roster_veteran_captures c ON c.account_id = v.account_id "
            "AND c.trained_chara_id = v.trained_chara_id WHERE " + " AND ".join(where))
    total = conn.execute(f"SELECT COUNT(*) {base}", args).fetchone()[0]
    ids = [r[0] for r in conn.execute(f"SELECT v.trained_chara_id {base} ORDER BY c.id DESC LIMIT ? OFFSET ?",
                                      [*args, limit, max(0, offset)])]
    items = [describe(conn, account_id, capture_row(conn, account_id, i), True) for i in ids]
    return {"items": items, "total": total, "offset": offset, "limit": limit, "counts": counts(conn, account_id)}


def counts(conn: sqlite3.Connection, account_id: int) -> dict[str, int]:
    out = {"count": 0, **{s: 0 for s in STATES}}
    for state, number in conn.execute("SELECT state, COUNT(*) FROM roster_veteran_captures WHERE account_id = ? "
                                      "GROUP BY state", (account_id,)):
        out[state] = number
        out["count"] += number
    return out


# --- Écritures -----------------------------------------------------------------------------------------------------

def _duplicate(conn: sqlite3.Connection, account_id: int, sig: Signature, exclude: int | None = None) -> str | None:
    for row in conn.execute("SELECT * FROM roster_veterans WHERE account_id = ? AND card_id = ? AND rank_score = ?",
                            (account_id, sig[0], sig[1])):
        if row["trained_chara_id"] == exclude or row_signature(conn, row) != sig:
            continue
        ident = row["trained_chara_id"]
        if row["source"] == SOURCE:
            return f"saisie identique à la vétérane provisoire {ident} déjà enregistrée"
        return (f"saisie identique à la vétérane importée {ident} (déjà dans le roster) : pour fusionner une "
                f"provisoire avec elle, appeler capture_confirm")
    return None


def _write_row(conn: sqlite3.Connection, account_id: int, trained_id: int, values: dict[str, Any],
               insert: bool) -> None:
    stats, apts = values["stats"], values["aptitudes"]
    sig = signature(values["card_id"], values["rank_score"], stats, apts, [s for s, _ in values["skills"]])
    columns = {"card_id": values["card_id"], **stats, **{f"apt_{k}": v for k, v in apts.items()},
               "rank_score": values["rank_score"], "scenario_id": values.get("scenario_id") or 0,
               "created_at": values["captured_at"],
               "fingerprint": "capture:" + hashlib.sha256(repr(sig).encode()).hexdigest()}
    if insert:
        columns.update({"running_style": 0, "rank": 0, "chara_grade": 0, "rarity": 0, "talent_level": 0,
                        "fans": 0, "wins": 0, "locked": 0, "source": SOURCE})
        cols = list(columns)
        conn.execute(f"INSERT INTO roster_veterans (account_id, trained_chara_id, {', '.join(cols)}) "
                     f"VALUES (?, ?, {', '.join('?' for _ in cols)})", (account_id, trained_id, *columns.values()))
    else:
        conn.execute(f"UPDATE roster_veterans SET {', '.join(f'{c} = ?' for c in columns)}, updated_at = {NOW} "
                     "WHERE account_id = ? AND trained_chara_id = ?", (*columns.values(), account_id, trained_id))
        conn.execute("DELETE FROM roster_veteran_skills WHERE account_id = ? AND trained_chara_id = ?",
                     (account_id, trained_id))
    conn.executemany("INSERT INTO roster_veteran_skills VALUES (?, ?, ?, ?)",
                     [(account_id, trained_id, s, lv) for s, lv in values["skills"]])


def _values_of(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    return {"card_id": row["card_id"], "rank_score": row["rank_score"], "stats": {k: row[k] for k in STATS},
            "aptitudes": {k: row[f"apt_{k}"] for k in APTITUDE_KEYS}, "scenario_id": row["scenario_id"],
            "captured_at": row["captured_at"],
            "skills": [(r[0], r[1]) for r in conn.execute(
                "SELECT skill_id, level FROM roster_veteran_skills WHERE account_id = ? AND trained_chara_id = ? "
                "ORDER BY rowid", (row["account_id"], row["trained_chara_id"]))]}


def _sig_of_values(values: dict[str, Any]) -> Signature:
    return signature(values["card_id"], values["rank_score"], values["stats"], values["aptitudes"],
                     [s for s, _ in values["skills"]])


def create(conn: sqlite3.Connection, account_id: int, args: dict[str, Any]) -> dict[str, Any]:
    _known(args, FIELDS, "capture_create")
    values = _validate(conn, args, partial=False)
    if counts(conn, account_id)["count"] >= MAX_CAPTURES:
        raise ToolError(f"{MAX_CAPTURES} vétéranes saisies par capture au plus par compte : importer l'export du PC "
                        "ou supprimer des saisies (capture_delete)")
    problem = _duplicate(conn, account_id, _sig_of_values(values))
    if problem:
        raise ToolError(f"Doublon refusé : {problem}")
    row = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'roster_veteran_captures'").fetchone()
    seq = (row[0] if row else 0) + 1
    _write_row(conn, account_id, -seq, values, insert=True)
    conn.execute("INSERT INTO roster_veteran_captures (id, account_id, trained_chara_id, captured_at) "
                 "VALUES (?, ?, ?, ?)", (seq, account_id, -seq, values["captured_at"]))
    return describe(conn, account_id, capture_row(conn, account_id, -seq), False)


def _check_revision(row: sqlite3.Row, base_revision: Any) -> None:
    if base_revision is None:
        raise ToolError(f"base_revision obligatoire (révision actuelle : {row['revision']}, lue par capture_list "
                        "ou get)")
    if _ident(base_revision, "base_revision") != row["revision"]:
        raise Conflict(f"Révision périmée pour la vétérane provisoire {row['trained_chara_id']} : "
                       f"révision actuelle {row['revision']}, relire avant de réessayer")


def update(conn: sqlite3.Connection, account_id: int, args: dict[str, Any]) -> dict[str, Any]:
    _known(args, ("id", "base_revision", *FIELDS), "capture_update")
    row = capture_row(conn, account_id, args.get("id"))
    _check_revision(row, args.get("base_revision"))
    changes = _validate(conn, {k: v for k, v in args.items() if k in FIELDS}, partial=True)
    if not changes:
        raise ToolError(f"Rien à modifier : indiquer au moins un champ parmi {', '.join(FIELDS)}")
    values = {**_values_of(conn, row), **changes}
    problem = _duplicate(conn, account_id, _sig_of_values(values), exclude=row["trained_chara_id"])
    if problem:
        raise ToolError(f"Correction refusée : {problem}")
    before = _card_of(conn, account_id, row["trained_chara_id"])
    _write_row(conn, account_id, row["trained_chara_id"], values, insert=False)
    if values["card_id"] != before:
        _hand_over_races(conn, account_id, row["trained_chara_id"], row["trained_chara_id"],
                         (before, values["card_id"]))
    conn.execute(f"UPDATE roster_veteran_captures SET captured_at = ?, state = 'pending', matches = '[]', "
                 f"checked_import_id = NULL, checked_at = NULL, revision = revision + 1, updated_at = {NOW} "
                 "WHERE account_id = ? AND trained_chara_id = ?",
                 (values["captured_at"], account_id, row["trained_chara_id"]))
    return describe(conn, account_id, capture_row(conn, account_id, row["trained_chara_id"]), False)


def _owned_parent_runs(conn: sqlite3.Connection, account_id: int, trained_id: int) -> list[int]:
    return [r[0] for r in conn.execute(
        "SELECT id FROM prep_runs WHERE account_id = ? AND json_extract(parents_json, '$.owned.veteran_id') = ? "
        "ORDER BY id", (account_id, trained_id))]


def _trials_places(conn: sqlite3.Connection, account_id: int, trained_id: int) -> list[dict[str, Any]]:
    """Places de Team Trials tenues par cette vétérane (table trials_slots, docs/fr/team-trials.md)."""
    return [{"category": r["category"], "position": r["position"]} for r in conn.execute(
        "SELECT category, position FROM trials_slots WHERE account_id = ? AND trained_chara_id = ? "
        "ORDER BY rowid", (account_id, trained_id))]


def _move_trials_places(conn: sqlite3.Connection, account_id: int, trained_id: int, target: int | None) -> None:
    conn.execute(f"UPDATE trials_slots SET trained_chara_id = ?, revision = revision + 1, updated_at = {NOW} "
                 "WHERE account_id = ? AND trained_chara_id = ?", (target, account_id, trained_id))


def delete(conn: sqlite3.Connection, account_id: int, args: dict[str, Any]) -> dict[str, Any]:
    _known(args, ("id", "base_revision"), "capture_delete")
    row = capture_row(conn, account_id, args.get("id"))
    _check_revision(row, args.get("base_revision"))
    trained_id = row["trained_chara_id"]
    runs = _owned_parent_runs(conn, account_id, trained_id)
    if runs:
        raise ToolError(f"Vétérane provisoire {trained_id} choisie comme parent possédé des runs "
                        f"{', '.join(map(str, runs))} : changer ces parents (prep_update) avant de la supprimer")
    detached = [r[0] for r in conn.execute("SELECT run_id FROM prep_run_veterans WHERE account_id = ? "
                                           "AND trained_chara_id = ?", (account_id, trained_id))]
    _hand_over_races(conn, account_id, trained_id, None)
    places = _trials_places(conn, account_id, trained_id)
    _move_trials_places(conn, account_id, trained_id, None)
    conn.execute("DELETE FROM roster_veteran_notes WHERE account_id = ? AND trained_chara_id = ?",
                 (account_id, trained_id))
    conn.execute("DELETE FROM roster_veterans WHERE account_id = ? AND trained_chara_id = ? AND source = ?",
                 (account_id, trained_id, SOURCE))
    return {"deleted": trained_id, "detached_from_runs": sorted(detached), "removed_from_trials": places}


def _hand_over_races(conn: sqlite3.Connection, account_id: int, capture_id: int, veteran_id: int | None,
                     cards: tuple[int, int] | None = None) -> None:
    """Places relevées en course (race_runners) : passent à la vétérane veteran_id (None : seule la carte d'uma reste).
    cards (ancienne, nouvelle) : carte corrigée, reprise aussi comme gagnante des courses que cette vétérane a gagnées.
    La révision des entrées touchées avance."""
    key = (account_id, capture_id)
    conn.execute(f"UPDATE race_entries SET revision = revision + 1, updated_at = {NOW} WHERE account_id = ? AND id IN "
                 "(SELECT r.entry_id FROM race_results r JOIN race_runners t ON t.race_id = r.id "
                 "WHERE t.account_id = ? AND t.trained_chara_id = ?)", (account_id, *key))
    if cards is not None and cards[0] != cards[1]:
        conn.execute("UPDATE race_results SET winner_card_id = ? WHERE account_id = ? AND winner_card_id = ? AND id IN "
                     "(SELECT race_id FROM race_runners WHERE account_id = ? AND trained_chara_id = ? AND place = 1)",
                     (cards[1], account_id, cards[0], *key))
        conn.execute("UPDATE race_runners SET card_id = ? WHERE account_id = ? AND trained_chara_id = ?",
                     (cards[1], *key))
    conn.execute("UPDATE race_runners SET trained_chara_id = ? WHERE account_id = ? AND trained_chara_id = ?",
                 (veteran_id, *key))


def _card_of(conn: sqlite3.Connection, account_id: int, trained_id: int) -> int:
    return conn.execute("SELECT card_id FROM roster_veterans WHERE account_id = ? AND trained_chara_id = ?",
                        (account_id, trained_id)).fetchone()[0]


# --- Fusion --------------------------------------------------------------------------------------------------------

def merge(conn: sqlite3.Connection, account_id: int, capture_id: int, veteran_id: int,
          write: bool = True) -> dict[str, Any]:
    """Transmet à la vétérane importée veteran_id l'annotation, les rattachements et les places de Team Trials de la
    provisoire capture_id,
    sans rien écraser de ce que la vraie a déjà, puis supprime la provisoire. write False : bilan seulement.
    La vraie doit exister quand write est vrai (clé étrangère de prep_run_veterans)."""
    report: dict[str, Any] = {"id": capture_id, "veteran_id": veteran_id,
                              "inherited": {"annotation": False, "attachments": [], "owned_parent_of_runs": [],
                                            "trials_places": _trials_places(conn, account_id, capture_id)},
                              "kept_existing": []}
    key_cap, key_real = (account_id, capture_id), (account_id, veteran_id)
    note = conn.execute("SELECT 1 FROM roster_veteran_notes WHERE account_id = ? AND trained_chara_id = ?",
                        key_cap).fetchone()
    if note is not None:
        if conn.execute("SELECT 1 FROM roster_veteran_notes WHERE account_id = ? AND trained_chara_id = ?",
                        key_real).fetchone() is not None:
            report["kept_existing"].append(f"annotation : la vétérane {veteran_id} avait déjà la sienne, gardée ; "
                                           "celle de la saisie est abandonnée")
            if write:
                conn.execute("DELETE FROM roster_veteran_notes WHERE account_id = ? AND trained_chara_id = ?", key_cap)
        else:
            report["inherited"]["annotation"] = True
            if write:
                conn.execute(f"UPDATE roster_veteran_notes SET trained_chara_id = ?, updated_at = {NOW} "
                             "WHERE account_id = ? AND trained_chara_id = ?", (veteran_id, *key_cap))
    for link in conn.execute("SELECT * FROM prep_run_veterans WHERE account_id = ? AND trained_chara_id = ? "
                             "ORDER BY run_id", key_cap).fetchall():
        taken = conn.execute("SELECT 1 FROM prep_run_veterans WHERE run_id = ? AND trained_chara_id = ?",
                             (link["run_id"], veteran_id)).fetchone()
        if taken is not None:
            report["kept_existing"].append(f"run {link['run_id']} : la vétérane {veteran_id} y était déjà rattachée, "
                                           "rattachement gardé ; celui de la saisie est retiré")
            if write:
                conn.execute("DELETE FROM prep_run_veterans WHERE id = ?", (link["id"],))
        else:
            report["inherited"]["attachments"].append(link["run_id"])
            if write:
                conn.execute(f"UPDATE prep_run_veterans SET trained_chara_id = ?, revision = revision + 1, "
                             f"updated_at = {NOW} WHERE id = ?", (veteran_id, link["id"]))
    for run_id in _owned_parent_runs(conn, account_id, capture_id):
        report["inherited"]["owned_parent_of_runs"].append(run_id)
        if write:
            conn.execute(f"UPDATE prep_runs SET parents_json = json_set(parents_json, '$.owned.veteran_id', ?), "
                         f"revision = revision + 1, updated_at = {NOW} WHERE id = ? AND account_id = ?",
                         (veteran_id, run_id, account_id))
    if write:
        _hand_over_races(conn, account_id, capture_id, veteran_id,
                         (_card_of(conn, *key_cap), _card_of(conn, *key_real)))
        _move_trials_places(conn, account_id, capture_id, veteran_id)
        conn.execute("DELETE FROM roster_veterans WHERE account_id = ? AND trained_chara_id = ? AND source = ?",
                     (*key_cap, SOURCE))
    return report


def confirm(conn: sqlite3.Connection, account_id: int, args: dict[str, Any]) -> dict[str, Any]:
    """Fusion décidée par le joueur : la provisoire id est la vétérane importée veteran_id (même carte)."""
    _known(args, ("id", "veteran_id", "base_revision"), "capture_confirm")
    row = capture_row(conn, account_id, args.get("id"))
    _check_revision(row, args.get("base_revision"))
    target_id = _ident(args.get("veteran_id"), "veteran_id")
    target = conn.execute("SELECT * FROM roster_veterans WHERE account_id = ? AND trained_chara_id = ?",
                          (account_id, target_id)).fetchone()
    if target is None:
        raise NotFound(f"Vétéran {target_id} introuvable dans ce compte")
    if target["source"] == SOURCE:
        raise ToolError(f"Vétéran {target_id} : c'est aussi une saisie par capture ; la cible doit être une "
                        "vétérane importée de l'export du PC")
    if target["card_id"] != row["card_id"]:
        raise ToolError(f"Vétéran {target_id} : carte {target['card_id']}, la saisie porte la carte "
                        f"{row['card_id']} ; corriger la saisie (capture_update) ou la supprimer")
    diff = differences(_row_parts(conn, row), _row_parts(conn, target))
    report = merge(conn, account_id, row["trained_chara_id"], target_id)
    return {**report, **diff, "captured_at": row["captured_at"]}


# --- Rapprochement à l'import ---------------------------------------------------------------------------------

@dataclass
class CapturePlan:
    replaced: list[tuple[int, int]] = field(default_factory=list)
    unmatched: list[int] = field(default_factory=list)
    ambiguous: dict[int, list[int]] = field(default_factory=dict)
    summary: dict[str, Any] = field(default_factory=dict)


def message(replaced: int, unmatched: int, ambiguous: int, preview: bool) -> str:
    """Récapitulatif en une phrase, par exemple « 2 vétéranes saisies par capture remplacées, 1 non retrouvée »."""
    many = replaced > 1
    if replaced:
        head = f"{replaced} vétérane{'s' if many else ''} saisie{'s' if many else ''} par capture"
        parts = [f"{head} {'à remplacer' if preview else 'remplacée' + ('s' if many else '')}"]
    else:
        parts = [f"Vétéranes saisies par capture : aucune {'à remplacer' if preview else 'remplacée'}"]
    if unmatched:
        parts.append(f"{unmatched} non retrouvée{'s' if unmatched > 1 else ''}")
    if ambiguous:
        parts.append(f"{ambiguous} avec plusieurs correspondances (à trancher)")
    return ", ".join(parts)


def plan(conn: sqlite3.Connection, account_id: int, incoming: list[Veteran]) -> CapturePlan | None:
    """Rapprochements prévus par l'import d'un fichier des vétérans ; None si le compte n'a aucune provisoire (le
    résumé de l'import reste alors celui d'avant cette fonction)."""
    rows = conn.execute("SELECT v.*, c.captured_at FROM roster_veterans v JOIN roster_veteran_captures c "
                        "ON c.account_id = v.account_id AND c.trained_chara_id = v.trained_chara_id "
                        "WHERE v.account_id = ? AND v.source = ? ORDER BY c.id", (account_id, SOURCE)).fetchall()
    if not rows:
        return None
    by_sig: dict[Signature, list[int]] = {}
    for vet in incoming:
        by_sig.setdefault(parsed_signature(vet), []).append(vet.trained_chara_id)
    found = {row["trained_chara_id"]: sorted(by_sig.get(row_signature(conn, row), [])) for row in rows}
    claimed: dict[int, int] = {}
    for matches in found.values():
        if len(matches) == 1:
            claimed[matches[0]] = claimed.get(matches[0], 0) + 1
    result = CapturePlan()
    info = {row["trained_chara_id"]: row for row in rows}
    replaced, unmatched, ambiguous = [], [], []
    for cap_id, matches in found.items():
        row = info[cap_id]
        base = {"id": cap_id, "card_id": row["card_id"], "captured_at": row["captured_at"]}
        if len(matches) == 1 and claimed[matches[0]] == 1:
            result.replaced.append((cap_id, matches[0]))
            replaced.append({**base, **merge(conn, account_id, cap_id, matches[0], write=False)})
        elif not matches:
            result.unmatched.append(cap_id)
            unmatched.append(base)
        else:
            result.ambiguous[cap_id] = matches
            ambiguous.append({**base, "matches": matches})
    result.summary = {"total": len(rows), "replaced": replaced, "unmatched": unmatched, "ambiguous": ambiguous}
    return result


def apply_plan(conn: sqlite3.Connection, account_id: int, capture_plan: CapturePlan, import_id: int,
               imported_at: str) -> dict[str, Any]:
    """Exécute le plan dans la transaction de l'import (après l'écriture des vétérans importés)."""
    replaced = [merge(conn, account_id, cap, real) for cap, real in capture_plan.replaced]
    by_id = {r["id"]: r for r in replaced}
    summary = {**capture_plan.summary,
               "replaced": [{**item, **by_id[item["id"]]} for item in capture_plan.summary["replaced"]]}
    marks = [(cap, "unmatched", "[]") for cap in capture_plan.unmatched]
    marks += [(cap, "ambiguous", json.dumps(m)) for cap, m in capture_plan.ambiguous.items()]
    conn.executemany(f"UPDATE roster_veteran_captures SET state = ?, matches = ?, checked_import_id = ?, "
                     f"checked_at = ?, updated_at = {NOW} WHERE account_id = ? AND trained_chara_id = ?",
                     [(state, matches, import_id, imported_at, account_id, cap) for cap, state, matches in marks])
    return summary
