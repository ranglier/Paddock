"""Outils communs aux tests des préparations et de cm_brief : référentiel et roster factices, appels d'outils."""

from __future__ import annotations

import unittest
from typing import Any

from paddock.core import db, toolkit
from paddock.core.toolkit import ToolContext
from paddock.ref.importer import import_master
from paddock.roster import importer, parser
from paddock.prep import tools as prep_tools  # noqa: F401  (déclare le kind et les outils)
from tests.support import DbTestCase
from tests.test_ref_fixtures import write_master
from tests.test_roster_support import export, support, uma, veteran


def custom_veteran(trained_id: int, card_id: int = 900101, **changes: Any) -> dict[str, Any]:
    """Vétéran factice ; changes remplace des clés de l'export (stats, proper_*, skill_array…)."""
    skills = changes.pop("skills", None)
    factors = changes.pop("factors", None)
    data = veteran(trained_id, card_id=card_id, skills=skills, factors=factors)
    data.update(changes)
    return data


def account_export(veterans: list[dict[str, Any]] | None = None) -> dict[str, bytes]:
    return export(
        umas=[uma(900101, rarity=3, talent_level=2), uma(900201, rarity=4)],
        supports=[support(30901, limit_break=4, level=50), support(30902, limit_break=1, level=30)],
        veterans=veterans if veterans is not None else [
            custom_veteran(5001, skills=[(290001, 1), (290002, 1)], factors=[(103, 0), (3301, 0)],
                           proper_running_style_senko=7),
            custom_veteran(5002, card_id=900201, skills=[(290003, 1)], factors=[(3301, 0)], speed=1250),
            custom_veteran(5003, skills=[(290001, 1)], factors=[(101, 0)], proper_distance_middle=8),
        ],
    )


class PrepTestCase(DbTestCase):
    """Base migrée ; with_reference : importe le mini master.mdb ; roster factice importé pour le compte."""

    with_reference = True

    def setUp(self) -> None:
        super().setUp()
        if self.with_reference:
            import_master(self.db_path, write_master(self.data_dir / "master.mdb"))
        self.import_roster(account_export())
        self.other_id = self.add_account("autre")
        self.import_roster(export(umas=[uma(900101)], supports=[support(30901)],
                                  veterans=[custom_veteran(6001)]), self.other_id)

    def import_roster(self, files: dict[str, bytes], account_id: int | None = None) -> None:
        with db.transaction(self.db_path) as conn:
            importer.apply(conn, account_id or self.account_id, parser.parse_files(files), "sync")

    def tool(self, name: str, args: dict[str, Any], account_id: int | None = None) -> dict[str, Any]:
        tool = toolkit.TOOLS[name]
        with db.transaction(self.db_path, write=tool.write) as conn:
            return tool.handler(ToolContext(conn, account_id or self.account_id), args)

    def get(self, ident: Any, account_id: int | None = None) -> dict[str, Any]:
        with db.transaction(self.db_path, write=False) as conn:
            return toolkit.KINDS["preparation"].get(ToolContext(conn, account_id or self.account_id), ident)

    def list(self, filters: dict | None = None, account_id: int | None = None, offset: int = 0,
             limit: int = 25) -> dict[str, Any]:
        with db.transaction(self.db_path, write=False) as conn:
            return toolkit.KINDS["preparation"].list(ToolContext(conn, account_id or self.account_id),
                                                     filters or {}, offset, limit)

    def count(self, table: str) -> int:
        with db.transaction(self.db_path, write=False) as conn:
            return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def build_tree(self) -> dict[str, int]:
        """Préparation complète : une candidate, une run build détaillée, une run parent, deux vétérans."""
        prep_ = self.tool("prep_create", {"title": "CM de test", "cm_id": 22, "notes": "notes",
                                          "target": {"surface": "turf", "distance": 2000,
                                                     "date_status": "estimated", "start_at": "2027-01-10"}})
        prep_id = prep_["preparation"]["id"]
        cand = self.tool("prep_add", {"node": "candidate", "parent_id": prep_id,
                                      "fields": {"card_id": 900101, "role": "as", "style": "pace"}})["item"]
        run = self.tool("prep_add", {"node": "run", "parent_id": cand["id"], "fields": {
            "kind": "build", "label": "principale", "scenario_id": 1,
            "deck": [{"support_card_id": 30901, "source": "owned"}, {"support_card_id": 30902, "source": "borrowed"}],
            "stat_targets": {"speed": 1200, "stamina": 800},
            "keep_rule": [
                {"type": "aptitude_min", "aptitude": "medium", "min": "S", "label": "Medium S"},
                {"type": "stat_min", "stat": "speed", "min": 1100},
                {"type": "skills_all", "skill_ids": [290001]},
                {"type": "skills_count", "skill_ids": [290002, 290003], "min": 1},
                {"type": "factor_min", "factor_group_id": 1, "min_stars": 3},
            ],
            "purchases": [
                {"category": "debuff", "label": "Débuffs", "rank": 2, "reason": "ensuite",
                 "skills": [{"skill_id": 290002}]},
                {"category": "accel", "label": "Accélération", "rank": 1, "reason": "d'abord",
                 "skills": [{"skill_id": 290001, "note": "si l'indice tombe"}, {"skill_id": 290003}]},
            ],
            "parents": {"owned": {"veteran_id": 5002}, "borrowed": {"lender_id": "402118557390",
                                                                     "description": "Stamina 3 étoiles"}},
            "reasons": "raisons",
        }})["item"]
        parent_run = self.tool("prep_add", {"node": "run", "parent_id": cand["id"], "fields": {
            "kind": "parent", "card_id": 900201, "label": "parent"}})["item"]
        self.tool("prep_attach_veteran", {"run_id": run["id"], "veteran_id": 5003, "label": "reserve"})
        self.tool("prep_attach_veteran", {"run_id": run["id"], "veteran_id": 5001, "note": "première"})
        return {"prep": prep_id, "candidate": cand["id"], "run": run["id"], "parent_run": parent_run["id"]}


class SupportTest(unittest.TestCase):
    def test_export_is_parsable(self) -> None:
        parsed = parser.parse_files(account_export())
        self.assertEqual(len(parsed.veterans), 3)
