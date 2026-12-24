"""Noms du référentiel dans les réponses du roster (owned_uma, owned_support, veteran), filtre name, recherche par
nom, et réponses valides sans référentiel."""

from __future__ import annotations

from paddock.core import db, toolkit
from paddock.core.toolkit import ToolContext
from paddock.ref.importer import import_master
from paddock.roster import importer, parser
from paddock.roster import tools  # noqa: F401  (déclare les kinds)
from tests.support import DbTestCase
from tests.test_ref_fixtures import write_master
from tests.test_roster_support import ancestor, export, support, uma, veteran


def named_export() -> dict[str, bytes]:
    """Export dont les identifiants existent dans le mini master.mdb factice."""
    lineage = [ancestor(10, 900201, factors=[(103, 0)], saddles=[1]), ancestor(20, 900101, saddles=[])]
    vet = veteran(7001, card_id=900101, skills=[(290001, 1), (424242, 1)], factors=[(101, 0), (3301, 0)],
                  ancestors=lineage)
    vet["win_saddle_id_array"] = [1, 777]
    vet["support_card_list"] = [{"position": 1, "support_card_id": 30901, "exp": 0, "limit_break_count": 4}]
    return export(umas=[uma(900101, skills=[{"skill_id": 290001, "level": 1}]), uma(900201)],
                  supports=[support(30901, limit_break=4), support(30902)], veterans=[vet])


class NamesTestCase(DbTestCase):
    def setUp(self) -> None:
        super().setUp()
        with db.transaction(self.db_path) as conn:
            importer.apply(conn, self.account_id, parser.parse_files(named_export()), "sync")

    def with_reference(self) -> None:
        import_master(self.db_path, write_master(self.data_dir / "master.mdb"))

    def ctx_call(self, fn):
        with db.transaction(self.db_path, write=False) as conn:
            return fn(ToolContext(conn, self.account_id))

    def list(self, kind: str, filters: dict | None = None) -> dict:
        return self.ctx_call(lambda ctx: toolkit.KINDS[kind].list(ctx, filters or {}, 0, 25))

    def get(self, kind: str, ident) -> dict:
        return self.ctx_call(lambda ctx: toolkit.KINDS[kind].get(ctx, ident))

    def search(self, kind: str, query: str) -> list:
        return toolkit.search_items(self.ctx_call(lambda ctx: toolkit.KINDS[kind].search(ctx, query, 10)))


class WithReferenceTest(NamesTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.with_reference()

    def test_owned_uma_names(self) -> None:
        result = self.list("owned_uma")
        self.assertTrue(result["reference"]["available"])
        first = result["items"][0]
        self.assertEqual((first["card_id"], first["name"], first["title"], first["chara_name"]),
                         (900101, "[Dawn Test] Alpha Runner", "[Dawn Test]", "Alpha Runner"))
        item = self.get("owned_uma", 900101)
        self.assertEqual(item["skills"][0]["name"], "Front Push")

    def test_owned_support_names(self) -> None:
        item = self.get("owned_support", 30901)
        self.assertEqual((item["name"], item["title"]), ("[Test Card] Beta Comet", "[Test Card]"))

    def test_owned_support_hint_type_rarity_filters(self) -> None:
        # Essai de bout en bout : croiser « cartes qui donnent ce skill » et « cartes possédées » demandait de lire
        # les 218 cartes possédées.
        ids = lambda filters: [i["support_card_id"] for i in self.list("owned_support", filters)["items"]]  # noqa: E731
        self.assertEqual(ids({"hint_skill_id": 290002}), [30901])
        self.assertEqual(ids({"hint_skill_id": 290001}), [30901, 30902])
        self.assertEqual(ids({"hint_skill_id": 424242}), [])
        self.assertEqual(ids({"type": "speed"}), [30901])
        self.assertEqual(ids({"type": 105}), [30902])
        self.assertEqual(ids({"rarity": 3}), [30901, 30902])
        self.assertEqual(ids({"rarity": 1}), [])

    def test_import_summary_names_the_objects(self) -> None:
        # Essai de bout en bout : l'aperçu d'un premier import listait « 100101, 100102… » ; illisible pour vérifier
        # qu'une nouvelle uma de bannière est bien arrivée.
        other = self.add_account("autre")
        with db.transaction(self.db_path) as conn:
            summary = importer.preview(conn, other, parser.parse_files(named_export()))
        self.assertEqual(summary["umas"]["names"]["900101"], "[Dawn Test] Alpha Runner")
        self.assertEqual(summary["supports"]["names"]["30901"], "[Test Card] Beta Comet")
        self.assertEqual(summary["veterans"]["names"]["7001"], "[Dawn Test] Alpha Runner")
        with db.transaction(self.db_path) as conn:
            again = importer.preview(conn, self.account_id, parser.parse_files(named_export()))
        self.assertEqual(again["umas"]["names"], {})

    def test_veteran_factor_colour(self) -> None:
        vet = self.get("veteran", 7001)
        self.assertEqual([(f["factor_id"], f["color"]) for f in vet["factors"]], [(101, "blue"), (3301, "pink")])
        self.assertEqual([f["color"] for f in vet["ancestors"][0]["factors"]], ["blue"])

    def test_veteran_names(self) -> None:
        listed = self.list("veteran")["items"][0]
        self.assertEqual((listed["name"], listed["scenario_name"]), ("[Dawn Test] Alpha Runner", "Test Scenario"))
        vet = self.get("veteran", 7001)
        self.assertEqual([s["name"] for s in vet["skills"]], ["Front Push", None])
        self.assertEqual([(f["factor_id"], f["name"], f["factor_type"], f["stars"]) for f in vet["factors"]],
                         [(101, "Speed", 1, 1), (3301, "Medium", 2, 1)])
        self.assertEqual(vet["saddles"], [1, 777])
        self.assertEqual([(w["saddle_id"], w["name"]) for w in vet["win_saddles"]], [(1, "Test Crown"), (777, None)])
        self.assertIsInstance(vet["wins"], int)
        self.assertNotIsInstance(vet["wins"], bool)
        parent = vet["ancestors"][0]
        self.assertEqual((parent["position_id"], parent["name"], parent["chara_name"]),
                         (10, "[Iron Test] Beta Comet", "Beta Comet"))
        self.assertEqual(parent["factors"][0]["stars"], 3)
        self.assertEqual(parent["win_saddles"][0]["name"], "Test Crown")
        self.assertNotIn("wins", parent)
        self.assertEqual(vet["deck"][0]["name"], "[Test Card] Beta Comet")

    def test_owned_uma_base_aptitudes(self) -> None:
        """Aptitudes de base de la carte (référentiel), en lettres, dans list et get ; mêmes clés que veteran."""
        expected = {"turf": "A", "dirt": "G", "short": "F", "mile": "C", "middle": "A", "long": "A", "front": "G",
                    "pace": "A", "late": "A", "end": "C"}
        self.assertEqual(self.get("owned_uma", 900101)["base_aptitudes"], expected)
        listed = {i["id"]: i for i in self.list("owned_uma")["items"]}
        self.assertEqual(listed[900101]["base_aptitudes"], expected)

    def test_owned_uma_base_aptitudes_unknown_card(self) -> None:
        with db.transaction(self.db_path) as conn:
            conn.execute("UPDATE ref_uma_cards SET apt_mile = NULL WHERE id = 900101")
            conn.execute("DELETE FROM ref_uma_cards WHERE id = 900201")
        self.assertIsNone(self.get("owned_uma", 900101)["base_aptitudes"]["mile"])
        self.assertIsNone(self.get("owned_uma", 900201)["base_aptitudes"])

    def test_name_filter(self) -> None:
        self.assertEqual([i["id"] for i in self.list("owned_uma", {"name": "beta"})["items"]], [900201])
        self.assertEqual([i["id"] for i in self.list("owned_uma", {"name": "Dawn"})["items"]], [900101])
        self.assertEqual([i["id"] for i in self.list("owned_support", {"name": "gamma"})["items"]], [30902])
        self.assertEqual([i["id"] for i in self.list("veteran", {"name": "alpha"})["items"]], [7001])
        self.assertEqual(self.list("veteran", {"name": "beta"})["total"], 0)
        self.assertEqual(self.list("owned_uma", {"name": "100%_"})["total"], 0)

    def test_search_by_name(self) -> None:
        found = self.search("owned_uma", "alpha")
        self.assertEqual([r["id"] for r in found], [900101])
        self.assertIn("Alpha Runner", found[0]["label"])
        self.assertEqual([r["id"] for r in self.search("owned_support", "Other Card")], [30902])
        self.assertEqual([r["id"] for r in self.search("veteran", "Alpha")], [7001])
        self.assertEqual([r["id"] for r in self.search("owned_uma", "900201")], [900201])

    def test_other_account_sees_nothing(self) -> None:
        other = self.add_account("autre")
        with db.transaction(self.db_path, write=False) as conn:
            ctx = ToolContext(conn, other)
            self.assertEqual(toolkit.KINDS["owned_uma"].list(ctx, {"name": "alpha"}, 0, 25)["total"], 0)
            self.assertEqual(toolkit.search_items(toolkit.KINDS["veteran"].search(ctx, "alpha", 10)), [])


class WithoutReferenceTest(NamesTestCase):
    def test_answers_stay_valid(self) -> None:
        result = self.list("owned_uma")
        self.assertFalse(result["reference"]["available"])
        self.assertIn("jamais importé", result["reference"]["note"])
        self.assertIsNone(result["items"][0]["name"])
        vet = self.get("veteran", 7001)
        self.assertIsNone(vet["skills"][0]["name"])
        self.assertEqual(vet["win_saddles"][0], {"saddle_id": 1, "name": None, "win_saddle_type": None})
        self.assertIsInstance(vet["wins"], int)
        self.assertFalse(vet["reference"]["available"])
        self.assertEqual(self.list("owned_uma", {"name": "alpha"})["total"], 0)
        self.assertEqual([r["id"] for r in self.search("owned_uma", "900101")], [900101])
