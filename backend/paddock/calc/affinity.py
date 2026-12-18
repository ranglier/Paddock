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


# --- Éléments inconnus : fourchette ----------------------------------------------------------------------------

RANGE_LIMITS = [
    "Fourchette : bornes arithmétiques de la même formule quand des éléments manquent (parent emprunté décrit "
    "en partie). Minimum : aucune victoire G1 commune sur un lien inconnu, triplet nul pour un grand-parent "
    "inconnu. Maximum : un lien avec un côté connu partage au plus les groupes G1 de ce côté, un lien entre deux "
    "inconnus au plus tous les groupes G1 du référentiel (borne théorique, jamais atteinte en pratique) ; un "
    "grand-parent inconnu donne au plus le meilleur triplet possible avec un personnage du référentiel.",
]


def _rank_symbol(rank: int | None) -> str | None:
    return SYMBOLS.get(rank) if rank is not None else None


def _optional_chara(entry: Any, label: str) -> int | None:
    if not isinstance(entry, Mapping):
        raise ValueError(f"{label} : objet attendu")
    if entry.get("chara_id") is None:
        return None
    return _chara(entry, label)


def _optional_wins(entry: Mapping[str, Any], g1_groups: Mapping[int, int]) -> set[int] | None:
    wins = entry.get("wins")
    return None if wins is None else g1_set(wins, g1_groups)


def affinity_range(trainee: int, parent1: Mapping[str, Any], parent2: Mapping[str, Any], *,
                   relation_points: Mapping[int, int], relation_members: Members, g1_groups: Mapping[int, int],
                   ranks: Iterable[Mapping[str, int]]) -> dict[str, Any]:
    """Affinité du trio quand des éléments peuvent manquer : "wins": None (victoires inconnues), grand-parent
    {"chara_id": None} (personnage inconnu). Rend le total minimal et maximal, le palier atteint à coup sûr et le
    palier le plus haut possible ; value n'est renseignée que si tout est connu (alors égale à affinity()).
    Un grand-parent absent de la liste (lignée incomplète d'un vétéran) garde la règle d'affinity() : sauté et
    signalé. Les personnages de l'uma et des deux parents sont obligatoires."""
    trainee = int(trainee)
    parents = {"parent1": parent1, "parent2": parent2}
    charas = {name: _chara(p, name) for name, p in parents.items()}
    pts, mem = relation_points, relation_members
    all_groups = len(set(g1_groups.values()))
    warnings: list[str] = []
    unknown: list[str] = []
    grandparents: dict[str, list[tuple[str, int | None, set[int] | None]]] = {}
    for name, p in parents.items():
        found = []
        for index, gp in enumerate(list(p.get("grandparents") or [])[:2], 1):
            label = f"{name}.grandparent{index}"
            gchara = _optional_chara(gp, label)
            gwins = _optional_wins(gp, g1_groups)
            if gchara is None:
                unknown.append(f"{label}.chara")
            if gwins is None:
                unknown.append(f"{label}.wins")
            found.append((label, gchara, gwins))
        if len(found) < 2:
            warnings.append(f"{name} : {2 - len(found)} grand-parent(s) absent(s), triplets et liens de victoires "
                            "correspondants non comptés.")
        grandparents[name] = found
    wins: dict[str, set[int] | None] = {}
    for name, p in parents.items():
        wins[name] = _optional_wins(p, g1_groups)
        if wins[name] is None:
            unknown.insert(0, f"{name}.wins")

    pairs = [
        {"between": ["trainee", "parent1"], "points": pair(trainee, charas["parent1"], pts, mem)},
        {"between": ["trainee", "parent2"], "points": pair(trainee, charas["parent2"], pts, mem)},
        {"between": ["parent1", "parent2"], "points": pair(charas["parent1"], charas["parent2"], pts, mem)},
    ]
    triples = []
    for name in parents:
        for label, gchara, _ in grandparents[name]:
            between = ["trainee", name, label]
            if gchara is not None:
                triples.append({"between": between, "points": triple(trainee, charas[name], gchara, pts, mem)})
                continue
            best = max((triple(trainee, charas[name], other, pts, mem) for other in mem), default=0)
            triples.append({"between": between, "points": None, "points_min": 0, "points_max": best})

    def link(between: list[str], a: set[int] | None, b: set[int] | None) -> dict[str, Any]:
        if a is not None and b is not None:
            common = len(a & b)
            return {"between": between, "common_g1": common, "points": G1_POINTS * common}
        bound = len(a) if a is not None else len(b) if b is not None else all_groups
        if bound == 0:
            return {"between": between, "common_g1": 0, "points": 0}
        return {"between": between, "common_g1": None, "points": None, "points_min": 0,
                "points_max": G1_POINTS * bound}

    links = [link(["parent1", "parent2"], wins["parent1"], wins["parent2"])]
    links += [link([name, label], wins[name], gwins)
              for name in parents for label, _, gwins in grandparents[name]]

    def low(item: dict[str, Any]) -> int:
        return item["points"] if item["points"] is not None else item["points_min"]

    def high(item: dict[str, Any]) -> int:
        return item["points"] if item["points"] is not None else item["points_max"]

    pairs_total = sum(p["points"] for p in pairs)
    total_min = pairs_total + sum(low(t) for t in triples) + sum(low(x) for x in links)
    total_max = pairs_total + sum(high(t) for t in triples) + sum(high(x) for x in links)
    exact = total_min == total_max and all(t["points"] is not None for t in triples) \
        and all(x["points"] is not None for x in links)
    rank_min, rank_max = rank_of(total_min, ranks), rank_of(total_max, ranks)
    detail: dict[str, Any] = {
        "charas": {"trainee": trainee, **charas,
                   **{label: c for name in parents for label, c, _ in grandparents[name]}},
        "pairs": pairs, "pairs_total": pairs_total, "triples": triples, "g1_links": links,
        "exact": exact, "total_min": total_min, "total_max": total_max, "unknown": unknown,
        "rank_certain": rank_min, "symbol_certain": _rank_symbol(rank_min),
        "rank_possible_max": rank_max, "symbol_possible_max": _rank_symbol(rank_max),
        "rank_uncertain": rank_min != rank_max,
    }
    if exact:
        detail.update(triples_total=sum(t["points"] for t in triples), g1_bonus=sum(x["points"] for x in links),
                      rank=rank_min, symbol=_rank_symbol(rank_min))
    if rank_min is None or rank_max is None:
        warnings.append("Total hors des paliers fournis.")
    return result(total_min if exact else None, detail=detail, formula=FORMULA, source=SOURCE,
                  status="verified_in_game", limits=LIMITS + ([] if exact else RANGE_LIMITS), warnings=warnings)
