"""Forme commune des résultats de calcul."""

from __future__ import annotations

from typing import Any

from paddock.knowledge.model import STATUSES

REFERENCE_DOCUMENT = "Umamusume Global Reference Document"


def result(value: Any, *, detail: dict[str, Any], formula: str, source: dict[str, Any], status: str,
           limits: list[str] | None = None, warnings: list[str] | None = None) -> dict[str, Any]:
    """Résultat d'un calcul. source : {"label", "section", "date"…} ; status : clé de STATUSES."""
    if status not in STATUSES:
        raise ValueError(f"Statut inconnu : {status!r}")
    return {"value": value, "detail": detail, "formula": formula, "source": source, "status": status,
            "status_label": STATUSES[status], "limits": limits or [], "warnings": warnings or []}


def positive_number(value: Any, name: str, allow_zero: bool = False) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} : nombre attendu") from None
    if number != number or number in (float("inf"), float("-inf")) or number < 0 or (number == 0 and not allow_zero):
        raise ValueError(f"{name} : nombre {'positif ou nul' if allow_zero else 'strictement positif'} attendu")
    return number
