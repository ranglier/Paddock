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

STATUS = {"counts": "données du jeu", "wit_only_chance": "heuristique"}

RULE = ("planned : skills prévus d'office (obligatoires de la règle de conservation, achats, et ce qu'une liste « au "
        "moins n » impose au minimum) dont un effet est une récupération d'endurance (valeur positive), sans doublon ; "
        "de deux niveaux d'un même skill, le plus haut seulement. planned_max : toutes les listes prises en entier. "
        "spare = planned - needs, null si needs change selon les cas de la condition. wit_only_chance : chance que "
        "needs skills donnés partent tous au seul test de Wit, max(0,20 ; 1 - 90 / Wit)^needs, null sans cible de Wit, "
        "sans spare ou s'il est négatif ; ni la position ni les autres conditions n'y entrent.")


def _planned(keep_rule: list[dict[str, Any]],
             purchases: list[dict[str, Any]]) -> tuple[list[int], set[int], list[tuple[list[int], int]]]:
    """Skills nommés (règle puis achats, sans doublon), ceux prévus d'office, et les listes au choix avec leur n."""
    every, sure, choices = [], [], []
    for cond in keep_rule:
        ids = cond.get("skill_ids") or []
        if not ids:
            continue
        every += ids
        if cond.get("min", len(ids)) >= len(ids):
            sure += ids
        else:
            choices.append((ids, cond["min"]))
    bought = [s["skill_id"] for cat in sorted(purchases, key=lambda p: p["rank"]) for s in cat["skills"]]
    return list(dict.fromkeys(every + bought)), set(sure + bought), choices


def _levels(conn: sqlite3.Connection, skill_ids: list[int]) -> dict[int, tuple[int, int]]:
    """Skill connu du référentiel -> (skill commun à ses niveaux, niveau) : même group_id et grade_value croissant,
    comme rules.covering ; sans niveau établi, le skill est seul."""
    marks = ",".join("?" * len(skill_ids))
    return {r["id"]: (r["group_id"], r["grade_value"]) if r["group_id"] is not None and (r["grade_value"] or 0) > 0
            else (-r["id"], 0) for r in conn.execute(
                f"SELECT id, group_id, grade_value FROM ref_skills WHERE id IN ({marks}) AND retired_at IS NULL",
                skill_ids)}


def _recovery(conn: sqlite3.Connection, skill_id: int) -> dict[str, Any] | None:
    """None : aucun effet de récupération. plain : récupération sur soi et rien d'autre (sinon le compte par le jeu
    n'est pas établi) ; flags : drapeaux de la condition des seuls blocs de la récupération, None si inconnue."""
    effects = conn.execute("SELECT idx, ability_type, value_raw, target_type FROM ref_skill_effects "
                           "WHERE skill_id = ? AND retired_at IS NULL", (skill_id,)).fetchall()
    heals = [e for e in effects if e["ability_type"] == HEAL_EFFECT and (e["value_raw"] or 0) > 0]
    if not heals:
        return None
    idx = {e["idx"] for e in heals}
    blocks = [(r["precondition"], r["condition"]) for r in conn.execute(
        "SELECT idx, precondition, condition FROM ref_skill_conditions WHERE skill_id = ? AND retired_at IS NULL "
        "ORDER BY idx", (skill_id,)) if r["idx"] in idx]
    return {"plain": len(heals) == len(effects) and all(e["target_type"] == SELF_TARGET for e in heals),
            "flags": ref_conditions.profile(blocks) if blocks else None}


def _imposed(choices: list[tuple[list[int], int]], levels: dict[int, tuple[int, int]], heals: set[int],
             sure: set[int]) -> int:
    """Récupérations que les listes « au moins n » imposent en plus de celles prévues d'office, au minimum : les
    autres skills de la liste d'abord, puis le moins de skills de récupération possible (un niveau haut remplit aussi la
    place des niveaux bas). Deux listes qui partagent une récupération ne s'ajoutent pas."""
    found = []
    for ids, minimum in choices:
        places: dict[int, int] = {}
        for skill_id in ids:
            key = levels.get(skill_id, (None, 0))[0]
            if key in heals and key not in sure:
                places[key] = places.get(key, 0) + 1
        left, count = minimum - (len(ids) - sum(places.values())), 0
        for size in sorted(places.values(), reverse=True):
            if left > 0:
                left, count = left - size, count + 1
        found.append((count, set(places)))
    total, used = 0, set()
    for count, keys in sorted(found, key=lambda f: -f[0]):
        if not keys & used:
            total, used = total + count, used | keys
    return total


def _heal_facts(conn: sqlite3.Connection, names: common.Names, keep_rule: list[dict[str, Any]],
                purchases: list[dict[str, Any]]) -> dict[str, Any]:
    planned, sure_ids, choices = _planned(keep_rule, purchases)
    levels = _levels(conn, planned)
    recoveries = {s: found for s in planned if s in levels and (found := _recovery(conn, s))}
    heals = {levels[s][0] for s in recoveries}
    sure = {levels[s][0] for s in recoveries if s in sure_ids}
    kept: dict[int, int] = {}      # un skill par groupe : le plus haut niveau, prévu d'office de préférence
    for s in recoveries:
        key = levels[s][0]
        if key not in kept or (s in sure_ids, levels[s][1]) > (kept[key] in sure_ids, levels[kept[key]][1]):
            kept[key] = s
    counted, position, mixed = [], [], []
    counts = {"position": 0, "position_some_cases": 0, "position_unknown": 0, "unverified": 0}
    for skill_id in (s for s in recoveries if s in kept.values()):
        flags, name = recoveries[skill_id]["flags"], names.skill(skill_id) or f"skill {skill_id}"
        depends = None if flags is None else bool(flags["depends_on_position"])
        item: dict[str, Any] = {"skill_id": skill_id, "name": name, "position_dependent": depends}
        if depends:
            position.append(name)
            always = flags["position_in_all_cases"]
            counts["position" if always else "position_some_cases"] += 1
            if not always:
                item["position_in_all_cases"] = False
        counts["position_unknown"] += depends is None
        if not recoveries[skill_id]["plain"]:
            item["unverified"] = True
            counts["unverified"] += 1
            mixed.append(name)
        if levels[skill_id][0] not in sure:
            item["choice"] = True
        counted.append(item)
    doubts = []
    if mixed:
        more = f" et {len(mixed) - SHOWN_MAX} autre(s)" if len(mixed) > SHOWN_MAX else ""
        doubts.append("effet mixte ou autre cible, compte par le jeu non établi : "
                      f"{', '.join(mixed[:SHOWN_MAX])}{more}")
    unknown = sum(s not in levels for s in planned)
    if unknown:
        doubts.append(f"{unknown} skill(s) absent(s) du référentiel, non compté(s)")
    out: dict[str, Any] = {"planned": len(sure) + _imposed(choices, levels, heals, sure), "planned_max": len(counted),
                           "counted_skills": counted[:SHOWN_MAX], "position_dependent": position[:SHOWN_MAX],
                           "counts": {k: n for k, n in counts.items() if n}}
    if doubts:
        out["unverified"] = " ; ".join(doubts)
    return out


def _requirement(read: dict[str, Any]) -> dict[str, Any]:
    """Compteur lu -> needs (nombre, None s'il change selon les cas : needs_by_case) et in_all_cases s'il est faux."""
    needs = read["needs"]
    out: dict[str, Any] = {"counter": read["counter"], "needs": needs[0] if len(needs) == 1 else None}
    if len(needs) > 1:
        out["needs_by_case"] = needs
    if needs and not read["in_all_cases"]:
        out["in_all_cases"] = False
    return out


def build(conn: sqlite3.Connection, names: common.Names, card_id: int | None, keep_rule: list[dict[str, Any]],
          purchases: list[dict[str, Any]], stat_targets: dict[str, int],
          brief: bool = False) -> dict[str, Any] | None:
    """Bloc unique_chain d'une run (valeurs stockées) ; None si l'unique est inconnu ou ne porte aucun compteur de
    déclenchements. brief : sans conditions, status ni rule (cm_brief donne ces deux-là par rubrique)."""
    row = conn.execute("SELECT unique_skill_id FROM ref_uma_cards WHERE id = ? AND retired_at IS NULL",
                       (card_id,)).fetchone()
    if row is None or not row["unique_skill_id"]:
        return None
    blocks = ref_queries.skill_blocks(conn, row["unique_skill_id"])
    read = ref_conditions.counter_requirements(blocks)
    if not read["counters"]:
        return None
    # Les récupérations d'abord : seul compteur rapproché de skills prévus.
    main, *others = sorted(read["counters"], key=lambda c: c["counter"] != HEAL_COUNTER)
    wit = stat_targets.get("wiz")
    out: dict[str, Any] = {"unique": names.skill(row["unique_skill_id"]), **_requirement(main), "planned": None,
                           "planned_max": None, "spare": None, "counted_skills": [], "position_dependent": [],
                           "counts": {}, "wit_only_chance": None, "wit_used": wit, "ignores": "position"}
    if main["counter"] == HEAL_COUNTER:
        out.update(_heal_facts(conn, names, keep_rule, purchases))
        if out["needs"] is not None and main["in_all_cases"]:
            out["spare"] = out["planned"] - out["needs"]
            if wit and out["spare"] >= 0:
                out["wit_only_chance"] = round(activation.single_chance(wit) ** out["needs"], 3)
    else:
        out["unverified"] = f"skills comptés par {main['counter']} non établis : nombre prévu non calculé"
    if others:
        out["other_counters"] = [_requirement(c) for c in others]
    if read["unparsed"]:
        out["unparsed"] = read["unparsed"]
    if not brief:
        out["conditions"] = [f"{pre} puis {cond}" if pre else cond for pre, cond in blocks]
        out.update(status=STATUS, rule=RULE)
    return out
