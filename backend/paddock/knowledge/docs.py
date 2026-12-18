"""Import d'un texte de référence par sections.

Le document n'entre jamais dans le dépôt : il est fourni à l'exécution.

    python -m paddock.knowledge.docs --db <base> --title <titre> --version <version> [--date AAAA-MM-JJ]
        [--url <adresse>] <fichier>

Découpage, pensé pour l'export texte d'un Google Docs à onglets (le Umamusume Global Reference Document) mais
sans rien qui lui soit propre :
- onglets : une ligne « Document Tabs: A | B | … » annonce les onglets ; l'onglet commence à la ligne qui porte
  son nom, juste au-dessus. Le texte d'avant le premier onglet annoncé forme l'onglet par défaut ;
- table des matières : après « Table Of Contents » ou après la ligne « Document Tabs: », une suite de lignes
  courtes. Ses entrées sont cherchées dans l'ordre dans le texte de l'onglet : chacune ouvre une section
  (niveau 2). Un titre suivi aussitôt d'un autre devient le parent de celui-ci ;
- intertitres (niveau 3) : ligne courte sans ponctuation finale, précédée d'une ligne vide, d'un séparateur ou
  d'un titre, et suivie d'une ligne de texte ;
- séparateurs « ________________ » (saut de page) : coupent la section ;
- tableaux aplatis (une cellule par ligne, précédée d'une tabulation) : cellules regroupées sur une ligne,
  séparées par « | ».

Réimport : une section se reconnaît à sa clé (chemin de titres, numéro d'occurrence si le chemin se répète).
Inchangée, elle garde son identité ; modifiée, son texte est remplacé (même identifiant) et les faits tirés d'elle
sont signalés à revoir ; disparue, elle passe à l'état « périmée » (jamais supprimée) et ses faits sont signalés.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from paddock.core import db
from paddock.knowledge import model

SEPARATOR = re.compile(r"^\s*_{8,}\s*$")
TABS_LINE = "Document Tabs:"
TOC_MARKER = "table of contents"
TERMINAL = (".", ":", "!", "?", ",", ";", "…")
MAX_TITLE = 70
TAB_LOOKBACK = 6
TOC_SKIP_LONG = 3


@dataclass
class Section:
    path: list[str]
    text: str
    key: str = ""
    position: int = 0


def _is_title(line: str, max_len: int = MAX_TITLE) -> bool:
    """Ligne qui a la forme d'un titre : courte, sans ponctuation finale, ni puce, ni cellule de tableau."""
    if not line or line[:1] in ("\t", " ") or SEPARATOR.match(line):
        return False
    text = line.strip()
    return (0 < len(text) <= max_len and not text.endswith(TERMINAL) and ": " not in text
            and "=" not in text and " * " not in text and not text.startswith(("*", "-", "•", "http", "(")))


def _is_toc_entry(line: str) -> bool:
    """Entrée de table des matières : plus permissive qu'un titre (« How do they work? », « (Unofficial) … »)."""
    text = line.strip()
    return (not line.startswith("\t") and 0 < len(text) <= MAX_TITLE + 10 and not text.endswith(".")
            and not SEPARATOR.match(line))


def _tabs(lines: list[str], default_tab: str) -> list[tuple[str, int, int | None]]:
    """Onglets : (nom, première ligne, ligne « Document Tabs: » ou None)."""
    starts: list[tuple[str, int, int | None]] = []
    for i, line in enumerate(lines):
        if not line.startswith(TABS_LINE):
            continue
        names = {n.strip() for n in line[len(TABS_LINE):].split("|") if n.strip()}
        for j in range(i - 1, max(-1, i - TAB_LOOKBACK - 1), -1):
            if lines[j].strip() in names and (not starts or j > starts[-1][1]):
                starts.append((lines[j].strip(), j, i))
                break
    if not starts or starts[0][1] > 0:
        starts.insert(0, (default_tab, 0, None))
    return starts


def _toc(lines: list[str], start: int, end: int, marker: int | None, tab: str) -> tuple[list[str], int]:
    """Entrées de la table des matières de l'onglet et première ligne du contenu (start si aucune table)."""
    if marker is None:
        marker = next((i for i in range(start, min(end, start + 80))
                       if lines[i].strip().lower() == TOC_MARKER), None)
        if marker is None:
            return [], start
    entries: list[str] = []
    long_lines = 0
    i = marker + 1
    while i < end:
        text = lines[i].strip()
        if not text:
            if entries:
                break
        elif _is_toc_entry(lines[i]):
            if text in entries:
                break
            if text != tab:
                entries.append(text)
        else:
            if entries or long_lines >= TOC_SKIP_LONG:
                break
            long_lines += 1
        i += 1
    if len(entries) < 2:
        return [], start
    return entries, i


def _clean(lines: list[str]) -> str:
    """Texte d'une section : cellules de tableau regroupées, lignes vides réduites, séparateurs retirés."""
    out: list[str] = []
    cells: list[str] = []
    for line in lines + [""]:
        if line.startswith("\t"):
            if line.strip():
                cells.append(line.strip())
            continue
        if cells:
            out.append(" | ".join(cells))
            cells = []
        if SEPARATOR.match(line):
            continue
        if not line.strip():
            if out and out[-1] != "":
                out.append("")
            continue
        out.append(line.strip())
    return "\n".join(out).strip()


def split_sections(text: str, default_tab: str = "Document") -> list[Section]:
    """Découpe un texte de référence en sections (voir la docstring du module)."""
    lines = [line.rstrip("\r\n").rstrip() if not line.startswith("\t") else line.rstrip()
             for line in text.lstrip("﻿").splitlines()]
    tabs = _tabs(lines, default_tab)
    sections: list[Section] = []
    for index, (tab, start, marker) in enumerate(tabs):
        end = tabs[index + 1][1] if index + 1 < len(tabs) else len(lines)
        entries, content = _toc(lines, start, end, marker, tab)
        # Titres de niveau 2 : entrées de la table des matières, trouvées dans l'ordre.
        level2: dict[int, str] = {}
        cursor = content
        for entry in entries:
            found = next((j for j in range(cursor, end) if lines[j].strip() == entry), None)
            if found is not None:
                level2[found] = entry
                cursor = found + 1
        breaks: dict[int, tuple[int, str]] = {j: (2, title) for j, title in level2.items()}
        first_body = max(content, start + 1)
        for j in range(first_body, end):
            if j in breaks or not _is_title(lines[j], 60):
                continue
            before = lines[j - 1]
            after = lines[j + 1] if j + 1 < end else ""
            preceded = not before.strip() or SEPARATOR.match(before) or (j - 1) in breaks
            followed = bool(after.strip()) and not after.startswith("\t") and not SEPARATOR.match(after)
            if preceded and followed:
                breaks[j] = (3, lines[j].strip())
        for j in range(start, end):
            if SEPARATOR.match(lines[j]) and j + 1 < end and (j + 1) not in breaks:
                breaks[j] = (0, "")
        sections.extend(_build(lines, start, end, tab, breaks))
    counts: dict[str, int] = {}
    for position, section in enumerate(sections):
        base = " > ".join(section.path)
        counts[base] = counts.get(base, 0) + 1
        section.key = base if counts[base] == 1 else f"{base} #{counts[base]}"
        section.position = position
    return sections


def _build(lines: list[str], start: int, end: int, tab: str,
           breaks: dict[int, tuple[int, str]]) -> list[Section]:
    out: list[Section] = []
    h2: list[str] = []
    current_path = [tab]
    body_start = start
    last_level = 0
    for j in [*sorted(b for b in breaks if start <= b < end), end]:
        body = _clean(lines[body_start:j])
        if body:
            out.append(Section(path=list(current_path), text=body))
        if j == end:
            break
        level, title = breaks[j]
        if level == 2:
            # Titre sans texte suivi aussitôt d'un autre titre : il en devient le parent.
            parent = h2[-1] if last_level == 2 and not body and len(h2) == 1 else None
            h2 = [parent, title] if parent else [title]
            current_path = [tab, *h2]
        elif level == 3:
            current_path = [tab, *h2, title]
        body_start = j + 1
        last_level = level
    return out


def _hash(section: Section) -> str:
    payload = json.dumps([section.path, section.text], ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _flag_facts(conn: sqlite3.Connection, section_ids: list[int], reason: str) -> int:
    if not section_ids:
        return 0
    marks = ", ".join("?" for _ in section_ids)
    ids = [r[0] for r in conn.execute(
        f"SELECT id FROM knowledge_notes WHERE level = 'fact' AND state <> 'stale' AND source_note_id IN ({marks})",
        section_ids)]
    return model.flag_for_review(conn, ids, reason)


def import_document(conn: sqlite3.Connection, text: str, *, title: str, version: str,
                    source_date: str | None = None, source_url: str | None = None) -> dict[str, Any]:
    """Importe ou réimporte un texte de référence (sections communes à l'instance, statut « document »).
    Renvoie le bilan : sections ajoutées, inchangées, modifiées, retirées, faits signalés à revoir."""
    title = title.strip()
    if not title or not version.strip():
        raise ValueError("Titre et version du document obligatoires")
    sections = split_sections(text, default_tab="Main Page")
    if not sections:
        raise ValueError("Aucune section trouvée dans le document")
    existing = {r["section_key"]: dict(r) for r in conn.execute(
        "SELECT id, section_key, content_hash, state FROM knowledge_notes WHERE level = 'source' AND doc_title = ?",
        (title,))}
    summary = {"sections": len(sections), "added": 0, "unchanged": 0, "modified": 0, "removed": 0,
               "flagged_facts": 0}
    modified_ids: list[int] = []
    for section in sections:
        digest = _hash(section)
        common = {"doc_version": version, "position": section.position, "source_date": source_date,
                  "source_url": source_url, "state": "validated"}
        old = existing.pop(section.key, None)
        if old is None:
            model.create_note(conn, level="source", account_id=None, body=section.text, title=section.path[-1],
                              source_label=title, source_url=source_url, source_date=source_date,
                              status="document", author="import",
                              extra={"doc_title": title, "doc_version": version, "position": section.position,
                                     "section_path": json.dumps(section.path, ensure_ascii=False),
                                     "section_key": section.key, "content_hash": digest})
            summary["added"] += 1
        elif old["content_hash"] == digest:
            db.update(conn, "knowledge_notes", old["id"], common, touch=old["state"] == "stale")
            summary["unchanged"] += 1
        else:
            db.update(conn, "knowledge_notes", old["id"], {**common, "body": section.text, "content_hash": digest,
                                                            "title": section.path[-1]})
            conn.execute("UPDATE knowledge_notes SET reviewed_at = updated_at WHERE id = ?", (old["id"],))
            modified_ids.append(old["id"])
            summary["modified"] += 1
    summary["flagged_facts"] += _flag_facts(conn, modified_ids, f"section source modifiée ({title}, {version})")
    removed = [old["id"] for old in existing.values() if old["state"] != "stale"]
    for note_id in removed:
        db.update(conn, "knowledge_notes", note_id, {"state": "stale"})
    summary["removed"] = len(removed)
    summary["flagged_facts"] += _flag_facts(conn, removed, f"section source absente de la version {version}")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m paddock.knowledge.docs",
                                     description="Importe un texte de référence par sections.")
    parser.add_argument("--db", required=True, type=Path, help="base SQLite de Paddock")
    parser.add_argument("--title", required=True, help="titre du document")
    parser.add_argument("--version", required=True, help="version ou date du document")
    parser.add_argument("--date", help="date de la version (AAAA-MM-JJ)")
    parser.add_argument("--url", help="adresse du document")
    parser.add_argument("file", type=Path, help="fichier texte (UTF-8)")
    args = parser.parse_args(argv)
    text = args.file.read_text(encoding="utf-8-sig")
    db.migrate(args.db)
    with db.transaction(args.db) as conn:
        summary = import_document(conn, text, title=args.title, version=args.version, source_date=args.date,
                                  source_url=args.url)
    print(f"{args.title} ({args.version}) : {summary['sections']} section(s), {summary['added']} ajoutée(s), "
          f"{summary['unchanged']} inchangée(s), {summary['modified']} modifiée(s), {summary['removed']} "
          f"retirée(s) ; {summary['flagged_facts']} fait(s) signalé(s) à revoir.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
