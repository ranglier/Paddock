"""Vocabulaire et lectures partagés par les préparations et par cm_brief.

Valeurs internes en anglais (docs/fr/preparations.md). Noms traduits par le référentiel quand il est chargé ; les
fonctions renvoient None sinon, sans erreur.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from paddock.core.toolkit import NotFound, ToolError
from paddock.ref import conditions as ref_conditions
from paddock.ref import queries as ref_queries

STYLES = ("front", "pace", "late", "end")
SURFACES = ("turf", "dirt")
DISTANCE_CATEGORIES = ("sprint", "mile", "medium", "long")
STATS = ("speed", "stamina", "power", "guts", "wiz")
LETTERS = ("G", "F", "E", "D", "C", "B", "A", "S")  # valeur du jeu 1 à 8
APTITUDES = SURFACES + DISTANCE_CATEGORIES + STYLES
ALIASES = {"short": "sprint", "middle": "medium"}
STYLE_NAMES = {"front runner": "front", "pace chaser": "pace", "late surger": "late", "end closer": "end"}
# Codes du jeu (vérifiés dans master.mdb, voir docs/fr/referentiel.md et paddock.ref.conditions).
STYLE_CODES = {"front": 1, "pace": 2, "late": 3, "end": 4}
DISTANCE_CODES = {"sprint": 1, "mile": 2, "medium": 3, "long": 4}
SURFACE_CODES = {"turf": 1, "dirt": 2}
# Colonnes des aptitudes d'un vétéran (roster_veterans) selon le nom canonique.
VETERAN_APT_COLUMNS = {"turf": "apt_turf", "dirt": "apt_dirt", "sprint": "apt_short", "mile": "apt_mile",
                       "medium": "apt_middle", "long": "apt_long", "front": "apt_front", "pace": "apt_pace",
                       "late": "apt_late", "end": "apt_end"}
# Colonnes des aptitudes de base d'une carte d'uma (ref_uma_cards).
CARD_APT_COLUMNS = {"turf": "apt_turf", "dirt": "apt_dirt", "sprint": "apt_short", "mile": "apt_mile",
                    "medium": "apt_medium", "long": "apt_long", "front": "apt_front", "pace": "apt_pace",
                    "late": "apt_late", "end": "apt_end"}
# Catégories de distance (intégration C7). master.mdb ne porte aucune table qui relie une distance en mètres à sa
# catégorie (race_course_set n'a que la distance ; distance_type n'existe que dans les conditions des skills).
# Source : Umamusume Global Reference Document, chapitre « New Player Info », sections « Sprint », « Mile », « Medium »
# et « Long », qui listent les distances courues dans chaque catégorie des Team Trials (statut « document » ; la section
# « Dirt », toujours en Mile, n'est pas reprise). La section « Team Trials Race Frequencies », qui les précède, ne
# contient qu'un lien : ne pas la citer. Les distances
# absentes de cette liste (1150, 1300, 1700, 1900, 2100 m dans race_course_set) sont rangées par les bornes qui
# séparent les catégories documentées : statut « heuristique ».
DOCUMENTED_DISTANCES = {1000: "sprint", 1200: "sprint", 1400: "sprint", 1500: "mile", 1600: "mile", 1800: "mile",
                        2000: "medium", 2200: "medium", 2300: "medium", 2400: "medium", 2500: "long", 2600: "long",
                        3000: "long", 3200: "long", 3400: "long", 3600: "long"}
DISTANCE_BOUNDS = ((1400, "sprint"), (1800, "mile"), (2400, "medium"))
DISTANCE_SECTIONS = {"sprint": "Sprint", "mile": "Mile", "medium": "Medium", "long": "Long"}
DISTANCE_CHAPTER = "New Player Info"
DISTANCE_DOCUMENT = (f"Umamusume Global Reference Document, « {DISTANCE_CHAPTER} », sections "
                     + ", ".join(f"« {name} »" for name in DISTANCE_SECTIONS.values()))
DISTANCE_CATEGORY_SOURCE = (f"déduite de la distance (statut : document pour les distances listées par "
                            f"{DISTANCE_DOCUMENT}, heuristique entre deux d'entre elles)")
# factor_type : 1 stats (étincelles bleues), 2 aptitudes (roses) ; vérifié par les noms des facteurs dans master.mdb.
BLUE_FACTOR_TYPE = 1
PINK_FACTOR_TYPE = 2

CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def letter(value: int | None) -> str | None:
    if value is None or not 1 <= value <= 8:
        return None
    return LETTERS[value - 1]


def letter_value(value: Any, field: str) -> int:
    """Lettre d'aptitude (G à S, casse ignorée) -> valeur du jeu 1 à 8."""
    text = str(value or "").strip().upper()
    if text not in LETTERS:
        raise ToolError(f"{field} : lettre d'aptitude attendue parmi S, A, B, C, D, E, F, G")
    return LETTERS.index(text) + 1


def distance_category_source(meters: int) -> str:
    """Source et statut de distance_category(meters)."""
    if meters in DOCUMENTED_DISTANCES:
        section = f"« {DISTANCE_CHAPTER} > {DISTANCE_SECTIONS[DOCUMENTED_DISTANCES[meters]]} »"
        return f"déduite de la distance (statut : document ; Umamusume Global Reference Document, {section})"
    return ("déduite de la distance (statut : heuristique ; distance absente du document, rangée par les bornes "
            "des catégories documentées)")


def distance_category(meters: int) -> str:
    """Catégorie d'une distance en mètres : voir DOCUMENTED_DISTANCES (document) et DISTANCE_BOUNDS (heuristique)."""
    for bound, name in DISTANCE_BOUNDS:
        if meters <= bound:
            return name
    return "long"


def canonical(value: Any, allowed: tuple[str, ...], field: str) -> str:
    text = str(value if value is not None else "").strip().lower()
    text = ALIASES.get(text, STYLE_NAMES.get(text, text))
    if text not in allowed:
        raise ToolError(f"{field} : valeur attendue parmi {', '.join(allowed)}")
    return text


def text(value: Any, field: str, limit: int, required: bool = False) -> str:
    """Texte brut : chaîne, longueur bornée, sans caractères de contrôle (saut de ligne et tabulation permis)."""
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ToolError(f"{field} : texte attendu")
    if CONTROL.search(value):
        raise ToolError(f"{field} : caractères de contrôle interdits")
    if len(value) > limit:
        raise ToolError(f"{field} : {limit} caractères au plus")
    if required and not value.strip():
        raise ToolError(f"{field} : texte obligatoire")
    return value


INTEGER_MAX = 2 ** 63 - 1   # plus grand entier de SQLite


def integer(value: Any, field: str, minimum: int | None = None, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        digits = value.strip().removeprefix("-") if isinstance(value, str) else ""
        if not (digits.isascii() and digits.isdigit()):
            raise ToolError(f"{field} : entier attendu")
        value = int(value) if len(digits) <= 40 else INTEGER_MAX + 1
    if (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
        bounds = f"{minimum if minimum is not None else '…'} à {maximum if maximum is not None else '…'}"
        raise ToolError(f"{field} : entier de {bounds} attendu")
    if abs(value) > INTEGER_MAX:
        raise ToolError(f"{field} : entier trop grand ({INTEGER_MAX} au plus)")
    return value


# --- Référentiel ---------------------------------------------------------------------------------------------

def ref_loaded(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM ref_imports LIMIT 1").fetchone() is not None


REF_CHECKS = {
    "uma": ("SELECT 1 FROM ref_uma_cards WHERE id = ? AND retired_at IS NULL", "Carte d'uma {} inconnue"),
    "support": ("SELECT 1 FROM ref_support_cards WHERE id = ? AND retired_at IS NULL", "Carte support {} inconnue"),
    "skill": ("SELECT 1 FROM ref_skills WHERE id = ? AND retired_at IS NULL", "Skill {} inconnu"),
    "scenario": ("SELECT 1 FROM ref_scenarios WHERE id = ? AND retired_at IS NULL", "Scénario {} inconnu"),
    "cm": ("SELECT 1 FROM ref_cms WHERE id = ? AND retired_at IS NULL", "CM {} inconnu"),
    "factor_group": ("SELECT 1 FROM ref_factors WHERE group_id = ? AND retired_at IS NULL",
                     "Groupe de facteurs {} inconnu"),
}


def check_ref(conn: sqlite3.Connection, what: str, ident: int) -> None:
    """Refuse un identifiant d'objet du jeu inconnu, si le référentiel est chargé."""
    if not ref_loaded(conn):
        return
    sql, message = REF_CHECKS[what]
    if conn.execute(sql, (ident,)).fetchone() is None:
        raise ToolError(f"{message.format(ident)} dans le référentiel")


LENDER_ID_MAX = INTEGER_MAX


def lender_number(value: Any) -> int | None:
    """Identifiant de prêteur en entier ; None s'il est absent, mal formé ou hors limites."""
    text = str(value or "").strip()
    if not (text.isascii() and text.isdigit() and len(text) <= 40) or not 1 <= int(text) <= LENDER_ID_MAX:
        return None
    return int(text)


def used_lender(lent: dict[str, Any]) -> dict[str, Any]:
    """Prêteur dont le parent sert aux calculs : celui réellement utilisé (chosen_lender_id), sinon le principal.
    role : main ou alternate ; label : de qui l'on parle, pour les textes (sans identifiant)."""
    chosen = lent.get("chosen_lender_id")
    entry, role = lent, "main"
    if chosen and chosen != lent.get("lender_id"):
        found = next((a for a in lent.get("alternates") or [] if a["lender_id"] == chosen), None)
        if found is not None:
            entry, role = found, "alternate"
    what = "prêteur principal" if role == "main" else "remplaçant utilisé"
    name = entry.get("lender_name")
    return {"lender_id": entry.get("lender_id"), "card_id": entry.get("card_id"), "name": name, "role": role,
            "label": f"{name} ({what})" if name else what}


SKILL_FLAGS = ("depends_on_position", "position_in_all_cases", "depends_on_other_runner", "other_runner_in_all_cases",
               "random_point")
NO_SKILL_CONDITION = {"conditions": None, "flags": None}


class Names:
    """Noms traduits par le référentiel, avec cache pour la durée d'un appel."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self._cache: dict[tuple[str, int], Any] = {}

    def _one(self, key: str, ident: int | None, sql: str) -> Any:
        if ident is None:
            return None
        if (key, ident) not in self._cache:
            row = self.conn.execute(sql, (ident,)).fetchone()
            self._cache[(key, ident)] = dict(row) if row is not None else None
        return self._cache[(key, ident)]

    def uma(self, card_id: int | None) -> dict[str, Any] | None:
        return self._one("uma", card_id, "SELECT name, title FROM ref_uma_cards WHERE id = ?")

    def support(self, card_id: int | None) -> dict[str, Any] | None:
        return self._one("support", card_id,
                         "SELECT name, title, type_label, rarity FROM ref_support_cards WHERE id = ?")

    def skill(self, skill_id: int | None) -> str | None:
        row = self._one("skill", skill_id, "SELECT name FROM ref_skills WHERE id = ?")
        return row["name"] if row else None

    def skill_cost(self, skill_id: int | None) -> int | None:
        """Coût de base en points de skill (need_skill_point), hors indices ; None si inconnu."""
        row = self._one("skill_cost", skill_id, "SELECT need_skill_point FROM ref_skills WHERE id = ?")
        return row["need_skill_point"] if row else None

    def skill_condition(self, skill_id: int) -> dict[str, Any]:
        """Condition brute (blocs) et drapeaux tirés des seuls noms de variables (paddock.ref.conditions.profile) ;
        conditions et flags None si le skill est absent du référentiel ou n'y a plus aucun bloc actif (skill retiré)."""
        if self.skill(skill_id) is None:
            return dict(NO_SKILL_CONDITION)
        key = ("skill_condition", skill_id)
        if key not in self._cache:
            blocks = ref_queries.skill_blocks(self.conn, skill_id)
            profile = ref_conditions.profile(blocks)
            self._cache[key] = dict(NO_SKILL_CONDITION) if not blocks else {
                "conditions": [{"precondition": pre or None, "condition": cond} for pre, cond in blocks],
                "flags": {k: profile[k] for k in SKILL_FLAGS}}
        return self._cache[key]

    def scenario(self, scenario_id: int | None) -> dict[str, Any] | None:
        return self._one("scenario", scenario_id, "SELECT name FROM ref_scenarios WHERE id = ?")

    def factor(self, factor_id: int | None) -> dict[str, Any] | None:
        return self._one("factor", factor_id,
                         "SELECT name, group_id, rarity, factor_type FROM ref_factors WHERE id = ?")

    def factor_group(self, group_id: int | None) -> str | None:
        row = self._one("factor_group", group_id,
                        "SELECT name FROM ref_factors WHERE group_id = ? ORDER BY rarity, id LIMIT 1")
        return row["name"] if row else None


# --- Vétérans ------------------------------------------------------------------------------------------------

CAPTURE_SOURCE = "capture"   # vétérane saisie depuis une capture (roster/captures.py)


def veteran_row(conn: sqlite3.Connection, account_id: int, trained_id: int) -> sqlite3.Row | None:
    """Vétéran du compte ; pour une saisie par capture, colonnes cap_* (date de capture, état, révision)."""
    return conn.execute("SELECT v.*, c.captured_at AS cap_captured_at, c.state AS cap_state, "
                        "c.checked_at AS cap_checked_at, c.revision AS cap_revision FROM roster_veterans v "
                        "LEFT JOIN roster_veteran_captures c ON c.account_id = v.account_id "
                        "AND c.trained_chara_id = v.trained_chara_id "
                        "WHERE v.account_id = ? AND v.trained_chara_id = ?", (account_id, trained_id)).fetchone()


def is_capture(row: sqlite3.Row) -> bool:
    return row["source"] == CAPTURE_SOURCE


def capture_mark(row: sqlite3.Row) -> dict[str, Any] | None:
    """Marque d'une saisie par capture (date, état), None pour un vétéran importé."""
    if not is_capture(row):
        return None
    return {"captured_at": row["cap_captured_at"], "state": row["cap_state"], "checked_at": row["cap_checked_at"],
            "revision": row["cap_revision"], "label": f"saisie depuis une capture du {row['cap_captured_at']}"}


def veteran_summary(row: sqlite3.Row, names: Names) -> dict[str, Any]:
    uma = names.uma(row["card_id"]) or {}
    capture = is_capture(row)
    return {
        "id": row["trained_chara_id"], "card_id": row["card_id"], "name": uma.get("name"),
        "title": uma.get("title"), "rank_score": row["rank_score"], "rank": None if capture else row["rank"],
        "scenario_id": (row["scenario_id"] or None) if capture else row["scenario_id"],
        "stats": {k: row[k] for k in STATS},
        "aptitudes": {k: letter(row[col]) for k, col in VETERAN_APT_COLUMNS.items()},
        "created_at": row["created_at"], "status": "left" if row["left_at"] else "in_game",
        "provenance": "capture" if capture else "import", "capture": capture_mark(row),
    }


def require_veteran(conn: sqlite3.Connection, account_id: int, trained_id: Any) -> int:
    ident = integer(trained_id, "veteran_id")
    if veteran_row(conn, account_id, ident) is None:
        raise NotFound(f"Vétéran {ident} introuvable dans ce compte")
    return ident
