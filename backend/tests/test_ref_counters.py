"""Compteurs de déclenchements lus dans une condition (activate_count_*) : lecture mécanique, sans déduction."""

from __future__ import annotations

import unittest

from paddock.ref import conditions

HEAL, START = "activate_count_heal", "activate_count_start"


def read(*blocks: str) -> dict:
    return conditions.counter_requirements([(None, block) for block in blocks])


def counter(name: str, *needs: int, always: bool = True) -> dict:
    return {"counter": name, "needs": list(needs), "in_all_cases": always}


class CounterRequirementsTest(unittest.TestCase):
    def test_minimum_operators(self) -> None:
        self.assertEqual(read("activate_count_heal>=3&distance_rate>=50"),
                         {"counters": [counter(HEAL, 3)], "unparsed": []})
        self.assertEqual(read("activate_count_heal>2")["counters"], [counter(HEAL, 3)])
        self.assertEqual(read("activate_count_heal>=1&activate_count_heal>=3")["counters"], [counter(HEAL, 3)])

    def test_condition_without_counter(self) -> None:
        self.assertEqual(read("order==1&phase==2"), {"counters": [], "unparsed": []})
        self.assertEqual(read()["counters"], [])

    def test_other_operators_stay_raw(self) -> None:
        out = read("activate_count_heal==2&activate_count_start<=1&activate_count_heal>=0")
        self.assertEqual(out["counters"], [counter(HEAL, always=False), counter(START, always=False)])
        self.assertEqual(out["unparsed"], ["activate_count_heal==2", "activate_count_start<=1",
                                           "activate_count_heal>=0"])

    def test_unreadable_and_unknown_terms_stay_raw(self) -> None:
        out = read("activate_count_heal>=2&terme illisible&is_activate_any_skill==1&order==1")
        self.assertEqual((out["counters"], out["unparsed"]),
                         ([counter(HEAL, 2)], ["terme illisible", "is_activate_any_skill==1"]))

    def test_alternative_cases(self) -> None:
        self.assertEqual(read("activate_count_heal>=3@order==1")["counters"], [counter(HEAL, 3, always=False)])
        self.assertEqual(read("activate_count_heal>=3", "order==1")["counters"], [counter(HEAL, 3, always=False)])
        self.assertEqual(read("activate_count_heal>=3@activate_count_heal>=1&order==1")["counters"],
                         [counter(HEAL, 3, 1)])

    def test_several_counters(self) -> None:
        self.assertEqual(read("activate_count_start>=1&activate_count_heal>=3")["counters"],
                         [counter(START, 1), counter(HEAL, 3)])

    def test_precondition_counts(self) -> None:
        out = conditions.counter_requirements([("activate_count_heal>=1", "order==1@order==2")])
        self.assertEqual(out["counters"], [counter(HEAL, 1)])
