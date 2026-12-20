"""Étincelles (facteurs) de la recherche de parents de uma.moe : validation des filtres et décodage des réponses.

Codage lu dans le code public de uma.moe (dépôts uma-moe/umamoe-backend, commit cca2aad du 17 décembre 2026, et
uma-moe/umamoe-frontend, commit 6e3f8e3 du 18 décembre 2026 ; aucun code repris) :
- une valeur d'étincelle vaut « identifiant de base du facteur » × 10 + étoiles ; l'identifiant de base est
  valeur // 10, les étoiles valeur % 10 (frontend : decodeFactor ; backend : format_sparks_summary) ;
- l'identifiant de base finit par zéro (frontend, commentaire de decodeFactorEntry) : pour 1 à 3 étoiles, la valeur
  est donc l'identifiant du facteur dans master.mdb (famille factor du référentiel), par exemple 3303 = facteur
  3303 (groupe 33, 3 étoiles), 103 = facteur 103 ;
- main_blue_factors, main_pink_factors, main_green_factors (un entier, 0 = aucun) et main_white_factors (liste) :
  facteurs propres du parent partagé, 1 à 3 étoiles ; left_* et right_* (non documentés) : ceux de ses deux parents ;
- blue_sparks, pink_sparks, green_sparks, white_sparks : facteurs de la lignée (parent et ses deux parents)
  regroupés par facteur, étoiles additionnées (1 à 9) : 109 = facteur de base 10 à 9 étoiles sur la lignée (test
  du frontend « preserves nine-star totals… » : blue_sparks [109] avec main, left et right à 103).
Filtres de /api/v3/search (backend, handlers/search.rs, base de secours ; le service de recherche principal n'est
pas public) : chaque valeur du paramètre est un groupe de valeurs séparées par des virgules (OU dans le groupe) ;
plusieurs valeurs du paramètre = plusieurs groupes (ET). Une valeur de 1 à 9 est un joker « n'importe quel facteur
avec ce nombre d'étoiles » (le frontend ne l'envoie jamais pour les blanches). optional_white_sparks et
optional_main_white_factors attendent des identifiants de base (valeur sans chiffre d'étoiles).
"""

from __future__ import annotations

import sqlite3
from typing import Any

COLORS = ("blue", "pink", "green", "white")
# Filtres : nom -> (couleur, étoiles au plus, forme). forme : "encoded" (valeur codée) ou "base" (sans étoiles).
LINEAGE_FILTERS = {f"{c}_sparks": (c, 9, "encoded") for c in COLORS}
MAIN_FILTERS = {**{f"main_parent_{c}_sparks": (c, 3, "encoded") for c in COLORS},
                "main_white_factors": ("white", 3, "encoded")}
BASE_FILTERS = {"optional_white_sparks": ("white", 0, "base"), "optional_main_white_factors": ("white", 0, "base")}
SPARK_FILTERS = {**LINEAGE_FILTERS, **MAIN_FILTERS, **BASE_FILTERS}
GROUP_MAX = 50
VALUE_MAX = 10 ** 9

FORMAT = ("format attendu : liste de chaînes de chiffres ; chaque chaîne est un groupe de valeurs séparées par des "
          "virgules (OU), plusieurs chaînes se combinent en ET. Valeur = identifiant de facteur de la famille "
          "factor du référentiel (list kind factor, champ id) pour le facteur propre, par exemple \"3303\" ; pour la "
          "lignée (blue_sparks…), identifiant de base × 10 + total d'étoiles de 1 à 9, par exemple \"3309\"")


def split(value: int) -> tuple[int, int]:
    """(identifiant de base, étoiles) d'une valeur codée."""
    return value // 10, value % 10


def _parts(name: str, item: Any) -> list[int]:
    if isinstance(item, bool) or not isinstance(item, (str, int)):
        raise ValueError(f"{name} : valeur {item!r} invalide, chiffres attendus ; {FORMAT}")
    text = str(item).strip()
    pieces = text.split(",")
    if not text or len(pieces) > GROUP_MAX or not all(p.strip().isascii() and p.strip().isdigit() for p in pieces):
        raise ValueError(f"{name} : valeur {item!r} invalide, chiffres séparés par des virgules attendus "
                         f"(un identifiant de la famille factor, pas un nom) ; {FORMAT}")
    values = [int(p) for p in pieces]
    if any(v >= VALUE_MAX for v in values):
        raise ValueError(f"{name} : valeur {item!r} trop grande ; {FORMAT}")
    return values


def check_filter(name: str, value: Any) -> None:
    """Lève ValueError, avec le format attendu, si le filtre d'étincelles name est mal formé."""
    color, cap, form = SPARK_FILTERS[name]
    items = value if isinstance(value, (list, tuple)) else [value]
    for item in items:
        for number in _parts(name, item):
            if form == "base":
                if number < 10 or number % 10 != 0:
                    raise ValueError(f"{name} : {number} n'est pas un identifiant de base (il finit par 0 : "
                                     f"identifiant de facteur sans son chiffre d'étoiles, par exemple 3303 -> 330)")
                continue
            if number < 10:
                if color == "white":
                    raise ValueError(f"{name} : joker d'étoiles ({number}) non pris en charge pour les étincelles "
                                     "blanches ; donner l'identifiant du facteur")
                if not 1 <= number <= cap:
                    raise ValueError(f"{name} : joker d'étoiles {number} hors limites (1 à {cap})")
                continue
            stars = number % 10
            if not 1 <= stars <= cap:
                what = "facteur propre du parent" if cap == 3 else "total de la lignée"
                raise ValueError(f"{name} : {number} se termine par {stars} étoile(s) ; {what} : 1 à {cap} étoiles "
                                 f"(dernier chiffre) ; {FORMAT}")


class FactorNames:
    """Noms des facteurs d'après le référentiel importé, par identifiant de base (cache par réponse)."""

    def __init__(self, conn: sqlite3.Connection, available: bool) -> None:
        self.conn = conn
        self.available = available
        self._cache: dict[int, str | None] = {}

    def name(self, base: int) -> str | None:
        if not self.available or base <= 0:
            return None
        if base not in self._cache:
            row = self.conn.execute("SELECT name FROM ref_factors WHERE id BETWEEN ? AND ? AND name IS NOT NULL "
                                    "ORDER BY rarity, id LIMIT 1", (base * 10 + 1, base * 10 + 9)).fetchone()
            self._cache[base] = row[0] if row else None
        return self._cache[base]

    def decode(self, color: str, value: Any) -> dict[str, Any] | None:
        """Une étincelle : couleur, valeur brute, nom, étoiles ; None pour 0 ou une valeur hors forme."""
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            return None
        base, stars = split(value)
        entry: dict[str, Any] = {"color": color, "value": value, "name": self.name(base), "stars": stars}
        if entry["name"] is None:
            entry["unknown"] = ("facteur absent du référentiel importé" if self.available
                                else "référentiel jamais importé")
        return entry

    def decode_many(self, color: str, values: Any) -> list[dict[str, Any]]:
        if isinstance(values, int) and not isinstance(values, bool):
            values = [values]
        if not isinstance(values, list):
            return []
        return [e for e in (self.decode(color, v) for v in values) if e is not None]


def decode_inheritance(names: FactorNames, inheritance: dict[str, Any], limit: int) -> dict[str, Any]:
    """own : facteurs propres du parent partagé ; lineage : totaux de la lignée ; left, right : facteurs propres de
    ses deux parents, seulement si le service les renvoie (champs non documentés)."""
    def owner(prefix: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for color in ("blue", "pink", "green"):
            out += names.decode_many(color, inheritance.get(f"{prefix}_{color}_factors"))
        whites = inheritance.get(f"{prefix}_white_factors")
        return out + names.decode_many("white", whites[:limit] if isinstance(whites, list) else whites)

    result = {"own": owner("main"), "lineage": []}
    for color in COLORS:
        values = inheritance.get(f"{color}_sparks")
        result["lineage"] += names.decode_many(color, values[:limit] if isinstance(values, list) else values)
    for side in ("left", "right"):
        if any(f"{side}_{color}_factors" in inheritance for color in COLORS):
            result[side] = owner(side)
    return result
