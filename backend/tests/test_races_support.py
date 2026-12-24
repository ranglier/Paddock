"""Outils communs aux tests des relevés de course : entrées factices, valeurs inventées."""

from __future__ import annotations

import unittest
from typing import Any

from paddock.races import tools as race_tools  # noqa: F401  (déclare les outils)
from tests.test_prep_support import PrepTestCase

STATS = ("speed", "stamina", "power", "guts", "wiz")


def sheet(guts: int | None = None, **changes: Any) -> dict[str, Any]:
    """Fiche adverse factice : seules les valeurs données sont relevées."""
    out: dict[str, Any] = {"card_id": 900201}
    if guts is not None:
        out["stats"] = {"guts": guts}
    out.update(changes)
    return out


def twelve_sheets() -> list[dict[str, Any]]:
    """Dix fiches comparables et deux débuffeuses aux valeurs extrêmes. Guts de 500 à 950 par pas de 50, dans le
    désordre ; les autres stats s'en déduisent (speed +500, stamina +100, power +200, wiz -100)."""
    out = []
    for guts in (700, 500, 950, 550, 900, 600, 850, 650, 800, 750):
        out.append(sheet(role="ace", style="pace", stats={
            "speed": guts + 500, "stamina": guts + 100, "power": guts + 200, "guts": guts, "wiz": guts - 100}))
    for value in (100, 1500):
        out.append(sheet(role="debuffer", style="late", stats=dict.fromkeys(STATS, value)))
    return out


class RaceTestCase(PrepTestCase):
    def prep(self, title: str = "Coupe inventée", account_id: int | None = None, **target: Any) -> int:
        target = target or {"surface": "turf", "distance": 2000}
        return self.tool("prep_create", {"title": title, "target": target}, account_id)["preparation"]["id"]

    def create(self, prep_id: int, account_id: int | None = None, **changes: Any) -> dict[str, Any]:
        args = {"preparation_id": prep_id, "date": "2026-12-01", "label": "manche 1", "source": "video", **changes}
        return self.tool("entry_create", args, account_id)["entry"]


class SupportTest(unittest.TestCase):
    def test_twelve(self) -> None:
        self.assertEqual(len(twelve_sheets()), 12)
