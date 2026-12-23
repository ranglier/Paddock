"""Base de connaissance exposée au connecteur : kinds « note » et « doc_section », outils doc_search,
note_create, note_update, note_review, notes_for et notes_to_review.

Des faits datés et sourcés, jamais de score : l'ordre des notes suit seulement l'hygiène (état, statut, échéance,
âge). Une note créée ou modifiée par Claude repasse « à valider » jusqu'à l'accord du joueur.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from paddock.core.toolkit import Conflict, Kind, NotFound, Sort, SortChoice, Tool, ToolContext, ToolError, \
    clamp_limit, register_guide_section, register_kind, register_overview, register_tool, require_account, sort_items
from paddock.core import db
from paddock.knowledge import fetch, hygiene, model, sources
from paddock.ref import queries as ref_queries

EXCERPT_CHARS = 400
LIST_TEXT_CHARS = 800
MAX_OBJECTS = 50
NOTE_LEVELS = ("fact", "rule")


def _cut(text: str, size: int) -> tuple[str, bool]:
    if len(text) <= size:
        return text, False
    return text[:size].rstrip() + "…", True


LINK_NAME_SQL = {
    "skill": ["SELECT name FROM ref_skills WHERE id = ?"],
    # Une note d'uma est rattachée à une carte (tenue) ou à un personnage (cm_brief propose les deux).
    "uma": ["SELECT name FROM ref_uma_cards WHERE id = ?", "SELECT name FROM ref_characters WHERE id = ?"],
    "support_card": ["SELECT name FROM ref_support_cards WHERE id = ?"],
    "cm": ["SELECT name FROM ref_cms WHERE id = ?"],
    "track": ["SELECT name FROM ref_race_tracks WHERE id = ?"],
}


def _link_name(conn: sqlite3.Connection, kind: str, key: str) -> str | None:
    if not str(key).isdigit():
        return None
    for sql in LINK_NAME_SQL.get(kind, ()):
        try:
            row = conn.execute(sql, (int(key),)).fetchone()
        except sqlite3.OperationalError:
            return None
        if row is not None and row[0]:
            return row[0]
    return None


def _note_out(note: dict[str, Any], full: bool = False, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    text, truncated = (note["body"], False) if full else _cut(note["body"], LIST_TEXT_CHARS)
    out = {
        "id": note["id"], "level": note["level"], "level_label": note["level_label"], "title": note["title"],
        "text": text, "truncated": truncated,
        "status": note["status"], "status_label": note["status_label"],
        "state": note["state"], "state_label": note["state_label"],
        "author": note["author"], "scope": note["scope"], "scope_label": note["scope_label"],
        "source": {"label": note["source_label"], "url": note["source_url"], "date": note["source_date"]},
        "source_note_id": note.get("source_note_id"),
        "source_section_id": note.get("source_note_id"),
        "links": [{**link, "name": _link_name(conn, link["type"], link["key"])} if conn is not None else link
                  for link in note.get("links", [])],
        "age_days": note.get("age_days"),
        "created_at": note["created_at"], "updated_at": note["updated_at"], "reviewed_at": note["reviewed_at"],
        "review_reason": note.get("review_reason"),
    }
    if "due" in note:
        out["due"] = note["due"]
        out["due_reasons"] = note["due_reasons"]
    if "in_context" in note:
        out["in_context"] = note["in_context"]
    return out


def _section_out(row: sqlite3.Row | dict[str, Any], text: bool = False,
                 checked: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    data = dict(row)
    out = {
        "id": data["id"], "doc_title": data["doc_title"], "doc_version": data["doc_version"],
        "source_date": data["source_date"], "source_url": data["source_url"],
        "source_checked_at": ((checked or {}).get(data["doc_title"]) or {}).get("last_checked_at"),
        "section_path": json.loads(data["section_path"] or "[]"), "title": data["title"],
        "stale": data["state"] == "stale", "updated_at": data["updated_at"],
    }
    if text:
        out["text"] = data["body"]
    else:
        out["length"] = len(data["body"])
    return out


def _fail(exc: Exception) -> ToolError:
    return ToolError(str(exc))


def documents(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Bloc de fraîcheur : documents importés, version courante, date du dernier import et, pour un document chargé
    depuis une adresse déclarée, date de la dernière vérification de la source et son état."""
    rows = conn.execute("""SELECT doc_title, MAX(updated_at) AS imported_at, COUNT(*) AS sections,
                                  (SELECT doc_version FROM knowledge_notes m WHERE m.level = 'source'
                                     AND m.doc_title = n.doc_title AND m.state <> 'stale'
                                   ORDER BY m.updated_at DESC LIMIT 1) AS version
                             FROM knowledge_notes n WHERE level = 'source' GROUP BY doc_title ORDER BY doc_title""")
    checked = _source_states(conn)
    out = []
    for r in rows:
        state = checked.get(r["doc_title"]) or {}
        out.append({"title": r["doc_title"], "version": r["version"], "imported_at": r["imported_at"],
                    "sections": r["sections"], "last_checked_at": state.get("last_checked_at"),
                    "last_status": state.get("last_status"), "changelog_date": state.get("changelog_date"),
                    "source_id": state.get("id"),
                    "loaded_by": "adresse déclarée" if state else "envoi manuel ou ligne de commande"})
    return out


def _source_states(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    return {r["title"]: dict(r) for r in conn.execute(
        "SELECT id, title, last_checked_at, last_status, changelog_date FROM doc_sources")}


# --- kind « doc_section » (référentiel commun) ---

def _section_list(ctx: ToolContext, filters: dict[str, Any], offset: int, limit: int) -> dict[str, Any]:
    where = ["n.level = 'source'"]
    params: list[Any] = []
    if filters.get("doc_title"):
        where.append("n.doc_title = ?")
        params.append(filters["doc_title"])
    if not filters.get("include_stale"):
        where.append("n.state <> 'stale'")
    if filters.get("query"):
        match = model.fts_query(str(filters["query"]))
        if match is None:
            return {"items": [], "total": 0}
        where.append("n.id IN (SELECT rowid FROM knowledge_notes_fts WHERE knowledge_notes_fts MATCH ?)")
        params.append(match)
    clause = " AND ".join(where)
    total = ctx.conn.execute(f"SELECT COUNT(*) FROM knowledge_notes n WHERE {clause}", params).fetchone()[0]
    rows = ctx.conn.execute(f"SELECT n.* FROM knowledge_notes n WHERE {clause} ORDER BY n.doc_title, n.position "
                            "LIMIT ? OFFSET ?", [*params, clamp_limit(limit), max(0, int(offset or 0))]).fetchall()
    checked = _source_states(ctx.conn)
    return {"items": [_section_out(r, checked=checked) for r in rows], "total": total,
            "documents": documents(ctx.conn)}


def _section_get(ctx: ToolContext, ident: Any) -> dict[str, Any]:
    try:
        row = ctx.conn.execute("SELECT * FROM knowledge_notes WHERE id = ? AND level = 'source'",
                               (int(ident),)).fetchone()
    except (TypeError, ValueError):
        row = None
    if row is None:
        raise NotFound("Section introuvable")
    return _section_out(row, text=True, checked=_source_states(ctx.conn))


def _section_search(ctx: ToolContext, query: str, limit: int) -> list[dict[str, Any]]:
    rows = model.search_notes(ctx.conn, query, None, levels=("source",), limit=clamp_limit(limit))
    return [{"kind": "doc_section", "id": r["id"],
             "label": " > ".join(json.loads(r["section_path"] or "[]")) + f" ({r['doc_title']}, {r['doc_version']})",
             "snippet": _cut(r["snippet"], EXCERPT_CHARS)[0]} for r in rows]


# --- kind « note » (faits et règles, données du compte) ---

# Tris choisis des notes : clé -> valeur lue sur la note (après l'ordre d'hygiène, qui reste l'ordre par défaut).
# Titre : celui affiché (titre, ou début du texte pour une note sans titre), casse ignorée. Statut : ordre du
# vocabulaire (vérifié en jeu, document, guide, heuristique). Dernière revue : date de revue, sinon de création.
NOTE_SORTS = {
    "updated_at": lambda n: n["updated_at"],
    "title": lambda n: (n["title"] or n["body"]).strip().casefold(),
    "status": lambda n: hygiene.STATUS_RANK.get(n["status"]),
    "reviewed": lambda n: n.get("reviewed_at") or n.get("created_at"),
}


def _note_list(ctx: ToolContext, filters: dict[str, Any], offset: int, limit: int,
               sort: SortChoice | None = None) -> dict[str, Any]:
    account_id = require_account(ctx)
    where = [model.visible_clause(), "n.level IN ('fact', 'rule')"]
    params: list[Any] = [account_id]
    for name, allowed in (("level", model.LEVELS), ("state", model.STATES), ("status", model.STATUSES)):
        value = filters.get(name)
        if value:
            if value not in allowed or (name == "level" and value == "source"):
                raise ToolError(f"Filtre {name} : valeur inconnue {value!r}")
            where.append(f"n.{name} = ?")
            params.append(value)
    if filters.get("object_type"):
        if filters["object_type"] not in model.OBJECT_TYPES:
            raise ToolError(f"Type d'objet inconnu : {filters['object_type']!r}")
        sub = "SELECT note_id FROM knowledge_links WHERE object_type = ?"
        params.append(filters["object_type"])
        if filters.get("object_key") not in (None, ""):
            sub += " AND object_key = ?"
            params.append(str(filters["object_key"]))
        where.append(f"n.id IN ({sub})")
    if filters.get("query"):
        match = model.fts_query(str(filters["query"]))
        if match is None:
            return {"items": [], "total": 0}
        where.append("n.id IN (SELECT rowid FROM knowledge_notes_fts WHERE knowledge_notes_fts MATCH ?)")
        params.append(match)
    rows = ctx.conn.execute(f"SELECT n.* FROM knowledge_notes n WHERE {' AND '.join(where)}", params).fetchall()
    return _ordered_page(ctx.conn, rows, offset, limit, sort)


def _ordered_page(conn: sqlite3.Connection, rows: list[sqlite3.Row], offset: Any, limit: Any,
                  sort: SortChoice | None = None) -> dict[str, Any]:
    links = model.links_of(conn, [r["id"] for r in rows])
    notes = hygiene.order_notes(conn, [model.note_dict(r, links[r["id"]]) for r in rows])
    notes = sort_items(notes, sort, NOTE_SORTS, lambda n: n["id"])
    start = max(0, int(offset or 0))
    page = notes[start:start + clamp_limit(limit)]
    return {"items": [_note_out(n, conn=conn) for n in page], "total": len(notes)}


def _note_get(ctx: ToolContext, ident: Any) -> dict[str, Any]:
    note = model.get_note(ctx.conn, ident, require_account(ctx))
    if note is None or note["level"] == "source":
        raise NotFound("Note introuvable")
    return _note_out(hygiene.order_notes(ctx.conn, [note])[0], full=True, conn=ctx.conn)


def _note_search(ctx: ToolContext, query: str, limit: int) -> list[dict[str, Any]]:
    rows = model.search_notes(ctx.conn, query, require_account(ctx), levels=NOTE_LEVELS, limit=clamp_limit(limit))
    return [{"kind": "note", "id": r["id"], "label": r["title"] or _cut(r["body"], 80)[0],
             "snippet": _cut(r["snippet"], EXCERPT_CHARS)[0]} for r in rows]


# --- outils ---

def doc_search(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query") or "")[:300]
    if model.fts_query(query) is None:
        raise ToolError("Recherche vide : donnez au moins un mot")
    extra, params = "", []
    if args.get("doc_title"):
        extra, params = "AND n.doc_title = ?", [args["doc_title"]]
    if not args.get("include_stale"):
        extra += " AND n.state <> 'stale'"
    rows = model.search_notes(ctx.conn, query, None, levels=("source",), limit=min(20, clamp_limit(
        args.get("limit", 8))), extra_where=extra, extra_params=params)
    results = []
    checked = _source_states(ctx.conn)
    for row in rows:
        item = _section_out(row, checked=checked)
        item["excerpt"] = _cut(row["snippet"], EXCERPT_CHARS)[0]
        results.append(item)
    return {"results": results, "documents": documents(ctx.conn),
            "note": "Extraits bornés : lire la section entière avec get (kind doc_section)."}


def _source_section(conn: sqlite3.Connection, ident: Any) -> sqlite3.Row | None:
    """Section citée par source_section_id (id, source_url, source_date), ou None."""
    if ident in (None, ""):
        return None
    try:
        row = conn.execute("SELECT id, source_url, source_date FROM knowledge_notes WHERE id = ? AND level = 'source'",
                           (int(ident),)).fetchone()
    except (TypeError, ValueError):
        row = None
    if row is None:
        raise ToolError("source_section_id : section de source introuvable")
    return row


def note_create(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    level = args.get("level")
    if level not in NOTE_LEVELS:
        raise ToolError("level : « fact » ou « rule »")
    if not str(args.get("source_label") or "").strip():
        raise ToolError("source_label obligatoire : d'où vient cette affirmation ?")
    section = _source_section(ctx.conn, args.get("source_section_id"))
    # Adresse et date de la section reprises quand la note ne les donne pas.
    url = args.get("source_url") or (section["source_url"] if section is not None else None)
    date = args.get("source_date") or (section["source_date"] if section is not None else None)
    try:
        note_id = model.create_note(
            ctx.conn, level=level, account_id=account_id, body=str(args.get("text") or ""),
            title=str(args.get("title") or ""), source_label=str(args["source_label"]),
            source_url=url, source_date=date,
            status=str(args.get("status") or ""), author="claude", state="to_validate",
            links=args.get("links") or [], source_note_id=section["id"] if section is not None else None)
    except ValueError as exc:
        raise _fail(exc) from None
    return {"note": _note_get(ctx, note_id)}


UPDATE_FIELDS = {"text": "body", "title": "title", "status": "status", "source_label": "source_label",
                 "source_url": "source_url", "source_date": "source_date", "links": "links"}


def note_update(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    unknown = set(args) - set(UPDATE_FIELDS) - {"id", "base_updated_at"}
    if unknown:
        raise ToolError(f"Champs non modifiables : {', '.join(sorted(unknown))} (la revue passe par note_review)")
    try:
        row = ctx.conn.execute("SELECT * FROM knowledge_notes WHERE id = ? AND account_id = ? AND level <> 'source'",
                               (int(args.get("id")), account_id)).fetchone()
    except (TypeError, ValueError):
        row = None
    if row is None:
        raise NotFound("Note introuvable ou commune à l'instance (non modifiable depuis un compte)")
    if args.get("base_updated_at") and args["base_updated_at"] != row["updated_at"]:
        raise Conflict(f"La note a changé depuis (modifiée le {row['updated_at']}) : relisez-la avant de la modifier")
    fields = {UPDATE_FIELDS[k]: v for k, v in args.items() if k in UPDATE_FIELDS}
    if not fields:
        raise ToolError("Aucun champ à modifier")
    if "source_label" in fields and not str(fields["source_label"] or "").strip():
        raise ToolError("source_label ne peut pas être vide")
    fields["state"] = "to_validate"
    try:
        model.update_note(ctx.conn, row["id"], fields)
    except ValueError as exc:
        raise _fail(exc) from None
    return {"note": _note_get(ctx, row["id"])}


def note_review(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        note = hygiene.review_note(ctx.conn, require_account(ctx), args.get("id"), str(args.get("verdict") or ""))
    except (ValueError, LookupError) as exc:
        raise _fail(exc) from None
    return {"note": _note_out(note, full=False, conn=ctx.conn)}


def notes_for(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    objects = args.get("objects") or []
    if not objects:
        raise ToolError("objects : au moins un objet {type, key}")
    if len(objects) > MAX_OBJECTS:
        raise ToolError(f"objects : {MAX_OBJECTS} au plus")
    try:
        pairs = model.normalize_links(objects)
    except ValueError as exc:
        raise _fail(exc) from None
    cond = " OR ".join("(l.object_type = ? AND l.object_key = ?)" for _ in pairs)
    params: list[Any] = [account_id, *[v for pair in pairs for v in pair]]
    stale = "" if args.get("include_stale", True) else "AND n.state <> 'stale'"
    rows = ctx.conn.execute(
        f"""SELECT n.* FROM knowledge_notes n WHERE {model.visible_clause()} AND n.level IN ('fact', 'rule') {stale}
              AND n.id IN (SELECT l.note_id FROM knowledge_links l WHERE {cond})""", params).fetchall()
    return _ordered_page(ctx.conn, rows, args.get("offset", 0), args.get("limit", 25))


def notes_to_review(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account_id = require_account(ctx)
    context = args.get("context") or None
    try:
        queue = hygiene.review_queue(ctx.conn, account_id, context)
    except ValueError as exc:
        raise _fail(exc) from None
    start = max(0, int(args.get("offset") or 0))
    page = queue[start:start + clamp_limit(args.get("limit", 25))]
    return {"items": [_note_out(n, conn=ctx.conn) for n in page], "total": len(queue)}


LINK_KEY_HELP = ("identifiant selon type : skill = id du kind skill ; uma = id du kind uma (carte) ou chara_id (kind "
                 "character) ; support_card = id du kind support_card ; cm = id du kind cm ; track = track_id de "
                 "l'hippodrome (bloc course de cm_brief) ; general = clé libre courte")
OBJECTS_SCHEMA = {
    "type": "array", "maxItems": MAX_OBJECTS,
    "items": {"type": "object", "required": ["type", "key"], "properties": {
        "type": {"type": "string", "enum": list(model.OBJECT_TYPES)},
        "key": {"type": ["string", "integer"], "description": LINK_KEY_HELP}}},
}
STATUS_HELP = "verified_in_game (vérifié en jeu), document, guide, heuristic (heuristique)"

register_kind(Kind(
    name="doc_section", scope="ref",
    description="Section d'un texte de référence importé (Reference Document…), avec titre, version et chemin de "
                "titres. get renvoie le texte entier de la section.",
    list=_section_list, get=_section_get, search=_section_search,
    filters={"doc_title": "titre du document", "query": "mots à chercher",
             "include_stale": "inclure les sections absentes de la dernière version"},
    freshness=lambda ctx: {"documents": documents(ctx.conn)},
))
register_kind(Kind(
    name="note", scope="account",
    description="Fait ou règle de la base de connaissance (notes communes et notes du compte), avec source, "
                "statut, état, rattachements et âge en jours. Par défaut triés selon l'hygiène, jamais par "
                "pertinence de jeu ; un tri choisi (sort) porte sur toute la liste filtrée.",
    list=_note_list, get=_note_get, search=_note_search,
    filters={"level": "fact ou rule", "state": "to_validate, validated, to_fix, stale",
             "status": STATUS_HELP, "object_type": "type d'objet rattaché", "object_key": "identifiant de l'objet",
             "query": "mots à chercher"},
    freshness=lambda ctx: {"documents": documents(ctx.conn)},
    sorts=(Sort("updated_at", "Mise à jour", "desc"), Sort("title", "Titre"),
           Sort("status", "Statut de la source"), Sort("reviewed", "Dernière revue")),
))
register_tool(Tool(
    name="doc_search",
    description="Cherche dans les textes de référence importés, par section : titre du document, version, chemin "
                "de la section et extrait borné. Citer la section et sa version dans la réponse.",
    input_schema={"type": "object", "required": ["query"], "properties": {
        "query": {"type": "string"}, "doc_title": {"type": "string"},
        "limit": {"type": "integer", "minimum": 1, "maximum": 20},
        "include_stale": {"type": "boolean"}}},
    handler=doc_search,
))
register_tool(Tool(
    name="note_create",
    description="Propose une note de connaissance (fait rattaché à des objets du jeu, ou règle de travail). Elle "
                "reste « à valider » jusqu'à l'accord du joueur. Source et statut obligatoires.",
    input_schema={"type": "object", "required": ["level", "text", "status", "source_label"], "properties": {
        "level": {"type": "string", "enum": list(NOTE_LEVELS)},
        "text": {"type": "string"}, "title": {"type": "string"},
        "status": {"type": "string", "enum": list(model.STATUSES), "description": STATUS_HELP},
        "source_label": {"type": "string"}, "source_url": {"type": "string"},
        "source_date": {"type": "string", "description": "AAAA-MM-JJ"},
        "source_section_id": {"type": "integer", "description": "section de doc_search dont le fait est tiré"},
        "links": OBJECTS_SCHEMA}},
    handler=note_create, write=True,
))
register_tool(Tool(
    name="note_update",
    description="Modifie une note du compte (texte, titre, statut, source, rattachements). La note repasse « à "
                "valider ». base_updated_at : updated_at lu avant, pour ne pas écraser une modification.",
    input_schema={"type": "object", "required": ["id"], "properties": {
        "id": {"type": "integer"}, "base_updated_at": {"type": "string"},
        "text": {"type": "string"}, "title": {"type": "string"},
        "status": {"type": "string", "enum": list(model.STATUSES)},
        "source_label": {"type": "string"}, "source_url": {"type": "string"},
        "source_date": {"type": "string", "description": "AAAA-MM-JJ"},
        "links": OBJECTS_SCHEMA}},
    handler=note_update, write=True,
))
register_tool(Tool(
    name="note_review",
    description="Revue en un geste d'une note du compte, sur instruction explicite du joueur seulement : "
                "still_true (toujours vrai : valide la note et remet son âge à zéro), to_fix (à corriger), "
                "stale (périmée : elle reste consultable, en bas des résultats).",
    input_schema={"type": "object", "required": ["id", "verdict"], "properties": {
        "id": {"type": "integer"}, "verdict": {"type": "string", "enum": list(hygiene.VERDICTS)}}},
    handler=note_review, write=True,
))
register_tool(Tool(
    name="notes_for",
    description="Notes rattachées à une liste d'objets du jeu, triées selon l'hygiène (état, statut, échéance, "
                "âge), avec leur âge en jours, leur état et les raisons d'une revue due.",
    input_schema={"type": "object", "required": ["objects"], "properties": {
        "objects": OBJECTS_SCHEMA, "include_stale": {"type": "boolean"},
        "offset": {"type": "integer", "minimum": 0}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}},
    handler=notes_for,
))
register_tool(Tool(
    name="notes_to_review",
    description="Notes du compte à revoir (proposées, à corriger, signalées, trop anciennes), d'abord celles liées "
                "au contexte donné (un CM et des objets). À proposer au joueur en début de préparation.",
    input_schema={"type": "object", "properties": {
        "context": {"type": "object", "properties": {"cm": {"type": ["string", "integer"],
                                                            "description": "id du CM (kind cm)"},
                                                     "objects": OBJECTS_SCHEMA}},
        "offset": {"type": "integer", "minimum": 0}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}},
    handler=notes_to_review,
))


def _due_count(ctx: ToolContext) -> dict[str, Any] | None:
    if ctx.account_id is None:
        return None
    return {"count": hygiene.count_due(ctx.conn, ctx.account_id), "tool": "notes_to_review"}


register_overview("notes_to_review", _due_count)


# --- sources des textes de référence (adresses déclarées par un administrateur) ---

SOURCE_HIDDEN = ("content_sha256", "fetch_url")


def _public_source(source: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in source.items() if k not in SOURCE_HIDDEN}


def doc_sources(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    return {"sources": [_public_source(s) for s in sources.list_sources(ctx.conn)],
            "documents": documents(ctx.conn),
            "note": "Dire au joueur la version du document utilisé et depuis quand il n'a pas été vérifié "
                    "(days_since_check). Les sources sont déclarées par un administrateur (Plus > Documents de "
                    "référence) ; doc_refresh lance une vérification."}


def doc_refresh(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    if ctx.db_path is None:
        raise ToolError("Vérification impossible dans ce contexte")
    source_id = args.get("source_id")
    if source_id in (None, ""):
        results = fetch.check_all(ctx.db_path)
    else:
        try:
            results = [fetch.check_source(ctx.db_path, int(source_id), manual=True)]
        except (LookupError, TypeError, ValueError):
            raise NotFound("Source introuvable (voir doc_sources)") from None
    with db.transaction(ctx.db_path, write=False) as conn:
        current = [_public_source(s) for s in sources.list_sources(conn)]
    return {"results": results, "sources": current,
            "note": "status : ok (texte changé et importé), unchanged (identique, rien réimporté), error, deferred "
                    "(vérification trop rapprochée ou délai demandé par le service)."}


register_tool(Tool(
    name="doc_sources",
    description="Sources des textes de référence (Reference Document…) : titre, version importée, date de la "
                "dernière vérification et du dernier changement, état, prochaine échéance. Pour dire au joueur "
                "de quand date le document utilisé.",
    input_schema={"type": "object", "properties": {}},
    handler=doc_sources,
))
register_tool(Tool(
    name="doc_refresh",
    description="Vérifie tout de suite une source de texte de référence (source_id, voir doc_sources) ou toutes "
                "les sources activées : récupération, import si le texte a changé, résumé. Administrateurs.",
    input_schema={"type": "object", "properties": {"source_id": {"type": "integer"}}},
    handler=doc_refresh, write=True, admin_only=True, outbound=True,
))
register_overview("reference_documents", lambda ctx: documents(ctx.conn))
register_guide_section("Textes de référence : version et fraîcheur", """\
Avant de citer un texte de référence, lire sa version et sa date de dernière vérification : bloc \
reference_documents d'overview, bloc documents de doc_search, ou doc_sources. Le dire au joueur, par exemple : \
« Reference Document, version du 2026-12-12 (journal du document : 2025-11-14), vérifié il y a 3 jours ». \
Si la dernière vérification est en erreur (last_status error) ou ancienne, le signaler. doc_refresh (administrateurs) \
relance une vérification ; un compte ordinaire demande à l'administrateur. Les sources se déclarent dans \
l'interface : Plus > Documents de référence.""")

hygiene.set_cm_end_loader(ref_queries.cm_end_dates)
