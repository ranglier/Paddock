"""Règle de conservation d'une run : validation des conditions et évaluation mécanique sur un vétéran.

Chaque condition est un fait vérifiable (aptitude, stat, skills, facteur) ; l'évaluation dit « remplie », « non
remplie » ou « inconnue » (donnée absente) avec la valeur constatée. Aucune pondération, aucun score.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from paddock.core.toolkit import ToolError
from paddock.prep import common

TYPES = ("aptitude_min", "stat_min", "skills_all", "skills_count", "factor_min")
MAX_CONDITIONS = 20
MAX_SKILLS = 50
LABEL_MAX = 200


def _skill_list(conn: sqlite3.Connection, value: Any, field: str) -> list[int]:
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_SKILLS:
        raise ToolError(f"{field} : liste de 1 à {MAX_SKILLS} identifiants de skills attendue")
    out: list[int] = []
    for item in value:
        ident = common.integer(item, field)
        common.check_ref(conn, "skill", ident)
        if ident not in out:
            out.append(ident)
    return out


def validate(conn: sqlite3.Connection, value: Any) -> list[dict[str, Any]]:
    """Règle saisie -> liste canonique de conditions (message d'erreur avec le numéro de la condition)."""
    if not isinstance(value, list):
        raise ToolError("keep_rule : liste de conditions attendue")
    if len(value) > MAX_CONDITIONS:
        raise ToolError(f"keep_rule : {MAX_CONDITIONS} conditions au plus")
    out = []
    for n, cond in enumerate(value, start=1):
        where = f"keep_rule, condition {n}"
        if not isinstance(cond, dict):
            raise ToolError(f"{where} : objet attendu")
        kind = cond.get("type")
        if kind not in TYPES:
            raise ToolError(f"{where} : type attendu parmi {', '.join(TYPES)}")
        allowed = {"type", "label", *FIELDS[kind]}
        extra = sorted(set(cond) - allowed)
        if extra:
            raise ToolError(f"{where} : champs inconnus {', '.join(extra)} (attendus : "
                            f"{', '.join([*FIELDS[kind], 'label'])})")
        item: dict[str, Any] = {"type": kind}
        if kind == "aptitude_min":
            item["aptitude"] = common.canonical(cond.get("aptitude"), common.APTITUDES, f"{where}, aptitude")
            item["min"] = common.LETTERS[common.letter_value(cond.get("min"), f"{where}, min") - 1]
        elif kind == "stat_min":
            item["stat"] = common.canonical(cond.get("stat"), common.STATS, f"{where}, stat")
            item["min"] = common.integer(cond.get("min"), f"{where}, min", 0, 3000)
        elif kind == "skills_all":
            item["skill_ids"] = _skill_list(conn, cond.get("skill_ids"), f"{where}, skill_ids")
        elif kind == "skills_count":
            item["skill_ids"] = _skill_list(conn, cond.get("skill_ids"), f"{where}, skill_ids")
            item["min"] = common.integer(cond.get("min"), f"{where}, min", 1, len(item["skill_ids"]))
        else:
            item["factor_group_id"] = common.integer(cond.get("factor_group_id"), f"{where}, factor_group_id", 1)
            common.check_ref(conn, "factor_group", item["factor_group_id"])
            item["min_stars"] = common.integer(cond.get("min_stars"), f"{where}, min_stars", 1, 3)
        item["label"] = common.text(cond.get("label"), f"{where}, label", LABEL_MAX)
        out.append(item)
    return out


FIELDS = {"aptitude_min": ("aptitude", "min"), "stat_min": ("stat", "min"), "skills_all": ("skill_ids",),
          "skills_count": ("skill_ids", "min"), "factor_min": ("factor_group_id", "min_stars")}


def decorate(cond: dict[str, Any], names: common.Names) -> dict[str, Any]:
    """Condition stockée -> condition renvoyée (noms des skills, nom du groupe de facteurs)."""
    out = dict(cond)
    if "skill_ids" in cond:
        out["skills"] = [{"skill_id": s, "name": names.skill(s)} for s in cond["skill_ids"]]
    if cond["type"] == "factor_min":
        out["factor_name"] = names.factor_group(cond["factor_group_id"])
    return out


def covering(conn: sqlite3.Connection, held: set[int]) -> dict[int, int]:
    """Pour chaque skill que les skills possédés rendent « présent » : le skill possédé qui le couvre.

    Un skill possédé se couvre lui-même, et couvre les niveaux strictement inférieurs du même skill : dans
    master.mdb, les niveaux d'un skill (simple et double, blanc et doré) partagent un group_id et grade_value
    croît avec le niveau, dans le même ordre que group_rate (statut : relevé sur les données du jeu, aucun écart
    sur l'ensemble des groupes). La liste d'un vétéran ne porte que le niveau le plus haut : sans cette règle, un
    skill attendu au niveau simple paraîtrait absent chez qui l'a au niveau double. La version à malus
    (grade_value négatif) ne couvre rien et n'est couverte par rien.
    """
    covers = {skill_id: skill_id for skill_id in held}
    if not held:
        return covers
    marks = ",".join("?" * len(held))
    levels = conn.execute(f"SELECT id, group_id, grade_value FROM ref_skills WHERE id IN ({marks})",
                          sorted(held)).fetchall()
    best: dict[int, tuple[int, int]] = {}
    for row in levels:
        if row["group_id"] is None or row["grade_value"] is None or row["grade_value"] <= 0:
            continue
        if row["group_id"] not in best or row["grade_value"] > best[row["group_id"]][0]:
            best[row["group_id"]] = (row["grade_value"], row["id"])
    for group_id, (grade, holder) in best.items():
        lower = conn.execute("SELECT id FROM ref_skills WHERE group_id = ? AND grade_value > 0 AND grade_value < ?",
                             (group_id, grade))
        for row in lower:
            covers.setdefault(row["id"], holder)
    return covers


def _held(facts: dict[str, Any], skill_ids: list[int]) -> tuple[list[int], list[int], dict[str, int]]:
    """Skills attendus présents, absents, et ceux tenus par un niveau supérieur ({attendu: possédé})."""
    covers = facts.get("covers") or {s: s for s in facts["skills"]}
    present = [s for s in skill_ids if s in covers]
    held_as = {str(s): covers[s] for s in present if covers[s] != s}
    return present, [s for s in skill_ids if s not in covers], held_as


def veteran_facts(conn: sqlite3.Connection, account_id: int, trained_id: int,
                  names: common.Names) -> dict[str, Any] | None:
    """Données d'un vétéran utiles à la règle. factors : None si un facteur propre est absent du référentiel, ou
    pour une vétérane saisie par capture (étincelles inconnues : une condition sur les facteurs est « inconnue »)."""
    row = common.veteran_row(conn, account_id, trained_id)
    if row is None:
        return None
    skills = {r[0] for r in conn.execute("SELECT skill_id FROM roster_veteran_skills WHERE account_id = ? "
                                         "AND trained_chara_id = ?", (account_id, trained_id))}
    factors: list[dict[str, int]] | None = []
    for r in conn.execute("SELECT factor_id FROM roster_veteran_factors WHERE account_id = ? AND trained_chara_id = ? "
                          "AND position_id = 0", (account_id, trained_id)):
        info = names.factor(r[0])
        if info is None:
            factors = None
            break
        factors.append({"group_id": info["group_id"], "stars": info["rarity"]})
    if common.is_capture(row):
        factors = None
    return {"row": row, "skills": skills, "covers": covering(conn, skills), "factors": factors,
            "stats": {k: row[k] for k in common.STATS},
            "aptitudes": {k: common.letter(row[c]) for k, c in common.VETERAN_APT_COLUMNS.items()}}


def evaluate(cond: dict[str, Any], facts: dict[str, Any] | None) -> dict[str, Any]:
    """Évalue une condition. facts : {aptitudes (lettres), stats, skills (ensemble), covers (voir covering ;
    facultatif), factors ([{group_id, stars}] ou None)} ; None si le vétéran manque. held_as : skills attendus que le
    vétéran tient par un niveau supérieur."""
    kind = cond["type"]
    out: dict[str, Any] = {"type": kind, "label": cond.get("label", "")}
    if kind == "aptitude_min":
        out["expected"] = cond["min"]
        observed = facts["aptitudes"].get(cond["aptitude"]) if facts else None
        met = None if observed is None else common.LETTERS.index(observed) >= common.LETTERS.index(cond["min"])
    elif kind == "stat_min":
        out["expected"] = cond["min"]
        observed = facts["stats"].get(cond["stat"]) if facts else None
        met = None if observed is None else observed >= cond["min"]
    elif kind == "skills_all":
        out["expected"] = cond["skill_ids"]
        observed = None
        met = None
        if facts:
            present, absent, held_as = _held(facts, cond["skill_ids"])
            observed = {"present": present, "absent": absent}
            if held_as:
                observed["held_as"] = held_as
            met = not absent
    elif kind == "skills_count":
        out["expected"] = {"min": cond["min"], "skill_ids": cond["skill_ids"]}
        observed = None
        met = None
        if facts:
            present, _absent, held_as = _held(facts, cond["skill_ids"])
            observed = {"count": len(present), "present": present}
            if held_as:
                observed["held_as"] = held_as
            met = len(present) >= cond["min"]
    else:
        out["expected"] = {"factor_group_id": cond["factor_group_id"], "min_stars": cond["min_stars"]}
        observed = None
        met = None
        if facts and facts.get("factors") is not None:
            stars = [f["stars"] for f in facts["factors"] if f["group_id"] == cond["factor_group_id"]]
            observed = {"max_stars": max(stars) if stars else 0}
            met = observed["max_stars"] >= cond["min_stars"]
    out["observed"] = observed
    out["result"] = "unknown" if met is None else ("met" if met else "not_met")
    return out


def satisfied(results: list[dict[str, Any]]) -> bool | None:
    """True si toutes les conditions sont remplies, False si l'une ne l'est pas, None sinon (ou règle vide)."""
    if not results:
        return None
    if any(r["result"] == "not_met" for r in results):
        return False
    if all(r["result"] == "met" for r in results):
        return True
    return None
