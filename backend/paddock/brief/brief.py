"""cm_brief : le dossier d'une cible en un appel (cadrage, sections 2 et 6).

Rassemble des faits datés : la cible (CM du référentiel ou cible libre), les umas possédées avec leurs aptitudes de
base et la condition de leur unique, les cartes support possédées avec la part de leurs indices compatible avec la
cible, les vétérans en jeu qui ont les aptitudes de la cible avec leur lignée, les notes de connaissance liées.
Aucun score, aucun tri par qualité : les listes sont triées par identifiant, les notes selon l'hygiène.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any

from paddock.core.toolkit import ToolError
from paddock.knowledge import hygiene
from paddock.knowledge import model as knowledge
from paddock.prep import common, unique_chain
from paddock.ref import conditions
from paddock.ref import queries as ref_queries
from paddock.roster import queries as roster_queries

SECTIONS = ("target", "umas", "supports", "veterans", "knowledge", "affinities", "unique_chains")
# Rubrique -> (taille de page par défaut, maximum). Intégration C2 : sur un roster réel (43 umas, 218 cartes, 66
# vétérans), les anciens défauts donnaient environ 79 400 octets, au ras du plafond du connecteur (RESULT_MAX,
# 80 000 caractères). Un élément pèse environ 1,3 ko (uma), 0,4 ko (carte), 2,1 ko (vétéran et sa lignée).
PAGES = {"umas": (10, 30), "supports": (20, 60), "veterans": (6, 15), "knowledge": (10, 30), "affinities": (10, 30),
         "unique_chains": (10, 30)}
# Budget de la réponse entière, en octets UTF-8 (au moins autant que de caractères) : au-delà, les rubriques les plus
# lourdes sont raccourcies (size_trimmed) et next_offset reprend au premier élément retiré. Sûr par construction,
# quelles que soient les pages demandées.
BUDGET_BYTES = 60_000
# Objets cherchés par la rubrique knowledge, renvoyés au plus (le compte complet est donné).
OBJECTS_SHOWN = 30
NOTE_CHARS = 400
ANCESTORS = (10, 11, 12, 20, 21, 22)
NOTICE = ("Des faits seulement : aucune note, aucun classement. Les listes sont triées par identifiant, les notes de "
          "connaissance selon l'hygiène (état, statut, échéance, âge). Chaque rubrique se lit seule (sections) et "
          "page par page (page.<rubrique>, next_offset).")
TRIMMED_NOTICE = (" Réponse raccourcie pour rester sous la taille maximale : rubrique(s) marquée(s) size_trimmed, à "
                  "poursuivre avec next_offset.")
MISSING = {
    "reference_empty": "Référentiel vide : importer master.mdb (noms, aptitudes de base, conditions, indices)",
    "cm_unknown": "CM absent du référentiel",
    "track_unknown": "Piste de la cible inconnue (CM absent ou courses différentes selon les manches)",
    "roster_umas_empty": "Aucune uma dans le roster du compte",
    "roster_supports_empty": "Aucune carte support dans le roster du compte",
    "roster_veterans_empty": "Aucun vétéran dans le roster du compte",
}


@dataclass
class Target:
    source: str
    surface: str | None
    distance: int | None
    category: str | None
    category_source: str | None
    style: str | None
    cm: dict[str, Any] | None = None
    course: dict[str, Any] | None = None
    races: list[dict[str, Any]] | None = None
    track_id: int | None = None


def _page(args: dict[str, Any], section: str) -> tuple[int, int]:
    default, maximum = PAGES[section]
    page = (args.get("page") or {}).get(section) or {}
    if not isinstance(page, dict):
        raise ToolError(f"page.{section} : objet {{offset, limit}} attendu")
    offset = common.integer(page.get("offset", 0), f"page.{section}.offset", 0)
    limit = common.integer(page.get("limit", default), f"page.{section}.limit", 1)
    return offset, min(limit, maximum)


def _paged(items: list[Any], total: int, offset: int, limit: int, **extra: Any) -> dict[str, Any]:
    return {**extra, "items": items, "total": total, "offset": offset, "limit": limit,
            "next_offset": offset + limit if offset + limit < total else None}


# --- Cible ---------------------------------------------------------------------------------------------------

def _style(args: dict[str, Any]) -> str | None:
    raw = args.get("style")
    if raw is None and isinstance(args.get("target"), dict):
        raw = args["target"].get("style")
    return None if raw in (None, "") else common.canonical(raw, common.STYLES, "style")


def _category(distance: int | None, explicit: Any) -> tuple[str | None, str | None]:
    if explicit not in (None, ""):
        return common.canonical(explicit, common.DISTANCE_CATEGORIES, "distance_category"), "fournie"
    if distance is None:
        return None, None
    return common.distance_category(distance), common.distance_category_source(distance)


def resolve_target(conn: sqlite3.Connection, args: dict[str, Any], ref_loaded: bool) -> Target:
    has_cm = args.get("cm_id") is not None
    has_free = args.get("target") is not None
    if has_cm == has_free:
        raise ToolError("Indiquer cm_id ou target (surface et distance), l'un ou l'autre")
    style = _style(args)
    if has_free:
        free = args["target"]
        if not isinstance(free, dict):
            raise ToolError("target : objet {surface, distance, distance_category, style} attendu")
        extra = sorted(set(free) - {"surface", "distance", "distance_category", "style"})
        if extra:
            raise ToolError(f"target : champs inconnus {', '.join(extra)}")
        surface = common.canonical(free.get("surface"), common.SURFACES, "target.surface")
        if free.get("distance") is None:
            raise ToolError("target.distance : distance en mètres obligatoire")
        distance = common.integer(free.get("distance"), "target.distance", 1000, 4000)
        category, source = _category(distance, free.get("distance_category"))
        return Target("free", surface, distance, category, source, style)
    cm_id = common.integer(args["cm_id"], "cm_id", 1)
    data = ref_queries.cm(conn, cm_id) if ref_loaded else None
    if data is None:
        if ref_loaded:
            raise ToolError(f"CM {cm_id} inconnu dans le référentiel")
        return Target("cm", None, None, None, None, style, cm={"id": cm_id, "found": False})
    course = data.get("course")
    cm = {"id": cm_id, "name": data["name"], "start_at": data["start_at"], "end_at": data["end_at"],
          "date_status": "confirmed", "date_source": "master.mdb", "found": True,
          "rounds": data["rounds"]}
    races = [{"round_id": r["round_id"], "race_instance_id": r["race_instance_id"], "race_name": r.get("race_name"),
              "season": r["season"], "weather": r["weather"], "ground_condition": r["ground_condition"]}
             for r in data["races"]]
    if not course:
        return Target("cm", None, None, None, None, style, cm=cm, races=races)
    course_out = {"course_id": course["id"], "track_id": course["track_id"], "track_name": course["track_name"],
                  "distance": course["distance"], "surface": course["surface"], "turn": course["turn"],
                  "turn_label": course["turn_label"], "inout": course["inout"]}
    category, source = _category(course["distance"], None)
    return Target("cm", course["surface"], course["distance"], category, source, style, cm=cm, course=course_out,
                  races=races, track_id=course["track_id"])


def _codes(target: Target) -> dict[str, int]:
    codes = {}
    if target.surface:
        codes[conditions.GROUND_VAR] = common.SURFACE_CODES[target.surface]
    if target.category:
        codes[conditions.DISTANCE_VAR] = common.DISTANCE_CODES[target.category]
    if target.style:
        codes[conditions.STYLE_VAR] = common.STYLE_CODES[target.style]
    return codes


def target_section(target: Target) -> dict[str, Any]:
    return {
        "source": target.source, "cm": target.cm, "races": target.races, "course": target.course,
        "surface": target.surface, "distance": target.distance, "distance_category": target.category,
        "distance_category_source": target.category_source, "style": target.style, "codes": _codes(target),
        "notice": ref_queries.RACE_CONDITION_CODES,
    }


# --- Umas possédées ------------------------------------------------------------------------------------------

def _uma_item(conn: sqlite3.Connection, row: sqlite3.Row, target: Target, names: common.Names) -> dict[str, Any]:
    card = conn.execute("SELECT * FROM ref_uma_cards WHERE id = ? AND retired_at IS NULL",
                        (row["card_id"],)).fetchone()
    item: dict[str, Any] = {"card_id": row["card_id"], "name": None, "title": None, "rarity": row["rarity"],
                            "talent_level": row["talent_level"], "in_reference": card is not None,
                            "aptitudes": None, "unique_skill": None, "skills": []}
    if card is None:
        return item
    item.update(name=card["name"], title=card["title"])

    def grade(key: str) -> str | None:
        return common.letter(card[common.CARD_APT_COLUMNS[key]])

    item["aptitudes"] = {
        "surface": {k: grade(k) for k in ([target.surface] if target.surface else common.SURFACES)},
        "distance": {k: grade(k) for k in ([target.category] if target.category else common.DISTANCE_CATEGORIES)},
        "styles": {k: grade(k) for k in common.STYLES},
    }
    if card["unique_skill_id"]:
        blocks = ref_queries.skill_blocks(conn, card["unique_skill_id"])
        flags = conditions.profile(blocks)
        flags.pop("rule", None)
        item["unique_skill"] = {"id": card["unique_skill_id"], "name": names.skill(card["unique_skill_id"]),
                                "conditions": [{"precondition": p or None, "condition": c} for p, c in blocks],
                                "flags": flags}
    item["skills"] = [{"skill_id": r["skill_id"], "name": r["name"], "need_rank": r["need_rank"]}
                      for r in conn.execute("""SELECT s.skill_id, k.name, s.need_rank FROM ref_uma_card_skills s
                                               LEFT JOIN ref_skills k ON k.id = s.skill_id
                                               WHERE s.card_id = ? AND s.retired_at IS NULL
                                               ORDER BY s.need_rank, s.skill_id""", (row["card_id"],))]
    return item


def umas_section(conn: sqlite3.Connection, account_id: int, target: Target, names: common.Names,
                 page: tuple[int, int]) -> dict[str, Any]:
    offset, limit = page
    total = conn.execute("SELECT COUNT(*) FROM roster_umas WHERE account_id = ?", (account_id,)).fetchone()[0]
    rows = conn.execute("SELECT * FROM roster_umas WHERE account_id = ? ORDER BY card_id LIMIT ? OFFSET ?",
                        (account_id, limit, offset)).fetchall()
    return _paged([_uma_item(conn, r, target, names) for r in rows], total, offset, limit)


# --- Cartes support possédées --------------------------------------------------------------------------------

def supports_section(conn: sqlite3.Connection, account_id: int, target: Target, names: common.Names,
                     page: tuple[int, int]) -> dict[str, Any]:
    offset, limit = page
    codes = _codes(target)
    total = conn.execute("SELECT COUNT(*) FROM roster_supports WHERE account_id = ?", (account_id,)).fetchone()[0]
    rows = conn.execute("SELECT * FROM roster_supports WHERE account_id = ? ORDER BY support_card_id "
                        "LIMIT ? OFFSET ?", (account_id, limit, offset)).fetchall()
    items = []
    meta = ref_queries.event_skills_meta(conn)
    aims = {"style": codes.get(conditions.STYLE_VAR), "distance": codes.get(conditions.DISTANCE_VAR),
            "surface": codes.get(conditions.GROUND_VAR)}
    for row in rows:
        info = names.support(row["support_card_id"])
        hints = events = None
        if info is not None:
            if meta["state"] == "fetched":
                found = ref_queries.support_card_event_skills(conn, row["support_card_id"], **aims)
                events = {"total": found["total"], "compatible": found["compatible"]}
            found = ref_queries.support_card_hints(conn, row["support_card_id"], **aims)
            hints = {"total": found["total"], "compatible": found["compatible"],
                     "incompatible": [{"skill_id": h["skill_id"], "name": h["name"], "conflicts": h["conflicts"]}
                                      for h in found["hints"] if not h["compatible"]]}
        items.append({"support_card_id": row["support_card_id"], "name": (info or {}).get("name"),
                      "title": (info or {}).get("title"), "type_label": (info or {}).get("type_label"),
                      "rarity": (info or {}).get("rarity"), "level": row["level"],
                      "limit_break_count": row["limit_break_count"], "hints": hints,
                      "event_skills": events})
    return _paged(items, total, offset, limit, constraints=codes, event_skills=meta,
                  rule="compatible : une branche de la condition n'est contredite ni par le style, ni par la "
                       "distance, ni par la surface de la cible ; les autres variables ne comptent pas. Fait "
                       "mécanique, pas un jugement. event_skills : skills que les événements de la carte peuvent "
                       "donner en indice (GameTora, guide) ; null si non renseigné.")


# --- Vétérans ------------------------------------------------------------------------------------------------

def _sparks(factor_ids: list[int], names: common.Names) -> dict[str, list[Any]]:
    out: dict[str, list[Any]] = {"blue": [], "pink": [], "unclassified": []}
    for factor_id in factor_ids:
        info = names.factor(factor_id)
        if info is None:
            out["unclassified"].append(factor_id)
            continue
        entry = {"factor_id": factor_id, "name": info["name"], "stars": info["rarity"]}
        if info["factor_type"] == common.BLUE_FACTOR_TYPE:
            out["blue"].append(entry)
        elif info["factor_type"] == common.PINK_FACTOR_TYPE:
            out["pink"].append(entry)
    return out


def veterans_section(conn: sqlite3.Connection, account_id: int, target: Target, names: common.Names,
                     minimum: int, page: tuple[int, int]) -> dict[str, Any]:
    offset, limit = page
    where, params = ["v.account_id = ?", "v.left_at IS NULL"], [account_id]
    keys: list[str] = []
    applied = bool(target.surface and target.category)
    if applied:
        keys = [target.surface, target.category]
        if target.style:
            keys.append(target.style)
        for key in keys:
            where.append(f"v.{common.VETERAN_APT_COLUMNS[key]} >= ?")
            params.append(minimum)
    shown = (keys if target.style else keys + list(common.STYLES)) if applied else list(common.VETERAN_APT_COLUMNS)
    clause = " AND ".join(where)
    total = conn.execute(f"SELECT COUNT(*) FROM roster_veterans v WHERE {clause}", params).fetchone()[0]
    rows = conn.execute(f"""SELECT v.*, n.keep_parent, n.candidate, n.reserve, c.captured_at AS cap_captured_at,
                                   c.state AS cap_state, c.checked_at AS cap_checked_at, c.revision AS cap_revision
                            FROM roster_veterans v
                            LEFT JOIN roster_veteran_notes n ON n.account_id = v.account_id
                                 AND n.trained_chara_id = v.trained_chara_id
                            LEFT JOIN roster_veteran_captures c ON c.account_id = v.account_id
                                 AND c.trained_chara_id = v.trained_chara_id
                            WHERE {clause} ORDER BY v.trained_chara_id LIMIT ? OFFSET ?""",
                        [*params, limit, offset]).fetchall()
    items = []
    for row in rows:
        key = (account_id, row["trained_chara_id"])
        factors: dict[int, list[int]] = {}
        for f in conn.execute("SELECT position_id, factor_id FROM roster_veteran_factors WHERE account_id = ? "
                              "AND trained_chara_id = ? ORDER BY rowid", key):
            factors.setdefault(f["position_id"], []).append(f["factor_id"])
        ancestors = {a["position_id"]: a["card_id"] for a in conn.execute(
            "SELECT position_id, card_id FROM roster_veteran_ancestors WHERE account_id = ? AND trained_chara_id = ?",
            key)}
        uma = names.uma(row["card_id"]) or {}
        capture = common.is_capture(row)
        items.append({
            "id": row["trained_chara_id"], "card_id": row["card_id"], "name": uma.get("name"),
            "title": uma.get("title"), "rank_score": row["rank_score"], "created_at": row["created_at"],
            "provenance": "capture" if capture else "import", "capture": common.capture_mark(row),
            "scenario_id": (row["scenario_id"] or None) if capture else row["scenario_id"],
            "stats": {k: row[k] for k in common.STATS},
            "aptitudes": {k: common.letter(row[common.VETERAN_APT_COLUMNS[k]]) for k in shown},
            "tags": [t for t in ("keep_parent", "candidate", "reserve") if row[t]],
            # Saisie par capture : étincelles et lignée inconnues (None), jamais « aucune ».
            "sparks": None if capture else _sparks(factors.get(0, []), names),
            "lineage": None if capture else [
                        {"position_id": p, "role": roster_queries.ANCESTOR_ROLES[p], "card_id": ancestors[p],
                         "name": (names.uma(ancestors[p]) or {}).get("name"),
                         "sparks": _sparks(factors.get(p, []), names)}
                        for p in ANCESTORS if p in ancestors],
        })
    filt = {"surface": target.surface, "distance": target.category, "style": target.style,
            "min": common.LETTERS[minimum - 1], "applied": applied}
    return _paged(items, total, offset, limit, filter=filt)


# --- Connaissance --------------------------------------------------------------------------------------------

def knowledge_objects(conn: sqlite3.Connection, account_id: int, target: Target) -> list[tuple[str, str]]:
    objects: list[tuple[str, str]] = []
    if target.cm and target.cm.get("found"):
        objects.append(("cm", str(target.cm["id"])))
    if target.track_id is not None:
        objects.append(("track", str(target.track_id)))
    for row in conn.execute("""SELECT u.card_id, c.chara_id FROM roster_umas u
                               LEFT JOIN ref_uma_cards c ON c.id = u.card_id
                               WHERE u.account_id = ? ORDER BY u.card_id""", (account_id,)):
        for key in (row["card_id"], row["chara_id"]):
            if key is not None and ("uma", str(key)) not in objects:
                objects.append(("uma", str(key)))
    return objects


def knowledge_section(conn: sqlite3.Connection, account_id: int, target: Target,
                      page: tuple[int, int]) -> dict[str, Any]:
    offset, limit = page
    objects = knowledge_objects(conn, account_id, target)
    keys = json.dumps([f"{t}:{k}" for t, k in objects])
    rows = conn.execute(f"""
        SELECT n.* FROM knowledge_notes n
         WHERE {knowledge.visible_clause()} AND n.level IN ('fact', 'rule')
           AND (n.level = 'rule' OR n.id IN (
                SELECT l.note_id FROM knowledge_links l
                 WHERE l.object_type = 'general'
                    OR l.object_type || ':' || l.object_key IN (SELECT value FROM json_each(?))))""",
                        (account_id, keys)).fetchall()
    links = knowledge.links_of(conn, [r["id"] for r in rows])
    notes = hygiene.order_notes(conn, [knowledge.note_dict(r, links[r["id"]]) for r in rows])
    items = []
    for note in notes[offset:offset + limit]:
        body = note["body"]
        truncated = len(body) > NOTE_CHARS
        items.append({
            "id": note["id"], "level": note["level"], "title": note["title"],
            "text": body[:NOTE_CHARS].rstrip() + "…" if truncated else body, "truncated": truncated,
            "status": note["status"], "status_label": note["status_label"], "state": note["state"],
            "state_label": note["state_label"], "age_days": note["age_days"], "due": note["due"],
            "due_reasons": note["due_reasons"], "links": note["links"],
            "source": {"label": note["source_label"], "url": note["source_url"], "date": note["source_date"]},
        })
    return _paged(items, len(notes), offset, limit,
                  objects=[{"type": t, "key": k} for t, k in objects[:OBJECTS_SHOWN]],
                  objects_total=len(objects), objects_truncated=len(objects) > OBJECTS_SHOWN)


# --- Affinités des runs préparées pour ce CM ---------------------------------------------------------------------

AFFINITIES_RULE = ("Runs des préparations rattachées à ce CM qui ont au moins un parent renseigné : affinité du trio "
                   "(uma de la run, parent possédé, parent emprunté), source du parent emprunté et ce qui manque. "
                   "Parent emprunté : celui de chosen_lender_id s'il est renseigné, sinon du principal "
                   "(affinity.lender). Lignée du roster ou relevé uma.moe déjà gardé seulement : aucun appel réseau "
                   "ici.")


def _prepared_runs(conn: sqlite3.Connection, account_id: int, cm_id: int) -> list[sqlite3.Row]:
    """Runs du compte dans les préparations rattachées à ce CM : ordre préparation, candidate, run."""
    return conn.execute("""SELECT r.id AS run_id, r.kind, r.label, r.card_id AS run_card, r.parents_json,
                                  r.keep_rule_json, r.purchases_json, r.stat_targets_json,
                                  c.id AS candidate_id, c.card_id AS candidate_card, p.id AS preparation_id, p.title
                             FROM prep_runs r
                             JOIN prep_candidates c ON c.id = r.candidate_id AND c.account_id = r.account_id
                             JOIN prep_preparations p ON p.id = c.preparation_id AND p.account_id = r.account_id
                            WHERE r.account_id = ? AND p.cm_id = ?
                            ORDER BY p.id, c.position, c.id, r.position, r.id""", (account_id, cm_id)).fetchall()


def affinities_section(conn: sqlite3.Connection, account_id: int, target: Target,
                       page: tuple[int, int]) -> dict[str, Any]:
    from paddock.prep import model as prep_model

    offset, limit = page
    cm_id = (target.cm or {}).get("id")
    if cm_id is None:
        return _paged([], 0, offset, limit, rule=AFFINITIES_RULE,
                      note="Cible libre : seules les préparations rattachées à un CM (cm_id) sont reprises.")
    runs = []
    for row in _prepared_runs(conn, account_id, cm_id):
        parents = json.loads(row["parents_json"] or "{}") or {}
        if parents.get("owned") or parents.get("borrowed"):
            runs.append((row, parents))
    reader = prep_model.Reader(conn, account_id)
    items = []
    for row, parents in runs[offset:offset + limit]:
        card = row["candidate_card"] if row["kind"] == "build" else row["run_card"]
        lent = parents.get("borrowed") or None
        items.append({
            "preparation_id": row["preparation_id"], "preparation_title": row["title"],
            "candidate_id": row["candidate_id"], "run_id": row["run_id"], "kind": row["kind"], "label": row["label"],
            "card_id": card, "owned_veteran_id": (parents.get("owned") or {}).get("veteran_id"),
            "borrowed": {k: lent.get(k) for k in ("lender_id", "card_id", "chosen_lender_id")} if lent else None,
            "affinity": reader.parents_affinity(card, parents),
        })
    return _paged(items, len(runs), offset, limit, rule=AFFINITIES_RULE)


# --- Chaîne de l'unique des runs préparées pour ce CM ------------------------------------------------------------

UNIQUE_CHAINS_RULE = ("Runs build des préparations rattachées à ce CM dont l'unique compte des déclenchements. "
                      + unique_chain.RULE + " Condition de l'unique : get (kind preparation, id run:<run_id>).")


def unique_chains_section(conn: sqlite3.Connection, account_id: int, target: Target,
                          page: tuple[int, int]) -> dict[str, Any]:
    from paddock.prep import model as prep_model

    offset, limit = page
    cm_id = (target.cm or {}).get("id")
    if cm_id is None:
        return _paged([], 0, offset, limit, rule=UNIQUE_CHAINS_RULE, status=unique_chain.STATUS,
                      note="Cible libre : seules les préparations rattachées à un CM (cm_id) sont reprises.")
    reader = prep_model.Reader(conn, account_id)
    items = []
    for row in _prepared_runs(conn, account_id, cm_id):
        card = row["candidate_card"]      # runs build seulement : une run parent n'a pas de chaîne
        chain = reader.unique_chain(row, card, brief=True)
        if chain:
            items.append({"preparation_id": row["preparation_id"], "run_id": row["run_id"], "label": row["label"],
                          "card_id": card, "unique_chain": chain})
    return _paged(items[offset:offset + limit], len(items), offset, limit, rule=UNIQUE_CHAINS_RULE,
                  status=unique_chain.STATUS)


def _size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, default=str).encode())


def fit_budget(out: dict[str, Any], budget: int) -> bool:
    """Raccourcit les rubriques paginées jusqu'à tenir dans budget octets : retire le dernier élément de la rubrique
    la plus lourde, puis recommence. Chaque rubrique raccourcie : limit = éléments rendus, next_offset au premier
    élément retiré, size_trimmed. Renvoie True si quelque chose a été retiré."""
    total = _size(out)
    if total <= budget:
        return False
    weights = {k: [_size(item) for item in out[k]["items"]] for k in PAGES if k in out}   # séparateurs : marge
    trimmed = False
    while total > budget:
        heaviest = max((k for k in weights if weights[k]), key=lambda k: sum(weights[k]), default=None)
        if heaviest is None:
            break
        total -= weights[heaviest].pop()
        part = out[heaviest]
        part["items"].pop()
        part["limit"] = len(part["items"])
        part["next_offset"] = part["offset"] + len(part["items"])
        if not part.get("size_trimmed"):
            part["size_trimmed"] = True
            total += len(', "size_trimmed": true')
        trimmed = True
    return trimmed


# --- Assemblage ----------------------------------------------------------------------------------------------

def cm_brief(conn: sqlite3.Connection, account_id: int, args: dict[str, Any]) -> dict[str, Any]:
    extra = sorted(set(args) - {"cm_id", "target", "style", "min_aptitude", "sections", "page"})
    if extra:
        raise ToolError(f"Arguments inconnus : {', '.join(extra)}")
    sections = args.get("sections") or list(SECTIONS)
    if not isinstance(sections, list) or any(s not in SECTIONS for s in sections):
        raise ToolError(f"sections : liste attendue parmi {', '.join(SECTIONS)}")
    page = args.get("page") or {}
    if not isinstance(page, dict) or any(k not in PAGES for k in page):
        raise ToolError(f"page : rubriques paginées {', '.join(PAGES)}")
    minimum = common.letter_value(args.get("min_aptitude") or "A", "min_aptitude")
    ref_loaded = common.ref_loaded(conn)
    target = resolve_target(conn, args, ref_loaded)
    names = common.Names(conn)
    out: dict[str, Any] = {"request": {"cm_id": args.get("cm_id"), "target": args.get("target"),
                                       "style": target.style, "min_aptitude": common.LETTERS[minimum - 1],
                                       "sections": [s for s in SECTIONS if s in sections]}}
    if "target" in sections:
        out["target"] = target_section(target)
    if "umas" in sections:
        out["umas"] = umas_section(conn, account_id, target, names, _page(args, "umas"))
    if "supports" in sections:
        out["supports"] = supports_section(conn, account_id, target, names, _page(args, "supports"))
    if "veterans" in sections:
        out["veterans"] = veterans_section(conn, account_id, target, names, minimum, _page(args, "veterans"))
    if "knowledge" in sections:
        out["knowledge"] = knowledge_section(conn, account_id, target, _page(args, "knowledge"))
    if "affinities" in sections:
        out["affinities"] = affinities_section(conn, account_id, target, _page(args, "affinities"))
    if "unique_chains" in sections:
        out["unique_chains"] = unique_chains_section(conn, account_id, target, _page(args, "unique_chains"))
    reference = ref_queries.last_import(conn) or {"imported_at": None, "source": "master.mdb",
                                                  "note": "référentiel jamais importé"}
    out["freshness"] = {"reference": reference,
                        **{family: roster_queries.freshness(conn, account_id, family)
                           for family in ("umas", "supports", "veterans")}}
    missing = []
    if not ref_loaded:
        missing.append("reference_empty")
    if target.cm is not None and not target.cm.get("found", True):
        missing.append("cm_unknown")
    if target.source == "cm" and target.course is None:
        missing.append("track_unknown")
    for family, table, extra_where in (("umas", "roster_umas", ""), ("supports", "roster_supports", ""),
                                       ("veterans", "roster_veterans", " AND left_at IS NULL")):
        if conn.execute(f"SELECT 1 FROM {table} WHERE account_id = ?{extra_where} LIMIT 1",
                        (account_id,)).fetchone() is None:
            missing.append(f"roster_{family}_empty")
    out["missing"] = [{"code": code, "message": MISSING[code]} for code in missing]
    out["notice"] = NOTICE + TRIMMED_NOTICE
    if not fit_budget(out, BUDGET_BYTES):
        out["notice"] = NOTICE
    return out
