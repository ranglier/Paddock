"""Chaîne de l'unique d'une run (bloc unique_chain) : les déclenchements de skills que la condition de l'unique exige,
face aux skills prévus par la run (règle de conservation et achats).

Origine : un unique qui demande trois récupérations, une run qui en prévoyait exactement trois, dont une à condition de
place ; rien ne reliait ces faits. Le bloc les compte et les nomme, sans appréciation. Seul activate_count_heal est
rapproché de skills prévus (effet de récupération du référentiel) ; pour les autres compteurs, les skills comptés ne
sont pas établis : le bloc donne le nombre demandé et le dit. Contrat : docs/fr/preparations.md.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from paddock.calc import activation
from paddock.prep import common
from paddock.ref import conditions as ref_conditions
from paddock.ref import queries as ref_queries

HEAL_COUNTER = "activate_count_heal"
HEAL_EFFECT = 9       # ability_type « Récupération d'endurance » (paddock.ref.queries.EFFECT_TYPES)
SELF_TARGET = 1
SHOWN_MAX = 12        # skills comptés listés ; planned donne toujours le nombre entier

RULE = ("planned : skills de la règle de conservation et des achats dont un effet est une récupération d'endurance "
        "(valeur positive), sans doublon ; de deux niveaux d'un même skill, le plus haut seulement. "
        "wit_only_chance : chance que needs skills donnés partent tous au seul test de Wit, "
        "max(0,20 ; 1 - 90 / Wit)^needs, null sans cible de Wit ou si planned est inférieur à needs "
        "(heuristique) ; ni la position ni les autres conditions n'y entrent.")


def _planned(keep_rule: list[dict[str, Any]], purchases: list[dict[str, Any]]) -> tuple[list[int], set[int]]:
    """Skills prévus (règle puis achats, sans doublon) et ceux qui ne viennent que d'une liste « au moins n »."""
    sure = [s for cond in keep_rule for s in cond.get("skill_ids") or []
            if cond.get("min", len(cond["skill_ids"])) >= len(cond["skill_ids"])]
    sure += [s["skill_id"] for cat in sorted(purchases, key=lambda p: p["rank"]) for s in cat["skills"]]
    every = [s for cond in keep_rule for s in cond.get("skill_ids") or []] + sure
    return list(dict.fromkeys(every)), set(every) - set(sure)


def _highest_levels(conn: sqlite3.Connection, skill_ids: list[int]) -> tuple[list[int], int]:
    """Skills connus du référentiel, sans ceux dont un niveau supérieur (même group_id, grade_value plus grand, comme
    rules.covering) est aussi prévu ; et le nombre de skills inconnus."""
    marks = ",".join("?" * len(skill_ids))
    rows = {r["id"]: r for r in conn.execute(
        f"SELECT id, group_id, grade_value FROM ref_skills WHERE id IN ({marks}) AND retired_at IS NULL", skill_ids)}
    best: dict[int, int] = {}
    for row in rows.values():
        if row["group_id"] is not None and (row["grade_value"] or 0) > 0:
            best[row["group_id"]] = max(best.get(row["group_id"], 0), row["grade_value"])
    kept = [s for s in skill_ids if s in rows
            and not 0 < (rows[s]["grade_value"] or 0) < best.get(rows[s]["group_id"], 0)]
    return kept, sum(s not in rows for s in skill_ids)


def _recovery(conn: sqlite3.Connection, skill_id: int) -> bool | None:
    """None : aucun effet de récupération ; True : récupération sur soi et rien d'autre ; False : effet mixte ou autre
    cible, dont le compte par le jeu n'est pas établi."""
    effects = conn.execute("SELECT ability_type, value_raw, target_type FROM ref_skill_effects "
                           "WHERE skill_id = ? AND retired_at IS NULL", (skill_id,)).fetchall()
    heals = [e for e in effects if e["ability_type"] == HEAL_EFFECT and (e["value_raw"] or 0) > 0]
    if not heals:
        return None
    return len(heals) == len(effects) and all(e["target_type"] == SELF_TARGET for e in heals)


def _heal_facts(conn: sqlite3.Connection, names: common.Names, keep_rule: list[dict[str, Any]],
                purchases: list[dict[str, Any]]) -> dict[str, Any]:
    planned, optional = _planned(keep_rule, purchases)
    known, unknown = _highest_levels(conn, planned)
    counted, position, mixed, loose = [], [], [], 0
    for skill_id in known:
        plain = _recovery(conn, skill_id)
        if plain is None:
            continue
        flags = names.skill_condition(skill_id)["flags"]   # None : condition inconnue, position_dependent aussi
        name = names.skill(skill_id) or f"skill {skill_id}"
        item: dict[str, Any] = {"skill_id": skill_id, "name": name,
                                "position_dependent": None if flags is None else bool(flags["depends_on_position"])}
        if item["position_dependent"]:
            position.append(name)
            if not flags["position_in_all_cases"]:
                item["position_in_all_cases"] = False
        if not plain:
            item["unverified"] = True
            mixed.append(name)
        loose += skill_id in optional
        counted.append(item)
    doubts = []
    if mixed:
        shown = ", ".join(mixed[:SHOWN_MAX]) + (f" et {len(mixed) - SHOWN_MAX} autre(s)" if len(mixed) > SHOWN_MAX
                                                 else "")
        doubts.append(f"effet mixte ou autre cible, compte par le jeu non établi : {shown}")
    if loose:
        doubts.append(f"{loose} pris dans une liste « au moins n », comptée en entier")
    if unknown:
        doubts.append(f"{unknown} skill(s) absent(s) du référentiel, non compté(s)")
    out: dict[str, Any] = {"planned": len(counted), "counted_skills": counted[:SHOWN_MAX],
                           "position_dependent": position[:SHOWN_MAX]}
    if len(position) > SHOWN_MAX:
        out["position_dependent_total"] = len(position)
    if doubts:
        out["unverified"] = " ; ".join(doubts)
    return out


def build(conn: sqlite3.Connection, names: common.Names, card_id: int | None, keep_rule: list[dict[str, Any]],
          purchases: list[dict[str, Any]], stat_targets: dict[str, int],
          brief: bool = False) -> dict[str, Any] | None:
    """Bloc unique_chain d'une run (valeurs stockées) ; None si l'unique est inconnu ou ne dépend d'aucun
    déclenchement de skill. brief : sans rule ni conditions (cm_brief les donne ailleurs)."""
    row = conn.execute("SELECT unique_skill_id FROM ref_uma_cards WHERE id = ? AND retired_at IS NULL",
                       (card_id,)).fetchone()
    if row is None or not row["unique_skill_id"]:
        return None
    unique_id = row["unique_skill_id"]
    blocks = ref_queries.skill_blocks(conn, unique_id)
    read = ref_conditions.counter_requirements(blocks)
    if not read["needs"] and not read["unparsed"]:
        return None
    counter, needs = read["needs"][0] if read["needs"] else (None, None)
    wit = stat_targets.get("wiz")
    out: dict[str, Any] = {"unique": names.skill(unique_id), "counter": counter, "needs": needs, "planned": None,
                           "spare": None, "counted_skills": [], "position_dependent": [], "wit_only_chance": None,
                           "wit_used": wit, "status": "heuristique", "ignores": "position"}
    if counter == HEAL_COUNTER:
        out.update(_heal_facts(conn, names, keep_rule, purchases))
        out["spare"] = out["planned"] - needs
        if wit and out["spare"] >= 0:
            out["wit_only_chance"] = round(activation.single_chance(wit) ** needs, 3)
    elif counter:
        out["unverified"] = f"skills comptés par {counter} non établis : nombre prévu non calculé"
    if counter and not read["in_all_cases"]:
        out["in_all_cases"] = False
    if len(read["needs"]) > 1:
        out["other_needs"] = [f"{name}>={minimum}" for name, minimum in read["needs"][1:]]
    if read["unparsed"]:
        out["unparsed"] = read["unparsed"]
    if not brief:
        out["conditions"] = [f"{pre} puis {cond}" if pre else cond for pre, cond in blocks]
        out["rule"] = RULE
    return out
