"""Skills d'événements des cartes support dans une préparation : contrôle de deck, fiche de run, cm_brief. Formulations
prudentes (« possible », jamais « donne »), source et date toujours servies. Données inventées."""

from __future__ import annotations

import json
from unittest import mock

from paddock.brief import tools as brief_tools  # noqa: F401  (déclare cm_brief)
from paddock.core import db, guide
from paddock.core.mcp import RESULT_MAX, _text_result
from paddock.core.toolkit import NotFound
from paddock.prep import deck_check, model
from tests.test_prep_deck_check import DeckCheckCase
from tests.test_ref_event_skills import fill

EVENTS = [{"support_id": 30901, "event_skills": [290007]}, {"support_id": 30902, "event_skills": [290007, 290002]}]
KEEP = [{"type": "skills_all", "skill_ids": [290007, 290002, 290003]}]
DECK = [(30901, "owned"), (30902, "borrowed")]


class EventSkillsPrepTest(DeckCheckCase):
    def facts_by_skill(self, deck=None, keep=None) -> dict:
        block = self.check(self.make_run(DECK if deck is None else deck, keep_rule=keep or KEEP))
        return {f["skill_id"]: f for f in self.facts(block, "keep_skill")}

    def test_deck_check_names_the_cards_and_the_source(self) -> None:
        fill(self.db_path, EVENTS)
        facts = self.facts_by_skill()
        two = facts[290007]
        self.assertEqual((two["hint_cards"], two["event_cards"], two["level"]), ([], [30901, 30902], "info"))
        self.assertEqual(two["text"], "Two Blocks : indice sur 0 carte du deck ; indice possible par événement sur 2 "
                                      "cartes ([Test Card] Beta Comet, [Other Card] Gamma Star)")
        self.assertIn("GameTora (statut : guide, relevé du 24/12/2026)", two["source"])
        one = facts[290002]
        self.assertIn("indice sur 1 carte du deck ; indice possible par événement sur 1 carte ([Other Card] Gamma "
                      "Star) ; skill propre", one["text"])
        none = facts[290003]
        self.assertEqual(none["event_cards"], [])
        self.assertTrue(none["text"].endswith("indice possible par événement sur 0 carte"), none["text"])

    def test_deck_check_says_when_never_read(self) -> None:
        fact = self.facts_by_skill()[290007]
        self.assertEqual(fact["text"], "Two Blocks : indice sur 0 carte du deck (événements de carte non renseignés)")
        self.assertIsNone(fact["event_cards"])
        self.assertNotIn("GameTora", fact["source"])

    def test_block_stays_bounded_and_neutral(self) -> None:
        cards = [30901, 30902, 30903, 30904, 30905, 10901]
        skills = list(range(291001, 291001 + deck_check.KEEP_SKILLS_MAX))
        with db.transaction(self.db_path) as conn:
            for skill_id in skills:
                conn.execute("INSERT INTO ref_skills (id, name, rarity, import_id, updated_at) VALUES (?, ?, 1, 1, ?)",
                             (skill_id, f"Invented Skill With A Long Name {skill_id}", "2026-12-24T00:00:00Z"))
        fill(self.db_path, [{"support_id": c, "event_skills": skills} for c in cards])
        run = self.make_run([(c, "borrowed" if c == 30903 else "owned") for c in cards],
                            keep_rule=[{"type": "skills_all", "skill_ids": skills}])
        block = self.check(run)
        facts = self.facts(block, "keep_skill")
        self.assertEqual((len(facts), facts[0]["event_cards"]), (deck_check.KEEP_SKILLS_MAX, cards))
        self.assertIn("sur 6 cartes (", facts[0]["text"])
        self.assertIn(" et 3 de plus)", facts[0]["text"])
        text = json.dumps(block, ensure_ascii=False)
        self.assertLess(len(text), deck_check.MAX_BYTES)
        for word in ("carte donne", "meilleur", "recommand", "score"):
            self.assertNotIn(word, text.lower())

    def test_run_lists_skills_of_rule_and_purchases(self) -> None:
        run_id = self.make_run(DECK, keep_rule=[{"type": "skills_all", "skill_ids": [290002]}])
        item = self.get(f"run:{run_id}")["item"]
        self.assertEqual((item["event_hints"]["state"], item["event_hints"]["skills"]), ("not_fetched", None))
        self.tool("prep_update", {"node": "run", "id": run_id, "base_revision": item["revision"], "changes": {
            "purchases": [{"category": "a", "skills": [{"skill_id": 290007}, {"skill_id": 290003}]}]}})
        fill(self.db_path, EVENTS)
        block = self.get(f"run:{run_id}")["item"]["event_hints"]
        self.assertEqual((block["state"], block["source"], block["status"]), ("fetched", "GameTora", "guide"))
        self.assertEqual(block["skills"], [{"skill_id": 290002, "cards": [30902]},
                                           {"skill_id": 290007, "cards": [30901, 30902]}])
        prep_id = self.get(f"run:{run_id}")["item"]["preparation_id"]
        self.assertNotIn("event_hints", self.get(prep_id)["candidates"][0]["runs"][0])

    def test_run_list_is_bounded_and_says_so(self) -> None:
        fill(self.db_path, [{"support_id": 30901, "event_skills": [290002, 290003, 290007]}])
        run_id = self.make_run(DECK, keep_rule=KEEP)
        full = self.get(f"run:{run_id}")["item"]["event_hints"]
        self.assertEqual((full["skills_total"], full["trimmed"]), (3, None))
        with mock.patch.object(model, "EVENT_HINTS_BUDGET", 70):
            short = self.get(f"run:{run_id}")["item"]["event_hints"]
        self.assertEqual((len(short["skills"]), short["skills_total"]), (1, 3))
        self.assertIn("1 skill(s) sur 3", short["trimmed"])
        self.assertIn("event_from", short["trimmed"])

    def test_heavy_run_stays_under_the_connector_limit(self) -> None:
        cards = [30901, 30902, 30903, 30904, 30905, 10901]
        skills = list(range(291001, 291401))
        with db.transaction(self.db_path) as conn:
            for skill_id in skills:
                conn.execute("INSERT INTO ref_skills (id, name, rarity, import_id, updated_at) VALUES (?, ?, 1, 1, ?)",
                             (skill_id, f"Invented Skill With A Long Name {skill_id}", "2026-12-24T00:00:00Z"))
        run_id = self.make_run([(c, "borrowed" if c == 30903 else "owned") for c in cards],
                               keep_rule=[{"type": "skills_all", "skill_ids": skills[:20]}])
        self.tool("prep_update", {"node": "run", "id": run_id, "base_revision": 1, "changes": {"purchases": [
            {"category": f"c{i}", "skills": [{"skill_id": s} for s in skills[i * 50:(i + 1) * 50]]}
            for i in range(8)]}})
        fill(self.db_path, [{"support_id": c, "event_skills": skills} for c in cards])
        out = self.get(f"run:{run_id}")
        self.assertLessEqual(len(_text_result(out)["content"][0]["text"]), RESULT_MAX)
        self.assertEqual(out["item"]["event_hints"]["skills_total"], 400)
        self.assertIn("sur 400", out["item"]["event_hints"]["trimmed"])
        fact = self.facts(out["item"]["deck_check"], "keep_skill")[0]
        self.assertIsNone(fact["event_cards"])
        self.assertIn("événements de carte non repris", fact["text"])

    def test_brief_counts_next_to_hints(self) -> None:
        args = {"target": {"surface": "turf", "distance": 1600}, "style": "pace", "sections": ["supports"]}
        before = self.tool("cm_brief", args)["supports"]
        self.assertEqual(before["event_skills"]["state"], "not_fetched")
        self.assertTrue(all(i["event_skills"] is None for i in before["items"]))
        fill(self.db_path, [{"support_id": 30901, "event_skills": [290001, 290002]}])
        after = self.tool("cm_brief", args)["supports"]
        self.assertEqual((after["event_skills"]["state"], after["event_skills"]["source"]), ("fetched", "GameTora"))
        items = {i["support_card_id"]: i for i in after["items"]}
        # 290002 exige Medium (distance_type==3), la cible est Mile.
        self.assertEqual(items[30901]["event_skills"], {"total": 2, "compatible": 1})
        self.assertEqual(items[30902]["event_skills"], {"total": 0, "compatible": 0})

    def test_other_account_reads_its_own_deck_only(self) -> None:
        fill(self.db_path, EVENTS)
        run_id = self.make_run(DECK, keep_rule=KEEP)
        with self.assertRaises(NotFound):
            self.get(f"run:{run_id}", account_id=self.other_id)

    def test_guide_and_instructions_say_source_and_status(self) -> None:
        text = guide.guide_text()
        section = text.split("## Skills d'événements des cartes support", 1)[1].split("\n## ", 1)[0]
        for word in ("GameTora", "guide", "event_skills", "event_from", "event_hints", "not_fetched", "peut donner"):
            self.assertIn(word, section)
        line = next(x for x in guide.INSTRUCTIONS.splitlines() if "GameTora" in x)
        for word in ("événement", "guide", "peut donner", "non renseigné"):
            self.assertIn(word, line)
