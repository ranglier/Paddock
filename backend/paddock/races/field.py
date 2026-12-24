"""« Face au peloton » : stats des fiches adverses relevées, à lire à côté des cibles d'une run.

Médiane, minimum, maximum et effectif, rien d'autre : ni note, ni comparaison commentée. Les débuffeuses sont exclues
par défaut (leurs stats ne se comparent pas à celles d'une coureuse), leur nombre est annoncé. Le biais est toujours
écrit : ces fiches sont celles que le joueur a ouvertes, pas un tirage. Contrat : docs/fr/releves-course.md.
"""

from __future__ import annotations

import sqlite3
from statistics import median
from typing import Any

from paddock.core.toolkit import ToolError
from paddock.prep import common, team
from paddock.prep import model as prep_model

NAME_MAX = 60
PREPARATIONS_MAX = 20    # préparations nommées dans l'agrégat d'une cible
SURFACE_LABELS = {"turf": "Gazon", "dirt": "Terre"}
CATEGORY_LABELS = {"sprint": "Sprint", "mile": "Mile", "medium": "Medium", "long": "Long"}
HAS_STATS = "(" + " OR ".join(f"o.{s} IS NOT NULL" for s in common.STATS) + ")"


def _sheets(conn: sqlite3.Connection, account_id: int, prep_ids: list[int]) -> list[sqlite3.Row]:
    marks = ", ".join("?" for _ in prep_ids)
    return conn.execute(f"SELECT o.*, e.preparation_id, e.held_on FROM race_opponents o "
                        f"JOIN race_entries e ON e.id = o.entry_id WHERE o.account_id = ? AND e.account_id = ? "
                        f"AND e.preparation_id IN ({marks})", (account_id, account_id, *prep_ids)).fetchall()


def _number(value: float) -> int | float:
    return int(value) if value == int(value) else value


def _stat(rows: list[sqlite3.Row], stat: str) -> dict[str, Any] | None:
    values = [r[stat] for r in rows if r[stat] is not None]
    if not values:
        return None
    return {"min": min(values), "median": _number(median(values)), "max": max(values), "count": len(values)}


def _usable(rows: list[sqlite3.Row], include_debuffers: bool) -> tuple[list[sqlite3.Row], list[sqlite3.Row]]:
    """Fiches retenues (rôle), puis celles d'entre elles qui portent au moins une stat."""
    kept = [r for r in rows if include_debuffers or r["role"] != "debuffer"]
    return kept, [r for r in kept if any(r[s] is not None for s in common.STATS)]


def _block(rows: list[sqlite3.Row], include_debuffers: bool, head: dict[str, Any]) -> dict[str, Any]:
    kept, read = _usable(rows, include_debuffers)
    out = {**head, "count": len(read), **{s: _stat(read, s) for s in common.STATS},
           "last_entry_date": max((r["held_on"] for r in read), default=None),
           "bias": "fiches ouvertes par le joueur ; débuffeuses " + ("comprises" if include_debuffers else "exclues"),
           "by_role_excluded": {} if include_debuffers else {"debuffer": len(rows) - len(kept)}}
    if len(kept) > len(read):
        out["without_stats"] = len(kept) - len(read)
    return out


class Target:
    """Cible d'une préparation : surface et catégorie (comme le bloc team), distance, nom court."""

    def __init__(self, conn: sqlite3.Connection, account_id: int, prep: sqlite3.Row) -> None:
        target = prep_model.Reader(conn, account_id).target(prep)
        cm = target["cm"] or {}
        self.key = team.team_target(target)
        self.distance = target["description"]["distance"] or cm.get("distance")
        name = cm.get("name") or prep["title"]
        self.title = name if len(name) <= NAME_MAX else name[:NAME_MAX - 1].rstrip() + "…"
        self.name = f"{self.title}, {self.distance} m" if self.distance else self.title


def of_preparation(conn: sqlite3.Connection, account_id: int, preparation_id: Any,
                   include_debuffers: bool = False) -> dict[str, Any]:
    prep = prep_model.prep_row(conn, account_id, preparation_id)
    head = {"from": Target(conn, account_id, prep).name, "preparation_id": prep["id"], "same_preparation": True}
    return _block(_sheets(conn, account_id, [prep["id"]]), include_debuffers, head)


def of_target(conn: sqlite3.Connection, account_id: int, target: Any,
              include_debuffers: bool = False) -> dict[str, Any]:
    """Toutes les préparations du compte dont la cible a cette surface et cette catégorie de distance."""
    if not isinstance(target, dict) or set(target) != {"surface", "distance_category"}:
        raise ToolError("target : surface et distance_category attendues, toutes les deux")
    wanted = {"surface": common.canonical(target["surface"], common.SURFACES, "target.surface"),
              "distance_category": common.canonical(target["distance_category"], common.DISTANCE_CATEGORIES,
                                                    "target.distance_category")}
    found = {}
    for prep in conn.execute("SELECT * FROM prep_preparations p WHERE account_id = ? AND EXISTS (SELECT 1 FROM "
                             "race_entries e WHERE e.preparation_id = p.id AND e.account_id = p.account_id) "
                             "ORDER BY id DESC", (account_id,)).fetchall():
        info = Target(conn, account_id, prep)
        if info.key == wanted:
            found[prep["id"]] = info
    rows = _sheets(conn, account_id, list(found)) if found else []
    read = _usable(rows, include_debuffers)[1]
    named = [{"id": i, "title": t.title, "distance": t.distance,
              "count": sum(r["preparation_id"] == i for r in read)} for i, t in found.items()]
    named = [p for p in named if p["count"]]
    where = f"{SURFACE_LABELS[wanted['surface']]}, {CATEGORY_LABELS[wanted['distance_category']]}"
    head = {"from": f"{len(named)} préparation{'s' if len(named) > 1 else ''} : {where}", "target": wanted}
    return {**_block(rows, include_debuffers, head), "preparations": named[:PREPARATIONS_MAX],
            "preparations_total": len(named)}


def for_run(conn: sqlite3.Connection, account_id: int, preparation_id: int) -> dict[str, Any] | None:
    """Bloc servi avec une run : fiches de sa préparation ; si aucune n'est utilisable, celles d'une autre préparation
    du compte de même surface et même catégorie de distance (même distance d'abord, puis entrée la plus récente), ce
    que note dit, avec le décompte des fiches propres écartées. None sans aucune fiche."""
    own = of_preparation(conn, account_id, preparation_id)
    if own["count"]:
        return own
    unusable = {"debuffer": own["by_role_excluded"]["debuffer"], "without_stats": own.get("without_stats", 0)}
    has_own = any(unusable.values())
    here = Target(conn, account_id, prep_model.prep_row(conn, account_id, preparation_id))
    found = _nearest(conn, account_id, preparation_id, here)
    if found is None:
        return own if has_own else None
    other_id, distance = found
    if here.distance and here.distance == distance:
        note = "autre préparation, même distance"
    elif here.distance and distance:
        note = "autre préparation, autre distance : ordre de grandeur seulement"
    else:
        note = "autre préparation, distance non renseignée : ordre de grandeur seulement"
    out = {**of_preparation(conn, account_id, other_id), "same_preparation": False, "note": note}
    return {**out, "own_unusable": unusable} if has_own else out


def _nearest(conn: sqlite3.Connection, account_id: int, preparation_id: int,
             here: Target) -> tuple[int, int | None] | None:
    """Autre préparation à fiches utilisables, de même surface et même catégorie : (identifiant, distance)."""
    if None in here.key.values():
        return None
    others = conn.execute(
        "SELECT e.preparation_id FROM race_opponents o JOIN race_entries e ON e.id = o.entry_id "
        f"WHERE o.account_id = ? AND e.account_id = ? AND e.preparation_id <> ? AND o.role <> 'debuffer' "
        f"AND {HAS_STATS} GROUP BY e.preparation_id ORDER BY MAX(e.held_on) DESC, e.preparation_id DESC",
        (account_id, account_id, preparation_id)).fetchall()
    latest = None
    for row in others:
        there = Target(conn, account_id, prep_model.prep_row(conn, account_id, row["preparation_id"]))
        if there.key != here.key:
            continue
        if here.distance and there.distance == here.distance:
            return row["preparation_id"], there.distance
        latest = latest or (row["preparation_id"], there.distance)
    return latest
