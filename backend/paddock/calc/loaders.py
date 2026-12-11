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
