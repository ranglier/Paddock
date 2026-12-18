"""Affinité d'un trio (uma à entraîner, parent 1, parent 2).

Formule vérifiée en jeu le 5 décembre 2026 : quatorze relevés sur l'écran de sélection des parents, tous
conformes (suivi des décisions du projet, section « Affinité »). Réécriture du script d'analyse du propriétaire.

Fonction pure : le référentiel est passé en arguments. Correspondance avec master.mdb (à faire par le chargeur) :
- relation_points : succession_relation (relation_type -> relation_point) ;
- relation_members : succession_relation_member (chara_id -> ensemble des relation_type) ;
- g1_groups : single_mode_wins_saddle limité aux victoires G1 simples (win_saddle_type 3), id -> group_id ;
- ranks : succession_relation_rank (relation_rank, rank_value_min, rank_value_max) ;
- personnages : chara_id = card_id // 100 pour une uma ou un vétéran.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from paddock.calc.common import result

G1_POINTS = 3
SYMBOLS = {1: "triangle", 2: "cercle", 3: "double cercle"}

FORMULA = (
    "total = paire(uma, parent 1) + paire(uma, parent 2) + paire(parent 1, parent 2) "
    "+ quatre triplets (uma, parent, grand-parent) "
    "+ 3 points par victoire G1 commune sur cinq liens (parent 1 et parent 2, chaque parent avec chacun de ses "
    "deux grands-parents). Paire et triplet : somme des points des groupes de relation dont tous sont membres, "
    "zéro si un personnage est répété. Victoires : G1 simples seulement, appariées par groupe de course. "
    "Palier : celui dont l'intervalle contient le total (cercle jusqu'à 150, double cercle à partir de 151)."
)
SOURCE = {
    "label": "Relevés en jeu du 5 décembre 2026 (14 relevés, tous conformes)",
    "section": "Suivi des décisions du projet, « Affinité : formule vérifiée en jeu le 5 décembre 2026 »",
    "date": "2026-12-05",
    "tables": ["succession_relation", "succession_relation_member", "succession_relation_rank",
               "single_mode_wins_saddle"],
}
LIMITS = [
    "Palier bas (0 à 50) non testé en jeu : aucun trio du roster n'y tombait.",
    "Lien entre l'affinité et la probabilité de transmission des facteurs non vérifié (valeurs communautaires).",
    "Réfutés par les relevés : le modèle du Reference Document (paires uma - grand-parent, sans victoires), "
    "l'appariement des victoires par identifiant exact, un seuil à 150.",
]

Members = Mapping[int, Iterable[int]]


def _relations(chara: int, members: Members) -> set[int]:
    return set(members.get(chara, ()))


def pair(a: int, b: int, points: Mapping[int, int], members: Members) -> int:
    if a == b:
        return 0
    return sum(points.get(r, 0) for r in _relations(a, members) & _relations(b, members))


def triple(a: int, b: int, c: int, points: Mapping[int, int], members: Members) -> int:
    if len({a, b, c}) < 3:
        return 0
    common = _relations(a, members) & _relations(b, members) & _relations(c, members)
    return sum(points.get(r, 0) for r in common)


def g1_set(wins: Iterable[int], g1_groups: Mapping[int, int]) -> set[int]:
    """Groupes de course des victoires G1 simples (les autres victoires sont ignorées)."""
    return {g1_groups[w] for w in wins if w in g1_groups}


def rank_of(total: int, ranks: Iterable[Mapping[str, int]]) -> int | None:
    for rank in ranks:
        if rank["min"] <= total <= rank["max"]:
            return rank["rank"]
    return None


def _chara(entry: Any, label: str) -> int:
    if not isinstance(entry, Mapping) or "chara_id" not in entry:
        raise ValueError(f"{label} : chara_id manquant")
    try:
        return int(entry["chara_id"])
    except (TypeError, ValueError):
        raise ValueError(f"{label} : chara_id entier attendu") from None


def affinity(trainee: int, parent1: Mapping[str, Any], parent2: Mapping[str, Any], *,
             relation_points: Mapping[int, int], relation_members: Members, g1_groups: Mapping[int, int],
             ranks: Iterable[Mapping[str, int]]) -> dict[str, Any]:
    """Affinité du trio. parent : {"chara_id", "wins": [identifiants de victoires],
    "grandparents": [{"chara_id", "wins"}, …] (deux au plus)}. Un grand-parent absent est sauté et signalé."""
    trainee = int(trainee)
    parents = {"parent1": parent1, "parent2": parent2}
    charas = {name: _chara(p, name) for name, p in parents.items()}
    warnings: list[str] = []
    grandparents: dict[str, list[tuple[str, int, set[int]]]] = {}
    for name, p in parents.items():
        found = []
        for index, gp in enumerate(list(p.get("grandparents") or [])[:2], 1):
            label = f"{name}.grandparent{index}"
            found.append((label, _chara(gp, label), g1_set(gp.get("wins") or [], g1_groups)))
        if len(found) < 2:
            warnings.append(f"{name} : {2 - len(found)} grand-parent(s) absent(s), triplets et liens de victoires "
                            "correspondants non comptés.")
        grandparents[name] = found

    pts, mem = relation_points, relation_members
    pairs = [
        {"between": ["trainee", "parent1"], "points": pair(trainee, charas["parent1"], pts, mem)},
        {"between": ["trainee", "parent2"], "points": pair(trainee, charas["parent2"], pts, mem)},
        {"between": ["parent1", "parent2"], "points": pair(charas["parent1"], charas["parent2"], pts, mem)},
    ]
    triples = [{"between": ["trainee", name, label], "points": triple(trainee, charas[name], gchara, pts, mem)}
               for name in parents for label, gchara, _ in grandparents[name]]
    wins = {name: g1_set(p.get("wins") or [], g1_groups) for name, p in parents.items()}
    links = [{"between": ["parent1", "parent2"], "common_g1": len(wins["parent1"] & wins["parent2"])}]
    links += [{"between": [name, label], "common_g1": len(wins[name] & gwins)}
              for name in parents for label, _, gwins in grandparents[name]]
    for link in links:
        link["points"] = G1_POINTS * link["common_g1"]

    pairs_total = sum(p["points"] for p in pairs)
    triples_total = sum(t["points"] for t in triples)
    g1_bonus = sum(link["points"] for link in links)
    total = pairs_total + triples_total + g1_bonus
    rank = rank_of(total, ranks)
    detail = {
        "charas": {"trainee": trainee, **charas,
                   **{label: c for name in parents for label, c, _ in grandparents[name]}},
        "pairs": pairs, "pairs_total": pairs_total,
        "triples": triples, "triples_total": triples_total,
        "g1_links": links, "g1_bonus": g1_bonus,
        "rank": rank, "symbol": SYMBOLS.get(rank) if rank is not None else None,
    }
    if rank is None:
        warnings.append("Total hors des paliers fournis.")
    return result(total, detail=detail, formula=FORMULA, source=SOURCE, status="verified_in_game",
                  limits=LIMITS, warnings=warnings)
