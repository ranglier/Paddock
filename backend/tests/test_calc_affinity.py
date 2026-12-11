"""Calcul d'affinité (paddock.calc.affinity) : données factices, et relevés réels si les fichiers sont fournis."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import unittest
from pathlib import Path

from paddock.calc import affinity

# Référentiel factice : groupes de relation (points), membres, victoires G1 simples (identifiant > groupe), paliers.
POINTS = {1: 10, 2: 7, 3: 2}
MEMBERS = {
    11: {1, 2, 3},
    12: {1, 2},
    13: {1, 3},
    14: {2, 3},
    15: {3},
    16: set(),
}
G1 = {501: 50, 502: 50, 503: 60, 504: 70}   # 501 et 502 : deux variantes de la même course (même groupe)
RANKS = [{"rank": 1, "min": 0, "max": 50}, {"rank": 2, "min": 51, "max": 150}, {"rank": 3, "min": 151, "max": 9999}]
REF = dict(relation_points=POINTS, relation_members=MEMBERS, g1_groups=G1, ranks=RANKS)


def parent(chara, wins=(), grandparents=()):
    return {"chara_id": chara, "wins": list(wins),
            "grandparents": [{"chara_id": c, "wins": list(w)} for c, w in grandparents]}


class AffinityTest(unittest.TestCase):
    def test_pair_and_triple(self) -> None:
        self.assertEqual(affinity.pair(11, 12, POINTS, MEMBERS), 17)
        self.assertEqual(affinity.pair(11, 11, POINTS, MEMBERS), 0)
        self.assertEqual(affinity.triple(11, 12, 13, POINTS, MEMBERS), 10)
        self.assertEqual(affinity.triple(11, 12, 12, POINTS, MEMBERS), 0)
        self.assertEqual(affinity.pair(11, 99, POINTS, MEMBERS), 0)

    def test_total_without_wins(self) -> None:
        p1 = parent(12, grandparents=[(13, ()), (14, ())])
        p2 = parent(13, grandparents=[(14, ()), (15, ())])
        result = affinity.affinity(11, p1, p2, **REF)
        # paires : (11,12)=17, (11,13)=12, (12,13)=10 ; triplets : (11,12,13)=10, (11,12,14)=7,
        # (11,13,14)=2, (11,13,15)=2
        self.assertEqual(result["value"], 17 + 12 + 10 + 10 + 7 + 2 + 2)
        self.assertEqual(result["detail"]["pairs_total"], 39)
        self.assertEqual(result["detail"]["triples_total"], 21)
        self.assertEqual(result["detail"]["g1_bonus"], 0)
        self.assertEqual(result["detail"]["rank"], 2)
        self.assertEqual(result["detail"]["symbol"], "cercle")
        self.assertEqual(result["status"], "verified_in_game")
        self.assertEqual(result["status_label"], "vérifié en jeu")
        self.assertTrue(result["limits"])
        self.assertIn("triplet", result["formula"])
        json.dumps(result)

    def test_g1_wins_matched_by_group_on_five_links(self) -> None:
        p1 = parent(16, wins=[501, 503, 999], grandparents=[(16, [502]), (16, [504])])
        p2 = parent(16, wins=[502, 503, 504], grandparents=[(16, [501, 503]), (16, [])])
        result = affinity.affinity(15, p1, p2, **REF)
        links = {tuple(link["between"]): link["common_g1"] for link in result["detail"]["g1_links"]}
        # 999 n'est pas une victoire G1 simple : ignorée. 501 et 502 sont du même groupe.
        self.assertEqual(links[("parent1", "parent2")], 2)
        self.assertEqual(links[("parent1", "parent1.grandparent1")], 1)
        self.assertEqual(links[("parent1", "parent1.grandparent2")], 0)
        self.assertEqual(links[("parent2", "parent2.grandparent1")], 2)
        self.assertEqual(links[("parent2", "parent2.grandparent2")], 0)
        self.assertEqual(result["detail"]["g1_bonus"], 3 * 5)
        self.assertEqual(result["value"], 15)   # aucune relation commune : seules les victoires comptent

    def test_ranks(self) -> None:
        self.assertEqual(affinity.rank_of(50, RANKS), 1)
        self.assertEqual(affinity.rank_of(51, RANKS), 2)
        self.assertEqual(affinity.rank_of(150, RANKS), 2)
        self.assertEqual(affinity.rank_of(151, RANKS), 3)
        self.assertIsNone(affinity.rank_of(-1, RANKS))

    def test_missing_grandparent_is_skipped_and_said(self) -> None:
        p1 = parent(12, grandparents=[(13, ())])
        p2 = parent(13)
        result = affinity.affinity(11, p1, p2, **REF)
        self.assertEqual(len(result["detail"]["triples"]), 1)
        self.assertTrue(any("grand-parent" in w for w in result["warnings"]))

    def test_bad_input(self) -> None:
        with self.assertRaises(ValueError):
            affinity.affinity(11, {"wins": []}, parent(13), **REF)


MASTER = os.environ.get("PADDOCK_TEST_MASTER_MDB")
EXPORT = os.environ.get("PADDOCK_TEST_EXPORT_DIR")
NOTES = os.environ.get("PADDOCK_TEST_AFFINITY_NOTES")


@unittest.skipUnless(MASTER and EXPORT and NOTES,
                     "PADDOCK_TEST_MASTER_MDB, PADDOCK_TEST_EXPORT_DIR et PADDOCK_TEST_AFFINITY_NOTES requis")
class RealAffinityTest(unittest.TestCase):
    """Rejoue les relevés du fichier de relevés à partir du vrai master.mdb et du vrai export (local seulement).
    Le chargement ci-dessous préfigure le chargeur à brancher à l'intégration.

    Le fichier de relevés est la feuille préparée avant la vérification en jeu : les symboles observés n'y sont
    pas, et ses totaux « attendus » apparient les victoires par identifiant exact (variante réfutée depuis).
    Le test vérifie donc que, avec cet appariement (groupe = identifiant), le calcul redonne exactement ces
    totaux : identification des trios, paires, triplets et liens de victoires. Il affiche ensuite le total et le
    palier de la formule vérifiée (appariement par groupe)."""

    def test_replay(self) -> None:
        mdb = sqlite3.connect(f"file:{MASTER}?mode=ro&immutable=1", uri=True)
        ref = {
            "relation_points": dict(mdb.execute("SELECT relation_type, relation_point FROM succession_relation")),
            "relation_members": {},
            "g1_groups": dict(mdb.execute("SELECT id, group_id FROM single_mode_wins_saddle "
                                          "WHERE win_saddle_type = 3")),
            "ranks": [{"rank": r, "min": lo, "max": hi} for r, lo, hi in mdb.execute(
                "SELECT relation_rank, rank_value_min, rank_value_max FROM succession_relation_rank")],
        }
        for relation, chara in mdb.execute("SELECT relation_type, chara_id FROM succession_relation_member"):
            ref["relation_members"].setdefault(chara, set()).add(relation)

        def text(category: int, index: int) -> str:
            row = mdb.execute('SELECT text FROM text_data WHERE category = ? AND "index" = ?',
                              (category, index)).fetchone()
            return row[0] if row else ""

        veterans = json.loads((Path(EXPORT) / "trained_chara_data.json").read_text(encoding="utf-8"))
        by_signature = {}
        for vet in veterans:
            lineage = {e["position_id"]: e for e in vet["succession_chara_array"]}
            if 10 not in lineage or 20 not in lineage:
                continue
            signature = (text(4, vet["card_id"]), vet["rank_score"], vet["create_time"][:10])
            by_signature[signature] = {
                "chara_id": vet["card_id"] // 100, "wins": vet["win_saddle_id_array"],
                "grandparents": [{"chara_id": lineage[p]["card_id"] // 100, "wins": lineage[p]["win_saddle_id_array"]}
                                 for p in (10, 20)]}
        charas = {text(6, i): i for (i,) in mdb.execute("SELECT DISTINCT chara_id FROM card_data")}

        exact = dict(ref, g1_groups={w: w for w in ref["g1_groups"]})
        notes = Path(NOTES).read_text(encoding="utf-8")
        parent_re = re.compile(r"- Parent [12] : (.+), score (\d+), créée le (\d{4}-\d{2}-\d{2}),")
        replayed, mismatches, verified = 0, [], []
        for block in re.split(r"\n## ", notes)[1:]:
            uma = re.search(r"- Uma à entraîner : (.+)", block).group(1).strip()
            expected = re.search(r"- Attendu, formule des outils 2026 : (\d+) \(([^)]+)\)", block)
            parents = [by_signature.get((n, int(s), d)) for n, s, d in parent_re.findall(block)]
            if uma not in charas or len(parents) != 2 or None in parents:
                continue
            planned = affinity.affinity(charas[uma], parents[0], parents[1], **exact)
            result = affinity.affinity(charas[uma], parents[0], parents[1], **ref)
            replayed += 1
            title = block.splitlines()[0].split(" - ")[0]
            if planned["value"] != int(expected.group(1)):
                mismatches.append((title, planned["value"], expected.group(1)))
            verified.append(f"{title} : {result['value']} ({result['detail']['symbol']})")
        print(f"\nRelevés rejoués : {replayed} ; écarts avec les totaux de la feuille : {mismatches} ; "
              f"formule vérifiée : {verified}")
        self.assertGreater(replayed, 0)
        self.assertEqual(mismatches, [])
