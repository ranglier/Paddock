"""Préparations de CM : validation, écriture et lecture de l'arbre préparation > candidate > run > vétérans.

Toutes les fonctions prennent le compte en paramètre et filtrent dessus : un nœud d'un autre compte est
« introuvable ». Contrat JSON : docs/fr/preparations.md.
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from paddock.core.toolkit import Conflict, NotFound, SortChoice, ToolError, sql_order
from paddock.prep import common, deck_check, rules, unique_chain
from paddock.prep import team as prep_team
from paddock.ref import queries as ref_queries
from paddock.roster import queries as roster_queries

STATES = {"draft": "brouillon", "in_progress": "en cours", "done": "terminée"}
LABELS = {"candidate": "candidate", "reserve": "réserve", "discarded": "écarté"}
NODES = ("preparation", "candidate", "run")
RUN_KINDS = ("build", "parent")
DECK_SOURCES = ("owned", "borrowed")
DATE_STATUSES = ("estimated", "confirmed")
DIRECTIONS = ("right", "left")
SEASONS = ("spring", "summer", "fall", "winter")
WEATHERS = ("sunny", "cloudy", "rainy", "snowy")
GROUND_CONDITIONS = ("firm", "good", "soft", "heavy")
TARGET_KEYS = ("racecourse", "surface", "distance", "distance_category", "direction", "season", "weather",
               "ground_condition", "start_at", "end_at", "date_status")
SHORT = 200
LONG = 10000
NOTE = 2000
DECK_MAX = 6
PURCHASES_MAX = 20
ALTERNATES_MAX = 10        # prêteurs remplaçants d'une run
LENDER_NOTE = 500          # note d'un remplaçant
PARENT_SCORE_MAX = 999_999
AFFINITY_MAX = 999
STAT_MAX = 3000
# Bornes d'une préparation (essai de bout en bout : get n'était pas borné). Une run complète pèse 2 à 4 Ko, un
# rattachement environ 0,7 Ko ; le connecteur refuse une réponse de plus de 80 000 octets (core/mcp.py).
CANDIDATES_MAX = 8
RUNS_MAX = 6
ATTACHED_MAX = 60
ATTACHED_PREVIEW = 5
GET_BUDGET = 55_000
# Conditions des skills d'une run lue en entier (caractères) : une vingtaine de skills en pèse 6 000 à 8 000.
SKILL_FACTS_BUDGET = 15_000
# Taille visée pour une run entière, sous la limite du connecteur (80 000) : le reste va à l'enveloppe de la réponse.
RUN_BUDGET = 77_000
# Liste event_hints d'une run (caractères) : une centaine de skills ; une run réelle en montre une vingtaine.
EVENT_HINTS_BUDGET = 6_000
DATE = re.compile(r"\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2})?Z?)?")
NOW = "strftime('%Y-%m-%dT%H:%M:%SZ', 'now')"

PREP_FIELDS = ("title", "cm_id", "target", "state", "notes")
CANDIDATE_FIELDS = ("card_id", "role", "style", "position")
RUN_FIELDS = ("kind", "label", "card_id", "scenario_id", "deck", "stat_targets", "keep_rule", "purchases",
              "parents", "reasons", "position")


# --- Validation --------------------------------------------------------------------------------------------

def _known(fields: dict[str, Any], allowed: tuple[str, ...], where: str) -> None:
    if not isinstance(fields, dict):
        raise ToolError(f"{where} : objet attendu")
    extra = sorted(set(fields) - set(allowed))
    if extra:
        raise ToolError(f"{where} : champs inconnus {', '.join(extra)} (attendus : {', '.join(allowed)})")


def _optional_id(conn: sqlite3.Connection, value: Any, field: str, what: str) -> int | None:
    if value is None:
        return None
    ident = common.integer(value, field, 1)
    common.check_ref(conn, what, ident)
    return ident


def validate_target(value: Any, base: dict[str, Any] | None = None) -> dict[str, Any]:
    """Cible libre. Fusion sur base : chaque clé fournie remplace, null efface."""
    _known(value, TARGET_KEYS, "target")
    out = dict(base or {})
    for key, raw in value.items():
        if raw is None or raw == "":
            out.pop(key, None)
            continue
        field = f"target.{key}"
        if key == "racecourse":
            out[key] = common.text(raw, field, SHORT)
        elif key == "distance":
            out[key] = common.integer(raw, field, 1000, 4000)
        elif key in ("start_at", "end_at"):
            if not isinstance(raw, str) or not DATE.fullmatch(raw.strip()):
                raise ToolError(f"{field} : date ISO attendue (AAAA-MM-JJ ou AAAA-MM-JJTHH:MM:SSZ)")
            out[key] = raw.strip()
        else:
            allowed = {"surface": common.SURFACES, "distance_category": common.DISTANCE_CATEGORIES,
                       "direction": DIRECTIONS, "season": SEASONS, "weather": WEATHERS,
                       "ground_condition": GROUND_CONDITIONS, "date_status": DATE_STATUSES}[key]
            out[key] = common.canonical(raw, allowed, field)
    return out


def validate_deck(conn: sqlite3.Connection, account_id: int, value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise ToolError("deck : liste de cartes attendue")
    if len(value) > DECK_MAX:
        raise ToolError(f"deck : {DECK_MAX} cartes au plus")
    out: list[dict[str, Any]] = []
    for n, item in enumerate(value, start=1):
        where = f"deck, carte {n}"
        _known(item, ("support_card_id", "source"), where)
        card = common.integer(item.get("support_card_id"), f"{where}, support_card_id", 1)
        source = item.get("source")
        if source not in DECK_SOURCES:
            raise ToolError(f"{where}, source : owned (possédée) ou borrowed (empruntée) attendu")
        common.check_ref(conn, "support", card)
        if any(d["support_card_id"] == card for d in out):
            raise ToolError(f"deck : la carte {card} figure deux fois")
        if source == "owned" and conn.execute("SELECT 1 FROM roster_supports WHERE account_id = ? "
                                              "AND support_card_id = ?", (account_id, card)).fetchone() is None:
            raise ToolError(f"{where} : carte {card} non possédée par ce compte (la déclarer borrowed)")
        out.append({"support_card_id": card, "source": source})
    return out


def validate_stats(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        raise ToolError("stat_targets : objet {stat: valeur} attendu")
    out = {}
    for key, raw in value.items():
        if key not in common.STATS:
            raise ToolError(f"stat_targets : stat inconnue {key!r} (attendu : {', '.join(common.STATS)})")
        if raw is None:
            continue
        out[key] = common.integer(raw, f"stat_targets.{key}", 0, STAT_MAX)
    return {k: out[k] for k in common.STATS if k in out}


def validate_purchases(conn: sqlite3.Connection, value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise ToolError("purchases : liste de catégories attendue")
    if len(value) > PURCHASES_MAX:
        raise ToolError(f"purchases : {PURCHASES_MAX} catégories au plus")
    out = []
    for n, item in enumerate(value, start=1):
        where = f"purchases, catégorie {n}"
        _known(item, ("category", "label", "rank", "reason", "skills"), where)
        skills = item.get("skills") or []
        if not isinstance(skills, list) or len(skills) > rules.MAX_SKILLS:
            raise ToolError(f"{where}, skills : liste de {rules.MAX_SKILLS} skills au plus attendue")
        entries = []
        for m, skill in enumerate(skills, start=1):
            if not isinstance(skill, dict):
                raise ToolError(f"{where}, skill {m} : objet {{skill_id, note}} attendu, reçu {skill!r}"[:200])
            _known(skill, ("skill_id", "note"), f"{where}, skill {m}")
            ident = common.integer(skill.get("skill_id"), f"{where}, skill {m}, skill_id", 1)
            common.check_ref(conn, "skill", ident)
            entries.append({"skill_id": ident, "note": common.text(skill.get("note"), f"{where}, skill {m}, note",
                                                                   NOTE)})
        rank = item.get("rank")
        out.append({
            "category": common.text(item.get("category"), f"{where}, category", SHORT),
            "label": common.text(item.get("label"), f"{where}, label", SHORT),
            "rank": n if rank is None else common.integer(rank, f"{where}, rank", 0, 999),
            "reason": common.text(item.get("reason"), f"{where}, reason", LONG),
            "skills": entries,
        })
    return out


# Blocs de lecture d'un prêteur (relevé gardé, nom de l'uma) : tolérés au retour d'une run relue, jamais stockés.
LENDER_READ_KEYS = ("lender", "uma")
LENDER_KEYS = ("lender_id", "lender_name", "card_id", "score")


def _lender_id(value: Any, field: str) -> str | None:
    text = "" if value is None else str(value).strip()
    if not text:
        return None
    number = common.lender_number(text)
    if number is None:
        raise ToolError(f"{field} : identifiant de joueur en chiffres attendu (de 1 à {common.LENDER_ID_MAX})")
    return str(number)      # sans zéros de tête : un même prêteur n'a qu'une écriture


def _lender(value: Any, extra: tuple[str, ...], where: str) -> dict[str, Any]:
    """Champs communs au prêteur principal et à un remplaçant ; seuls les champs renseignés sont gardés."""
    if isinstance(value, dict):
        value = {k: v for k, v in value.items() if k not in LENDER_READ_KEYS}
    _known(value, (*LENDER_KEYS, *extra), where)
    out: dict[str, Any] = {"lender_id": _lender_id(value.get("lender_id"), f"{where}.lender_id")}
    name = common.text(value.get("lender_name"), f"{where}.lender_name", SHORT).strip()
    if name:
        out["lender_name"] = name
    if value.get("card_id") is not None:
        # Carte du parent emprunté : désigne le bon parent quand le prêteur en a partagé plusieurs.
        out["card_id"] = common.integer(value["card_id"], f"{where}.card_id", 1)
    if value.get("score") is not None:
        out["score"] = common.integer(value["score"], f"{where}.score", 1, PARENT_SCORE_MAX)
    return out


def validate_borrowed(conn: sqlite3.Connection, value: Any, before: dict[str, Any] | None = None) -> dict[str, Any]:
    """Prêteur principal, remplaçants (alternates) et prêteur réellement utilisé (chosen_lender_id, l'un d'eux).
    before : bloc déjà enregistré ; ses cartes ne sont pas recontrôlées, une run relue se renvoie telle quelle."""
    where = "parents.borrowed"
    before = before or {}
    kept_cards = {e.get("card_id") for e in (before, *(before.get("alternates") or []))}

    def check_card(entry: dict[str, Any]) -> None:
        if entry.get("card_id") is not None and entry["card_id"] not in kept_cards:
            common.check_ref(conn, "uma", entry["card_id"])

    out = _lender(value, ("description", "alternates", "chosen_lender_id"), where)
    check_card(out)
    out["description"] = common.text(value.get("description"), f"{where}.description", NOTE)
    raw = value.get("alternates")
    if raw is not None and not isinstance(raw, list):
        raise ToolError(f"{where}.alternates : liste de remplaçants attendue")
    if raw and len(raw) > ALTERNATES_MAX:
        raise ToolError(f"{where}.alternates : {ALTERNATES_MAX} remplaçants au plus")
    alternates = []
    seen = {out["lender_id"]} - {None}
    for n, item in enumerate(raw or [], start=1):
        spot = f"{where}.alternates, remplaçant {n}"
        entry = _lender(item, ("affinity", "note"), spot)
        if entry["lender_id"] is None:
            raise ToolError(f"{spot} : lender_id obligatoire (identifiant du prêteur, chiffres)")
        if entry["lender_id"] in seen:
            raise ToolError(f"{spot} : le même prêteur figure deux fois")
        seen.add(entry["lender_id"])
        check_card(entry)
        if item.get("affinity") is not None:
            entry["affinity"] = common.integer(item["affinity"], f"{spot}.affinity", 0, AFFINITY_MAX)
        note = common.text(item.get("note"), f"{spot}.note", LENDER_NOTE)
        if note.strip():
            entry["note"] = note
        alternates.append(entry)
    if alternates:
        out["alternates"] = alternates
    chosen = _lender_id(value.get("chosen_lender_id"), f"{where}.chosen_lender_id")
    if chosen:
        if chosen not in seen:
            raise ToolError(f"{where}.chosen_lender_id : ce prêteur n'est ni le principal ni un remplaçant ; "
                            "l'ajouter d'abord à alternates")
        out["chosen_lender_id"] = chosen
    return out


def validate_parents(conn: sqlite3.Connection, account_id: int, value: Any,
                     before: dict[str, Any] | None = None) -> dict[str, Any]:
    _known(value, ("owned", "borrowed"), "parents")
    out: dict[str, Any] = {"owned": None, "borrowed": None}
    owned = value.get("owned")
    if owned is not None:
        _known(owned, ("veteran_id",), "parents.owned")
        out["owned"] = {"veteran_id": common.require_veteran(conn, account_id, owned.get("veteran_id"))}
    borrowed = value.get("borrowed")
    if borrowed is not None:
        out["borrowed"] = validate_borrowed(conn, borrowed, (before or {}).get("borrowed"))
    return out


def _prep_values(conn: sqlite3.Connection, fields: dict[str, Any], base_target: dict[str, Any]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    if "title" in fields:
        values["title"] = common.text(fields["title"], "titre", SHORT, required=True).strip()
    if "cm_id" in fields:
        values["cm_id"] = _optional_id(conn, fields["cm_id"], "cm_id", "cm")
    if "target" in fields:
        values["target_json"] = json.dumps(validate_target(fields["target"] or {}, base_target))
    if "state" in fields:
        if fields["state"] not in STATES:
            raise ToolError(f"state : valeur attendue parmi {', '.join(STATES)}")
        values["state"] = fields["state"]
    if "notes" in fields:
        values["notes"] = common.text(fields["notes"], "notes", LONG)
    return values


def _candidate_values(conn: sqlite3.Connection, fields: dict[str, Any]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    if "card_id" in fields:
        values["card_id"] = common.integer(fields["card_id"], "card_id", 1)
        common.check_ref(conn, "uma", values["card_id"])
    if "role" in fields:
        values["role"] = common.text(fields["role"], "role", SHORT)
    if "style" in fields:
        values["style"] = None if fields["style"] is None else common.canonical(fields["style"], common.STYLES,
                                                                                "style")
    if "position" in fields:
        values["position"] = common.integer(fields["position"], "position", 0, 100000)
    return values


def _run_values(conn: sqlite3.Connection, account_id: int, fields: dict[str, Any],
                current_kind: str | None, parents: dict[str, Any] | None = None) -> dict[str, Any]:
    values: dict[str, Any] = {}
    kind = current_kind
    if "kind" in fields:
        if fields["kind"] not in RUN_KINDS:
            raise ToolError("kind : build (la candidate) ou parent (un vétéran sur mesure) attendu")
        kind = values["kind"] = fields["kind"]
    if "card_id" in fields and fields["card_id"] is not None:
        if kind != "parent":
            raise ToolError("card_id : réservé aux runs parent (une run build entraîne la candidate)")
        values["card_id"] = common.integer(fields["card_id"], "card_id", 1)
        common.check_ref(conn, "uma", values["card_id"])
    if kind == "build":
        values["card_id"] = None
    elif "card_id" not in values and current_kind != "parent":
        raise ToolError("card_id : obligatoire pour une run parent (carte de l'uma entraînée)")
    if "label" in fields:
        values["label"] = common.text(fields["label"], "label", SHORT)
    if "scenario_id" in fields:
        values["scenario_id"] = _optional_id(conn, fields["scenario_id"], "scenario_id", "scenario")
    if "deck" in fields:
        values["deck_json"] = json.dumps(validate_deck(conn, account_id, fields["deck"] or []))
    if "stat_targets" in fields:
        values["stat_targets_json"] = json.dumps(validate_stats(fields["stat_targets"] or {}))
    if "keep_rule" in fields:
        values["keep_rule_json"] = json.dumps(rules.validate(conn, fields["keep_rule"] or []))
    if "purchases" in fields:
        values["purchases_json"] = json.dumps(validate_purchases(conn, fields["purchases"] or []))
    if "parents" in fields:
        values["parents_json"] = json.dumps(validate_parents(conn, account_id, fields["parents"] or {}, parents))
    if "reasons" in fields:
        values["reasons"] = common.text(fields["reasons"], "reasons", LONG)
    if "position" in fields:
        values["position"] = common.integer(fields["position"], "position", 0, 100000)
    return values


# --- Accès aux nœuds du compte -----------------------------------------------------------------------------

def _ident(value: Any, label: str) -> int:
    try:
        return common.integer(value, label)
    except ToolError:
        raise ToolError(f"{label} : identifiant entier attendu") from None


def prep_row(conn: sqlite3.Connection, account_id: int, ident: Any) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM prep_preparations WHERE id = ? AND account_id = ?",
                       (_ident(ident, "Préparation"), account_id)).fetchone()
    if row is None:
        raise NotFound("Préparation introuvable dans ce compte")
    return row


def candidate_row(conn: sqlite3.Connection, account_id: int, ident: Any) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM prep_candidates WHERE id = ? AND account_id = ?",
                       (_ident(ident, "Candidate"), account_id)).fetchone()
    if row is None:
        raise NotFound("Candidate introuvable dans ce compte")
    return row


def run_row(conn: sqlite3.Connection, account_id: int, ident: Any) -> sqlite3.Row:
    row = conn.execute("""SELECT r.*, c.preparation_id, c.card_id AS candidate_card_id FROM prep_runs r
                          JOIN prep_candidates c ON c.id = r.candidate_id
                          WHERE r.id = ? AND r.account_id = ?""", (_ident(ident, "Run"), account_id)).fetchone()
    if row is None:
        raise NotFound("Run introuvable dans ce compte")
    return row


def _node_row(conn: sqlite3.Connection, account_id: int, node: str, ident: Any) -> sqlite3.Row:
    if node not in NODES:
        raise ToolError(f"node : valeur attendue parmi {', '.join(NODES)}")
    return {"preparation": prep_row, "candidate": candidate_row, "run": run_row}[node](conn, account_id, ident)


def _prep_id(node: str, row: sqlite3.Row) -> int:
    return row["id"] if node == "preparation" else row["preparation_id"]


def check_revision(row: sqlite3.Row, base_revision: Any, label: str, required: bool = True) -> None:
    if base_revision is None:
        if required:
            raise ToolError("base_revision : révision du nœud attendue (entier, lue par get)")
        return
    if isinstance(base_revision, bool) or not isinstance(base_revision, int):
        raise ToolError("base_revision : entier attendu")
    if base_revision != row["revision"]:
        raise Conflict(f"Révision périmée : {label} est en révision {row['revision']} (base_revision "
                        f"{base_revision}) ; relire puis réessayer")


def touch(conn: sqlite3.Connection, prep_id: int) -> str:
    conn.execute(f"UPDATE prep_preparations SET updated_at = {NOW} WHERE id = ?", (prep_id,))
    return conn.execute("SELECT updated_at FROM prep_preparations WHERE id = ?", (prep_id,)).fetchone()[0]


def _update(conn: sqlite3.Connection, table: str, ident: int, values: dict[str, Any]) -> None:
    sets = ", ".join(f"{k} = ?" for k in values)
    conn.execute(f"UPDATE {table} SET {sets}{', ' if sets else ''}revision = revision + 1, updated_at = {NOW} "
                 "WHERE id = ?", (*values.values(), ident))


def _insert(conn: sqlite3.Connection, table: str, values: dict[str, Any]) -> int:
    cols = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    return int(conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(values.values())).lastrowid)


def _check_count(conn: sqlite3.Connection, table: str, column: str, parent: int, maximum: int, message: str) -> None:
    if conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {column} = ?", (parent,)).fetchone()[0] >= maximum:
        raise ToolError(message)


def _next_position(conn: sqlite3.Connection, table: str, column: str, parent: int) -> int:
    return conn.execute(f"SELECT COALESCE(MAX(position), 0) + 1 FROM {table} WHERE {column} = ?",
                        (parent,)).fetchone()[0]


# --- Écriture ----------------------------------------------------------------------------------------------

def create_preparation(conn: sqlite3.Connection, account_id: int, fields: dict[str, Any]) -> int:
    _known(fields, PREP_FIELDS, "prep_create")
    if "title" not in fields:
        raise ToolError("titre : texte obligatoire (title)")
    values = _prep_values(conn, fields, {})
    return _insert(conn, "prep_preparations", {"account_id": account_id, **values})


def update_node(conn: sqlite3.Connection, account_id: int, node: str, ident: Any, base_revision: Any,
                changes: dict[str, Any]) -> tuple[int, int]:
    """Modifie un nœud ; renvoie (identifiant du nœud, identifiant de la préparation)."""
    row = _node_row(conn, account_id, node, ident)
    check_revision(row, base_revision, f"{node} {row['id']}")
    if not isinstance(changes, dict) or not changes:
        raise ToolError("changes : au moins un champ à modifier")
    if node == "preparation":
        _known(changes, PREP_FIELDS, "changes")
        values = _prep_values(conn, changes, json.loads(row["target_json"]))
        _update(conn, "prep_preparations", row["id"], values)
    elif node == "candidate":
        _known(changes, CANDIDATE_FIELDS, "changes")
        _update(conn, "prep_candidates", row["id"], _candidate_values(conn, changes))
    else:
        _known(changes, RUN_FIELDS, "changes")
        _update(conn, "prep_runs", row["id"], _run_values(conn, account_id, changes, row["kind"],
                                                          json.loads(row["parents_json"])))
    return row["id"], _prep_id(node, row)


def add_node(conn: sqlite3.Connection, account_id: int, node: str, parent_id: Any,
             fields: dict[str, Any]) -> tuple[int, int]:
    """Ajoute une candidate à une préparation ou une run à une candidate ; renvoie (nœud, préparation)."""
    fields = fields or {}
    if node == "candidate":
        prep = prep_row(conn, account_id, parent_id)
        _known(fields, CANDIDATE_FIELDS, "fields")
        if "card_id" not in fields:
            raise ToolError("card_id : obligatoire pour une candidate")
        _check_count(conn, "prep_candidates", "preparation_id", prep["id"], CANDIDATES_MAX,
                     f"{CANDIDATES_MAX} candidates au plus par préparation")
        values = _candidate_values(conn, fields)
        values.setdefault("position", _next_position(conn, "prep_candidates", "preparation_id", prep["id"]))
        ident = _insert(conn, "prep_candidates", {"account_id": account_id, "preparation_id": prep["id"], **values})
        return ident, prep["id"]
    if node == "run":
        cand = candidate_row(conn, account_id, parent_id)
        _known(fields, RUN_FIELDS, "fields")
        if "kind" not in fields:
            raise ToolError("kind : obligatoire pour une run (build ou parent)")
        _check_count(conn, "prep_runs", "candidate_id", cand["id"], RUNS_MAX,
                     f"{RUNS_MAX} runs au plus par candidate")
        values = _run_values(conn, account_id, fields, None)
        values.setdefault("position", _next_position(conn, "prep_runs", "candidate_id", cand["id"]))
        ident = _insert(conn, "prep_runs", {"account_id": account_id, "candidate_id": cand["id"], **values})
        return ident, cand["preparation_id"]
    raise ToolError("node : candidate (dans une préparation) ou run (dans une candidate) attendu")


def remove_node(conn: sqlite3.Connection, account_id: int, node: str, ident: Any, base_revision: Any) -> int:
    row = _node_row(conn, account_id, node, ident)
    check_revision(row, base_revision, f"{node} {row['id']}")
    table = {"preparation": "prep_preparations", "candidate": "prep_candidates", "run": "prep_runs"}[node]
    conn.execute(f"DELETE FROM {table} WHERE id = ? AND account_id = ?", (row["id"], account_id))
    return _prep_id(node, row)


def attach_veteran(conn: sqlite3.Connection, account_id: int, args: dict[str, Any]) -> tuple[int, int, int]:
    """Rattache (ou modifie le rattachement) ; renvoie (run, vétéran, préparation)."""
    _known(args, ("run_id", "veteran_id", "label", "note", "base_revision"), "prep_attach_veteran")
    run = run_row(conn, account_id, args.get("run_id"))
    veteran = common.require_veteran(conn, account_id, args.get("veteran_id"))
    values: dict[str, Any] = {}
    if "label" in args:
        if args["label"] not in LABELS:
            raise ToolError(f"label : valeur attendue parmi {', '.join(LABELS)}")
        values["label"] = args["label"]
    if "note" in args:
        values["note"] = common.text(args["note"], "note", NOTE)
    existing = conn.execute("SELECT * FROM prep_run_veterans WHERE run_id = ? AND trained_chara_id = ?",
                            (run["id"], veteran)).fetchone()
    if existing is None:
        _check_count(conn, "prep_run_veterans", "run_id", run["id"], ATTACHED_MAX,
                     f"{ATTACHED_MAX} vétérans rattachés au plus par run (détacher ceux qui sont écartés)")
        _insert(conn, "prep_run_veterans", {"account_id": account_id, "run_id": run["id"],
                                            "trained_chara_id": veteran, **values})
    else:
        if args.get("base_revision") is None:
            raise Conflict(f"Vétéran {veteran} déjà rattaché à cette run : fournir base_revision (révision "
                            f"{existing['revision']}) pour modifier l'étiquette ou la note")
        check_revision(existing, args["base_revision"], f"rattachement du vétéran {veteran}")
        _update(conn, "prep_run_veterans", existing["id"], values)
    return run["id"], veteran, run["preparation_id"]


def detach_veteran(conn: sqlite3.Connection, account_id: int, args: dict[str, Any]) -> tuple[int, int, int]:
    _known(args, ("run_id", "veteran_id", "base_revision"), "prep_detach_veteran")
    run = run_row(conn, account_id, args.get("run_id"))
    veteran = common.integer(args.get("veteran_id"), "veteran_id")
    existing = conn.execute("SELECT * FROM prep_run_veterans WHERE run_id = ? AND trained_chara_id = ?",
                            (run["id"], veteran)).fetchone()
    if existing is None:
        raise ToolError(f"Vétéran {veteran} pas rattaché à cette run")
    check_revision(existing, args.get("base_revision"), f"rattachement du vétéran {veteran}", required=False)
    conn.execute("DELETE FROM prep_run_veterans WHERE id = ?", (existing["id"],))
    return run["id"], veteran, run["preparation_id"]


# --- Lecture -----------------------------------------------------------------------------------------------

class Reader:
    """Construit les nœuds renvoyés (noms du référentiel, données du roster), pour un compte."""

    def __init__(self, conn: sqlite3.Connection, account_id: int) -> None:
        self.conn = conn
        self.account_id = account_id
        self.names = common.Names(conn)
        self._categories: dict[int, str | None] = {}

    def veteran(self, trained_id: int) -> dict[str, Any] | None:
        row = common.veteran_row(self.conn, self.account_id, trained_id)
        return common.veteran_summary(row, self.names) if row is not None else None

    def attachment(self, row: sqlite3.Row) -> dict[str, Any]:
        return {"run_id": row["run_id"], "veteran_id": row["trained_chara_id"], "label": row["label"],
                "label_text": LABELS[row["label"]], "note": row["note"], "revision": row["revision"],
                "created_at": row["created_at"], "updated_at": row["updated_at"],
                "veteran": self.veteran(row["trained_chara_id"])}

    def attachments(self, run_id: int, limit: int | None = None) -> tuple[list[dict[str, Any]], int]:
        total = self.conn.execute("SELECT COUNT(*) FROM prep_run_veterans WHERE run_id = ? AND account_id = ?",
                                  (run_id, self.account_id)).fetchone()[0]
        rows = self.conn.execute(
            "SELECT * FROM prep_run_veterans WHERE run_id = ? AND account_id = ? ORDER BY created_at, id LIMIT ?",
            (run_id, self.account_id, -1 if limit is None else limit))
        return [self.attachment(r) for r in rows], total

    def _owned_support(self, card_id: int) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT level, limit_break_count FROM roster_supports WHERE account_id = ? "
                                "AND support_card_id = ?", (self.account_id, card_id)).fetchone()
        return dict(row) if row is not None else None

    def distance_category(self, prep_id: int) -> str | None:
        """Catégorie de distance de la cible de la préparation (comme le bloc team), gardée pour l'appel."""
        if prep_id not in self._categories:
            prep = prep_row(self.conn, self.account_id, prep_id)
            self._categories[prep_id] = prep_team.team_target(self.target(prep))["distance_category"]
        return self._categories[prep_id]

    def deck_check(self, row: sqlite3.Row, card_id: int | None, prep_id: int, preview: bool,
                   with_events: bool = True) -> dict[str, Any]:
        """Contrôles du deck ; preview (lecture de la préparation) : faits notice seulement."""
        stored = {"scenario_id": row["scenario_id"], "deck": json.loads(row["deck_json"]),
                  "keep_rule": json.loads(row["keep_rule_json"]), "parents": json.loads(row["parents_json"]) or {}}
        block = deck_check.DeckChecker(self.conn, self.account_id, self.names).check(
            stored, card_id, self.distance_category(prep_id), with_events)
        return deck_check.shorten(block, row["id"]) if preview else block

    def run(self, row: sqlite3.Row, candidate_card: int, prep_id: int, preview: bool = False) -> dict[str, Any]:
        """Run complète ; preview : ATTACHED_PREVIEW premiers rattachements seulement (lecture de la préparation)."""
        card_id = candidate_card if row["kind"] == "build" else row["card_id"]
        deck = []
        for item in json.loads(row["deck_json"]):
            info = self.names.support(item["support_card_id"]) or {}
            deck.append({**item, "name": info.get("name"), "title": info.get("title"),
                         "type_label": info.get("type_label"), "owned": self._owned_support(item["support_card_id"])})
        purchases = sorted(json.loads(row["purchases_json"]), key=lambda p: p["rank"])
        for purchase in purchases:
            purchase["skills"] = [{"skill_id": s["skill_id"], "name": self.names.skill(s["skill_id"]),
                                   "note": s["note"]} for s in purchase["skills"]]
        keep_rule = [rules.decorate(c, self.names) for c in json.loads(row["keep_rule_json"])]
        parents = json.loads(row["parents_json"]) or {}
        owned = parents.get("owned")
        if owned:
            owned = {**owned, "veteran": self.veteran(owned["veteran_id"])}
        scenario = self.names.scenario(row["scenario_id"])
        out = {
            "id": row["id"], "candidate_id": row["candidate_id"], "preparation_id": prep_id,
            "kind": row["kind"], "label": row["label"], "card_id": card_id, "uma": self.names.uma(card_id),
            "scenario_id": row["scenario_id"], "scenario": {"name": scenario["name"]} if scenario else None,
            "deck": deck, "deck_check": self.deck_check(row, card_id, prep_id, preview),
            "stat_targets": json.loads(row["stat_targets_json"]),
            "keep_rule": keep_rule, "purchases": purchases,
            "parents": {"owned": owned, "borrowed": self.borrowed_parent(parents.get("borrowed")),
                        "affinity": self.parents_affinity(card_id, parents)},
            "reasons": row["reasons"], "position": row["position"], "revision": row["revision"],
            "created_at": row["created_at"], "updated_at": row["updated_at"], "detail": True,
            **self._veterans_block(row["id"], preview),
        }
        if not preview:
            out["unique_chain"] = self.unique_chain(row, card_id)
            self.skill_facts(out)
            if len(json.dumps(out, ensure_ascii=False, default=str)) > RUN_BUDGET:
                out["deck_check"] = self.deck_check(row, card_id, prep_id, preview, with_events=False)
        return out

    def event_hints(self, run: dict[str, Any], budget: int) -> dict[str, Any]:
        """Skills de la règle et des achats qu'un événement d'une carte du deck peut donner en indice, avec la
        provenance (GameTora) ; skills vaut None si le relevé n'a jamais abouti. budget (caractères) : au-delà, la
        liste est coupée et trimmed le dit."""
        meta = ref_queries.event_skills_meta(self.conn)
        if meta["state"] != "fetched":
            return {**meta, "skills": None, "skills_total": None, "trimmed": None}
        ids = dict.fromkeys(s["skill_id"] for block in (*run["keep_rule"], *run["purchases"])
                            for s in block.get("skills") or [])
        found = ref_queries.deck_event_skills(self.conn, [d["support_card_id"] for d in run["deck"]], list(ids))
        shown = []
        for skill_id, cards in found.items():
            item = {"skill_id": skill_id, "cards": cards}
            budget -= len(json.dumps(item)) + 2
            if budget < 0:
                break
            shown.append(item)
        trimmed = None if len(shown) == len(found) else (
            f"{len(shown)} skill(s) sur {len(found)}, réponse trop grosse : event_from de get (kind skill)")
        return {**meta, "skills": shown, "skills_total": len(found), "trimmed": trimmed}

    def unique_chain(self, row: sqlite3.Row, card_id: int | None, brief: bool = False) -> dict[str, Any] | None:
        """Skills exigés par la condition de l'unique face aux skills prévus (paddock.prep.unique_chain) ;
        None pour une run parent, qui ne court pas en CM."""
        if row["kind"] != "build":
            return None
        return unique_chain.build(self.conn, self.names, card_id, json.loads(row["keep_rule_json"]),
                                  json.loads(row["purchases_json"]), json.loads(row["stat_targets_json"]), brief)

    def skill_facts(self, run: dict[str, Any]) -> None:
        """Complète sur place chaque skill de la règle puis des achats : coût de base, condition brute, drapeaux ;
        ajoute event_hints, borné avant les conditions.
        Budget : SKILL_FACTS_BUDGET caractères, moins si le reste de la run (vétérans, textes) approche RUN_BUDGET ;
        au-delà, conditions et flags valent None et skills_trimmed le dit."""
        skills = [s for block in (*run["keep_rule"], *run["purchases"]) for s in block.get("skills") or []]
        for skill in skills:
            skill.update(need_skill_point=self.names.skill_cost(skill["skill_id"]), **common.NO_SKILL_CONDITION)
        run["skills_trimmed"] = None
        rest = len(json.dumps(run, ensure_ascii=False, default=str))
        run["event_hints"] = self.event_hints(run, min(EVENT_HINTS_BUDGET, max(0, RUN_BUDGET - rest)))
        rest += len(json.dumps(run["event_hints"], ensure_ascii=False))
        left, trimmed = min(SKILL_FACTS_BUDGET, max(0, RUN_BUDGET - rest)), 0
        for skill in skills:
            facts = self.names.skill_condition(skill["skill_id"])
            size = len(json.dumps(facts, ensure_ascii=False))
            if size > left:
                facts, left, trimmed = common.NO_SKILL_CONDITION, 0, trimmed + 1
            left = max(0, left - size)
            skill.update(facts)
        if trimmed:
            run["skills_trimmed"] = (f"Condition non reprise pour {trimmed} skill(s), réponse trop grosse : la lire "
                                     "par get (kind skill)")

    def borrowed_parent(self, lent: dict[str, Any] | None) -> dict[str, Any] | None:
        """Parent emprunté de la run et ses remplaçants, chacun complété par uma (nom de la carte) et lender."""
        if not lent:
            return lent
        out = self._lender(lent)
        if lent.get("alternates"):
            out["alternates"] = [self._lender(item) for item in lent["alternates"]]
        return out

    def _lender(self, lent: dict[str, Any]) -> dict[str, Any]:
        """lender : nom du prêteur et score du parent partagé tirés du relevé gardé de uma.moe pour ce compte
        (paddock.umamoe.lender.identity), sans appel réseau ; None sans relevé."""
        from paddock.umamoe import lender
        number = common.lender_number(lent.get("lender_id"))
        record = lender.read_cached(self.conn, self.account_id, str(number)) if number else None
        return {**lent, "uma": self.names.uma(lent.get("card_id")),
                "lender": lender.identity(record, lent.get("card_id"))}

    def parents_affinity(self, card_id: int | None, parents: dict[str, Any]) -> dict[str, Any] | None:
        """Affinité du trio de la run (paddock.calc.borrowed.trio), sans appel réseau ; None sans aucun parent. Parent
        emprunté : celui du prêteur réellement utilisé, sinon du principal (lender dit lequel)."""
        owned, lent = parents.get("owned"), parents.get("borrowed")
        if not owned and not lent:
            return None
        from paddock.calc import borrowed
        used = common.used_lender(lent or {})
        lender = {"lender": {k: used[k] for k in ("lender_id", "name", "role", "label")}} if lent else {}
        missing = []
        if not owned:
            missing.append("parent possédé non renseigné")
        if not used["lender_id"]:
            missing.append("identifiant du prêteur du parent emprunté non renseigné")
        elif common.lender_number(used["lender_id"]) is None:
            missing.append(f"identifiant de prêteur impossible, à corriger : {used['label']}")
        if card_id is None:
            missing.append("uma de la run inconnue")
        if missing:
            return {**borrowed.unavailable(missing), **lender}
        spec = {"lender_id": used["lender_id"], "card_id": used["card_id"]}
        block = borrowed.trio(self.conn, self.account_id, card_id, owned["veteran_id"], spec, used["label"])
        return {**block, **lender}

    def _veterans_block(self, run_id: int, preview: bool) -> dict[str, Any]:
        veterans, total = self.attachments(run_id, ATTACHED_PREVIEW if preview else None)
        more = None
        if len(veterans) < total:
            more = (f"{len(veterans)} sur {total} : liste entière par get (kind preparation, id run:{run_id}) ; "
                    f"comparaison paginée par run_compare (run_id {run_id})")
        return {"veterans": veterans, "veterans_total": total, "veterans_more": more}

    def run_summary(self, row: sqlite3.Row, candidate_card: int, prep_id: int) -> dict[str, Any]:
        """Run réduite (budget de taille de get dépassé) : à lire par get run:<id>."""
        card_id = candidate_card if row["kind"] == "build" else row["card_id"]
        total = self.conn.execute("SELECT COUNT(*) FROM prep_run_veterans WHERE run_id = ? AND account_id = ?",
                                  (row["id"], self.account_id)).fetchone()[0]
        return {"id": row["id"], "candidate_id": row["candidate_id"], "preparation_id": prep_id,
                "kind": row["kind"], "label": row["label"], "card_id": card_id, "uma": self.names.uma(card_id),
                "position": row["position"], "revision": row["revision"], "updated_at": row["updated_at"],
                "detail": False, "veterans_total": total}

    def candidate(self, row: sqlite3.Row, budget: list[int] | None = None) -> dict[str, Any]:
        """Candidate et ses runs ; budget : octets restants (liste mutable), runs réduites une fois épuisé."""
        owned = self.conn.execute("SELECT 1 FROM roster_umas WHERE account_id = ? AND card_id = ?",
                                  (self.account_id, row["card_id"])).fetchone() is not None
        runs = []
        for r in self.conn.execute("SELECT * FROM prep_runs WHERE candidate_id = ? AND account_id = ? "
                                   "ORDER BY position, id", (row["id"], self.account_id)).fetchall():
            if budget is None:
                runs.append(self.run(r, row["card_id"], row["preparation_id"]))
                continue
            full = self.run(r, row["card_id"], row["preparation_id"], preview=True) if budget[0] > 0 else None
            size = len(json.dumps(full, ensure_ascii=False)) if full is not None else 0
            if full is not None and size <= budget[0]:
                budget[0] -= size
                runs.append(full)
            else:
                budget[0] = 0
                runs.append(self.run_summary(r, row["card_id"], row["preparation_id"]))
        return {"id": row["id"], "preparation_id": row["preparation_id"], "card_id": row["card_id"],
                "uma": self.names.uma(row["card_id"]), "owned": owned, "role": row["role"], "style": row["style"],
                "position": row["position"], "revision": row["revision"], "created_at": row["created_at"],
                "updated_at": row["updated_at"], "runs": runs}

    def cm(self, cm_id: int | None) -> dict[str, Any] | None:
        if cm_id is None:
            return None
        row = self.conn.execute("SELECT id, name, start_at, end_at FROM ref_cms WHERE id = ? AND retired_at IS NULL",
                                (cm_id,)).fetchone()
        if row is None:
            return {"id": cm_id, "found": False}
        course = (ref_queries.cm(self.conn, cm_id) or {}).get("course") or {}
        return {**dict(row), "date_status": "confirmed", "date_source": "master.mdb", "found": True,
                **{k: course.get(k) for k in ("track_name", "distance", "surface", "turn_label")}}

    def target(self, row: sqlite3.Row) -> dict[str, Any]:
        stored = json.loads(row["target_json"])
        return {"cm_id": row["cm_id"], "cm": self.cm(row["cm_id"]),
                "description": {k: stored.get(k) for k in TARGET_KEYS}}

    def counts(self, prep_id: int) -> dict[str, int]:
        row = self.conn.execute("""
            SELECT (SELECT COUNT(*) FROM prep_candidates WHERE preparation_id = :p) AS candidates,
                   (SELECT COUNT(*) FROM prep_runs r JOIN prep_candidates c ON c.id = r.candidate_id
                     WHERE c.preparation_id = :p) AS runs,
                   (SELECT COUNT(*) FROM prep_run_veterans v JOIN prep_runs r ON r.id = v.run_id
                     JOIN prep_candidates c ON c.id = r.candidate_id WHERE c.preparation_id = :p) AS veterans""",
                                {"p": prep_id}).fetchone()
        return dict(row)

    def freshness(self) -> dict[str, Any]:
        reference = ref_queries.last_import(self.conn) or {"imported_at": None, "source": "master.mdb",
                                                            "note": "référentiel jamais importé"}
        return {"reference": reference,
                "veterans": roster_queries.freshness(self.conn, self.account_id, "veterans")}

    def preparation(self, row: sqlite3.Row) -> dict[str, Any]:
        target = self.target(row)
        team = prep_team.team(self.conn, self.account_id, self.names, row["id"], target)
        budget = [GET_BUDGET]
        candidates = [self.candidate(c, budget) for c in self.conn.execute(
            "SELECT * FROM prep_candidates WHERE preparation_id = ? AND account_id = ? ORDER BY position, id",
            (row["id"], self.account_id)).fetchall()]
        trimmed = None
        if any(not r["detail"] for c in candidates for r in c["runs"]):
            trimmed = ("Préparation trop grosse pour une réponse : les dernières runs sont réduites (detail false) ; "
                       "lire chacune par get (kind preparation, id run:<id>)")
        return {"id": row["id"], "title": row["title"], "state": row["state"], "state_label": STATES[row["state"]],
                "notes": row["notes"], "revision": row["revision"], "created_at": row["created_at"],
                "updated_at": row["updated_at"], "target": target, "team": team, "counts": self.counts(row["id"]),
                "candidates": candidates, "trimmed": trimmed, "freshness": self.freshness(),
                "limits": {"candidates": CANDIDATES_MAX, "runs_per_candidate": RUNS_MAX,
                           "veterans_per_run": ATTACHED_MAX, "veterans_shown_per_run": ATTACHED_PREVIEW}}

    def summary(self, row: sqlite3.Row) -> dict[str, Any]:
        stored = json.loads(row["target_json"])
        cm = self.cm(row["cm_id"]) or {}
        course: dict[str, Any] = {}
        if cm.get("found"):
            course = (ref_queries.cm(self.conn, row["cm_id"]) or {}).get("course") or {}
        counts = self.counts(row["id"])
        date_status = stored.get("date_status") or ("confirmed" if cm.get("found") else None)
        return {
            "id": row["id"], "title": row["title"], "state": row["state"], "state_label": STATES[row["state"]],
            "target": {"cm_id": row["cm_id"], "cm_name": cm.get("name"), "racecourse": stored.get("racecourse"),
                       "surface": stored.get("surface") or course.get("surface"),
                       "distance": stored.get("distance") or course.get("distance"),
                       "start_at": stored.get("start_at") or cm.get("start_at"),
                       "end_at": stored.get("end_at") or cm.get("end_at"), "date_status": date_status},
            "candidates": counts["candidates"], "runs": counts["runs"], "revision": row["revision"],
            "created_at": row["created_at"], "updated_at": row["updated_at"],
        }

    def node(self, node: str, ident: int) -> dict[str, Any]:
        if node == "preparation":
            return self.preparation(prep_row(self.conn, self.account_id, ident))
        if node == "candidate":
            return self.candidate(candidate_row(self.conn, self.account_id, ident), [GET_BUDGET])
        row = run_row(self.conn, self.account_id, ident)
        return self.run(row, row["candidate_card_id"], row["preparation_id"])

    def attachment_of(self, run_id: int, veteran_id: int) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM prep_run_veterans WHERE run_id = ? AND trained_chara_id = ? "
                                "AND account_id = ?", (run_id, veteran_id, self.account_id)).fetchone()
        return self.attachment(row)


# Tris : clé -> expression écrite ici. Date du CM : celle de la cible libre, sinon celle du CM du référentiel.
PREP_SORTS = {
    "updated_at": "updated_at", "title": "title COLLATE NOCASE",
    "cm_date": "COALESCE(json_extract(target_json, '$.start_at'), "
               "(SELECT c.start_at FROM ref_cms c WHERE c.id = cm_id))",
}


def list_preparations(conn: sqlite3.Connection, account_id: int, filters: dict[str, Any], offset: int,
                      limit: int, sort: SortChoice | None = None) -> dict[str, Any]:
    where, args = ["account_id = ?"], [account_id]
    unknown = sorted(set(filters) - {"state"})
    if unknown:
        raise ToolError(f"Filtres inconnus : {', '.join(unknown)} (attendu : state)")
    state = filters.get("state")
    if state not in (None, ""):
        if state not in STATES:
            raise ToolError(f"Filtre state : valeur attendue parmi {', '.join(STATES)}")
        where.append("state = ?")
        args.append(state)
    clause = " AND ".join(where)
    total = conn.execute(f"SELECT COUNT(*) FROM prep_preparations WHERE {clause}", args).fetchone()[0]
    order = sql_order(sort, PREP_SORTS, "id", default="updated_at DESC, id DESC")
    rows = conn.execute(f"SELECT * FROM prep_preparations WHERE {clause} ORDER BY {order} "
                        "LIMIT ? OFFSET ?", [*args, limit, offset]).fetchall()
    reader = Reader(conn, account_id)
    return {"items": [reader.summary(r) for r in rows], "total": total, "offset": offset, "limit": limit}


def search_preparations(conn: sqlite3.Connection, account_id: int, query: str, limit: int) -> list[dict[str, Any]]:
    text = query.strip()
    if not text:
        return []
    pattern = "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = conn.execute("SELECT * FROM prep_preparations WHERE account_id = ? AND (title LIKE ? ESCAPE '\\' "
                        "OR notes LIKE ? ESCAPE '\\') ORDER BY updated_at DESC, id DESC LIMIT ?",
                        (account_id, pattern, pattern, limit)).fetchall()
    reader = Reader(conn, account_id)
    out = []
    for row in rows:
        target = reader.summary(row)["target"]
        where = target["cm_name"] or " ".join(str(v) for v in (target["surface"], target["distance"]) if v)
        out.append({"kind": "preparation", "id": row["id"], "label": row["title"],
                    "snippet": f"{STATES[row['state']]}{' ; ' + where if where else ''}"})
    return out
