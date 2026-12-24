"""Lecture des conditions de déclenchement des skills (colonnes condition_N et precondition_N de skill_data).

Syntaxe (Reference Document, section « Skills » ; statut : document) : « @ » sépare des branches alternatives (ou),
« & » des termes cumulés (et), « & » est prioritaire. Un terme est « variable opérateur entier ».

Tout ce qui suit est mécanique et factuel : on lit les noms de variables présents, sans juger un skill. Les classes
de variables (position, autre coureur, point aléatoire) reposent sur les seuls noms, listés ci-dessous et dans
docs/fr/referentiel.md.
"""

from __future__ import annotations

import operator
import re
from collections.abc import Callable, Iterable
from typing import Any

TERM = re.compile(r"([a-z_0-9]+)(==|!=|>=|<=|>|<)(-?\d+)")
OPS = {"==": operator.eq, "!=": operator.ne, ">=": operator.ge, "<=": operator.le, ">": operator.gt,
       "<": operator.lt}

# Variables d'aptitude de course ; codes établis dans master.mdb par concordance avec les descriptions des skills
# (voir docs/fr/referentiel.md) : running_style 1 Front Runner, 2 Pace Chaser, 3 Late Surger, 4 End Closer ;
# distance_type 1 Sprint, 2 Mile, 3 Medium, 4 Long ; ground_type 1 Turf, 2 Dirt.
STYLE_VAR = "running_style"
DISTANCE_VAR = "distance_type"
GROUND_VAR = "ground_type"

# Classement par le nom de la variable.
POSITION_VARS = {"order", "order_rate", "distance_diff_top", "distance_diff_top_float", "distance_diff_rate"}
POSITION_PREFIXES = ("order_rate_", "change_order_", "bashin_diff_")
OTHER_RUNNER_VARS = {"near_count", "is_surrounded", "is_overtake", "is_exist_chara_id", "same_skill_horse_count",
                     "compete_fight_count", "is_other_character_activate_advantage_skill",
                     "running_style_equal_popularity_one", "infront_near_lane_time", "is_temptation"}
OTHER_RUNNER_PREFIXES = ("bashin_diff_", "blocked_", "overtake_target", "behind_near_lane_time",
                         "temptation_opponent_", "running_style_temptation_opponent_", "running_style_count_")
TRACK_VARS = {"track_id", "rotation", "is_basis_distance", "is_dirtgrade", "grade"}
ENVIRONMENT_VARS = {"season", "weather", "ground_condition", "time"}
# Déclenchements de skills : activate_count_* les compte ; is_activate_* en dépend sans donner de nombre (non lu).
COUNTER_PREFIX = "activate_count_"
ACTIVATION_PREFIXES = (COUNTER_PREFIX, "is_activate_")

Term = tuple[str, str, int]


def parse_branch(text: str) -> list[Term | str]:
    """Termes d'une branche ; un terme illisible est gardé tel quel (chaîne)."""
    terms: list[Term | str] = []
    for raw in text.split("&"):
        raw = raw.strip()
        if not raw:
            continue
        match = TERM.fullmatch(raw)
        terms.append((match.group(1), match.group(2), int(match.group(3))) if match else raw)
    return terms


def parse(condition: str | None) -> list[list[Term | str]]:
    """Branches alternatives d'une condition ; liste vide si la condition est vide."""
    if not condition:
        return []
    return [parse_branch(b) for b in condition.split("@") if b.strip()]


def effective_branches(precondition: str | None, condition: str | None) -> list[list[Term | str]]:
    """Branches de « précondition et condition » : chaque branche de l'une combinée à chaque branche de l'autre."""
    pre = parse(precondition) or [[]]
    cond = parse(condition) or [[]]
    return [p + c for p in pre for c in cond]


def variables(texts: Iterable[str | None]) -> list[str]:
    found: set[str] = set()
    for text in texts:
        for branch in parse(text):
            found.update(t[0] for t in branch if isinstance(t, tuple))
    return sorted(found)


def required_values(blocks: Iterable[tuple[str | None, str | None]], var: str) -> list[int] | None:
    """Valeurs de var exigées (var==x) par toutes les branches de tous les blocs ; None si une branche n'en exige
    pas. Une liste de plusieurs valeurs veut dire « l'une de ces valeurs »."""
    values: set[int] = set()
    seen = False
    for pre, cond in blocks:
        for branch in effective_branches(pre, cond):
            seen = True
            own = {t[2] for t in branch if isinstance(t, tuple) and t[0] == var and t[1] == "=="}
            if not own:
                return None
            values |= own
    return sorted(values) if seen else None


def branch_conflicts(branch: list[Term | str], constraints: dict[str, int]) -> list[str]:
    """Termes de la branche contredits par les contraintes (variable -> valeur fixée)."""
    conflicts = []
    for term in branch:
        if isinstance(term, tuple) and term[0] in constraints and not OPS[term[1]](constraints[term[0]], term[2]):
            conflicts.append(f"{term[0]}{term[1]}{term[2]}")
    return conflicts


def satisfiable(blocks: Iterable[tuple[str | None, str | None]], constraints: dict[str, int]) -> dict[str, Any]:
    """Un bloc au moins a-t-il une branche que les contraintes ne contredisent pas ? Les variables absentes des
    contraintes sont réputées pouvoir prendre n'importe quelle valeur. conflicts : termes contredits, s'il n'y a
    aucune branche possible."""
    conflicts: list[str] = []
    for pre, cond in blocks:
        for branch in effective_branches(pre, cond):
            found = branch_conflicts(branch, constraints)
            if not found:
                return {"compatible": True, "conflicts": []}
            conflicts.extend(c for c in found if c not in conflicts)
    return {"compatible": not conflicts, "conflicts": conflicts}


def _is_position(var: str) -> bool:
    return var in POSITION_VARS or var.startswith(POSITION_PREFIXES)


def _is_other_runner(var: str) -> bool:
    return var in OTHER_RUNNER_VARS or var.startswith(OTHER_RUNNER_PREFIXES)


def _is_random(var: str) -> bool:
    return "random" in var


def in_all_cases(blocks: Iterable[tuple[str | None, str | None]], belongs: Callable[[str], bool]) -> bool:
    """Chaque branche (« @ ») de chaque bloc porte-t-elle une variable de la classe ? Faux si une seule s'en passe."""
    branches = [b for pre, cond in blocks for b in effective_branches(pre, cond)]
    return bool(branches) and all(any(isinstance(t, tuple) and belongs(t[0]) for t in b) for b in branches)


def counter_requirements(blocks: Iterable[tuple[str | None, str | None]]) -> dict[str, Any]:
    """Déclenchements de skills exigés par une condition (termes activate_count_*).

    counters : par compteur, dans l'ordre de lecture, needs (minimums distincts d'une branche ou d'un bloc à l'autre,
    termes >= ou > ; vide si aucun terme ne donne un minimum) et in_all_cases (faux si une branche ou un bloc n'en donne
    pas) ; unparsed : termes illisibles, et termes de déclenchement qui ne donnent pas un minimum."""
    cases: list[dict[str, int]] = []
    names: list[str] = []
    unparsed: list[str] = []
    for branch in (b for pre, cond in blocks for b in effective_branches(pre, cond)):
        case: dict[str, int] = {}
        for term in branch:
            raw = term if isinstance(term, str) else f"{term[0]}{term[1]}{term[2]}"
            if isinstance(term, tuple):
                if not term[0].startswith(ACTIVATION_PREFIXES):
                    continue
                if term[0].startswith(COUNTER_PREFIX):
                    if term[0] not in names:
                        names.append(term[0])
                    minimum = {">=": term[2], ">": term[2] + 1}.get(term[1], 0)
                    if minimum >= 1:
                        case[term[0]] = max(minimum, case.get(term[0], 0))
                        continue
            if raw not in unparsed:
                unparsed.append(raw)
        cases.append(case)
    return {"counters": [{"counter": name, "needs": list(dict.fromkeys(c[name] for c in cases if name in c)),
                          "in_all_cases": all(name in c for c in cases)} for name in names], "unparsed": unparsed}


def profile(blocks: list[tuple[str | None, str | None]]) -> dict[str, Any]:
    """Classe de fiabilité factuelle d'une condition : variables présentes et drapeaux dérivés de leurs noms."""
    names = variables(t for block in blocks for t in block)
    return {
        "variables": names,
        "depends_on_position": sorted(v for v in names if _is_position(v)),
        "depends_on_other_runner": sorted(v for v in names if _is_other_runner(v)),
        "position_in_all_cases": in_all_cases(blocks, _is_position),
        "other_runner_in_all_cases": in_all_cases(blocks, _is_other_runner),
        "random_point": sorted(v for v in names if _is_random(v)),
        "track_or_course": sorted(v for v in names if v in TRACK_VARS),
        "race_environment": sorted(v for v in names if v in ENVIRONMENT_VARS),
        "style_required": required_values(blocks, STYLE_VAR),
        "distance_required": required_values(blocks, DISTANCE_VAR),
        "surface_required": required_values(blocks, GROUND_VAR),
        "rule": "Drapeaux dérivés des seuls noms de variables (voir docs/fr/referentiel.md) ; « *_required » : "
                "valeurs exigées par toutes les branches, null si aucune exigence.",
    }
