"""Chargeurs branchés à l'intégration : affinité (référentiel et vétérans du compte) et dates de fin des CM.

De bout en bout sur données factices : import du mini master.mdb, import d'un export, outil calc. Facultatif : vrais
fichiers (PADDOCK_TEST_MASTER_MDB et PADDOCK_TEST_EXPORT_DIR), comparaison de l'outil au calcul direct.
"""

from __future__ import annotations

import json
import os
import sqlite3
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from paddock.calc import affinity, loaders
from paddock.calc import tools as calc_tools  # noqa: F401  (déclare l'outil et branche le chargeur)
from paddock.core import db, toolkit
from paddock.core.toolkit import ToolContext, ToolError
from paddock.knowledge import hygiene, model
from paddock.knowledge import tools as knowledge_tools  # noqa: F401  (branche le chargeur des CM)
from paddock.ref import queries as ref_queries
from paddock.ref.importer import import_master
from paddock.roster import importer, parser, upload
from tests.support import DbTestCase
from tests.test_ref_fixtures import T0, master_data, write_master
from tests.test_roster_support import ancestor, export, veteran


def g1_master() -> dict:
    data = master_data()
    blank = {f"race_instance_id_{i}": 0 for i in range(1, 9)}
    data["single_mode_wins_saddle"] += [
        {"id": 2, "priority": 1, "group_id": 20, "condition": 0, "win_saddle_type": 3, **blank},
        {"id": 3, "priority": 1, "group_id": 20, "condition": 0, "win_saddle_type": 3, **blank},
        {"id": 4, "priority": 1, "group_id": 40, "condition": 0, "win_saddle_type": 3, **blank},
    ]
    data["succession_relation_rank"].append({"relation_rank": 3, "rank_value_min": 151, "rank_value_max": 9999})
    return data


def lineage_export() -> dict[str, bytes]:
    p1 = veteran(8001, card_id=900101, ancestors=[ancestor(10, 900201, saddles=[3]), ancestor(20, 900301, saddles=[1])])
    p1["win_saddle_id_array"] = [2, 4, 1]
    p2 = veteran(8002, card_id=900201, ancestors=[ancestor(10, 900101, saddles=[4]), ancestor(20, 900101, saddles=[1])])
    p2["win_saddle_id_array"] = [3]
    return export(veterans=[p1, p2])


class AffinityLoaderTest(DbTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.assertIs(loaders.affinity_loader(), loaders.load_affinity)
        with db.transaction(self.db_path) as conn:
            importer.apply(conn, self.account_id, parser.parse_files(lineage_export()), "sync")

    def calc(self, args: dict, account_id: int | None = None) -> dict:
        with db.transaction(self.db_path, write=False) as conn:
            return toolkit.TOOLS["calc"].handler(ToolContext(conn, account_id or self.account_id),
                                                 {"name": "affinity", "args": args})

    def test_without_reference(self) -> None:
        with self.assertRaises(ToolError) as caught:
            self.calc({"trainee_chara_id": 9003, "parent1_id": 8001, "parent2_id": 8002})
        self.assertIn("référentiel", str(caught.exception).lower())

    def test_end_to_end(self) -> None:
        import_master(self.db_path, write_master(self.data_dir / "master.mdb", g1_master()))
        # Paires : (9003, 9002) = 3, (9001, 9002) = 2 ; triplets nuls ; victoires G1 communes par groupe : parent 1 et
        # parent 2 (groupe 20), parent 1 et son parent 10 (saddle 3, groupe 20) : 2 x 3 points.
        result = self.calc({"trainee_card_id": 900301, "parent1_id": 8001, "parent2_id": 8002})
        self.assertEqual(result["value"], 11)
        self.assertEqual(result["detail"]["rank"], 1)
        self.assertEqual(result["status"], "verified_in_game")
        self.assertEqual(result["detail"]["charas"]["trainee"], 9003)
        self.assertIn("reference", result["freshness"])
        self.assertIn("veterans", result["freshness"])
        same = self.calc({"trainee_chara_id": 9003, "parent1_id": "8001", "parent2_id": 8002})
        self.assertEqual(same["value"], 11)
        # La carte du référentiel donne le personnage quand elle existe (ici 900101 -> 9001).
        self.assertEqual(self.calc({"trainee_card_id": 900101, "parent1_id": 8001, "parent2_id": 8002})
                         ["detail"]["charas"]["trainee"], 9001)

    def test_errors(self) -> None:
        import_master(self.db_path, write_master(self.data_dir / "master.mdb", g1_master()))
        other = self.add_account("autre")
        cases = [
            ({"parent1_id": 8001, "parent2_id": 8002}, "trainee"),
            ({"trainee_chara_id": 9003, "parent1_id": 8001}, "parent2_id"),
            ({"trainee_chara_id": 9003, "parent1_id": 8001, "parent2_id": 8001}, "différents"),
            ({"trainee_chara_id": 9003, "parent1_id": 8001, "parent2_id": 9999}, "introuvable"),
            ({"trainee_chara_id": "x", "parent1_id": 8001, "parent2_id": 8002}, "entier"),
        ]
        for args, fragment in cases:
            with self.subTest(args=args), self.assertRaises(ToolError) as caught:
                self.calc(args)
            self.assertIn(fragment, str(caught.exception))
        with self.assertRaises(ToolError) as caught:   # vétérans d'un autre compte : introuvables
            self.calc({"trainee_chara_id": 9003, "parent1_id": 8001, "parent2_id": 8002}, account_id=other)
        self.assertIn("introuvable", str(caught.exception))


class CmEndLoaderTest(DbTestCase):
    def test_cm_end_dates_from_reference(self) -> None:
        self.assertIs(hygiene.cm_end_loader(), ref_queries.cm_end_dates)
        import_master(self.db_path, write_master(self.data_dir / "master.mdb"))
        conn = self.conn()
        self.assertEqual(ref_queries.cm_end_dates(conn, ["22", "abc", "999"]),
                         {"22": datetime.fromtimestamp(T0 + 864000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
        with db.transaction(self.db_path) as wconn:
            note = model.create_note(wconn, level="fact", account_id=self.account_id, body="méta du CM",
                                     source_label="essai", status="guide", author="player")
            model.set_links(wconn, note, [{"type": "cm", "key": "22"}])
            wconn.execute("UPDATE knowledge_notes SET state = 'validated' WHERE id = ?", (note,))
        queue = hygiene.review_queue(conn, self.account_id)
        self.assertEqual([n["id"] for n in queue], [note])
        self.assertTrue(any("CM 22 terminé" in r for r in queue[0]["due_reasons"]))


MASTER = os.environ.get("PADDOCK_TEST_MASTER_MDB", "")
EXPORT = os.environ.get("PADDOCK_TEST_EXPORT_DIR", "")


@unittest.skipUnless(MASTER and EXPORT, "PADDOCK_TEST_MASTER_MDB et PADDOCK_TEST_EXPORT_DIR requis")
class RealAffinityLoaderTest(DbTestCase):
    """Vrais fichiers (local seulement) : outil calc contre calcul direct depuis master.mdb et l'export."""

    def test_tool_matches_direct_computation(self) -> None:
        import_master(self.db_path, Path(MASTER))
        files = {name: (Path(EXPORT) / name).read_bytes()
                 for name in ("card_data.json", "support_card_data.json", "trained_chara_data.json")}
        with db.transaction(self.db_path) as conn:
            upload.receive_upload(conn, self.account_id, files, "sync")
        with closing(sqlite3.connect(f"file:{MASTER}?mode=ro&immutable=1", uri=True)) as mdb:
            points = dict(mdb.execute("SELECT relation_type, relation_point FROM succession_relation"))
            ref = {"relation_points": points,
                   "relation_members": {},
                   "g1_groups": dict(mdb.execute("SELECT id, group_id FROM single_mode_wins_saddle "
                                                 "WHERE win_saddle_type = 3")),
                   "ranks": [{"rank": r, "min": lo, "max": hi} for r, lo, hi in mdb.execute(
                       "SELECT relation_rank, rank_value_min, rank_value_max FROM succession_relation_rank")]}
            for relation, chara in mdb.execute("SELECT relation_type, chara_id FROM succession_relation_member"):
                ref["relation_members"].setdefault(chara, set()).add(relation)
        vets = []
        for vet in json.loads(files["trained_chara_data.json"]):
            lineage = {e["position_id"]: e for e in vet["succession_chara_array"]}
            if 10 in lineage and 20 in lineage:
                vets.append((vet["trained_chara_id"], {
                    "chara_id": vet["card_id"] // 100, "wins": vet["win_saddle_id_array"],
                    "grandparents": [{"chara_id": lineage[p]["card_id"] // 100,
                                      "wins": lineage[p]["win_saddle_id_array"]} for p in (10, 20)]}))
        trainees = sorted({c["card_id"] for c in json.loads(files["card_data.json"])})
        compared = 0
        for index in range(0, min(len(vets) - 1, 40), 2):
            (id1, p1), (id2, p2) = vets[index], vets[index + 1]
            card = trainees[index % len(trainees)]
            if len({card // 100, p1["chara_id"], p2["chara_id"]}) < 3:
                continue
            expected = affinity.affinity(card // 100, p1, p2, **ref)
            with db.transaction(self.db_path, write=False) as conn:
                got = toolkit.TOOLS["calc"].handler(ToolContext(conn, self.account_id), {
                    "name": "affinity", "args": {"trainee_card_id": card, "parent1_id": id1, "parent2_id": id2}})
            self.assertEqual((got["value"], got["detail"]), (expected["value"], expected["detail"]))
            compared += 1
        print(f"\nTrios comparés (outil calc contre calcul direct) : {compared}")
        self.assertGreater(compared, 0)
