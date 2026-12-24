"""Relevés de course d'une préparation : validation, écriture et lecture d'une entrée (courses et fiches adverses).

Toutes les fonctions prennent le compte en paramètre et filtrent dessus : une entrée d'un autre compte est
« introuvable ». None veut dire « non relevé », partout : jamais zéro, jamais « non vu ». Aucun nom ni identifiant de
joueur adverse n'est accepté. Contrat JSON : docs/fr/releves-course.md.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date
from typing import Any

from paddock.core import db
from paddock.core.toolkit import NotFound, ToolError
from paddock.prep import common
from paddock.prep import model as prep_model

SOURCES = {"capture": "capture", "video": "vidéo", "story": "récit"}
ROLES = {"ace": "as", "debuffer": "débuffeuse", "unknown": "inconnu"}
ACTIVATIONS = ("seen", "not_seen")
ENTRIES_MAX = 40        # par préparation
RACES_MAX = 5           # par entrée
OPPONENTS_MAX = 12      # par entrée
TEAM_MAX = 3
SKILLS_MAX = 3          # en plus de l'unique
PLACE_MAX = 18
SCORE_MAX = 999_999
NOTE_MAX = 1000
LIST_BUDGET = 50_000    # caractères d'entrées dans une réponse (60 000 au plus en tout)

ENTRY_FIELDS = ("date", "label", "note", "source", "races", "opponents")
RACE_FIELDS = ("number", "winner_card_id", "winner_style", "time", "won", "team")
RUNNER_FIELDS = ("veteran_id", "card_id", "place")
OPPONENT_FIELDS = ("card_id", "race", "style", "role", "stats", "rank", "rank_score", "place", "scenario_id",
                   "unique", "skills")
SKILL_FIELDS = ("skill_id", "activation")
# Noms ajoutés à la lecture : tolérés au retour d'une entrée relue, jamais stockés.
RACE_READ = ("winner_uma",)
RUNNER_READ = ("uma",)
OPPONENT_READ = ("uma", "scenario")
SKILL_READ = ("name",)

IDENTITY_KEY = re.compile(r"name|nom|player|joueu|trainer|dresseu|viewer|friend|account|compte|lender|user|owner|"
                          r"pseudo", re.IGNORECASE)
# Un identifiant de joueur est une longue suite de chiffres, d'un bloc ou par groupes de trois : quatre groupes isolés
# (une suite de stats en a trois, cinq, ou un nombre à quatre chiffres), ou trois groupes collés par un signe.
IDENTITY_NUMBER = re.compile(r"\d{9,}"
                             r"|(?<!\d)(?<!\d{3}[ \u00a0\u202f])\d{3}(?:[ \u00a0\u202f.,-]\d{3}){3}"
                             r"(?![ \u00a0\u202f]?\d)"
                             r"|(?<!\d)\d{3}(?:[.,-]\d{3}){2,3}(?!\d)")
TIME = re.compile(r"(\d{1,2}):([0-5]\d)(?:[.,](\d{1,3}))?")
RANK = re.compile(r"[A-Z]{1,3}\d{0,2}\+?")


# --- Validation --------------------------------------------------------------------------------------------

def _fields(value: Any, allowed: tuple[str, ...], where: str, read: tuple[str, ...] = ()) -> dict[str, Any]:
    """Champs connus seulement ; un champ qui désigne un joueur est refusé avec la raison."""
    if not isinstance(value, dict):
        raise ToolError(f"{where} : objet attendu")
    value = {k: v for k, v in value.items() if k not in read}
    extra = sorted(set(value) - set(allowed))
    identity = [k for k in extra if IDENTITY_KEY.search(k)]
    if identity:
        raise ToolError(f"{where} : aucun nom ni identifiant de joueur n'est stocké, retirer {', '.join(identity)}")
    if extra:
        raise ToolError(f"{where} : champs inconnus {', '.join(extra)} (attendus : {', '.join(allowed)})")
    return value


def _list(value: Any, where: str, maximum: int, what: str) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ToolError(f"{where} : liste attendue")
    if len(value) > maximum:
        raise ToolError(f"{where} : {maximum} {what}")
    return value


def _free_text(value: Any, field: str, limit: int) -> str:
    text = common.text(value, field, limit)
    if IDENTITY_NUMBER.search(text):
        raise ToolError(f"{field} : retirer la longue suite de chiffres, un identifiant de joueur n'est jamais stocké "
                        "(des stats vont dans stats, ou s'écrivent séparées par « / »)")
    return text


def _date(value: Any) -> str:
    text = value.strip() if isinstance(value, str) else ""
    try:
        if len(text) != 10:
            raise ValueError
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise ToolError("date : date de l'entrée attendue, AAAA-MM-JJ") from None


def _time(value: Any, field: str) -> int | None:
    if value is None:
        return None
    match = TIME.fullmatch(value.strip()) if isinstance(value, str) else None
    if match is None:
        raise ToolError(f"{field} : temps attendu sous la forme 2:01.3 (minutes:secondes.dixièmes)")
    return (int(match[1]) * 60 + int(match[2])) * 1000 + int((match[3] or "0").ljust(3, "0"))


def _optional(value: Any, field: str, minimum: int, maximum: int) -> int | None:
    return None if value is None else common.integer(value, field, minimum, maximum)


def _style(value: Any, field: str) -> str | None:
    return None if value is None else common.canonical(value, common.STYLES, field)


class Validator:
    """Contrôle les courses et les fiches d'une entrée. kept : identifiants déjà enregistrés dans l'entrée, non
    recontrôlés : une entrée relue se renvoie telle quelle, même si une carte a quitté le référentiel."""

    def __init__(self, conn: sqlite3.Connection, account_id: int, kept: dict[str, set[int]] | None = None) -> None:
        self.conn = conn
        self.account_id = account_id
        self.kept = kept or {}

    def ref(self, what: str, value: Any, where: str, key: str) -> int:
        ident = common.integer(value, f"{where}, {key}", 1)
        if ident not in self.kept.get(what, ()):
            try:
                common.check_ref(self.conn, what, ident)
            except ToolError as exc:
                raise ToolError(f"{where}, {key} : {exc}") from None
        return ident

    def runner(self, value: Any, where: str) -> dict[str, Any]:
        value = _fields(value, RUNNER_FIELDS, where, RUNNER_READ)
        card = None if value.get("card_id") is None else self.ref("uma", value["card_id"], where, "card_id")
        veteran = value.get("veteran_id")
        if veteran is not None:
            veteran = common.require_veteran(self.conn, self.account_id, veteran)
            own = common.veteran_row(self.conn, self.account_id, veteran)["card_id"]
            if card not in (None, own):
                raise ToolError(f"{where} : card_id {card} ne correspond pas à la vétérane {veteran} (carte {own})")
            card = own
        if card is None:
            raise ToolError(f"{where} : veteran_id ou card_id attendu")
        return {"trained_chara_id": veteran, "card_id": card,
                "place": _optional(value.get("place"), f"{where}, place", 1, PLACE_MAX)}

    def races(self, value: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for n, item in enumerate(_list(value, "races", RACES_MAX, "courses au plus par entrée"), start=1):
            where = f"course {n}"
            item = _fields(item, RACE_FIELDS, where, RACE_READ)
            number = common.integer(item.get("number"), f"{where}, number", 1, RACES_MAX)
            where = f"course {number}"
            if any(r["number"] == number for r in out):
                raise ToolError(f"races : la course {number} figure deux fois")
            won = item.get("won")
            if won is not None and not isinstance(won, bool):
                raise ToolError(f"{where}, won : true, false, ou null si le résultat n'est pas relevé")
            team = [self.runner(r, f"{where}, coureuse {m}") for m, r in enumerate(
                _list(item.get("team"), f"{where}, team", TEAM_MAX, "coureuses au plus"), start=1)]
            veterans = [r["trained_chara_id"] for r in team if r["trained_chara_id"] is not None]
            if len(set(veterans)) != len(veterans):
                raise ToolError(f"{where}, team : la même vétérane figure deux fois")
            card = item.get("winner_card_id")
            out.append({
                "number": number,
                "winner_card_id": None if card is None else self.ref("uma", card, where, "winner_card_id"),
                "winner_style": _style(item.get("winner_style"), f"{where}, winner_style"),
                "time_ms": _time(item.get("time"), f"{where}, time"),
                "team_won": None if won is None else int(won), "team": team})
        return out

    def skill(self, value: Any, where: str, unique: bool) -> dict[str, Any]:
        value = _fields(value, SKILL_FIELDS, where, SKILL_READ)
        ident = self.ref("skill", value.get("skill_id"), where, "skill_id")
        if unique:
            row = self.conn.execute("SELECT rarity FROM ref_skills WHERE id = ?", (ident,)).fetchone()
            if row is not None and row["rarity"] in (1, 2):
                raise ToolError(f"{where} : le skill {ident} n'est pas un unique (le mettre dans skills)")
        activation = value.get("activation")
        if activation is not None and activation not in ACTIVATIONS:
            raise ToolError(f"{where}, activation : seen (vu se déclencher), not_seen (non vu), ou null (non relevé)")
        return {"skill_id": ident, "is_unique": int(unique), "activation": activation}

    def stats(self, value: Any, where: str) -> dict[str, int | None]:
        value = _fields({} if value is None else value, common.STATS, f"{where}, stats")
        out: dict[str, int | None] = {}
        for stat in common.STATS:
            raw = value.get(stat)
            if raw == 0 and raw is not False:
                raise ToolError(f"{where}, stats.{stat} : 0 n'est pas une stat lue ; non relevée, laisser null")
            out[stat] = _optional(raw, f"{where}, stats.{stat}", 1, prep_model.STAT_MAX)
        return out

    def opponents(self, value: Any) -> list[dict[str, Any]]:
        out = []
        for n, item in enumerate(_list(value, "opponents", OPPONENTS_MAX, "fiches au plus par entrée"), start=1):
            where = f"fiche {n}"
            item = _fields(item, OPPONENT_FIELDS, where, OPPONENT_READ)
            if item.get("card_id") is None:
                raise ToolError(f"{where} : card_id obligatoire (carte d'uma, kind uma)")
            role = item.get("role")
            if role is not None and role not in ROLES:
                raise ToolError(f"{where}, role : valeur attendue parmi {', '.join(ROLES)}")
            rank = item.get("rank")
            if rank is not None and not (isinstance(rank, str) and RANK.fullmatch(rank.strip())):
                raise ToolError(f"{where}, rank : rang tel qu'affiché par le jeu attendu (lettres, par exemple SS+)")
            skills = [self.skill(s, f"{where}, skill {m}", False) for m, s in enumerate(
                _list(item.get("skills"), f"{where}, skills", SKILLS_MAX, "skills au plus, en plus de l'unique"),
                start=1)]
            if item.get("unique") is not None:
                skills.insert(0, self.skill(item["unique"], f"{where}, unique", True))
            if len({s["skill_id"] for s in skills}) != len(skills):
                raise ToolError(f"{where} : le même skill figure deux fois")
            scenario = item.get("scenario_id")
            out.append({
                "race_number": _optional(item.get("race"), f"{where}, race", 1, RACES_MAX),
                "card_id": self.ref("uma", item["card_id"], where, "card_id"),
                "style": _style(item.get("style"), f"{where}, style"), "role": role or "unknown",
                **self.stats(item.get("stats"), where), "rank": rank.strip() if rank else None,
                "rank_score": _optional(item.get("rank_score"), f"{where}, rank_score", 1, SCORE_MAX),
                "place": _optional(item.get("place"), f"{where}, place", 1, PLACE_MAX),
                "scenario_id": None if scenario is None else self.ref("scenario", scenario, where, "scenario_id"),
                "skills": skills})
        return out


def _head(fields: dict[str, Any]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    if "date" in fields:
        values["held_on"] = _date(fields["date"])
    if "label" in fields:
        values["label"] = _free_text(fields["label"], "label", prep_model.SHORT).strip()
    if "note" in fields:
        values["note"] = _free_text(fields["note"], "note", NOTE_MAX)
    if "source" in fields:
        if fields["source"] not in SOURCES:
            raise ToolError(f"source : valeur attendue parmi {', '.join(SOURCES)} (capture, vidéo, récit du joueur)")
        values["source"] = fields["source"]
    return values


def outcome(declared: int | None, team: list[int | None], opponents: list[int | None]) -> bool | None:
    """Victoire de l'équipe, lue sur les places relevées, sinon déclarée ; None si rien ne la donne."""
    if 1 in team:
        return True
    if 1 in opponents or (len(team) == TEAM_MAX and None not in team):
        return False
    return None if declared is None else bool(declared)


def _check_story(entry: dict[str, Any]) -> None:
    """Refuse une entrée qui se contredit : fiche d'une course absente, place prise deux fois, résultat impossible."""
    numbers = {r["number"] for r in entry["races"]}
    for n, sheet in enumerate(entry["opponents"], start=1):
        if sheet["race"] is not None and sheet["race"] not in numbers:
            raise ToolError(f"fiche {n} : la course {sheet['race']} n'est pas dans races (l'ajouter, ou laisser race "
                            "à null)")
    for race in entry["races"]:
        where = f"course {race['number']}"
        sheets = [o for o in entry["opponents"] if o["race"] == race["number"]]
        runners = [*race["team"], *sheets]
        places = [r["place"] for r in runners if r["place"] is not None]
        for place in places:
            if places.count(place) > 1:
                raise ToolError(f"{where} : la place {place} est donnée à deux coureuses")
        first = next((r for r in runners if r["place"] == 1), None)
        if first and race["winner_card_id"] not in (None, first["card_id"]):
            raise ToolError(f"{where} : la gagnante (winner_card_id {race['winner_card_id']}) n'est pas la coureuse "
                            f"placée première (carte {first['card_id']})")


def _check_won(conn: sqlite3.Connection, account_id: int, entry_id: int, entry: dict[str, Any]) -> None:
    """Résultat déclaré de chaque course enregistrée face aux places relevées, que l'appel ait envoyé les courses, les
    fiches ou les deux."""
    declared = {r["number"]: r["team_won"] for r in conn.execute(
        "SELECT number, team_won FROM race_results WHERE entry_id = ? AND account_id = ?", (entry_id, account_id))}
    for race in entry["races"]:
        number = race["number"]
        read = outcome(None, [r["place"] for r in race["team"]],
                       [o["place"] for o in entry["opponents"] if o["race"] == number])
        if declared[number] is not None and read is not None and bool(declared[number]) != read:
            raise ToolError(f"course {number}, won : contredit par les places relevées (corriger won dans races, ou "
                            "la place dans opponents)")


# --- Écriture ----------------------------------------------------------------------------------------------

def entry_row(conn: sqlite3.Connection, account_id: int, ident: Any) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM race_entries WHERE id = ? AND account_id = ?",
                       (common.integer(ident, "id (entrée)"), account_id)).fetchone()
    if row is None:
        raise NotFound("Entrée introuvable dans ce compte")
    return row


def _write_races(conn: sqlite3.Connection, account_id: int, entry_id: int, races: list[dict[str, Any]]) -> None:
    conn.execute("DELETE FROM race_results WHERE entry_id = ? AND account_id = ?", (entry_id, account_id))
    for race in races:
        values = {k: v for k, v in race.items() if k != "team"}
        race_id = db.insert(conn, "race_results", {"account_id": account_id, "entry_id": entry_id, **values})
        for runner in race["team"]:
            db.insert(conn, "race_runners", {"account_id": account_id, "race_id": race_id, **runner})


def _write_opponents(conn: sqlite3.Connection, account_id: int, entry_id: int, sheets: list[dict[str, Any]]) -> None:
    conn.execute("DELETE FROM race_opponents WHERE entry_id = ? AND account_id = ?", (entry_id, account_id))
    for sheet in sheets:
        values = {k: v for k, v in sheet.items() if k != "skills"}
        ident = db.insert(conn, "race_opponents", {"account_id": account_id, "entry_id": entry_id, **values})
        for skill in sheet["skills"]:
            db.insert(conn, "race_opponent_skills", {"account_id": account_id, "opponent_id": ident, **skill})


def _write_children(conn: sqlite3.Connection, account_id: int, entry_id: int, fields: dict[str, Any],
                    kept: dict[str, set[int]] | None = None) -> None:
    """Remplace en entier les listes fournies (races, opponents), puis contrôle l'entrée telle qu'enregistrée : une
    contradiction lève ToolError et la transaction annule tout."""
    check = Validator(conn, account_id, kept)
    if "races" in fields:
        _write_races(conn, account_id, entry_id, check.races(fields["races"]))
    if "opponents" in fields:
        _write_opponents(conn, account_id, entry_id, check.opponents(fields["opponents"]))
    entry = Reader(conn, account_id).entry(entry_row(conn, account_id, entry_id))
    _check_story(entry)
    _check_won(conn, account_id, entry_id, entry)


def _same_entry(conn: sqlite3.Connection, account_id: int, prep_id: int, values: dict[str, Any]) -> str | None:
    """Avertissement si la préparation a déjà une entrée de même date et même étiquette (casse ignorée)."""
    label = values.get("label", "").casefold()
    same = [r["id"] for r in conn.execute("SELECT id, label FROM race_entries WHERE preparation_id = ? AND "
                                          "account_id = ? AND held_on = ? ORDER BY id",
                                          (prep_id, account_id, values["held_on"])) if r["label"].casefold() == label]
    if not same:
        return None
    return (f"Déjà dans cette préparation, même date et même étiquette : {', '.join(f'entry:{i}' for i in same)}. "
            "Si c'est la même manche, supprimer l'une des deux (entry_remove) : ses fiches compteraient deux fois")


def create(conn: sqlite3.Connection, account_id: int, args: dict[str, Any]) -> tuple[int, int, str | None]:
    """Écrit une entrée complète ; renvoie (entrée, préparation, avertissement de doublon)."""
    args = _fields(args, ("preparation_id", *ENTRY_FIELDS), "entry_create")
    prep_id = prep_model.prep_row(conn, account_id, args.get("preparation_id"))["id"]
    count = conn.execute("SELECT COUNT(*) FROM race_entries WHERE preparation_id = ? AND account_id = ?",
                         (prep_id, account_id)).fetchone()[0]
    if count >= ENTRIES_MAX:
        raise ToolError(f"{ENTRIES_MAX} entrées au plus par préparation")
    values = _head({"date": None, "source": None, **args})
    warning = _same_entry(conn, account_id, prep_id, values)
    entry_id = db.insert(conn, "race_entries", {"account_id": account_id, "preparation_id": prep_id, **values})
    _write_children(conn, account_id, entry_id, args)
    return entry_id, prep_id, warning


def _kept(conn: sqlite3.Connection, entry: dict[str, Any]) -> dict[str, set[int]]:
    races, sheets = entry["races"], entry["opponents"]
    return {"uma": {r["winner_card_id"] for r in races} | {t["card_id"] for r in races for t in r["team"]}
            | {o["card_id"] for o in sheets},
            "scenario": {o["scenario_id"] for o in sheets},
            "skill": {s["skill_id"] for o in sheets for s in (*o["skills"], *([o["unique"]] if o["unique"] else []))}}


def update(conn: sqlite3.Connection, account_id: int, args: dict[str, Any]) -> tuple[int, int]:
    """Corrige une entrée ; seuls les champs fournis changent, races et opponents étant remplacés en entier."""
    args = _fields(args, ("id", "base_revision", "changes"), "entry_update")
    row = entry_row(conn, account_id, args.get("id"))
    prep_model.check_revision(row, args.get("base_revision"), f"entrée {row['id']}")
    changes = args.get("changes")
    if not isinstance(changes, dict) or not changes:
        raise ToolError("changes : au moins un champ à modifier")
    changes = _fields(changes, ENTRY_FIELDS, "changes")
    for key in ("races", "opponents"):
        if key in changes and changes[key] is None:
            raise ToolError(f"{key} : null refusé ; liste vide [] pour vider, ou ne pas envoyer le champ pour ne rien "
                            "changer")
    values = _head(changes)
    sets = "".join(f"{k} = ?, " for k in values)
    conn.execute(f"UPDATE race_entries SET {sets}revision = revision + 1, updated_at = {prep_model.NOW} "
                 "WHERE id = ? AND account_id = ?", (*values.values(), row["id"], account_id))
    if "races" in changes or "opponents" in changes:
        kept = _kept(conn, Reader(conn, account_id).entry(row))
        _write_children(conn, account_id, row["id"], changes, kept)
    return row["id"], row["preparation_id"]


def remove(conn: sqlite3.Connection, account_id: int, args: dict[str, Any]) -> tuple[int, int]:
    args = _fields(args, ("id", "base_revision"), "entry_remove")
    row = entry_row(conn, account_id, args.get("id"))
    prep_model.check_revision(row, args.get("base_revision"), f"entrée {row['id']}")
    conn.execute("DELETE FROM race_entries WHERE id = ? AND account_id = ?", (row["id"], account_id))
    return row["id"], row["preparation_id"]


# --- Lecture -----------------------------------------------------------------------------------------------

def time_text(value: int | None) -> str | None:
    if value is None:
        return None
    seconds, millis = divmod(value, 1000)
    decimals = f"{millis:03d}".rstrip("0") or "0"
    return f"{seconds // 60}:{seconds % 60:02d}.{decimals}"


class Reader:
    """Entrées renvoyées, avec les noms du référentiel, pour un compte."""

    def __init__(self, conn: sqlite3.Connection, account_id: int) -> None:
        self.conn = conn
        self.account_id = account_id
        self.names = common.Names(conn)

    def _rows(self, table: str, column: str, ident: int, order: str = "id") -> list[sqlite3.Row]:
        return self.conn.execute(f"SELECT * FROM {table} WHERE {column} = ? AND account_id = ? ORDER BY {order}",
                                 (ident, self.account_id)).fetchall()

    def _skill(self, row: sqlite3.Row) -> dict[str, Any]:
        return {"skill_id": row["skill_id"], "name": self.names.skill(row["skill_id"]),
                "activation": row["activation"]}

    def _opponent(self, row: sqlite3.Row) -> dict[str, Any]:
        skills = self._rows("race_opponent_skills", "opponent_id", row["id"])
        unique = next((self._skill(s) for s in skills if s["is_unique"]), None)
        return {"card_id": row["card_id"], "uma": self.names.uma(row["card_id"]), "race": row["race_number"],
                "style": row["style"], "role": row["role"], "stats": {k: row[k] for k in common.STATS},
                "rank": row["rank"], "rank_score": row["rank_score"], "place": row["place"],
                "scenario_id": row["scenario_id"], "scenario": self.names.scenario(row["scenario_id"]),
                "unique": unique, "skills": [self._skill(s) for s in skills if not s["is_unique"]]}

    def _race(self, row: sqlite3.Row, opponents: list[dict[str, Any]]) -> dict[str, Any]:
        team = [{"veteran_id": r["trained_chara_id"], "card_id": r["card_id"], "uma": self.names.uma(r["card_id"]),
                 "place": r["place"]} for r in self._rows("race_runners", "race_id", row["id"])]
        return {"number": row["number"],
                "won": outcome(row["team_won"], [r["place"] for r in team],
                               [o["place"] for o in opponents if o["race"] == row["number"]]),
                "winner_card_id": row["winner_card_id"], "winner_uma": self.names.uma(row["winner_card_id"]),
                "winner_style": row["winner_style"], "time": time_text(row["time_ms"]), "team": team}

    def entry(self, row: sqlite3.Row, detail: bool = True) -> dict[str, Any]:
        """Entrée ; detail faux : ses comptes seulement, sans la note. races_known : courses au résultat relevé."""
        opponents = [self._opponent(o) for o in self._rows("race_opponents", "entry_id", row["id"])]
        races = [self._race(r, opponents) for r in self._rows("race_results", "entry_id", row["id"], "number")]
        out = {"id": row["id"], "preparation_id": row["preparation_id"], "date": row["held_on"],
               "label": row["label"], "note": row["note"], "source": row["source"],
               "source_label": SOURCES[row["source"]], "revision": row["revision"],
               "created_at": row["created_at"], "updated_at": row["updated_at"], "races_total": len(races),
               "races_known": sum(r["won"] is not None for r in races), "wins": sum(r["won"] is True for r in races),
               "opponents_total": len(opponents)}
        if not detail:
            del out["note"]
            return out
        return {**out, "races": races, "opponents": opponents}

    def entries(self, prep_id: int, offset: int, limit: int, detail: bool) -> dict[str, Any]:
        """Entrées d'une préparation, la plus récente d'abord ; coupées avant LIST_BUDGET caractères."""
        total = self.conn.execute("SELECT COUNT(*) FROM race_entries WHERE preparation_id = ? AND account_id = ?",
                                  (prep_id, self.account_id)).fetchone()[0]
        rows = self.conn.execute("SELECT * FROM race_entries WHERE preparation_id = ? AND account_id = ? "
                                 "ORDER BY held_on DESC, id DESC LIMIT ? OFFSET ?",
                                 (prep_id, self.account_id, limit, offset)).fetchall()
        items: list[dict[str, Any]] = []
        left, trimmed = LIST_BUDGET, None
        for row in rows:
            item = self.entry(row, detail)
            left -= len(json.dumps(item, ensure_ascii=False))
            if items and left < 0:
                trimmed = "Réponse raccourcie : reprendre à next_offset, ou detail false pour les seuls comptes"
                break
            items.append(item)
        end = offset + len(items)
        return {"items": items, "total": total, "offset": offset, "limit": limit,
                "next_offset": end if items and end < total else None, "trimmed": trimmed}

    def summary(self, prep_id: int) -> dict[str, Any]:
        """Rappel porté par get d'une préparation : combien d'entrées et de fiches, où les lire."""
        row = self.conn.execute(
            "SELECT COUNT(*) AS total, (SELECT COUNT(*) FROM race_opponents o JOIN race_entries e ON e.id = o.entry_id "
            "WHERE e.preparation_id = :p AND o.account_id = :a) AS opponents_total "
            "FROM race_entries WHERE preparation_id = :p AND account_id = :a",
            {"p": prep_id, "a": self.account_id}).fetchone()
        return {**dict(row), "more": f"relevés de course : entry_list (preparation_id {prep_id})"}
