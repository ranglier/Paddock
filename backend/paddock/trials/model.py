"""Team Trials d'un compte : 15 places (cinq catégories de trois) et file de runs à faire.

Toutes les fonctions prennent le compte en paramètre et filtrent dessus. Des faits seulement : l'ordre de la file est
celui posé par l'utilisateur ou par Claude, jamais calculé ; aucune place n'est comparée à une autre. Contrat JSON :
docs/fr/team-trials.md.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from paddock.core.toolkit import Conflict, NotFound, ToolError
from paddock.prep import common
from paddock.prep import model as prep_model
from paddock.prep.team import TeamReader
from paddock.roster import queries as roster_queries

# Catégorie -> surface et distance courues. Source : Umamusume Global Reference Document, chapitre « New Player Info »
# (« PvP - Team Trials > Format », puis « Sprint » à « Dirt »), statut « document ». Dirt se court en Mile.
CATEGORIES = {"sprint": ("Sprint", "turf", "sprint"), "mile": ("Mile", "turf", "mile"),
              "medium": ("Medium", "turf", "medium"), "long": ("Long", "turf", "long"),
              "dirt": ("Dirt", "dirt", "mile")}
PLACES = (1, 2, 3)
STATES = {"todo": "à faire", "done": "faite", "dropped": "abandonnée"}
NOTE_MAX = 300
TITLE_MAX = 120
REASON_MAX = 1000
OPEN_MAX = 30            # lignes à faire par compte
CLOSED_LIMIT = 10
CLOSED_LIMIT_MAX = 20
RESPONSE_BUDGET = 58_000   # caractères, sous les 60 000 d'une réponse d'outil
# Au-delà du budget, raccourcis successifs, dans cet ordre, jusqu'à ce que la réponse tienne : (étape, taille gardée).
# closed : nombre de lignes closes servies (next_offset donne la suite) ; les autres : caractères par texte.
TRIM_STEPS = (("reasons", 400), ("reasons", 150), ("reasons", 0), ("closed", 5), ("closed", 3), ("notes", 60),
              ("runs", 40), ("notes", 0), ("titles", 40))
APT_A = 7                # valeur du jeu de la lettre A
NOW = "strftime('%Y-%m-%dT%H:%M:%SZ', 'now')"
SLOT_FIELDS = ("veteran_id", "style", "note")
LINE_FIELDS = ("category", "slot", "title", "reason", "run_id")
RULE = ("Places et ordre de la file posés par le joueur ou par Claude, jamais calculés. duplicates : un même "
        "personnage, toutes tenues confondues, sur plusieurs places (un personnage ne court qu'une fois sur les 15 ; "
        "statut : document). below_a : aptitudes sous A pour la catégorie et le style. coverage : personnages "
        "distincts ayant au moins A en surface et en distance, parmi les vétéranes en jeu (veteran_characters) et "
        "parmi les umas possédées, aptitudes de base (owned_characters).")
SCORING = "Barème des Team Trials non vérifié sur le serveur Global : Paddock n'en déduit rien."


# --- Validation --------------------------------------------------------------------------------------------------

def _category(value: Any) -> str:
    if not isinstance(value, str) or value not in CATEGORIES:
        raise ToolError(f"category : valeur attendue parmi {', '.join(CATEGORIES)}")
    return value


def _place(value: Any, field: str) -> int:
    return common.integer(value, field, PLACES[0], PLACES[-1])


def place_of(category: Any, position: Any) -> tuple[str, int]:
    return _category(category), _place(position, "position")


def _revision(current: int, base_revision: Any, label: str) -> None:
    if base_revision is None:
        raise ToolError("base_revision : révision lue par trials_team attendue (0 pour une place jamais remplie)")
    if isinstance(base_revision, bool) or not isinstance(base_revision, int):
        raise ToolError("base_revision : entier attendu")
    if base_revision != current:
        raise Conflict(f"Révision périmée : {label} est en révision {current} (base_revision {base_revision}) ; "
                       "relire (trials_team) puis réessayer")


def _known(fields: Any, allowed: tuple[str, ...], where: str) -> None:
    if not isinstance(fields, dict):
        raise ToolError(f"{where} : objet attendu")
    extra = sorted(set(fields) - set(allowed))
    if extra:
        raise ToolError(f"{where} : champs inconnus {', '.join(extra)} (attendus : {', '.join(allowed)})")


def _cut(item: dict[str, Any], key: str, size: int, mark: str | None = None) -> None:
    if len(item[key] or "") > size:
        item[key] = item[key][:size]
        if mark:
            item[mark] = True


# --- Écriture : places ---------------------------------------------------------------------------------------------

def set_slot(conn: sqlite3.Connection, account_id: int, args: dict[str, Any]) -> tuple[str, int]:
    """Pose, remplace ou retire (veteran_id null) la vétérane d'une place ; seuls les champs fournis changent."""
    _known(args, ("category", "position", "base_revision", *SLOT_FIELDS), "trials_slot_set")
    category, position = place_of(args.get("category"), args.get("position"))
    values: dict[str, Any] = {}
    if "veteran_id" in args:
        values["trained_chara_id"] = (None if args["veteran_id"] is None
                                      else common.require_veteran(conn, account_id, args["veteran_id"]))
    if "style" in args:
        values["style"] = None if args["style"] is None else common.canonical(args["style"], common.STYLES, "style")
    if "note" in args:
        values["note"] = common.text(args["note"], "note", NOTE_MAX)
    row = conn.execute("SELECT revision FROM trials_slots WHERE account_id = ? AND category = ? AND position = ?",
                       (account_id, category, position)).fetchone()
    _revision(row["revision"] if row else 0, args.get("base_revision"), f"place {category} {position}")
    if not values:
        raise ToolError(f"Rien à modifier : indiquer au moins un champ parmi {', '.join(SLOT_FIELDS)}")
    if row is None:
        cols = ", ".join(values)
        conn.execute(f"INSERT INTO trials_slots (account_id, category, position, {cols}) "
                     f"VALUES (?, ?, ?, {', '.join('?' for _ in values)})",
                     (account_id, category, position, *values.values()))
    else:
        sets = ", ".join(f"{k} = ?" for k in values)
        conn.execute(f"UPDATE trials_slots SET {sets}, revision = revision + 1, updated_at = {NOW} "
                     "WHERE account_id = ? AND category = ? AND position = ?",
                     (*values.values(), account_id, category, position))
    return category, position


# --- Écriture : file -----------------------------------------------------------------------------------------------

def line_row(conn: sqlite3.Connection, account_id: int, ident: Any) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM trials_queue WHERE id = ? AND account_id = ?",
                       (common.integer(ident, "id"), account_id)).fetchone()
    if row is None:
        raise NotFound("Ligne de la file introuvable dans ce compte")
    return row


def _line_values(conn: sqlite3.Connection, account_id: int, fields: dict[str, Any]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    if "category" in fields:
        values["category"] = _category(fields["category"])
    if "slot" in fields:
        values["slot"] = None if fields["slot"] is None else _place(fields["slot"], "slot")
    if "title" in fields:
        values["title"] = common.text(fields["title"], "title", TITLE_MAX, required=True).strip()
    if "reason" in fields:
        values["reason"] = common.text(fields["reason"], "reason", REASON_MAX)
    if "run_id" in fields:
        # run_row filtre sur le compte : la run d'un autre compte est introuvable.
        values["run_id"] = (None if fields["run_id"] is None
                            else prep_model.run_row(conn, account_id, fields["run_id"])["id"])
    return values


def _open_rows(conn: sqlite3.Connection, account_id: int) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM trials_queue WHERE account_id = ? AND state = 'todo' ORDER BY position, id",
                        (account_id,)).fetchall()


def _check_open_count(rows: list[sqlite3.Row]) -> None:
    if len(rows) >= OPEN_MAX:
        raise ToolError(f"{OPEN_MAX} lignes à faire au plus dans la file : en clore avant d'en ajouter")


def _next_position(rows: list[sqlite3.Row]) -> int:
    return rows[-1]["position"] + 1 if rows else 1


def _store_order(conn: sqlite3.Connection, account_id: int, before: list[int], after: list[int],
                 bump: bool = True) -> None:
    """Écrit l'ordre after ; la révision n'augmente que pour les lignes dont le rang change."""
    for rank, ident in enumerate(after, start=1):
        moved = bump and (rank > len(before) or before[rank - 1] != ident)
        extra = f", revision = revision + 1, updated_at = {NOW}" if moved else ""
        conn.execute(f"UPDATE trials_queue SET position = ?{extra} WHERE id = ? AND account_id = ?",
                     (rank, ident, account_id))


def add_line(conn: sqlite3.Connection, account_id: int, args: dict[str, Any]) -> int:
    """Ajoute une ligne à faire, à la fin de la file ou au rang demandé (position, 1 = première)."""
    _known(args, (*LINE_FIELDS, "position"), "trials_queue_add")
    for key in ("title", "category"):
        if args.get(key) is None:
            raise ToolError(f"{key} : obligatoire pour une ligne de la file")
    values = _line_values(conn, account_id, args)
    rank = None if args.get("position") is None else common.integer(args["position"], "position", 1)
    rows = _open_rows(conn, account_id)
    _check_open_count(rows)
    values["position"] = _next_position(rows)
    cols = ", ".join(values)
    ident = int(conn.execute(f"INSERT INTO trials_queue (account_id, {cols}) "
                             f"VALUES (?, {', '.join('?' for _ in values)})",
                             (account_id, *values.values())).lastrowid)
    if rank is not None and rank <= len(rows):
        # L'ordre relatif des autres lignes ne change pas : leurs révisions non plus.
        order = [r["id"] for r in rows]
        _store_order(conn, account_id, order, [*order[:rank - 1], ident, *order[rank - 1:]], bump=False)
    return ident


def update_line(conn: sqlite3.Connection, account_id: int, args: dict[str, Any]) -> int:
    """Modifie une ligne ; state done ou dropped la clôt, todo la rouvre en fin de file. L'ordre des autres lignes ne
    change jamais ici."""
    _known(args, ("id", "base_revision", "changes"), "trials_queue_update")
    row = line_row(conn, account_id, args.get("id"))
    _revision(row["revision"], args.get("base_revision"), f"ligne {row['id']}")
    changes = args.get("changes")
    if isinstance(changes, dict) and "position" in changes:
        raise ToolError("position : l'ordre se change par trials_queue_reorder")
    _known(changes, (*LINE_FIELDS, "state"), "changes")
    if not changes:
        raise ToolError("changes : au moins un champ à modifier")
    values = _line_values(conn, account_id, changes)
    closed = ""
    if "state" in changes:
        state = changes["state"]
        if not isinstance(state, str) or state not in STATES:
            raise ToolError(f"state : valeur attendue parmi {', '.join(STATES)}")
        if state != row["state"]:
            values["state"] = state
            if state == "todo":
                rows = _open_rows(conn, account_id)
                _check_open_count(rows)
                values["position"] = _next_position(rows)
                closed = "closed_at = NULL, "
            else:
                values["position"] = None
                closed = f"closed_at = {NOW}, "
    sets = "".join(f"{k} = ?, " for k in values)
    conn.execute(f"UPDATE trials_queue SET {sets}{closed}revision = revision + 1, updated_at = {NOW} "
                 "WHERE id = ? AND account_id = ?", (*values.values(), row["id"], account_id))
    return row["id"]


def reorder(conn: sqlite3.Connection, account_id: int, args: dict[str, Any]) -> None:
    """Pose l'ordre des lignes à faire : toute la file, dans l'ordre voulu, avec la révision lue de chaque ligne."""
    _known(args, ("lines",), "trials_queue_reorder")
    lines = args.get("lines")
    if not isinstance(lines, list) or not lines or len(lines) > OPEN_MAX:
        raise ToolError("lines : liste de toutes les lignes à faire attendue, dans l'ordre voulu : "
                        "[{id, base_revision}]")
    wanted: list[int] = []
    for n, item in enumerate(lines, start=1):
        _known(item, ("id", "base_revision"), f"lines, ligne {n}")
        row = line_row(conn, account_id, item.get("id"))
        if row["id"] in wanted:
            raise ToolError(f"lines : la ligne {row['id']} figure deux fois")
        if row["state"] != "todo":
            raise Conflict(f"Ligne {row['id']} close entre-temps ({STATES[row['state']]}) ; relire (trials_team) puis "
                           "réessayer")
        _revision(row["revision"], item.get("base_revision"), f"ligne {row['id']}")
        wanted.append(row["id"])
    before = [r["id"] for r in _open_rows(conn, account_id)]
    missing = [i for i in before if i not in wanted]
    if missing:
        raise Conflict(f"La file a d'autres lignes à faire ({', '.join(map(str, missing))}) : donner toute la file ; "
                       "relire (trials_team) puis réessayer")
    _store_order(conn, account_id, before, wanted)


# --- Lecture -------------------------------------------------------------------------------------------------------

class Reader:
    """Équipe et file d'un compte, avec les noms du référentiel et les faits du roster."""

    def __init__(self, conn: sqlite3.Connection, account_id: int) -> None:
        self.conn = conn
        self.account_id = account_id
        self.names = common.Names(conn)
        self.team_reader = TeamReader(conn, account_id, self.names)
        self.has_reference = common.ref_loaded(conn)

    def _skills(self, trained_id: int) -> dict[str, int] | None:
        """Nombre de skills par rareté du référentiel (1 blanc, 2 doré, 3 à 5 unique ; other : sens non établi ou skill
        absent du référentiel). Un unique hérité est un skill blanc dans les données du jeu. None sans référentiel."""
        if not self.has_reference:
            return None
        out = {"white": 0, "gold": 0, "unique": 0, "other": 0}
        for row in self.conn.execute(
                "SELECT k.rarity FROM roster_veteran_skills s LEFT JOIN ref_skills k ON k.id = s.skill_id "
                "WHERE s.account_id = ? AND s.trained_chara_id = ?", (self.account_id, trained_id)):
            rarity = row["rarity"] or 0
            key = {1: "white", 2: "gold"}.get(rarity, "unique" if 3 <= rarity <= 5 else "other")
            out[key] += 1
        return out

    def veteran(self, trained_id: int | None, category: str, style: str | None) -> dict[str, Any] | None:
        row = common.veteran_row(self.conn, self.account_id, trained_id) if trained_id is not None else None
        if row is None:
            return None
        summary = common.veteran_summary(row, self.names)
        _, surface, distance = CATEGORIES[category]
        keys = [k for k in (surface, distance, style) if k]
        scenario = self.names.scenario(summary["scenario_id"])
        return {
            **{k: summary[k] for k in ("id", "card_id", "name", "title", "rank_score", "stats")},
            "chara_id": self.team_reader.chara(row["card_id"]),
            "aptitudes": {k: summary["aptitudes"][k] for k in keys},
            "below_a": [k for k in keys if row[common.VETERAN_APT_COLUMNS[k]] < APT_A],
            "skills": self._skills(row["trained_chara_id"]),
            "scenario": {"id": summary["scenario_id"], "name": scenario["name"] if scenario else None},
            "created_at": summary["created_at"], "status": summary["status"], "left_at": row["left_at"],
            "provenance": summary["provenance"], "capture": summary["capture"],
        }

    def slot(self, category: str, position: int) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM trials_slots WHERE account_id = ? AND category = ? AND position = ?",
                                (self.account_id, category, position)).fetchone()
        if row is None:
            return {"category": category, "position": position, "revision": 0, "style": None, "note": "",
                    "note_cut": False, "updated_at": None, "veteran": None}
        return {"category": category, "position": position, "revision": row["revision"], "style": row["style"],
                "note": row["note"], "note_cut": False, "updated_at": row["updated_at"],
                "veteran": self.veteran(row["trained_chara_id"], category, row["style"])}

    def slots(self) -> list[dict[str, Any]]:
        return [self.slot(category, position) for category in CATEGORIES for position in PLACES]

    def duplicates(self, slots: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[int]]:
        """Personnages présents sur plusieurs places (chara_id, toutes tenues confondues) ; vétéranes dont la carte
        manque au référentiel, non contrôlées. Un fait : rien n'est bloqué."""
        by_chara: dict[int, list[dict[str, Any]]] = {}
        unknown: list[int] = []
        for slot in slots:
            vet = slot["veteran"]
            if vet is None:
                continue
            if vet["chara_id"] is None:
                unknown.append(vet["id"])
                continue
            by_chara.setdefault(vet["chara_id"], []).append(
                {"category": slot["category"], "position": slot["position"], "veteran_id": vet["id"]})
        return [{"chara_id": chara, "name": self.team_reader.chara_name(chara), "places": places}
                for chara, places in by_chara.items() if len(places) > 1], unknown

    def coverage(self, category: str) -> dict[str, int | None]:
        if not self.has_reference:
            return {"veteran_characters": None, "owned_characters": None}
        _, surface, distance = CATEGORIES[category]
        vet, card = common.VETERAN_APT_COLUMNS, common.CARD_APT_COLUMNS
        veterans = self.conn.execute(
            "SELECT COUNT(DISTINCT c.chara_id) FROM roster_veterans v JOIN ref_uma_cards c ON c.id = v.card_id "
            f"WHERE v.account_id = ? AND v.left_at IS NULL AND v.{vet[surface]} >= ? AND v.{vet[distance]} >= ?",
            (self.account_id, APT_A, APT_A)).fetchone()[0]
        owned = self.conn.execute(
            "SELECT COUNT(DISTINCT c.chara_id) FROM roster_umas u JOIN ref_uma_cards c ON c.id = u.card_id "
            f"WHERE u.account_id = ? AND c.{card[surface]} >= ? AND c.{card[distance]} >= ?",
            (self.account_id, APT_A, APT_A)).fetchone()[0]
        return {"veteran_characters": veterans, "owned_characters": owned}

    def run(self, run_id: int | None) -> dict[str, Any] | None:
        if run_id is None:
            return None
        row = self.conn.execute(
            "SELECT r.id, r.label, r.kind, r.card_id, c.card_id AS candidate_card_id, p.id AS prep_id, p.title "
            "FROM prep_runs r JOIN prep_candidates c ON c.id = r.candidate_id "
            "JOIN prep_preparations p ON p.id = c.preparation_id WHERE r.id = ? AND r.account_id = ?",
            (run_id, self.account_id)).fetchone()
        if row is None:
            return None
        card_id = row["card_id"] if row["kind"] == "parent" else row["candidate_card_id"]
        uma = self.names.uma(card_id) or {}
        return {"id": row["id"], "label": row["label"], "kind": row["kind"], "preparation_id": row["prep_id"],
                "preparation_title": row["title"], "card_id": card_id, "uma": uma.get("name"),
                "cut": False}

    def line(self, row: sqlite3.Row, rank: int | None) -> dict[str, Any]:
        """Ligne de la file ; position : rang parmi les lignes à faire, None si elle est close."""
        return {"id": row["id"], "position": rank, "category": row["category"], "slot": row["slot"],
                "title": row["title"], "title_cut": False, "reason": row["reason"], "reason_cut": False,
                "state": row["state"], "state_label": STATES[row["state"]], "run": self.run(row["run_id"]),
                "revision": row["revision"],
                "created_at": row["created_at"], "updated_at": row["updated_at"], "closed_at": row["closed_at"]}

    def line_of(self, ident: Any) -> dict[str, Any]:
        row = line_row(self.conn, self.account_id, ident)
        ranks = {r["id"]: n for n, r in enumerate(_open_rows(self.conn, self.account_id), start=1)}
        return self.line(row, ranks.get(row["id"]))

    def order(self) -> list[dict[str, Any]]:
        """Ordre de la file après une écriture : de quoi réordonner sans tout relire."""
        return [{"id": r["id"], "position": n, "title": r["title"], "revision": r["revision"]}
                for n, r in enumerate(_open_rows(self.conn, self.account_id), start=1)]

    def closed(self, offset: int, limit: int) -> dict[str, Any]:
        """Lignes closes, la plus récemment close d'abord ; sans la raison (la lire par line_id)."""
        where = "account_id = ? AND state <> 'todo'"
        total = self.conn.execute(f"SELECT COUNT(*) FROM trials_queue WHERE {where}",
                                  (self.account_id,)).fetchone()[0]
        rows = self.conn.execute(f"SELECT * FROM trials_queue WHERE {where} ORDER BY closed_at DESC, id DESC "
                                 "LIMIT ? OFFSET ?", (self.account_id, limit, offset)).fetchall()
        keys = ("id", "category", "slot", "title", "title_cut", "state", "state_label", "revision", "closed_at")
        items = []
        for row in rows:
            line = self.line(row, None)
            run = line["run"]
            items.append({**{k: line[k] for k in keys}, "has_reason": bool(line["reason"].strip()),
                          "run": {"id": run["id"], "preparation_id": run["preparation_id"]} if run else None})
        out = {"items": items, "total": total, "offset": offset, "limit": limit, "next_offset": None}
        self._keep_closed(out, limit)
        return out

    @staticmethod
    def _keep_closed(closed: dict[str, Any], count: int) -> None:
        closed["items"] = closed["items"][:count]
        after = closed["offset"] + len(closed["items"])
        closed["next_offset"] = after if closed["items"] and after < closed["total"] else None

    def freshness(self) -> dict[str, Any]:
        return roster_queries.freshness(self.conn, self.account_id, "veterans")

    def team(self, closed_offset: int, closed_limit: int) -> dict[str, Any]:
        slots = self.slots()
        duplicates, unknown = self.duplicates(slots)
        filled = sum(s["veteran"] is not None for s in slots)
        lines = [self.line(r, n) for n, r in enumerate(_open_rows(self.conn, self.account_id), start=1)]
        out = {
            "categories": [{"category": key, "label": label, "surface": surface, "distance": distance,
                            "slots": [s for s in slots if s["category"] == key], "coverage": self.coverage(key)}
                           for key, (label, surface, distance) in CATEGORIES.items()],
            "filled": filled, "empty": len(slots) - filled, "duplicates": duplicates, "chara_unknown": unknown,
            "queue": {"items": lines, "total": len(lines), "limit": OPEN_MAX},
            "closed": self.closed(closed_offset, closed_limit),
            "rule": RULE, "scoring": SCORING, "freshness": self.freshness(),
        }
        out["trimmed"] = self._trim(out, slots)
        return out

    def _trim(self, out: dict[str, Any], slots: list[dict[str, Any]]) -> list[str] | None:
        """Ramène la réponse sous RESPONSE_BUDGET en suivant TRIM_STEPS ; renvoie les étapes appliquées, None sinon.
        Tout texte raccourci porte sa marque (reason_cut, note_cut, title_cut, run.cut). Après la dernière étape, aucun
        texte n'est plus libre : le nombre de places, de lignes et de caractères par texte borne la réponse."""
        lines, closed = out["queue"]["items"], out["closed"]
        done: list[str] = []
        for step, size in TRIM_STEPS:
            # 100 caractères : place de la liste trimmed elle-même.
            if len(json.dumps(out, ensure_ascii=False)) + 100 <= RESPONSE_BUDGET:
                break
            if step == "reasons":
                for line in lines:
                    _cut(line, "reason", size, "reason_cut")
            elif step == "closed":
                self._keep_closed(closed, size)
            elif step == "notes":
                for slot in slots:
                    _cut(slot, "note", size, "note_cut")
            elif step == "runs":
                for run in (line["run"] for line in lines if line["run"]):
                    for key in ("label", "preparation_title"):
                        _cut(run, key, size, "cut")
            else:
                for line in (*lines, *closed["items"]):
                    _cut(line, "title", size, "title_cut")
                for run in (line["run"] for line in lines if line["run"]):
                    _cut(run, "uma", size, "cut")
                for vet in (slot["veteran"] for slot in slots if slot["veteran"]):
                    for key in ("name", "title"):
                        _cut(vet, key, size)
                    _cut(vet["scenario"], "name", size)
                for group in out["duplicates"]:
                    _cut(group, "name", size)
            if step not in done:
                done.append(step)
        return done or None
