"""Chance d'activation des skills soumis au test de Wit, pour un skill ou plusieurs skills indépendants.

Formule p = max(20 %, 1 - 90 / Wit). Le Reference Document (version du 14 novembre 2025) ne l'écrit pas : il donne
deux tableaux, « Skill Proc » (section Stats, onglet Mechanics, Wit 200 à 700) et « Recovery Consistency » (onglets
Strategy et Mechanics, Wit 300 à 800, 1 à 5 récupérations dorées). 1 - 90 / Wit redonne les 6 valeurs du premier et
les 54 du second (loi binomiale) à 0,16 point près. Statut : heuristique (formule déduite, non écrite). Le plancher
de 20 % n'est dans aucun tableau.
"""

from __future__ import annotations

from math import comb
from typing import Any

from paddock.calc.common import REFERENCE_DOCUMENT, result

WIT_MIN, WIT_MAX = 1, 2500
COUNT_MAX = 6
FLOOR = 0.2
TABLE_WIT_RANGE = (200, 800)

FORMULA = ("p = max(0,20 ; 1 - 90 / Wit) pour un skill ; pour n skills indépendants de même Wit, loi binomiale : "
           "P(exactement k) = C(n, k) × p^k × (1 - p)^(n - k), P(au moins k) = somme de k à n, P(tous) = p^n.")
SOURCE = {"label": REFERENCE_DOCUMENT, "section": "Stats", "tab": "Mechanics", "table": "Skill Proc",
          "also": "Recovery Consistency (onglets Strategy et Mechanics, Wit 300 à 800, 1 à 5 récupérations)",
          "document_version": "2025-11-14",
          "derivation": "formule déduite des deux tableaux par l'étude du modèle de course (décembre 2026) : 6 + 54 "
                        "valeurs reproduites à 0,16 point près ; non écrite dans le document"}
LIMITS = [
    "Formule déduite des tableaux du document, non écrite par lui (statut heuristique) ; le plancher de 20 % ne "
    "figure dans aucun tableau : non établi. Rien n'est vérifié en jeu.",
    "Le test de Wit ne dit rien de la condition du skill (position, phase, ligne droite, adversaire, phase_random) : "
    "la chance réelle qu'un skill parte est cette chance multipliée par celle que sa condition soit remplie.",
    "Les skills verts ne sont pas soumis au test de Wit (onglet New Player Info, section Skills > Conditions : "
    "« if it's not a green skill, it will do a check against your wisdom » ; onglet Strategy : chance de 100 % "
    "pour les verts). Les uniques : le document ne les exempte pas ; leur exemption est non établie.",
    "L'aptitude de style (S : +10 % de Wit) ne change pas cette chance (section Aptitudes : « this does not affect "
    "your chance of triggering skills »).",
    "Wit pris tel qu'il est donné, celui de la fiche : le document ne dit pas si l'humeur, les skills verts (qui "
    "peuvent dépasser le plafond de stat) ou d'autres bonus de course entrent dans ce test, ni si un Wit au-delà de "
    "1200 compte pour moitié : non établi.",
    "Plusieurs skills : supposés indépendants et de même chance (même Wit) ; leurs conditions ne sont pas prises "
    "en compte.",
]


def _integer(value: Any, name: str, low: int, high: int) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{name} : entier attendu")
    if isinstance(value, str):
        value = value.strip()
        if not value.lstrip("-").isdigit():
            raise ValueError(f"{name} : entier attendu")
        value = int(value)
    if isinstance(value, float):
        if value != value or not value.is_integer():
            raise ValueError(f"{name} : entier attendu")
        value = int(value)
    if not isinstance(value, int):
        raise ValueError(f"{name} : entier attendu")
    if not low <= value <= high:
        raise ValueError(f"{name} : entier de {low} à {high} attendu, reçu {value}")
    return value


def single_chance(wit: int) -> float:
    return max(FLOOR, 1 - 90 / wit)


def skill_activation(wit: Any, count: Any = 1, min_count: Any = None) -> dict[str, Any]:
    wit = _integer(wit, "wit", WIT_MIN, WIT_MAX)
    count = _integer(count, "count", 1, COUNT_MAX)
    k = count if min_count is None else _integer(min_count, "min_count", 1, count)
    p = single_chance(wit)
    exact = [comb(count, j) * p ** j * (1 - p) ** (count - j) for j in range(count + 1)]
    at_least = [sum(exact[j:]) for j in range(count + 1)]
    detail: dict[str, Any] = {
        "wit": wit, "single": round(p, 6), "count": count, "min_count": k,
        "all": round(exact[count], 6), "at_least_one": round(at_least[1], 6),
        "expected": round(count * p, 6),
        "distribution": [{"count": j, "probability": round(exact[j], 6)} for j in range(count + 1)],
        "at_least": [{"count": j, "probability": round(min(at_least[j], 1.0), 6)} for j in range(count + 1)],
        "floor_applied": 1 - 90 / wit <= FLOOR,
        "table_wit_range": list(TABLE_WIT_RANGE),
    }
    warnings = []
    if detail["floor_applied"]:
        warnings.append(f"Wit {wit} : plancher de 20 % appliqué (1 - 90 / Wit en dessous) ; plancher non établi par "
                        "le document.")
    if not TABLE_WIT_RANGE[0] <= wit <= TABLE_WIT_RANGE[1]:
        warnings.append(f"Wit {wit} hors des valeurs des tableaux du document (200 à 800) : extrapolation de la "
                        "formule.")
    return result(round(at_least[k], 6), detail=detail, formula=FORMULA, source=SOURCE, status="heuristic",
                  limits=LIMITS, warnings=warnings)
