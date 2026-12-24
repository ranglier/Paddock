"""Noms des objets du jeu dans les réponses du roster, lus dans le référentiel (tables ref_*).

Le roster stocke des identifiants ; cette couche ajoute à côté les noms (carte, personnage, skills, facteurs avec
type et étoiles, scénario, cartes du deck, victoires), sans retirer ni renommer aucun champ. Les lignes retirées du
jeu gardent leur nom (un ancêtre peut porter une carte retirée). Si le référentiel n'a jamais été importé, les noms
valent None et la réponse porte reference.available = false avec une indication.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from paddock.ref import queries as ref_queries
from paddock.roster.parser import APTITUDE_KEYS

NO_REFERENCE = ("Référentiel jamais importé : noms indisponibles (envoyer master.mdb ou lancer "
                "python -m paddock import-ref).")


def _like(text: str) -> str:
    escaped = text.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def uma_card_clause(column: str, text: str) -> tuple[str, list[Any]]:
    """Condition SQL « la carte d'uma de column a un nom (carte, tenue ou personnage) qui contient text »."""
    like = _like(text)
    return (f"{column} IN (SELECT c.id FROM ref_uma_cards c LEFT JOIN ref_characters h ON h.id = c.chara_id "
            "WHERE c.name LIKE ? ESCAPE '\\' OR c.title LIKE ? ESCAPE '\\' OR h.name LIKE ? ESCAPE '\\')",
            [like, like, like])


def support_card_clause(column: str, text: str) -> tuple[str, list[Any]]:
    like = _like(text)
    return (f"{column} IN (SELECT c.id FROM ref_support_cards c LEFT JOIN ref_characters h ON h.id = c.chara_id "
            "WHERE c.name LIKE ? ESCAPE '\\' OR c.title LIKE ? ESCAPE '\\' OR h.name LIKE ? ESCAPE '\\')",
            [like, like, like])


# factor_type 1 : stats (étincelles bleues), 2 : aptitudes (roses) ; vérifié par les noms des facteurs dans
# master.mdb (même lecture que prep/common.py). Les autres types ne sont pas libellés : color vaut null.
FACTOR_COLORS = {1: "blue", 2: "pink"}


# Colonnes de ref_uma_cards dont le nom diffère de la clé d'aptitude du roster.
BASE_APT_COLUMNS = {k: {"middle": "apt_medium"}.get(k, f"apt_{k}") for k in APTITUDE_KEYS}


class Names:
    """Lectures des noms sur une connexion, avec cache (une réponse cite souvent plusieurs fois le même objet)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self._cache: dict[tuple[str, int], Any] = {}
        self.last_import = ref_queries.last_import(conn)

    @property
    def available(self) -> bool:
        return self.last_import is not None

    def reference(self) -> dict[str, Any]:
        """Bloc « reference » d'une réponse : origine des noms et date du référentiel."""
        if not self.available:
            return {"available": False, "note": NO_REFERENCE}
        return {"available": True, "source": "master.mdb", "imported_at": self.last_import["imported_at"]}

    def _one(self, kind: str, ident: Any, sql: str) -> Any:
        if ident is None or not self.available:
            return None
        key = (kind, int(ident))
        if key not in self._cache:
            row = self.conn.execute(sql, (int(ident),)).fetchone()
            self._cache[key] = dict(row) if row is not None else None
        return self._cache[key]

    def uma_card(self, card_id: Any) -> dict[str, Any]:
        row = self._one("uma", card_id, "SELECT c.name, c.title, c.chara_id, h.name AS chara_name FROM ref_uma_cards c "
                                        "LEFT JOIN ref_characters h ON h.id = c.chara_id WHERE c.id = ?")
        if row is None:
            return {"name": None, "title": None, "chara_name": None}
        return {"name": row["name"], "title": row["title"], "chara_id": row["chara_id"],
                "chara_name": row["chara_name"]}

    def base_aptitudes(self, card_id: Any) -> dict[str, str | None] | None:
        """Aptitudes de base d'une carte d'uma, en lettres, sous les clés d'aptitude du roster ; None si la carte est
        absente du référentiel."""
        columns = ", ".join(f"{column} AS {key}" for key, column in BASE_APT_COLUMNS.items())
        row = self._one("base_aptitudes", card_id, f"SELECT {columns} FROM ref_uma_cards WHERE id = ?")
        return None if row is None else {k: ref_queries.APTITUDE_GRADES.get(row[k]) for k in APTITUDE_KEYS}

    def support_card(self, card_id: Any) -> dict[str, Any]:
        row = self._one("support", card_id, "SELECT name, title, rarity, type_label FROM ref_support_cards "
                                            "WHERE id = ?")
        if row is None:
            return {"name": None, "title": None}
        return {"name": row["name"], "title": row["title"], "card_rarity": row["rarity"],
                "type_label": row["type_label"]}

    def skill(self, skill_id: Any) -> dict[str, Any]:
        row = self._one("skill", skill_id, "SELECT name, rarity FROM ref_skills WHERE id = ?")
        return {"name": row["name"] if row else None, "skill_rarity": row["rarity"] if row else None}

    def factor(self, factor_id: Any) -> dict[str, Any]:
        row = self._one("factor", factor_id, "SELECT name, factor_type, rarity FROM ref_factors WHERE id = ?")
        if row is None:
            return {"name": None, "factor_type": None, "stars": None, "color": None}
        return {"name": row["name"], "factor_type": row["factor_type"], "stars": row["rarity"],
                "color": FACTOR_COLORS.get(row["factor_type"])}

    def saddle(self, saddle_id: Any) -> dict[str, Any]:
        row = self._one("saddle", saddle_id, "SELECT name, win_saddle_type FROM ref_win_saddles WHERE id = ?")
        return {"saddle_id": saddle_id, "name": row["name"] if row else None,
                "win_saddle_type": row["win_saddle_type"] if row else None}

    def scenario(self, scenario_id: Any) -> str | None:
        row = self._one("scenario", scenario_id, "SELECT name FROM ref_scenarios WHERE id = ?")
        return row["name"] if row else None


# --- Décoration des réponses -----------------------------------------------------------------------------------

def owned_uma(names: Names, item: dict[str, Any]) -> dict[str, Any]:
    out = {**item, **names.uma_card(item["card_id"]), "base_aptitudes": names.base_aptitudes(item["card_id"])}
    if "skills" in item:
        out["skills"] = [{**s, **names.skill(s["skill_id"])} for s in item["skills"]]
    return out


def owned_support(names: Names, item: dict[str, Any]) -> dict[str, Any]:
    return {**item, **names.support_card(item["support_card_id"])}


def _factors(names: Names, factors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**f, **names.factor(f["factor_id"])} for f in factors]


def veteran(names: Names, item: dict[str, Any]) -> dict[str, Any]:
    """Décore un vétéran. Pour une saisie par capture, factors, saddles, ancestors et deck valent None (inconnus) :
    ils restent None, de même que win_saddles."""
    out = {**item, **names.uma_card(item["card_id"]), "scenario_name": names.scenario(item.get("scenario_id"))}
    if "skills" in item:
        out["skills"] = [{**s, **names.skill(s["skill_id"])} for s in item["skills"]]
    if "factors" in item:
        out["factors"] = None if item["factors"] is None else _factors(names, item["factors"])
    if "saddles" in item:   # « wins » reste le nombre de victoires
        out["win_saddles"] = None if item["saddles"] is None else [names.saddle(s) for s in item["saddles"]]
    if "ancestors" in item:
        out["ancestors"] = None if item["ancestors"] is None else [
            {**a, **names.uma_card(a["card_id"]), "factors": _factors(names, a["factors"]),
             "win_saddles": [names.saddle(s) for s in a["saddles"]]} for a in item["ancestors"]]
    if "deck" in item:
        out["deck"] = None if item["deck"] is None else [{**d, **names.support_card(d["support_card_id"])}
                                                         for d in item["deck"]]
    return out


DECORATORS = {"owned_uma": owned_uma, "owned_support": owned_support, "veteran": veteran}


def page(conn: sqlite3.Connection, kind: str, result: dict[str, Any]) -> dict[str, Any]:
    names = Names(conn)
    decorate = DECORATORS[kind]
    return {**result, "items": [decorate(names, i) for i in result["items"]], "reference": names.reference()}


def one(conn: sqlite3.Connection, kind: str, item: dict[str, Any]) -> dict[str, Any]:
    names = Names(conn)
    return {**DECORATORS[kind](names, item), "reference": names.reference()}

