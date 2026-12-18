"""Taille des réponses sur les vrais fichiers (PADDOCK_TEST_MASTER_MDB et PADDOCK_TEST_EXPORT_DIR) ; ignoré sinon.

Intégration C2 : le connecteur refuse un résultat au-delà de RESULT_MAX (80 000 caractères). Les réponses courantes
doivent en rester loin : 50 000 octets au plus. N'affiche que des tailles, jamais de donnée du compte.
"""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

from paddock.app import load_domains
from paddock.core import db, toolkit
from paddock.core.toolkit import ToolContext
from paddock.ref.importer import import_master
from paddock.roster import importer, parser
from tests.support import DbTestCase

MASTER = os.environ.get("PADDOCK_TEST_MASTER_MDB")
EXPORT = os.environ.get("PADDOCK_TEST_EXPORT_DIR")
MAX_BYTES = 50_000

load_domains()


def size(value) -> int:
    return len(json.dumps(value, ensure_ascii=False, default=str).encode())


@unittest.skipUnless(MASTER and EXPORT, "PADDOCK_TEST_MASTER_MDB et PADDOCK_TEST_EXPORT_DIR non définis")
class RealSizesTest(DbTestCase):
    def setUp(self) -> None:
        super().setUp()
        import_master(self.db_path, Path(MASTER))
        files = {p.name: p.read_bytes() for p in Path(EXPORT).glob("*.json") if p.name in parser.EXPORT_FILES}
        with db.transaction(self.db_path) as conn:
            importer.apply(conn, self.account_id, parser.parse_files(files), "manual")

    def tool(self, name: str, args: dict) -> dict:
        tool = toolkit.TOOLS[name]
        with db.transaction(self.db_path, write=tool.write) as conn:
            return tool.handler(ToolContext(conn, self.account_id), args)

    def get(self, kind: str, ident) -> dict:
        with db.transaction(self.db_path, write=False) as conn:
            return toolkit.KINDS[kind].get(ToolContext(conn, self.account_id), ident)

    def ids(self, sql: str, *params) -> list[int]:
        with db.transaction(self.db_path, write=False) as conn:
            return [r[0] for r in conn.execute(sql, params)]

    def test_veteran_get(self) -> None:
        ids = self.ids("SELECT trained_chara_id FROM roster_veterans WHERE account_id = ?", self.account_id)
        biggest = max(size(self.get("veteran", i)) for i in ids)
        print(f"\nget veteran : {biggest} octets au plus ({len(ids)} vétérans)")
        self.assertLess(biggest, MAX_BYTES)

    def test_support_card_get(self) -> None:
        ids = self.ids("SELECT id FROM ref_support_cards")
        biggest = max(size(self.get("support_card", i)) for i in ids)
        owned = self.ids("SELECT support_card_id FROM roster_supports WHERE account_id = ?", self.account_id)
        biggest_owned = max(size(self.get("owned_support", i)) for i in owned)
        print(f"\nget support_card : {biggest} octets au plus ({len(ids)} cartes) ; owned_support : {biggest_owned}")
        self.assertLess(biggest, MAX_BYTES)
        self.assertLess(biggest_owned, MAX_BYTES)

    def test_full_preparation_get(self) -> None:
        """Préparation chargée : 3 candidates, chacune une run build (deck de 6 cartes possédées, règle de 5
        conditions, 5 catégories d'achats de 6 skills, textes de 1 000 caractères, 8 vétérans rattachés) et une run
        parent."""
        umas = self.ids("SELECT card_id FROM roster_umas WHERE account_id = ? ORDER BY card_id LIMIT 3",
                        self.account_id)
        supports = self.ids("SELECT support_card_id FROM roster_supports WHERE account_id = ? "
                            "ORDER BY support_card_id LIMIT 6", self.account_id)
        skills = self.ids("SELECT id FROM ref_skills ORDER BY id LIMIT 30")
        vets = self.ids("SELECT trained_chara_id FROM roster_veterans WHERE account_id = ? ORDER BY 1",
                        self.account_id)
        text = "x" * 1000
        prep = self.tool("prep_create", {"title": "Essai de taille", "notes": text,
                                         "target": {"surface": "turf", "distance": 2000}})["preparation"]
        for n, card in enumerate(umas):
            cand = self.tool("prep_add", {"node": "candidate", "parent_id": prep["id"],
                                          "fields": {"card_id": card, "role": "as", "style": "pace"}})["item"]
            run = self.tool("prep_add", {"node": "run", "parent_id": cand["id"], "fields": {
                "kind": "build", "label": "principale", "reasons": text,
                "deck": [{"support_card_id": s, "source": "owned"} for s in supports],
                "stat_targets": {"speed": 1200, "stamina": 800, "power": 900, "guts": 400, "wiz": 900},
                "keep_rule": [{"type": "aptitude_min", "aptitude": "medium", "min": "A"},
                              {"type": "stat_min", "stat": "speed", "min": 1100},
                              {"type": "skills_all", "skill_ids": skills[:3]},
                              {"type": "skills_count", "skill_ids": skills[3:8], "min": 2},
                              {"type": "factor_min", "factor_group_id": 1, "min_stars": 3}],
                "purchases": [{"category": f"c{i}", "label": f"catégorie {i}", "rank": i, "reason": text[:200],
                               "skills": [{"skill_id": k} for k in skills[i * 6:(i + 1) * 6]]} for i in range(5)],
            }})["item"]
            self.tool("prep_add", {"node": "run", "parent_id": cand["id"],
                                   "fields": {"kind": "parent", "card_id": card, "label": "parent"}})
            for vet in vets[n * 8:(n + 1) * 8]:
                self.tool("prep_attach_veteran", {"run_id": run["id"], "veteran_id": vet, "note": text[:300]})
        got = self.get("preparation", prep["id"])
        print(f"\nget preparation chargée : {size(got)} octets")
        self.assertLess(size(got), MAX_BYTES)
