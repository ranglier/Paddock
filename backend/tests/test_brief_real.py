"""cm_brief sur les vrais fichiers (PADDOCK_TEST_MASTER_MDB et PADDOCK_TEST_EXPORT_DIR) ; ignoré sinon.

Vérifie que la réponse reste bornée et qu'elle porte la condition d'unique des umas possédées. N'affiche que des
tailles et des compteurs, jamais de donnée du compte.
"""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

from paddock.brief import brief
from paddock.brief import tools as brief_tools  # noqa: F401
from paddock.core import db, toolkit
from paddock.core.toolkit import ToolContext
from paddock.ref.importer import import_master
from paddock.roster import importer, parser
from tests.support import DbTestCase

MASTER = os.environ.get("PADDOCK_TEST_MASTER_MDB")
EXPORT = os.environ.get("PADDOCK_TEST_EXPORT_DIR")
# Intégration C2 : le connecteur refuse au-delà de 80 000 caractères ; la réponse par défaut doit en rester loin.
MAX_BYTES = 50_000


@unittest.skipUnless(MASTER and EXPORT, "PADDOCK_TEST_MASTER_MDB et PADDOCK_TEST_EXPORT_DIR non définis")
class RealBriefTest(DbTestCase):
    def setUp(self) -> None:
        super().setUp()
        import_master(self.db_path, Path(MASTER))
        files = {p.name: p.read_bytes() for p in Path(EXPORT).glob("*.json") if p.name in parser.EXPORT_FILES}
        with db.transaction(self.db_path) as conn:
            importer.apply(conn, self.account_id, parser.parse_files(files), "manual")

    def brief(self, args: dict) -> dict:
        with db.transaction(self.db_path, write=False) as conn:
            return toolkit.TOOLS["cm_brief"].handler(ToolContext(conn, self.account_id), args)

    def all_umas(self, args: dict) -> list[dict]:
        items, offset = [], 0
        while offset is not None:
            page = self.brief({**args, "sections": ["umas"], "page": {"umas": {"offset": offset, "limit": 60}}})
            items += page["umas"]["items"]
            offset = page["umas"]["next_offset"]
        return items

    def check(self, args: dict, label: str) -> dict:
        out = self.brief(args)
        size = len(json.dumps(out, ensure_ascii=False).encode())
        print(f"\ncm_brief {label} : {size} octets ; umas {out['umas']['total']}, cartes {out['supports']['total']}, "
              f"vétérans {out['veterans']['total']}, notes {out['knowledge']['total']}, "
              f"manques {[m['code'] for m in out['missing']]}")
        self.assertLess(size, MAX_BYTES)
        self.assertLessEqual(len(out["supports"]["items"]), 60)
        for section, (_default, maximum) in brief.PAGES.items():
            alone = self.brief({**args, "sections": [section], "page": {section: {"limit": maximum}}})
            alone_size = len(json.dumps(alone, ensure_ascii=False).encode())
            print(f"  {section} seule, {maximum} par page : {alone_size} octets")
            self.assertLessEqual(alone_size, brief.BUDGET_BYTES)
        heal = [u for u in self.all_umas(args) if u["unique_skill"] and any(
            "activate_count_heal" in (c["condition"] or "") for c in u["unique_skill"]["conditions"])]
        print(f"umas dont l'unique dépend de activate_count_heal : {len(heal)}")
        self.assertTrue(heal)
        return out

    def test_cm_turf_2000(self) -> None:
        with db.transaction(self.db_path, write=False) as conn:
            row = conn.execute("""SELECT DISTINCT m.cm_id FROM ref_cm_races m
                                  JOIN ref_race_instances i ON i.id = m.race_instance_id
                                  JOIN ref_races r ON r.id = i.race_id
                                  JOIN ref_race_courses c ON c.id = r.course_set_id
                                  WHERE c.distance = 2000 AND c.ground = 1 ORDER BY m.cm_id LIMIT 1""").fetchone()
        self.assertIsNotNone(row)
        out = self.check({"cm_id": row[0]}, "CM gazon 2000 m")
        self.assertEqual((out["target"]["surface"], out["target"]["distance"]), ("turf", 2000))

    def test_free_target(self) -> None:
        out = self.check({"target": {"surface": "turf", "distance": 2000}, "style": "Pace Chaser"},
                         "gazon 2000 m Pace Chaser")
        self.assertEqual(out["target"]["style"], "pace")
