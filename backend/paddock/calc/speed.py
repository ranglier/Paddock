"""Gain d'un skill de vitesse, en mètres.

Source : Umamusume Global Reference Document (version du 14 novembre 2025), onglet Mechanics, section
« Calculating Effectiveness of Skills », sous-section « Speed Skills ». Statut : document.
"""

from __future__ import annotations

from typing import Any

from paddock.calc.common import REFERENCE_DOCUMENT, positive_number, result

FORMULA = ("gain (m) = vitesse ajoutée (m/s) × durée de base (s) × (longueur de la piste (m) / 1000). "
           "La durée d'un skill est multipliée par longueur / 1000.")
SOURCE = {"label": REFERENCE_DOCUMENT, "section": "Calculating Effectiveness of Skills",
          "subsection": "Speed Skills", "tab": "Mechanics", "document_version": "2025-11-14"}
LIMITS = [
    "Suppose le skill actif pendant toute sa durée, à vitesse maximale atteinte : le gain réel dépend du moment "
    "de l'activation (un skill de vitesse actif au début de la dernière accélération donne en plus un léger "
    "report de vitesse, section « Spurt Speed Carry-over »).",
    "Ne s'applique pas aux skills d'accélération, dont le calcul dépend de la vitesse de départ et de la "
    "puissance (même section, « Acceleration Skills ») : non codé.",
    "Ne dit rien de la probabilité d'activation du skill.",
]


def speed_skill_gain(speed_mps: Any, base_duration_s: Any, course_length_m: Any) -> dict[str, Any]:
    speed = positive_number(speed_mps, "vitesse (m/s)", allow_zero=True)
    duration = positive_number(base_duration_s, "durée de base (s)")
    length = positive_number(course_length_m, "longueur de la piste (m)")
    effective = duration * length / 1000
    gain = round(speed * effective, 6)
    detail = {"speed_mps": speed, "base_duration_s": duration, "course_length_m": length,
              "length_factor": length / 1000, "effective_duration_s": round(effective, 6)}
    return result(gain, detail=detail, formula=FORMULA, source=SOURCE, status="document", limits=LIMITS)
