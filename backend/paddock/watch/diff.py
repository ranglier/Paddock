"""Comparaison de deux fichiers master.mdb (ancien, nouveau), en lecture seule.

Pour chaque table suivie : lignes ajoutées, supprimées, modifiées (clé primaire, colonnes changées avec anciennes et
nouvelles valeurs), en exemples bornés et en nombres exacts. Générique : toute table SQLite ayant une clé primaire.
La sortie liste aussi les objets touchés par type (skill, support_card, uma, factor), pour la base de connaissance.

Commande : python -m paddock.watch.diff ancien.mdb nouveau.mdb [--tables a,b | --all] [--max-samples N]
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from collections.abc import Callable, Iterable, Sequence
from urllib.parse import quote

from paddock.watch.alerts import ANNOUNCEMENTS_URL, create_alert

# Tables qui portent l'équilibrage ; noms et clés vérifiés sur le master.mdb Global de décembre 2026.
DEFAULT_TABLES = (
    "skill_data",                     # clé id
    "single_mode_skill_need_point",   # clé id (= identifiant de skill)
    "support_card_effect_table",      # clé (id, type), id = carte support
    "support_card_unique_effect",     # clé id (= carte support)
    "single_mode_hint_gain",          # clé id ; support_card_id
    "available_skill_set",            # clé id ; available_skill_set_id, skill_id
    "card_data",                      # clé id (= uma, une tenue)
    "succession_factor",              # clé factor_id
)
MAX_SAMPLES = 50
MAX_OBJECT_IDS = 5000
MAX_TEXT = 200
# Bornes plus serrées pour le détail d'une alerte, stocké en base.
ALERT_SAMPLES = 10
ALERT_OBJECT_IDS = 500

Row = dict[str, Any]
Rule = tuple[str, str, Callable[[Row], bool] | None]
# Objet touché par une ligne : (type, colonne portant l'identifiant, condition facultative).
OBJECT_RULES: dict[str, list[Rule]] = {
    "skill_data": [("skill", "id", None)],
    "single_mode_skill_need_point": [("skill", "id", None)],
    "support_card_effect_table": [("support_card", "id", None)],
    "support_card_unique_effect": [("support_card", "id", None)],
    # hint_gain_type 0 : hint_value_1 est un identifiant de skill (relevé empirique sur le fichier de décembre 2026 :
    # toutes ces valeurs existent dans skill_data).
    "single_mode_hint_gain": [("support_card", "support_card_id", None),
                              ("skill", "hint_value_1", lambda r: r.get("hint_gain_type") == 0)],
    # Ensemble de skills d'une uma : rattaché aux uma par card_data.available_skill_set_id (voir _resolve_sets).
    "available_skill_set": [("skill", "skill_id", None), ("skill_set", "available_skill_set_id", None)],
    "card_data": [("uma", "id", None)],
    "succession_factor": [("factor", "factor_id", None)],
}


def _ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def open_read_only(path: Path) -> sqlite3.Connection:
    """Ouvre un fichier SQLite sans pouvoir l'écrire ni le créer."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Fichier introuvable : {path.name}")
    conn = sqlite3.connect(f"file:{quote(str(path.resolve()))}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only = ON")
    return conn


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}


def _columns(conn: sqlite3.Connection, table: str) -> tuple[list[str], list[str]]:
    """(colonnes, colonnes de la clé primaire dans l'ordre de la clé)."""
    info = conn.execute(f"PRAGMA table_info({_ident(table)})").fetchall()
    columns = [r[1] for r in info]
    key = [r[1] for r in sorted((r for r in info if r[5]), key=lambda r: r[5])]
    return columns, key


def _load(conn: sqlite3.Connection, table: str, key: list[str], columns: list[str]) -> dict[tuple, tuple]:
    sql = f"SELECT {', '.join(_ident(c) for c in key + columns)} FROM {_ident(table)}"
    width = len(key)
    return {row[:width]: row[width:] for row in conn.execute(sql)}


def _shown(value: Any) -> Any:
    if isinstance(value, bytes):
        return f"<blob de {len(value)} octets>"
    if isinstance(value, str) and len(value) > MAX_TEXT:
        return value[:MAX_TEXT] + "…"
    return value


def _sort_key(key: tuple) -> tuple:
    return tuple((value is None, type(value).__name__, value) for value in key)


def _objects_of(table: str, row: Row, found: dict[str, set]) -> None:
    for kind, column, condition in OBJECT_RULES.get(table, ()):
        value = row.get(column)
        if value is None or (condition and not condition(row)):
            continue
        found.setdefault(kind, set()).add(value)


def _compare_table(old: sqlite3.Connection, new: sqlite3.Connection, table: str, old_tables: set[str],
                   new_tables: set[str], max_samples: int, found: dict[str, set]) -> dict[str, Any]:
    in_old, in_new = table in old_tables, table in new_tables
    result: dict[str, Any] = {"status": "compared", "primary_key": [], "added": 0, "removed": 0, "modified": 0,
                              "columns_added": [], "columns_removed": [],
                              "samples": {"added": [], "removed": [], "modified": []}, "truncated": False}
    if not in_old and not in_new:
        result["status"] = "missing_in_both"
        return result
    old_cols, old_key = _columns(old, table) if in_old else ([], [])
    new_cols, new_key = _columns(new, table) if in_new else ([], [])
    key = new_key if in_new else old_key
    if not key or (in_old and in_new and old_key != new_key):
        result["status"] = "no_primary_key" if not key else "primary_key_changed"
        result["primary_key"] = key
        return result
    result["primary_key"] = key
    if in_old and in_new:
        result["columns_added"] = [c for c in new_cols if c not in old_cols]
        result["columns_removed"] = [c for c in old_cols if c not in new_cols]
    else:
        result["status"] = "missing_in_old" if in_new else "missing_in_new"
    common = [c for c in (new_cols if in_new else old_cols) if c not in key and (not in_old or c in old_cols)
              and (not in_new or c in new_cols)]
    old_rows = _load(old, table, key, common) if in_old else {}
    new_rows = _load(new, table, key, common) if in_new else {}

    def as_row(k: tuple, values: tuple) -> Row:
        return dict(zip(key + common, k + values))

    samples = result["samples"]
    for k in sorted(new_rows.keys() - old_rows.keys(), key=_sort_key):
        result["added"] += 1
        _objects_of(table, as_row(k, new_rows[k]), found)
        if len(samples["added"]) < max_samples:
            samples["added"].append(dict(zip(key, map(_shown, k))))
    for k in sorted(old_rows.keys() - new_rows.keys(), key=_sort_key):
        result["removed"] += 1
        _objects_of(table, as_row(k, old_rows[k]), found)
        if len(samples["removed"]) < max_samples:
            samples["removed"].append(dict(zip(key, map(_shown, k))))
    for k in sorted(old_rows.keys() & new_rows.keys(), key=_sort_key):
        before, after = old_rows[k], new_rows[k]
        if before == after:
            continue
        result["modified"] += 1
        _objects_of(table, as_row(k, before), found)
        _objects_of(table, as_row(k, after), found)
        if len(samples["modified"]) < max_samples:
            changes = {c: [_shown(b), _shown(a)] for c, b, a in zip(common, before, after) if b != a}
            samples["modified"].append({"key": dict(zip(key, map(_shown, k))), "changes": changes})
    result["truncated"] = any(result[n] > len(samples[n]) for n in ("added", "removed", "modified"))
    return result


def _resolve_sets(found: dict[str, set], conns: Iterable[sqlite3.Connection]) -> None:
    """Ensembles de skills > uma (card_data.available_skill_set_id), dans l'un ou l'autre fichier."""
    sets = found.get("skill_set")
    if not sets:
        return
    resolved: set = set()
    for conn in conns:
        if "card_data" not in _tables(conn):
            continue
        columns, _ = _columns(conn, "card_data")
        if "available_skill_set_id" not in columns:
            continue
        marks = ", ".join("?" for _ in sets)
        for card_id, set_id in conn.execute(
                f"SELECT id, available_skill_set_id FROM card_data WHERE available_skill_set_id IN ({marks})",
                list(sets)):
            found.setdefault("uma", set()).add(card_id)
            resolved.add(set_id)
    left = sets - resolved
    if left:
        found["skill_set"] = left
    else:
        del found["skill_set"]


def compare(old_path: Path, new_path: Path, tables: Sequence[str] | str | None = None,
            max_samples: int = MAX_SAMPLES) -> dict[str, Any]:
    """Compare deux fichiers SQLite. tables : liste de tables, "*" pour toutes, None pour DEFAULT_TABLES.
    Renvoie {"tables": {nom: {...}}, "objects": {type: [ids]}, "objects_truncated", "changed"}.
    Ne contient aucun chemin de fichier."""
    old, new = open_read_only(Path(old_path)), open_read_only(Path(new_path))
    try:
        old_tables, new_tables = _tables(old), _tables(new)
        if tables is None:
            names = list(DEFAULT_TABLES)
        elif tables == "*":
            names = sorted(old_tables | new_tables)
        else:
            names = list(tables)
        found: dict[str, set] = {}
        results = {name: _compare_table(old, new, name, old_tables, new_tables, max(0, max_samples), found)
                   for name in names}
        _resolve_sets(found, (new, old))
    finally:
        old.close()
        new.close()
    objects = {kind: sorted(ids, key=lambda v: _sort_key((v,))) for kind, ids in sorted(found.items())}
    truncated = any(len(ids) > MAX_OBJECT_IDS for ids in objects.values())
    objects = {kind: ids[:MAX_OBJECT_IDS] for kind, ids in objects.items()}
    changed = any(t["added"] or t["removed"] or t["modified"] or t["columns_added"] or t["columns_removed"]
                  or t["status"] in ("missing_in_old", "missing_in_new", "primary_key_changed")
                  for t in results.values())
    return {"tables": results, "objects": objects, "objects_truncated": truncated, "changed": changed}


def record_reference_change(conn: sqlite3.Connection, summary: dict[str, Any],
                            now: datetime | None = None) -> int | None:
    """Alerte « référentiel modifié » à partir du résultat de compare() ; None si rien n'a changé.
    Appelée par l'import du référentiel, dans sa transaction."""
    if not summary.get("changed"):
        return None
    tables = {}
    for name, table in summary["tables"].items():
        if not (table["added"] or table["removed"] or table["modified"] or table["status"] != "compared"
                or table["columns_added"] or table["columns_removed"]):
            continue
        samples = {n: s[:ALERT_SAMPLES] for n, s in table["samples"].items()}
        cut = any(len(s) < len(table["samples"][n]) for n, s in samples.items())
        tables[name] = {**table, "samples": samples, "truncated": table["truncated"] or cut}
    objects = {kind: ids[:ALERT_OBJECT_IDS] for kind, ids in summary["objects"].items()}
    detail = {
        "tables": tables,
        "objects": objects,
        "objects_count": {kind: len(ids) for kind, ids in summary["objects"].items()},
        "objects_truncated": summary.get("objects_truncated", False) or any(
            len(ids) > ALERT_OBJECT_IDS for ids in summary["objects"].values()),
        "announcements_url": ANNOUNCEMENTS_URL,
        "message": "Référentiel modifié : vérifier les connaissances qui citent ces objets.",
    }
    return create_alert(conn, "reference_changed", detail, now)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m paddock.watch.diff",
        description="Compare deux master.mdb (lecture seule) et écrit le résultat en JSON.")
    parser.add_argument("old", type=Path, help="ancien fichier")
    parser.add_argument("new", type=Path, help="nouveau fichier")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--tables", help="tables à comparer, séparées par des virgules")
    group.add_argument("--all", action="store_true", help="toutes les tables")
    parser.add_argument("--max-samples", type=int, default=MAX_SAMPLES, help="exemples par table et par sorte")
    args = parser.parse_args(argv)
    tables: Sequence[str] | str | None = None
    if args.all:
        tables = "*"
    elif args.tables:
        tables = [t.strip() for t in args.tables.split(",") if t.strip()]
    try:
        result = compare(args.old, args.new, tables, args.max_samples)
    except (FileNotFoundError, sqlite3.DatabaseError) as exc:
        print(f"Comparaison impossible : {exc}", file=sys.stderr)
        return 2
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2, default=str)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
