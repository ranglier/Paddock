"""Effet d'une aptitude (surface, distance, style) selon sa lettre.

Source : Umamusume Global Reference Document (version du 14 novembre 2025), onglet Mechanics, section
« Aptitudes » : tableau des valeurs exactes par lettre. Statut : document. Seul ce que la section dit est codé.
"""

from __future__ import annotations

from typing import Any

from paddock.calc.common import REFERENCE_DOCUMENT, result

RANKS = ("S", "A", "B", "C", "D", "E", "F", "G")
# Pourcentages du tableau de la section « Aptitudes », dans l'ordre de RANKS.
TABLE = {
    "surface": (5, 0, -10, -20, -30, -50, -70, -90),
    "distance": (5, 0, -10, -20, -40, -60, -80, -90),
    "style": (10, 0, -15, -25, -40, -60, -80, -90),
}
AFFECTS = {"surface": "accélération", "distance": "vitesse", "style": "Wit"}
SOURCE = {"label": REFERENCE_DOCUMENT, "section": "Aptitudes", "tab": "Mechanics", "document_version": "2025-11-14"}
FORMULA = {
    "surface": "accélération × (1 + pourcentage / 100), pourcentage lu dans le tableau des aptitudes de surface",
    "distance": "vitesse × (1 + pourcentage / 100), pourcentage lu dans le tableau des aptitudes de distance",
    "style": "Wit × (1 + pourcentage / 100), pourcentage lu dans le tableau des aptitudes de style",
}
LIMITS = {
    "surface": [
        "La section Stats applique ce coefficient (SurfaceAptitude) à toute l'accélération : "
        "BaseAcceleration × sqrt(500 × Power) × PhaseModifier × SurfaceAptitude.",
    ],
    "distance": [
        "La section Aptitudes parle de vitesse sans préciser ; la section Stats applique le coefficient de distance "
        "au seul terme sqrt(500 × Speed) × 0,002 des vitesses de fin de course et de dernière accélération. "
        "Non tranché ici.",
        "Une aptitude de distance E ou moins réduit aussi l'accélération « d'une quantité importante », non "
        "chiffrée par le document : non codé.",
        "L'onglet Strategy (« How to Win ») parle de « +10 % Speed » pour S en distance : c'est l'équivalent en "
        "stat donné par la section Aptitudes (+5 % de vitesse ≈ +10,25 % de stat Speed).",
    ],
    "style": [
        "Ne change pas la probabilité d'activation des skills, seulement les autres effets du Wit (section "
        "Aptitudes).",
    ],
}
STAT_EQUIVALENT = {5: "+10,25 % de stat Speed ou Power (environ 120 à 1200)",
                   -10: "-19 % de stat Speed ou Power (environ -230 à 1200)"}


def aptitude_effect(kind: str, rank: str) -> dict[str, Any]:
    kind = str(kind or "").strip().lower()
    if kind not in TABLE:
        raise ValueError(f"Aptitude inconnue : {kind!r} (attendu : surface, distance, style)")
    letter = str(rank or "").strip().upper()
    if letter not in RANKS:
        raise ValueError(f"Lettre d'aptitude inconnue : {rank!r} (attendu : {', '.join(RANKS)})")
    percent = TABLE[kind][RANKS.index(letter)]
    detail: dict[str, Any] = {"kind": kind, "rank": letter, "affects": AFFECTS[kind], "percent": percent,
                              "multiplier": round(1 + percent / 100, 4)}
    if kind in ("surface", "distance") and percent in STAT_EQUIVALENT:
        detail["stat_equivalent"] = STAT_EQUIVALENT[percent]
    return result(percent, detail=detail, formula=FORMULA[kind], source=SOURCE, status="document",
                  limits=LIMITS[kind])
