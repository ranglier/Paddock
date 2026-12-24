"""Contrôle de deck d'une run (bloc deck_check) : des faits déduits du deck, du référentiel et du roster.

Aucun score, aucun conseil : chaque fait a un niveau info ou notice (écart à l'attendu) et sa source.
"""

from __future__ import annotations

import json
from typing import Any

from paddock.core import db
from paddock.core.toolkit import NotFound
from paddock.prep import deck_check
from paddock.ref.importer import import_master
from tests.support import DbTestCase
from tests.test_prep_support import PrepTestCase, custom_veteran
from tests.test_ref_fixtures import T0, write_master
from tests.test_ref_scenario_cards import _support, scenario_master
from tests.test_roster_support import LENDER_A, ancestor, export, support, uma

LENDER = str(LENDER_A)


def deck_master() -> dict:
    """scenario_master, plus 30904 (personnage 9001, celui de l'uma 900101, effet unique au niveau 25) et 30905
    (personnage 9003, comme 30902)."""
    data = scenario_master()
    data["support_card_data"] += [{**_support(30904, 9001, 1, command_id=101), "unique_effect_id": 30904},
                                  _support(30905, 9003, 1, command_id=105)]
    data["support_card_unique_effect"].append({**data["support_card_unique_effect"][0], "id": 30904, "lv": 25})
    data["single_mode_hint_gain"].append({"id": 8, "support_card_id": 30904, "hint_group": 1, "hint_gain_type": 0,
                                          "hint_value_1": 290002, "hint_value_2": 1})
    data["chara_data"].append({"id": 9901, "birth_year": 2000, "birth_month": 1, "birth_day": 9, "start_date": T0})
    return data


def deck_export() -> dict[str, bytes]:
    lineage = [ancestor(10, 900201, owner=0), ancestor(20, 900201, owner=LENDER_A, factors=[(3301, 0), (101, 0)]),
               ancestor(11, 900101), ancestor(12, 900101), ancestor(21, 900101), ancestor(22, 900101)]
    return export(
        umas=[uma(900101, rarity=3, talent_level=2), uma(900201, rarity=4, talent_level=5)],
        supports=[support(30901, limit_break=4, level=50, max_level=50),
                  support(30902, limit_break=1, level=30, max_level=35),
                  support(30904, limit_break=4, level=1, max_level=50),
                  support(10901, limit_break=2, level=30, max_level=35),
                  support(30905, limit_break=3, level=45, max_level=45)],
        veterans=[custom_veteran(5001, skills=[(290001, 1)], factors=[(103, 0)], succession_chara_array=lineage),
                  custom_veteran(5002, card_id=900201, factors=[(3301, 0)],
                                 succession_chara_array=[ancestor(10, 900101), ancestor(20, 900101)])],
    )


class DeckCheckCase(PrepTestCase):
    """Décor commun, sans test : roster, run et lecture du bloc (repris par test_prep_event_skills)."""

    def setUp(self) -> None:
        DbTestCase.setUp(self)
        self.other_id = self.add_account("autre")
        import_master(self.db_path, write_master(self.data_dir / "master.mdb", deck_master()))
        self.import_roster(deck_export())
        # L'autre compte possède 30904 au niveau 50 et l'uma éveillée au maximum : jamais lus pour ce compte.
        self.import_roster(export(umas=[uma(900101, talent_level=5)],
                                  supports=[support(30904, limit_break=4, level=50, max_level=50)],
                                  veterans=[custom_veteran(6001)]), self.other_id)

    def make_run(self, deck: list[tuple[int, str]], scenario_id: int | None = 1, card_id: int = 900101,
                 keep_rule: list[dict[str, Any]] | None = None, parents: dict[str, Any] | None = None,
                 distance: int = 2000) -> int:
        prep = self.tool("prep_create", {"title": "CM", "target": {"surface": "turf", "distance": distance}})
        cand = self.tool("prep_add", {"node": "candidate", "parent_id": prep["preparation"]["id"],
                                      "fields": {"card_id": card_id, "style": "front"}})["item"]
        fields: dict[str, Any] = {"kind": "build", "deck": [{"support_card_id": c, "source": s} for c, s in deck],
                                  "keep_rule": keep_rule or [], "parents": parents or {}}
        if scenario_id is not None:
            fields["scenario_id"] = scenario_id
        return self.tool("prep_add", {"node": "run", "parent_id": cand["id"], "fields": fields})["item"]["id"]

    def check(self, run_id: int, account_id: int | None = None) -> dict[str, Any]:
        return self.get(f"run:{run_id}", account_id=account_id)["item"]["deck_check"]

    @staticmethod
    def fact(block: dict[str, Any], code: str) -> dict[str, Any]:
        found = [f for f in block["facts"] if f["code"] == code]
        if len(found) != 1:
            raise AssertionError(f"{code} : {len(found)} faits")
        return found[0]

    @staticmethod
    def facts(block: dict[str, Any], code: str) -> list[dict[str, Any]]:
        return [f for f in block["facts"] if f["code"] == code]


class DeckCheckTest(DeckCheckCase):
    # --- Forme et nombre de cartes -------------------------------------------------------------------------

    def test_every_fact_has_a_level_a_text_and_a_source(self) -> None:
        block = self.check(self.make_run([(30901, "owned"), (30902, "borrowed")]))
        self.assertTrue(block["facts"])
        for fact in block["facts"]:
            self.assertIn(fact["level"], ("info", "notice"))
            self.assertTrue(fact["text"])
            self.assertTrue(fact["source"])
        self.assertEqual(block["notices"], sum(f["level"] == "notice" for f in block["facts"]))
        self.assertIn("rule", block)
        text = json.dumps(block, ensure_ascii=False).lower()
        for word in ("score", "recommand", "conseil", "meilleur", "ajoutez"):
            self.assertNotIn(word, text)

    def test_preparation_get_carries_a_summary_and_points_to_the_run(self) -> None:
        run_id = self.make_run([(30901, "owned"), (30904, "owned")])
        full = self.check(run_id)
        prep_id = self.get(f"run:{run_id}")["item"]["preparation_id"]
        short = self.get(prep_id)["candidates"][0]["runs"][0]["deck_check"]
        # Lecture de la préparation (budget de get) : nombre de faits notice par code ; le bloc entier par run:<id>.
        self.assertEqual(short["summary"], True)
        self.assertEqual(short["notices"], full["notices"])
        self.assertEqual(short["notice_codes"], {"deck_size": 1, "scenario_card": 1, "own_character": 1, "card": 1,
                                                 "locked_skills": 1})
        self.assertEqual(short["facts_total"], len(full["facts"]))
        self.assertIn(f"run:{run_id}", short["more"])
        self.assertNotIn("facts", short)
        self.assertFalse(full["summary"])

    def test_card_count_and_borrowed_count(self) -> None:
        five = self.fact(self.check(self.make_run([(30901, "owned"), (30902, "owned"), (30905, "owned"),
                                                   (10901, "owned"), (30903, "borrowed")])), "deck_size")
        self.assertEqual((five["level"], five["count"], five["expected"], five["borrowed"]), ("notice", 5, 6, 1))
        six = self.fact(self.check(self.make_run([(30901, "owned"), (30902, "owned"), (30905, "owned"),
                                                  (10901, "owned"), (30904, "owned"), (30903, "borrowed")])),
                        "deck_size")
        self.assertEqual((six["level"], six["count"], six["borrowed"]), ("info", 6, 1))

    # --- Carte du scénario ---------------------------------------------------------------------------------

    def test_scenario_card_absent_says_which_ones_are_linked_and_owned(self) -> None:
        fact = self.fact(self.check(self.make_run([(30901, "owned")])), "scenario_card")
        self.assertEqual((fact["level"], fact["state"]), ("notice", "absent"))
        cards = {c["support_card_id"]: c for c in fact["cards"]}
        self.assertEqual(set(cards), {10901, 30903})
        self.assertEqual(cards[10901]["owned"], {"level": 30, "max_level": 35, "limit_break_count": 2})
        self.assertIsNone(cards[30903]["owned"])
        self.assertFalse(cards[10901]["in_deck"])
        self.assertIn("Aucune carte", fact["text"])
        self.assertIn("relevé sur les données", fact["source"])

    def test_scenario_card_present(self) -> None:
        fact = self.fact(self.check(self.make_run([(30901, "owned"), (30903, "borrowed")])), "scenario_card")
        self.assertEqual((fact["level"], fact["state"]), ("info", "present"))
        self.assertEqual([c["support_card_id"] for c in fact["cards"] if c["in_deck"]], [30903])

    def test_scenario_not_set_and_scenario_without_card(self) -> None:
        unset = self.fact(self.check(self.make_run([(30901, "owned")], scenario_id=None)), "scenario_card")
        self.assertEqual((unset["level"], unset["state"]), ("notice", "no_scenario"))
        self.assertIn("non renseigné", unset["text"])
        none = self.fact(self.check(self.make_run([(30901, "owned")], scenario_id=2)), "scenario_card")
        self.assertEqual((none["level"], none["state"]), ("info", "none_linked"))

    def test_card_restricted_in_the_scenario(self) -> None:
        block = self.check(self.make_run([(30902, "owned")], scenario_id=2))
        fact = self.fact(block, "scenario_restricted")
        self.assertEqual((fact["level"], fact["cards"]), ("notice", [30902]))
        self.assertEqual(self.facts(self.check(self.make_run([(30901, "owned")], scenario_id=2)),
                         "scenario_restricted"), [])

    # --- Personnages ---------------------------------------------------------------------------------------

    def test_card_of_the_trained_character(self) -> None:
        fact = self.fact(self.check(self.make_run([(30904, "owned"), (30901, "owned")])), "own_character")
        self.assertEqual((fact["level"], fact["cards"]), ("notice", [30904]))
        self.assertIn("Support Card Restrictions", fact["source"])
        clean = self.fact(self.check(self.make_run([(30901, "owned")])), "own_character")
        self.assertEqual((clean["level"], clean["cards"]), ("info", []))

    def test_same_character_twice(self) -> None:
        fact = self.fact(self.check(self.make_run([(30902, "owned"), (30905, "owned")])), "same_character")
        self.assertEqual(fact["level"], "notice")
        self.assertEqual(fact["groups"], [{"chara_id": 9003, "cards": [30902, 30905]}])
        clean = self.fact(self.check(self.make_run([(30901, "owned"), (30902, "owned")])), "same_character")
        self.assertEqual((clean["level"], clean["groups"]), ("info", []))

    # --- Niveau des cartes ---------------------------------------------------------------------------------

    def test_card_levels_against_limit_break_and_unique_effect(self) -> None:
        block = self.check(self.make_run([(30901, "owned"), (30904, "owned"), (30902, "owned"),
                                          (30903, "borrowed")]))
        cards = {f["support_card_id"]: f for f in self.facts(block, "card")}
        self.assertEqual(list(cards), [30901, 30904, 30902, 30903])
        full = cards[30901]
        self.assertEqual((full["level"], full["card_level"], full["max_level"], full["gap"]), ("info", 50, 50, 0))
        self.assertEqual(full["unique_effect"], {"unlock_level": 30, "unlocked": True})
        low = cards[30904]
        self.assertEqual((low["level"], low["card_level"], low["max_level"], low["gap"]), ("notice", 1, 50, 49))
        self.assertEqual(low["unique_effect"], {"unlock_level": 25, "unlocked": False})
        self.assertIn("niveau 1", low["text"])
        under = cards[30902]
        self.assertEqual((under["level"], under["gap"], under["unique_effect"]), ("notice", 5, None))
        lent = cards[30903]
        self.assertEqual((lent["level"], lent["source_kind"], lent["card_level"]), ("info", "borrowed", None))
        self.assertIn("empruntée", lent["text"])

    def test_types_are_counted(self) -> None:
        fact = self.fact(self.check(self.make_run([(30901, "owned"), (30904, "owned"), (30902, "owned"),
                                                   (10901, "owned"), (30903, "borrowed")])), "types")
        self.assertEqual(fact["level"], "info")
        self.assertEqual(fact["counts"], {"Speed": 2, "Stamina": 1, "Pal": 1, "Group": 1})

    # --- Skills --------------------------------------------------------------------------------------------

    def test_keep_rule_skills_hints_and_own_skill_rank(self) -> None:
        keep = [{"type": "skills_all", "skill_ids": [290001]},
                {"type": "skills_count", "skill_ids": [290002, 290003], "min": 1}]
        block = self.check(self.make_run([(30901, "owned"), (30902, "owned"), (30904, "owned")], keep_rule=keep))
        skills = {f["skill_id"]: f for f in self.facts(block, "keep_skill")}
        self.assertEqual(list(skills), [290001, 290002, 290003])
        self.assertEqual(skills[290001]["hint_cards"], [30901, 30902])
        self.assertEqual(skills[290001]["own_skill"], {"need_rank": 0, "available": True})
        self.assertEqual(skills[290001]["level"], "info")
        # 290002 : skill propre au rang 3, éveil du compte 2 : verrouillé.
        self.assertEqual(skills[290002]["hint_cards"], [30901, 30904])
        self.assertEqual(skills[290002]["own_skill"], {"need_rank": 3, "available": False})
        self.assertEqual(skills[290002]["level"], "notice")
        self.assertIsNone(skills[290003]["own_skill"])
        self.assertEqual(skills[290003]["hint_cards"], [30901])

    def test_locked_own_skills(self) -> None:
        fact = self.fact(self.check(self.make_run([(30901, "owned")])), "locked_skills")
        self.assertEqual((fact["level"], fact["talent_level"]), ("notice", 2))
        self.assertEqual(fact["skills"], [{"skill_id": 290002, "name": "Pressure Wave", "need_rank": 3}])
        self.assertEqual(fact["total"], 1)
        # 900201 est éveillée au maximum dans ce compte : rien de verrouillé.
        free = self.fact(self.check(self.make_run([(30901, "owned")], card_id=900201)), "locked_skills")
        self.assertEqual((free["level"], free["skills"], free["talent_level"]), ("info", [], 5))

    def test_awakening_is_read_in_the_account_roster_only(self) -> None:
        run_id = self.make_run([(30904, "owned")])
        block = self.check(run_id)
        self.assertEqual(self.fact(block, "locked_skills")["talent_level"], 2)
        self.assertEqual(self.facts(block, "card")[0]["card_level"], 1)
        with self.assertRaises(NotFound):
            self.check(run_id, account_id=self.other_id)

    def test_uma_not_owned_gives_unknown_awakening(self) -> None:
        with db.transaction(self.db_path) as conn:
            conn.execute("DELETE FROM roster_umas WHERE account_id = ? AND card_id = 900101", (self.account_id,))
        block = self.check(self.make_run([(30901, "owned")],
                                         keep_rule=[{"type": "skills_all", "skill_ids": [290002]}]))
        fact = self.fact(block, "locked_skills")
        self.assertEqual((fact["level"], fact["talent_level"]), ("info", None))
        self.assertEqual(self.fact(block, "keep_skill")["own_skill"], {"need_rank": 3, "available": None})

    # --- Parent emprunté -----------------------------------------------------------------------------------

    def test_borrowed_parent_pink_spark_matches_the_target_distance(self) -> None:
        parents = {"borrowed": {"lender_id": LENDER}}
        fact = self.fact(self.check(self.make_run([(30901, "owned")], parents=parents)), "borrowed_parent")
        self.assertEqual((fact["level"], fact["state"], fact["target_category"]), ("info", "match", "medium"))
        self.assertEqual([p["factor_id"] for p in fact["pink"]], [3301])
        self.assertIn("lignée", fact["source"])
        other = self.fact(self.check(self.make_run([(30901, "owned")], parents=parents, distance=1600)),
                          "borrowed_parent")
        self.assertEqual((other["level"], other["state"], other["target_category"]), ("notice", "other", "mile"))

    def test_borrowed_parent_is_the_lender_really_used_and_is_named(self) -> None:
        parents = {"borrowed": {"lender_id": "123", "lender_name": "Premier factice", "alternates": [
            {"lender_id": LENDER, "lender_name": "Second factice"}]}}
        main = self.fact(self.check(self.make_run([(30901, "owned")], parents=parents)), "borrowed_parent")
        self.assertEqual((main["state"], main["lender"]), ("unknown", "Premier factice (prêteur principal)"))
        self.assertIn("Premier factice (prêteur principal)", main["text"])
        parents["borrowed"]["chosen_lender_id"] = LENDER
        used = self.fact(self.check(self.make_run([(30901, "owned")], parents=parents)), "borrowed_parent")
        self.assertEqual(used["state"], "match")
        self.assertIn("Second factice (remplaçant utilisé)", used["text"])

    def test_borrowed_parent_unknown_or_absent(self) -> None:
        unknown = self.fact(self.check(self.make_run([(30901, "owned")],
                                                     parents={"borrowed": {"lender_id": "123"}})),
                            "borrowed_parent")
        self.assertEqual((unknown["level"], unknown["state"], unknown["pink"]), ("info", "unknown", None))
        self.assertEqual(self.facts(self.check(self.make_run([(30901, "owned")])), "borrowed_parent"), [])

    def test_lender_id_is_not_repeated_in_the_block(self) -> None:
        block = self.check(self.make_run([(30901, "owned")], parents={"borrowed": {"lender_id": LENDER}}))
        self.assertNotIn(LENDER, json.dumps(block))

    # --- Bornes --------------------------------------------------------------------------------------------

    def test_block_is_bounded(self) -> None:
        skills = [290001, 290002, 290003, 290004, 290005, 290006, 290007]
        keep = [{"type": "skills_count", "skill_ids": skills, "min": 1} for _ in range(3)]
        block = self.check(self.make_run([(30901, "owned"), (30902, "owned"), (30904, "owned"), (30905, "owned"),
                                          (10901, "owned"), (30903, "borrowed")], keep_rule=keep,
                                         parents={"borrowed": {"lender_id": LENDER}}))
        self.assertLess(len(json.dumps(block, ensure_ascii=False)), deck_check.MAX_BYTES)
        many = list(range(1, 60))
        with self.subTest("plafond des skills"):
            out = deck_check.keep_skill_ids([{"type": "skills_count", "skill_ids": many, "min": 1}])
            self.assertEqual(len(out), deck_check.KEEP_SKILLS_MAX)


class DeckCheckWithoutReferenceTest(PrepTestCase):
    with_reference = False

    def test_block_without_reference(self) -> None:
        prep = self.tool("prep_create", {"title": "CM"})
        cand = self.tool("prep_add", {"node": "candidate", "parent_id": prep["preparation"]["id"],
                                      "fields": {"card_id": 900101}})["item"]
        run = self.tool("prep_add", {"node": "run", "parent_id": cand["id"], "fields": {
            "kind": "build", "scenario_id": 1, "deck": [{"support_card_id": 30901, "source": "owned"}]}})["item"]
        block = self.get(f"run:{run['id']}")["item"]["deck_check"]
        self.assertEqual(self.fact_state(block, "scenario_card"), "unknown")
        self.assertEqual(self.fact_state(block, "deck_size"), None)

    @staticmethod
    def fact_state(block: dict[str, Any], code: str) -> Any:
        return next(f for f in block["facts"] if f["code"] == code).get("state")
