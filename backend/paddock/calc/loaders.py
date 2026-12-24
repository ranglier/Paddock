"""Points d'extension : chargement des données d'un calcul depuis la base (branché à l'intégration).

Les calculs restent purs ; seul l'outil calc passe par un chargeur.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import Any

AffinityLoader = Callable[[sqlite3.Connection, int | None, dict[str, Any]], dict[str, Any]]
_affinity_loader: AffinityLoader | None = None


def set_affinity_loader(fn: AffinityLoader | None) -> None:
    """Branche le chargeur d'affinité : fn(conn, account_id, args) -> dict.

    args : arguments de l'outil (trainee_chara_id, parent1_id, parent2_id : vétérans du compte, ou ce que le
    chargeur choisit d'accepter). Le chargeur filtre sur account_id et renvoie :
    - trainee : chara_id de l'uma à entraîner ;
    - parent1, parent2 : {"chara_id", "wins": [victoires], "grandparents": [{"chara_id", "wins"}, …]} ;
    - relation_points, relation_members, g1_groups, ranks : voir paddock.calc.affinity ;
    - freshness (facultatif) : dates des imports du référentiel et du roster, recopiées dans la réponse.
    Il lève LookupError ou ValueError (message en français) si une donnée manque."""
    global _affinity_loader
    _affinity_loader = fn


def affinity_loader() -> AffinityLoader | None:
    return _affinity_loader


# --- Chargeur branché par défaut : référentiel (ref_*) et vétérans du compte (roster_*) -----------------------------

PARENT_POSITIONS = (10, 20)   # parents d'un vétéran = grands-parents de l'uma à entraîner


def _int_arg(args: dict[str, Any], name: str) -> int | None:
    value = args.get(name)
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(f"{name} : entier attendu")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} : entier attendu") from None


def chara_of_card(conn: sqlite3.Connection, card_id: int) -> int:
    """Personnage d'une carte d'uma : ref_uma_cards.chara_id, à défaut card_id // 100 (numérotation du jeu, relevée
    sur master.mdb et reprise du script d'analyse du propriétaire)."""
    row = conn.execute("SELECT chara_id FROM ref_uma_cards WHERE id = ?", (card_id,)).fetchone()
    return int(row[0]) if row and row[0] is not None else card_id // 100


def _saddles(conn: sqlite3.Connection, key: tuple[int, int], position: int) -> list[int]:
    return [r[0] for r in conn.execute(
        "SELECT saddle_id FROM roster_veteran_saddles WHERE account_id = ? AND trained_chara_id = ? "
        "AND position_id = ? ORDER BY rowid", (*key, position))]


class OwnedParentError(LookupError):
    """Parent possédé inutilisable. player : phrase pour le joueur, le message reste technique (Claude)."""

    def __init__(self, message: str, player: str) -> None:
        super().__init__(message)
        self.player = player


def _parent(conn: sqlite3.Connection, account_id: int, trained_id: int, label: str) -> dict[str, Any]:
    key = (account_id, trained_id)
    row = conn.execute("SELECT card_id, source FROM roster_veterans WHERE account_id = ? AND trained_chara_id = ?",
                       key).fetchone()
    if row is None:
        raise OwnedParentError(f"{label} : vétéran {trained_id} introuvable dans ce compte",
                               "Le parent possédé n'est plus dans le roster : l'affinité ne peut pas être calculée.")
    if row["source"] == "capture":
        raise OwnedParentError(f"{label} : vétérane {trained_id} saisie depuis une capture, lignée et victoires "
                               "inconnues : affinité incalculable avant l'import de l'export du PC",
                               "Lignée du parent possédé inconnue (saisie par capture) : l'affinité sera calculée "
                               "après l'import de l'export du PC.")
    ancestors = {r["position_id"]: r["card_id"] for r in conn.execute(
        "SELECT position_id, card_id FROM roster_veteran_ancestors WHERE account_id = ? AND trained_chara_id = ?",
        key)}
    return {"chara_id": chara_of_card(conn, row["card_id"]), "wins": _saddles(conn, key, 0),
            "grandparents": [{"chara_id": chara_of_card(conn, ancestors[p]), "wins": _saddles(conn, key, p)}
                             for p in PARENT_POSITIONS if p in ancestors]}


def affinity_reference(conn: sqlite3.Connection) -> dict[str, Any]:
    """Référentiel du calcul d'affinité : relation_points, relation_members, g1_groups, ranks."""
    members: dict[int, set[int]] = {}
    for relation, member in conn.execute("SELECT relation_type, chara_id FROM ref_succession_relation_members "
                                         "WHERE retired_at IS NULL"):
        members.setdefault(member, set()).add(relation)
    return {
        "relation_points": dict(conn.execute("SELECT relation_type, relation_point FROM ref_succession_relations "
                                             "WHERE retired_at IS NULL").fetchall()),
        "relation_members": members,
        "g1_groups": dict(conn.execute("SELECT id, group_id FROM ref_win_saddles WHERE win_saddle_type = 3 "
                                       "AND retired_at IS NULL").fetchall()),
        "ranks": [{"rank": r[0], "min": r[1], "max": r[2]} for r in conn.execute(
            "SELECT relation_rank, value_min, value_max FROM ref_succession_relation_ranks WHERE retired_at IS NULL "
            "ORDER BY relation_rank")],
    }


def owned_parent(conn: sqlite3.Connection, account_id: int, trained_id: int, label: str) -> dict[str, Any]:
    """Parent possédé : vétéran du compte, ses victoires et celles de ses parents (lève LookupError)."""
    return _parent(conn, account_id, trained_id, label)


def load_affinity(conn: sqlite3.Connection, account_id: int | None, args: dict[str, Any]) -> dict[str, Any]:
    """Données du calcul d'affinité. args : trainee_card_id (carte d'uma) ou trainee_chara_id (personnage) ;
    parent1_id et parent2_id : trained_chara_id de deux vétérans du compte, ou parent1_id et borrowed (parent
    emprunté, paddock.calc.borrowed : clé « borrowed » ajoutée au résultat, avec la provenance). Lignée et victoires
    lues dans le roster (positions 10 et 20 du vétéran : ses parents) ; groupes de relation, victoires G1 simples
    et paliers lus dans le référentiel."""
    from paddock.ref import queries as ref_queries
    from paddock.roster import queries as roster_queries

    if account_id is None:
        raise LookupError("Calcul d'affinité : aucun compte dans ce contexte")
    reference = ref_queries.last_import(conn)
    if reference is None:
        raise LookupError("Référentiel jamais importé : envoyer master.mdb avant de calculer une affinité")
    card, chara = _int_arg(args, "trainee_card_id"), _int_arg(args, "trainee_chara_id")
    if card is None and chara is None:
        raise ValueError("trainee_card_id (carte d'uma) ou trainee_chara_id (personnage) obligatoire")
    trainee = chara if chara is not None else chara_of_card(conn, card)
    borrowed_spec = args.get("borrowed")
    names = ("parent1_id",) if borrowed_spec is not None else ("parent1_id", "parent2_id")
    if borrowed_spec is not None and _int_arg(args, "parent2_id") is not None:
        raise ValueError("parent2_id et borrowed : l'un ou l'autre (borrowed remplace le parent 2)")
    ids = []
    for name in names:
        value = _int_arg(args, name)
        if value is None:
            raise ValueError(f"{name} obligatoire (trained_chara_id d'un vétéran du compte)")
        ids.append(value)
    if len(ids) == 2 and ids[0] == ids[1]:
        raise ValueError("parent1_id et parent2_id doivent désigner deux vétérans différents")
    extra: dict[str, Any] = {}
    if borrowed_spec is not None:
        from paddock.calc import borrowed
        resolved = borrowed.resolve(conn, account_id, borrowed_spec, fetched=borrowed.FETCHED.get())
        parent2 = resolved["parent"]
        extra["borrowed"] = resolved["provenance"]
    else:
        parent2 = _parent(conn, account_id, ids[1], "parent2_id")
    return {
        **extra,
        "trainee": trainee,
        "parent1": _parent(conn, account_id, ids[0], "parent1_id"),
        "parent2": parent2,
        **affinity_reference(conn),
        "freshness": {"reference": reference,
                      "veterans": roster_queries.freshness(conn, account_id, "veterans")},
    }
