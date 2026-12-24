"""Lectures du roster d'un compte et annotations des vétérans.

Toutes les fonctions prennent le compte en paramètre explicite et filtrent dessus ; tools.py le tire du contexte.
Des faits seulement : par défaut les listes sont triées par identifiant ; un tri choisi (SORTS_*) porte sur une
valeur stockée (score du jeu, stat, aptitude, date, nom du référentiel), jamais sur une note calculée par Paddock.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from paddock.core.toolkit import NotFound, SortChoice, ToolError, sql_order
from paddock.roster import captures
from paddock.roster import names as ref_names
from paddock.roster.parser import ANCESTOR_POSITIONS, APTITUDE_KEYS

APTITUDE_LETTERS = {1: "G", 2: "F", 3: "E", 4: "D", 5: "C", 6: "B", 7: "A", 8: "S"}
LETTER_VALUES = {v: k for k, v in APTITUDE_LETTERS.items()}
DISTANCES = ("short", "mile", "middle", "long")
STYLES = ("front", "pace", "late", "end")
GROUNDS = ("turf", "dirt")
TAGS = ("keep_parent", "candidate", "reserve")
STATUSES = ("in_game", "left", "all")
PROVENANCES = ("all", "import", "capture")
NOTE_MAX = 2000
ANCESTOR_ROLES = {10: "parent 1", 20: "parent 2", 11: "parent 1 du parent 1", 12: "parent 2 du parent 1",
                  21: "parent 1 du parent 2", 22: "parent 2 du parent 2"}
FAMILY_HASH = {"umas": "card_sha256", "supports": "support_sha256", "veterans": "trained_sha256"}


# Fraîcheur

def freshness(conn: sqlite3.Connection, account_id: int, family: str) -> dict[str, Any]:
    """Date et origine du dernier import qui contenait le fichier de cette famille."""
    row = conn.execute(f"SELECT imported_at, origin FROM roster_imports WHERE account_id = ? "
                       f"AND {FAMILY_HASH[family]} IS NOT NULL ORDER BY id DESC LIMIT 1", (account_id,)).fetchone()
    return {"family": family, "source": "umadump", "last_import_at": row["imported_at"] if row else None,
            "origin": row["origin"] if row else None}


# Conversion des filtres

def _int(filters: dict[str, Any], key: str) -> int | None:
    value = filters.get(key)
    if value is None or value == "":
        return None
    try:
        if isinstance(value, bool):
            raise ValueError
        return int(value)
    except (TypeError, ValueError):
        raise ToolError(f"Filtre {key} : entier attendu") from None


def _choice(filters: dict[str, Any], key: str, allowed: tuple[str, ...]) -> str | None:
    value = filters.get(key)
    if value is None or value == "":
        return None
    if value not in allowed:
        raise ToolError(f"Filtre {key} : valeur attendue parmi {', '.join(allowed)}")
    return value


def _choices(filters: dict[str, Any], key: str, allowed: tuple[str, ...]) -> list[str]:
    """Une ou plusieurs valeurs, séparées par des virgules (ou en liste) ; [] sans filtre."""
    value = filters.get(key)
    if value is None or value == "":
        return []
    parts = value.split(",") if isinstance(value, str) else value if isinstance(value, list) else [value]
    parts = [p.strip() if isinstance(p, str) else p for p in parts]
    parts = [p for p in parts if p != ""]
    if not parts or any(p not in allowed for p in parts):
        raise ToolError(f"Filtre {key} : valeurs attendues parmi {', '.join(allowed)} (plusieurs : séparées par des "
                        "virgules)")
    return list(dict.fromkeys(parts))


def aptitude_value(value: Any, key: str) -> int:
    """Aptitude donnée en lettre (G à S) ou en nombre (1 à 8)."""
    if isinstance(value, str) and value.strip().upper() in LETTER_VALUES:
        return LETTER_VALUES[value.strip().upper()]
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = 0
    if isinstance(value, bool) or number not in APTITUDE_LETTERS:
        raise ToolError(f"Filtre {key} : aptitude attendue de G à S (ou 1 à 8)")
    return number


def _page(conn: sqlite3.Connection, base: str, where: list[str], args: list[Any], order: str, offset: int,
          limit: int) -> tuple[list[sqlite3.Row], int]:
    clause = " AND ".join(where)
    total = conn.execute(f"SELECT COUNT(*) FROM {base} WHERE {clause}", args).fetchone()[0]
    rows = conn.execute(f"SELECT * FROM {base} WHERE {clause} ORDER BY {order} LIMIT ? OFFSET ?",
                        [*args, limit, max(0, offset)]).fetchall()
    return rows, total


def _name_filter(filters: dict[str, Any], where: list[str], args: list[Any], column: str,
                 support: bool = False) -> None:
    text = filters.get("name")
    if text is None or str(text).strip() == "":
        return
    clause, params = (ref_names.support_card_clause if support else ref_names.uma_card_clause)(column, str(text))
    where.append(clause)
    args.extend(params)


def _ident(value: Any, label: str) -> int:
    try:
        if isinstance(value, bool):
            raise ValueError
        return int(value)
    except (TypeError, ValueError):
        raise ToolError(f"{label} : identifiant entier attendu") from None


# Tris : clé -> expression écrite ici (jamais construite à partir de la valeur reçue). Nom : celui du personnage
# puis celui de la carte (le nom affiché commence par la tenue entre crochets), casse ignorée.

def _uma_name(column: str) -> tuple[str, str]:
    return (f"(SELECT h.name FROM ref_uma_cards c JOIN ref_characters h ON h.id = c.chara_id WHERE c.id = {column}) "
            "COLLATE NOCASE", f"(SELECT c.name FROM ref_uma_cards c WHERE c.id = {column}) COLLATE NOCASE")


def _support_name(column: str) -> tuple[str, str]:
    return (f"(SELECT h.name FROM ref_support_cards c JOIN ref_characters h ON h.id = c.chara_id "
            f"WHERE c.id = {column}) COLLATE NOCASE",
            f"(SELECT c.name FROM ref_support_cards c WHERE c.id = {column}) COLLATE NOCASE")


# Ordre des types d'entraînement tel que le jeu les présente (Speed, Stamina, Power, Guts, Wit) ; types non
# libellés (support_card_type 2 et 3) en dernier.
TYPE_ORDER = ("CASE lower({label}) WHEN 'speed' THEN 1 WHEN 'stamina' THEN 2 WHEN 'power' THEN 3 "
              "WHEN 'guts' THEN 4 WHEN 'wit' THEN 5 WHEN 'pal' THEN 6 WHEN 'group' THEN 7 END")

SORTS_UMA = {"name": _uma_name("card_id"), "rarity": "rarity", "talent_level": "talent_level",
             "obtained_at": "obtained_at"}
SORTS_SUPPORT = {
    "name": _support_name("support_card_id"),
    "rarity": "(SELECT c.rarity FROM ref_support_cards c WHERE c.id = support_card_id)",
    "type": TYPE_ORDER.format(label="(SELECT c.type_label FROM ref_support_cards c WHERE c.id = support_card_id)"),
    "limit_break": "limit_break_count", "level": "level", "obtained_at": "obtained_at",
}
STAT_KEYS = ("speed", "stamina", "power", "guts", "wiz")
SORTS_VETERAN = {
    "rank_score": "v.rank_score", "created_at": "v.created_at", "name": _uma_name("v.card_id"),
    **{k: f"v.{k}" for k in STAT_KEYS},
    "stats_total": " + ".join(f"v.{k}" for k in STAT_KEYS),
    **{f"apt_{k}": f"v.apt_{k}" for k in APTITUDE_KEYS},
    "best_distance": "max(" + ", ".join(f"v.apt_{k}" for k in DISTANCES) + ")",
    "best_style": "max(" + ", ".join(f"v.apt_{k}" for k in STYLES) + ")",
}


def _bounded(filters: dict[str, Any], key: str, low: int, high: int) -> int | None:
    value = _int(filters, key)
    if value is not None and not low <= value <= high:
        raise ToolError(f"Filtre {key} : entier de {low} à {high} attendu")
    return value


# Umas possédées

def _uma(row: sqlite3.Row) -> dict[str, Any]:
    return {"id": row["card_id"], "card_id": row["card_id"], "rarity": row["rarity"],
            "talent_level": row["talent_level"], "obtained_at": row["obtained_at"],
            "skills": [{"skill_id": s, "level": lv} for s, lv in json.loads(row["skills"])],
            "source": row["source"], "updated_at": row["updated_at"]}


def list_umas(conn: sqlite3.Connection, account_id: int, filters: dict[str, Any], offset: int,
              limit: int, sort: SortChoice | None = None) -> dict[str, Any]:
    where, args = ["account_id = ?"], [account_id]
    card = _int(filters, "card_id")
    if card is not None:
        where.append("card_id = ?")
        args.append(card)
    for key, column in (("min_rarity", "rarity"), ("min_talent_level", "talent_level")):
        value = _bounded(filters, key, 1, 5)
        if value is not None:
            where.append(f"{column} >= ?")
            args.append(value)
    _name_filter(filters, where, args, "card_id")
    order = sql_order(sort, SORTS_UMA, "card_id", default="card_id")
    rows, total = _page(conn, "roster_umas", where, args, order, offset, limit)
    return {"items": [_uma(r) for r in rows], "total": total, "offset": offset, "limit": limit,
            "freshness": freshness(conn, account_id, "umas")}


def get_uma(conn: sqlite3.Connection, account_id: int, ident: Any) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM roster_umas WHERE account_id = ? AND card_id = ?",
                       (account_id, _ident(ident, "Uma"))).fetchone()
    if row is None:
        raise ToolError("Uma non possédée par ce compte")
    return {**_uma(row), "freshness": freshness(conn, account_id, "umas")}


# Cartes support possédées

def _support(row: sqlite3.Row) -> dict[str, Any]:
    return {"id": row["support_card_id"], "support_card_id": row["support_card_id"],
            "limit_break_count": row["limit_break_count"], "level": row["level"], "max_level": row["max_level"],
            "exp": row["exp"], "stock": row["stock"], "favorite": bool(row["favorite"]),
            "obtained_at": row["obtained_at"], "source": row["source"], "updated_at": row["updated_at"]}


def list_supports(conn: sqlite3.Connection, account_id: int, filters: dict[str, Any], offset: int,
                  limit: int, sort: SortChoice | None = None) -> dict[str, Any]:
    where, args = ["account_id = ?"], [account_id]
    card = _int(filters, "support_card_id")
    if card is not None:
        where.append("support_card_id = ?")
        args.append(card)
    min_lb = _int(filters, "min_limit_break")
    if min_lb is not None:
        where.append("limit_break_count >= ?")
        args.append(min_lb)
    min_level, max_level = _bounded(filters, "min_level", 1, 999), _bounded(filters, "max_level", 1, 999)
    if min_level is not None and max_level is not None and min_level > max_level:
        raise ToolError("Filtres min_level et max_level : le minimum dépasse le maximum")
    for value, op in ((min_level, ">="), (max_level, "<=")):
        if value is not None:
            where.append(f"level {op} ?")
            args.append(value)
    at_max = _choice(filters, "at_max_level", ("yes", "no"))
    if at_max is not None:
        where.append("level >= max_level" if at_max == "yes" else "level < max_level")
    hint = _int(filters, "hint_skill_id")
    if hint is not None:
        where.append("support_card_id IN (SELECT card_id FROM ref_support_card_hints WHERE skill_id = ? "
                     "AND gain_type = 0 AND retired_at IS NULL)")
        args.append(hint)
    rarity = _int(filters, "rarity")
    if rarity is not None:
        where.append("support_card_id IN (SELECT id FROM ref_support_cards WHERE rarity = ?)")
        args.append(rarity)
    kind = filters.get("type")
    if kind not in (None, ""):
        if str(kind).strip().isdigit():
            where.append("support_card_id IN (SELECT id FROM ref_support_cards WHERE command_id = ?)")
            args.append(int(str(kind).strip()))
        else:
            where.append("support_card_id IN (SELECT id FROM ref_support_cards WHERE type_label = ? COLLATE NOCASE)")
            args.append(str(kind).strip())
    _name_filter(filters, where, args, "support_card_id", support=True)
    order = sql_order(sort, SORTS_SUPPORT, "support_card_id", default="support_card_id")
    rows, total = _page(conn, "roster_supports", where, args, order, offset, limit)
    return {"items": [_support(r) for r in rows], "total": total, "offset": offset, "limit": limit,
            "freshness": freshness(conn, account_id, "supports")}


def get_support(conn: sqlite3.Connection, account_id: int, ident: Any) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM roster_supports WHERE account_id = ? AND support_card_id = ?",
                       (account_id, _ident(ident, "Carte support"))).fetchone()
    if row is None:
        raise ToolError("Carte support non possédée par ce compte")
    return {**_support(row), "freshness": freshness(conn, account_id, "supports")}


# Vétérans

VETERAN_BASE = ("roster_veterans v LEFT JOIN roster_veteran_notes n "
                "ON n.account_id = v.account_id AND n.trained_chara_id = v.trained_chara_id "
                "LEFT JOIN roster_veteran_captures cap "
                "ON cap.account_id = v.account_id AND cap.trained_chara_id = v.trained_chara_id")


def _annotation(row: sqlite3.Row) -> dict[str, Any]:
    tags = [t for t in TAGS if row[t]] if row["n_updated_at"] is not None else []
    return {"tags": tags, "note": row["note"] or "", "updated_at": row["n_updated_at"]}


def is_capture(row: sqlite3.Row) -> bool:
    return row["source"] == captures.SOURCE


def _veteran(row: sqlite3.Row) -> dict[str, Any]:
    """Vétéran en liste. provenance : import (export umadump) ou capture (saisie provisoire, champs inconnus à
    None, bloc capture avec la date) ; à ne pas confondre avec status (sorti du jeu ou non)."""
    capture = is_capture(row)
    out = {
        "id": row["trained_chara_id"], "card_id": row["card_id"], "created_at": row["created_at"],
        "scenario_id": (row["scenario_id"] or None) if capture else row["scenario_id"],
        "rank": None if capture else row["rank"], "rank_score": row["rank_score"],
        "stats": {k: row[k] for k in ("speed", "stamina", "power", "guts", "wiz")},
        "aptitudes": {k: APTITUDE_LETTERS[row[f"apt_{k}"]] for k in APTITUDE_KEYS},
        "running_style": None if capture else row["running_style"],
        "status": "left" if row["left_at"] else "in_game", "left_at": row["left_at"],
        "provenance": "capture" if capture else "import",
        "annotation": _annotation(row),
    }
    if capture:
        out["capture"] = captures.capture_block({"captured_at": row["cap_captured_at"], "state": row["cap_state"],
                                                 "checked_at": row["cap_checked_at"],
                                                 "revision": row["cap_revision"]})
        out["unknown"] = captures.unknown_fields(row["scenario_id"])
    return out


VETERAN_SELECT = (f"SELECT v.*, n.keep_parent, n.candidate, n.reserve, n.note, "
                  f"n.updated_at AS n_updated_at, cap.captured_at AS cap_captured_at, cap.state AS cap_state, "
                  f"cap.checked_at AS cap_checked_at, cap.revision AS cap_revision FROM {VETERAN_BASE}")


def list_veterans(conn: sqlite3.Connection, account_id: int, filters: dict[str, Any], offset: int,
                  limit: int, sort: SortChoice | None = None) -> dict[str, Any]:
    where, args = ["v.account_id = ?"], [account_id]
    status = _choice(filters, "status", STATUSES) or "in_game"
    if status == "in_game":
        where.append("v.left_at IS NULL")
    elif status == "left":
        where.append("v.left_at IS NOT NULL")
    provenance = _choice(filters, "provenance", PROVENANCES) or "all"
    if provenance == "capture":
        where.append("v.source = 'capture'")
    elif provenance == "import":
        where.append("v.source <> 'capture'")
    card = _int(filters, "card_id")
    if card is not None:
        where.append("v.card_id = ?")
        args.append(card)
    _name_filter(filters, where, args, "v.card_id")
    min_score = _int(filters, "min_score")
    if min_score is not None:
        where.append("v.rank_score >= ?")
        args.append(min_score)
    for axis, allowed in (("distance", DISTANCES), ("style", STYLES), ("ground", GROUNDS)):
        # style : plusieurs valeurs possibles, au moins un des styles doit atteindre le minimum.
        single = None if axis == "style" else _choice(filters, axis, allowed)
        chosen = _choices(filters, axis, allowed) if axis == "style" else [single] if single else []
        raw_min = filters.get(f"{axis}_min")
        if not chosen:
            if raw_min not in (None, ""):
                raise ToolError(f"Filtre {axis}_min : préciser aussi {axis}")
            continue
        minimum = aptitude_value(raw_min if raw_min not in (None, "") else "A", f"{axis}_min")
        where.append("(" + " OR ".join(f"v.apt_{name} >= ?" for name in chosen) + ")")
        args.extend([minimum] * len(chosen))
    tag = _choice(filters, "tag", TAGS)
    if tag is not None:
        where.append(f"n.{tag} = 1")
    for key, table, column, extra in (("skill_id", "roster_veteran_skills", "skill_id", ""),
                                      ("factor_id", "roster_veteran_factors", "factor_id", " AND c.position_id = 0")):
        value = _int(filters, key)
        if value is not None:
            where.append(f"EXISTS (SELECT 1 FROM {table} c WHERE c.account_id = v.account_id "
                         f"AND c.trained_chara_id = v.trained_chara_id AND c.{column} = ?{extra})")
            args.append(value)
    clause = " AND ".join(where)
    total = conn.execute(f"SELECT COUNT(*) FROM {VETERAN_BASE} WHERE {clause}", args).fetchone()[0]
    order = sql_order(sort, SORTS_VETERAN, "v.trained_chara_id", default="v.trained_chara_id")
    rows = conn.execute(f"{VETERAN_SELECT} WHERE {clause} ORDER BY {order} LIMIT ? OFFSET ?",
                        [*args, limit, max(0, offset)]).fetchall()
    return {"items": [_veteran(r) for r in rows], "total": total, "offset": offset, "limit": limit,
            "freshness": freshness(conn, account_id, "veterans")}


def get_veteran(conn: sqlite3.Connection, account_id: int, ident: Any) -> dict[str, Any]:
    trained_id = _ident(ident, "Vétéran")
    row = conn.execute(f"{VETERAN_SELECT} WHERE v.account_id = ? AND v.trained_chara_id = ?",
                       (account_id, trained_id)).fetchone()
    if row is None:
        raise NotFound("Vétéran introuvable dans ce compte")
    key = (account_id, trained_id)
    factors: dict[int, list[dict[str, int]]] = {}
    for r in conn.execute("SELECT position_id, factor_id, level FROM roster_veteran_factors "
                          "WHERE account_id = ? AND trained_chara_id = ? ORDER BY rowid", key):
        factors.setdefault(r["position_id"], []).append({"factor_id": r["factor_id"], "level": r["level"]})
    saddles: dict[int, list[int]] = {}
    for r in conn.execute("SELECT position_id, saddle_id FROM roster_veteran_saddles "
                          "WHERE account_id = ? AND trained_chara_id = ? ORDER BY rowid", key):
        saddles.setdefault(r["position_id"], []).append(r["saddle_id"])
    ancestors = {r["position_id"]: r for r in conn.execute(
        "SELECT * FROM roster_veteran_ancestors WHERE account_id = ? AND trained_chara_id = ?", key)}
    if is_capture(row):
        return _capture_detail(conn, account_id, row)
    return {
        **_veteran(row),
        "chara_grade": row["chara_grade"], "rarity": row["rarity"], "talent_level": row["talent_level"],
        "fans": row["fans"], "wins": row["wins"], "locked": bool(row["locked"]),
        "skills": [{"skill_id": r["skill_id"], "level": r["level"]} for r in conn.execute(
            "SELECT skill_id, level FROM roster_veteran_skills WHERE account_id = ? AND trained_chara_id = ? "
            "ORDER BY rowid", key)],
        "factors": factors.get(0, []),
        "saddles": saddles.get(0, []),
        "ancestors": [{"position_id": p, "role": ANCESTOR_ROLES[p], "card_id": a["card_id"], "rank": a["rank"],
                       "rarity": a["rarity"], "talent_level": a["talent_level"],
                       "factors": factors.get(p, []), "saddles": saddles.get(p, []),
                       "lender_viewer_id": a["lender_viewer_id"]}
                      for p in ANCESTOR_POSITIONS if (a := ancestors.get(p)) is not None],
        "deck": [{"slot": r["slot"], "support_card_id": r["support_card_id"],
                  "limit_break_count": r["limit_break_count"], "exp": r["exp"]} for r in conn.execute(
            "SELECT * FROM roster_veteran_deck WHERE account_id = ? AND trained_chara_id = ? ORDER BY slot", key)],
        "first_seen_at": row["first_seen_at"], "source": row["source"], "updated_at": row["updated_at"],
        "freshness": freshness(conn, account_id, "veterans"),
    }


def _capture_detail(conn: sqlite3.Connection, account_id: int, row: sqlite3.Row) -> dict[str, Any]:
    """Fiche d'une vétérane saisie par capture : ce que la capture ne montre pas vaut None (inconnu), jamais une
    liste vide (qui voudrait dire « aucun »)."""
    key = (account_id, row["trained_chara_id"])
    return {
        **_veteran(row),
        "chara_grade": None, "rarity": None, "talent_level": None, "fans": None, "wins": None, "locked": None,
        "skills": [{"skill_id": r["skill_id"], "level": r["level"] or None} for r in conn.execute(
            "SELECT skill_id, level FROM roster_veteran_skills WHERE account_id = ? AND trained_chara_id = ? "
            "ORDER BY rowid", key)],
        "factors": None, "saddles": None, "ancestors": None, "deck": None,
        "first_seen_at": row["first_seen_at"], "source": row["source"], "updated_at": row["updated_at"],
        "freshness": freshness(conn, account_id, "veterans"),
    }


# Recherche

def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _labelled(conn: sqlite3.Connection, results: list[dict[str, Any]], card_ids: list[int],
              support: bool = False) -> list[dict[str, Any]]:
    """Ajoute le nom de la carte (référentiel) au libellé de chaque résultat."""
    names = ref_names.Names(conn)
    for result, card_id in zip(results, card_ids, strict=False):
        name = (names.support_card(card_id) if support else names.uma_card(card_id))["name"]
        if name:
            result["label"] = f"{result['label']} : {name}"
    return results


def search_umas(conn: sqlite3.Connection, account_id: int, query: str, limit: int) -> list[dict[str, Any]]:
    """Recherche par identifiant de carte ou par nom (carte, tenue, personnage)."""
    text = query.strip()
    if not text:
        return []
    if text.isdigit():
        where, args = "card_id = ?", [int(text)]
    else:
        where, args = ref_names.uma_card_clause("card_id", text)
    rows = conn.execute(f"SELECT card_id, rarity FROM roster_umas WHERE account_id = ? AND {where} "
                        "ORDER BY card_id LIMIT ?", (account_id, *args, limit)).fetchall()
    results = [{"kind": "owned_uma", "id": r["card_id"], "label": f"Uma possédée {r['card_id']}",
                "snippet": f"{r['rarity']} étoiles"} for r in rows]
    return _labelled(conn, results, [r["card_id"] for r in rows])


def search_supports(conn: sqlite3.Connection, account_id: int, query: str, limit: int) -> list[dict[str, Any]]:
    """Recherche par identifiant de carte support ou par nom (carte, titre, personnage)."""
    text = query.strip()
    if not text:
        return []
    if text.isdigit():
        where, args = "support_card_id = ?", [int(text)]
    else:
        where, args = ref_names.support_card_clause("support_card_id", text)
    rows = conn.execute(f"SELECT support_card_id, limit_break_count, level FROM roster_supports "
                        f"WHERE account_id = ? AND {where} ORDER BY support_card_id LIMIT ?",
                        (account_id, *args, limit)).fetchall()
    results = [{"kind": "owned_support", "id": r["support_card_id"], "label": f"Carte support {r['support_card_id']}",
                "snippet": f"niveau {r['level']}, {r['limit_break_count']} limit break(s)"} for r in rows]
    return _labelled(conn, results, [r["support_card_id"] for r in rows], support=True)


def search_veterans(conn: sqlite3.Connection, account_id: int, query: str, limit: int) -> list[dict[str, Any]]:
    """Recherche par identifiant (vétéran ou carte), par nom de la carte ou dans la note d'annotation."""
    text = query.strip()
    if not text:
        return []
    if text.isdigit():
        rows = conn.execute(f"{VETERAN_SELECT} WHERE v.account_id = ? AND (v.trained_chara_id = ? OR v.card_id = ?) "
                            "ORDER BY v.trained_chara_id LIMIT ?", (account_id, int(text), int(text), limit))
    else:
        clause, params = ref_names.uma_card_clause("v.card_id", text)
        rows = conn.execute(f"{VETERAN_SELECT} WHERE v.account_id = ? AND (n.note LIKE ? ESCAPE '\\' OR {clause}) "
                            "ORDER BY v.trained_chara_id LIMIT ?",
                            (account_id, f"%{_escape_like(text)}%", *params, limit))
    rows = rows.fetchall()
    results = [{"kind": "veteran", "id": r["trained_chara_id"],
                "label": (f"Vétérane saisie par capture du {r['cap_captured_at']} (carte {r['card_id']})"
                          if is_capture(r) else f"Vétéran {r['trained_chara_id']} (carte {r['card_id']})"),
                "snippet": (r["note"] or "")[:200] or f"score {r['rank_score']}"} for r in rows]
    return _labelled(conn, results, [r["card_id"] for r in rows])


# Annotations

def annotate_veteran(conn: sqlite3.Connection, account_id: int, trained_chara_id: Any,
                     changes: dict[str, Any]) -> dict[str, Any]:
    """Pose ou modifie l'annotation d'un vétéran du compte. changes : tags (liste, remplace les étiquettes),
    note (texte). Seuls les champs présents changent. Le rattachement à une préparation passe par les outils de
    préparation (prep_attach_veteran, table prep_run_veterans, qui fait foi) : roster_veteran_notes.prep_id est
    obsolète, ni lue ni écrite."""
    trained_id = _ident(trained_chara_id, "Vétéran")
    if not conn.execute("SELECT 1 FROM roster_veterans WHERE account_id = ? AND trained_chara_id = ?",
                        (account_id, trained_id)).fetchone():
        raise NotFound("Vétéran introuvable dans ce compte")
    values: dict[str, Any] = {}
    if "tags" in changes:
        tags = changes["tags"]
        if not isinstance(tags, list) or any(t not in TAGS for t in tags):
            raise ToolError(f"tags : liste d'étiquettes attendue parmi {', '.join(TAGS)}")
        values.update({t: int(t in tags) for t in TAGS})
    if "note" in changes:
        note = changes["note"]
        if not isinstance(note, str) or len(note) > NOTE_MAX:
            raise ToolError(f"note : texte de {NOTE_MAX} caractères au plus attendu")
        values["note"] = note
    if not values:
        raise ToolError("Rien à modifier : indiquer tags ou note")
    cols = list(values)
    conn.execute(
        f"INSERT INTO roster_veteran_notes (account_id, trained_chara_id, {', '.join(cols)}) "
        f"VALUES (?, ?, {', '.join('?' for _ in cols)}) ON CONFLICT (account_id, trained_chara_id) DO UPDATE SET "
        f"{', '.join(f'{c} = excluded.{c}' for c in cols)}, updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')",
        (account_id, trained_id, *values.values()))
    row = conn.execute(f"{VETERAN_SELECT} WHERE v.account_id = ? AND v.trained_chara_id = ?",
                       (account_id, trained_id)).fetchone()
    return {"id": trained_id, "annotation": _annotation(row)}


# État du roster

def roster_status(conn: sqlite3.Connection, account_id: int) -> dict[str, Any]:
    """Volumes et fraîcheur de chaque famille."""
    def count(sql: str) -> int:
        return conn.execute(sql, (account_id,)).fetchone()[0]

    umas = freshness(conn, account_id, "umas")
    supports = freshness(conn, account_id, "supports")
    veterans = freshness(conn, account_id, "veterans")
    last = conn.execute("SELECT id, imported_at, origin, summary FROM roster_imports WHERE account_id = ? "
                        "ORDER BY id DESC LIMIT 1", (account_id,)).fetchone()
    return {
        "umas": {**umas, "count": count("SELECT COUNT(*) FROM roster_umas WHERE account_id = ?")},
        "supports": {**supports, "count": count("SELECT COUNT(*) FROM roster_supports WHERE account_id = ?")},
        "veterans": {**veterans,
                     "in_game": count("SELECT COUNT(*) FROM roster_veterans WHERE account_id = ? AND left_at IS NULL "
                                      "AND source <> 'capture'"),
                     "left": count("SELECT COUNT(*) FROM roster_veterans WHERE account_id = ? "
                                   "AND left_at IS NOT NULL AND source <> 'capture'")},
        "captures": captures_status(conn, account_id),
        "imports": count("SELECT COUNT(*) FROM roster_imports WHERE account_id = ?"),
        "last_import": None if last is None else {
            "id": last["id"], "imported_at": last["imported_at"], "origin": last["origin"],
            "changes": json.loads(last["summary"]).get("changes")},
    }


def captures_status(conn: sqlite3.Connection, account_id: int) -> dict[str, Any]:
    """Vétéranes saisies par capture : nombres par état et bilan du dernier rapprochement (dernier import du
    fichier des vétérans qui en a fait un)."""
    out: dict[str, Any] = captures.counts(conn, account_id)
    last = None
    for row in conn.execute("SELECT id, imported_at, summary FROM roster_imports WHERE account_id = ? "
                            "AND trained_sha256 IS NOT NULL ORDER BY id DESC LIMIT 20", (account_id,)):
        block = json.loads(row["summary"]).get("captures")
        if block:
            last = {"import_id": row["id"], "imported_at": row["imported_at"], "message": block.get("message"),
                    "replaced": [{"id": r["id"], "veteran_id": r["veteran_id"]} for r in block.get("replaced", [])],
                    "unmatched": [r["id"] for r in block.get("unmatched", [])],
                    "ambiguous": [r["id"] for r in block.get("ambiguous", [])]}
            break
    out["last_check"] = last
    return out
