"""Import d'un export umadump dans le roster d'un compte, en deux temps : aperçu des différences, puis application.

- preview ne fait que lire et renvoie le résumé des différences ;
- apply écrit, journalise l'import (roster_imports) et renvoie le même résumé, avec l'identifiant de l'import.

Idempotent : réappliquer le même export ne modifie aucune ligne du roster (seul le journal reçoit une entrée, qui
date la fraîcheur). Une famille absente de l'envoi n'est pas touchée. Umas et cartes absentes d'un export de leur
famille sont retirées ; un vétéran absent est marqué sorti du jeu (left_at), jamais supprimé, et rétabli s'il
réapparaît. Les annotations (roster_veteran_notes) ne sont jamais touchées, sauf pour passer d'une vétérane saisie
par capture à la vétérane importée qui la remplace (captures.py).

Vétéranes saisies par capture (source = 'capture') : jamais comparées ni marquées sorties comme les vétérans
importés ; rapprochées par signature exacte quand l'envoi contient le fichier des vétérans (bloc « captures » du
résumé, absent si le compte n'en a aucune).
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any

from paddock.roster import captures
from paddock.roster.parser import (CARD_FILE, SUPPORT_FILE, TRAINED_FILE, OwnedSupport, OwnedUma, ParsedExport,
                                   Veteran)

ORIGINS = ("sync", "manual")
SOURCE = "umadump"
NOW = "strftime('%Y-%m-%dT%H:%M:%SZ', 'now')"
UMA_FIELDS = ("rarity", "talent_level")
SUPPORT_FIELDS = ("limit_break_count", "level", "max_level")
# Champs de carte support qui bougent sans être montrés dans le résumé (expérience, exemplaires, favori).
SUPPORT_QUIET_FIELDS = ("exp", "stock", "favorite", "obtained_at")


@dataclass
class _Plan:
    summary: dict[str, Any]
    umas_upsert: list[OwnedUma]
    umas_remove: list[int]
    supports_upsert: list[OwnedSupport]
    supports_remove: list[int]
    veterans_write: list[Veteran]
    veterans_left: list[int]
    veterans_restored: list[int]
    capture_plan: captures.CapturePlan | None = None


def _uma_row(uma: OwnedUma) -> dict[str, Any]:
    return {"rarity": uma.rarity, "talent_level": uma.talent_level, "obtained_at": uma.obtained_at,
            "skills": json.dumps([list(s) for s in uma.skills])}


def _support_row(card: OwnedSupport) -> dict[str, Any]:
    return {"limit_break_count": card.limit_break_count, "level": card.level, "max_level": card.max_level,
            "exp": card.exp, "stock": card.stock, "favorite": int(card.favorite), "obtained_at": card.obtained_at}


def _diff_simple(current: dict[int, dict[str, Any]], incoming: dict[int, dict[str, Any]], key: str,
                 shown: tuple[str, ...]) -> tuple[dict[str, Any], list[int], list[int]]:
    """Différences d'une famille sans historique (umas, cartes) : (résumé, identifiants à écrire, à retirer)."""
    new = sorted(set(incoming) - set(current))
    removed = sorted(set(current) - set(incoming))
    changed, quiet = [], []
    for ident in sorted(set(incoming) & set(current)):
        before, after = current[ident], incoming[ident]
        if before == after:
            continue
        if any(before[f] != after[f] for f in shown):
            changed.append({key: ident, "before": {f: before[f] for f in shown},
                            "after": {f: after[f] for f in shown}})
        else:
            quiet.append(ident)
    summary = {"new": new, "changed": changed, "removed": removed, "updated_quietly": len(quiet),
               "total": len(incoming)}
    return summary, new + [c[key] for c in changed] + quiet, removed


def _plan(conn: sqlite3.Connection, account_id: int, parsed: ParsedExport) -> _Plan:
    summary: dict[str, Any] = {"families": []}
    plan = _Plan(summary, [], [], [], [], [], [], [])
    changes = 0
    if parsed.umas is not None:
        current = {r["card_id"]: {k: r[k] for k in ("rarity", "talent_level", "obtained_at", "skills")}
                   for r in conn.execute("SELECT * FROM roster_umas WHERE account_id = ?", (account_id,))}
        by_id = {u.card_id: u for u in parsed.umas}
        part, write, plan.umas_remove = _diff_simple(current, {i: _uma_row(u) for i, u in by_id.items()},
                                                     "card_id", UMA_FIELDS)
        plan.umas_upsert = [by_id[i] for i in write]
        summary["families"].append("umas")
        summary["umas"] = part
        changes += len(write) + len(plan.umas_remove)
    if parsed.supports is not None:
        cols = SUPPORT_FIELDS + SUPPORT_QUIET_FIELDS
        current = {r["support_card_id"]: {k: r[k] for k in cols}
                   for r in conn.execute("SELECT * FROM roster_supports WHERE account_id = ?", (account_id,))}
        by_id = {c.support_card_id: c for c in parsed.supports}
        part, write, plan.supports_remove = _diff_simple(
            current, {i: _support_row(c) for i, c in by_id.items()}, "support_card_id", SUPPORT_FIELDS)
        plan.supports_upsert = [by_id[i] for i in write]
        summary["families"].append("supports")
        summary["supports"] = part
        changes += len(write) + len(plan.supports_remove)
    if parsed.veterans is not None:
        current = {r["trained_chara_id"]: (r["fingerprint"], r["left_at"]) for r in conn.execute(
            "SELECT trained_chara_id, fingerprint, left_at FROM roster_veterans WHERE account_id = ? AND source <> ?",
            (account_id, captures.SOURCE))}
        incoming = {v.trained_chara_id: v for v in parsed.veterans}
        new = sorted(set(incoming) - set(current))
        left = sorted(i for i in set(current) - set(incoming) if current[i][1] is None)
        restored = sorted(i for i in set(current) & set(incoming) if current[i][1] is not None)
        changed = sorted(i for i in set(current) & set(incoming)
                         if current[i][0] != incoming[i].fingerprint())
        plan.veterans_write = [incoming[i] for i in sorted(set(new) | set(changed))]
        plan.veterans_left, plan.veterans_restored = left, restored
        summary["families"].append("veterans")
        summary["veterans"] = {"new": new, "changed": changed, "left": left, "restored": restored,
                               "total": len(incoming)}
        changes += len(new) + len(left) + len(set(restored) | set(changed))
        plan.capture_plan = captures.plan(conn, account_id, parsed.veterans)
        if plan.capture_plan is not None:
            block = plan.capture_plan.summary
            summary["captures"] = {**block, "message": captures.message(
                len(block["replaced"]), len(block["unmatched"]), len(block["ambiguous"]), preview=True)}
            changes += len(block["replaced"])
    summary["changes"] = changes
    summary["warnings"] = list(parsed.warnings)
    _name_summary(conn, account_id, parsed, summary)
    return plan


NAMED_MAX = 200


def _name_summary(conn: sqlite3.Connection, account_id: int, parsed: ParsedExport, summary: dict[str, Any]) -> None:
    """Ajoute à chaque famille names {identifiant: nom du référentiel} pour les objets cités (nouveaux, modifiés,
    retirés, sortis, revenus), NAMED_MAX au plus ; vide sans référentiel. Un vétéran est nommé par sa carte."""
    def ref_name(table: str, ident: int) -> str | None:
        try:
            row = conn.execute(f"SELECT name FROM {table} WHERE id = ?", (ident,)).fetchone()
        except sqlite3.OperationalError:
            return None
        return row[0] if row is not None else None

    def cited(part: dict[str, Any], key: str) -> list[int]:
        ids: list[int] = []
        for name in ("new", "changed", "removed", "left", "restored"):
            ids += [i[key] if isinstance(i, dict) else i for i in part.get(name, [])]
        return ids[:NAMED_MAX]

    if "umas" in summary:
        part = summary["umas"]
        part["names"] = {str(i): n for i in cited(part, "card_id") if (n := ref_name("ref_uma_cards", i))}
    if "supports" in summary:
        part = summary["supports"]
        part["names"] = {str(i): n for i in cited(part, "support_card_id")
                         if (n := ref_name("ref_support_cards", i))}
    if "veterans" in summary:
        part = summary["veterans"]
        cards = {v.trained_chara_id: v.card_id for v in parsed.veterans or []}
        cards.update({r[0]: r[1] for r in conn.execute(
            "SELECT trained_chara_id, card_id FROM roster_veterans WHERE account_id = ? AND source <> ?",
            (account_id, captures.SOURCE))
            if r[0] not in cards})
        part["names"] = {str(i): n for i in cited(part, "trained_chara_id")
                         if i in cards and (n := ref_name("ref_uma_cards", cards[i]))}


def preview(conn: sqlite3.Connection, account_id: int, parsed: ParsedExport) -> dict[str, Any]:
    """Résumé des différences entre l'export et le roster du compte, sans rien écrire."""
    return _plan(conn, account_id, parsed).summary


def _write_veteran(conn: sqlite3.Connection, account_id: int, vet: Veteran, import_id: int) -> None:
    key = (account_id, vet.trained_chara_id)
    values = {
        "card_id": vet.card_id, "speed": vet.speed, "stamina": vet.stamina, "power": vet.power, "wiz": vet.wiz,
        "guts": vet.guts, **{f"apt_{k}": v for k, v in vet.aptitudes.items()},
        "running_style": vet.running_style, "rank": vet.rank, "rank_score": vet.rank_score,
        "chara_grade": vet.chara_grade, "rarity": vet.rarity, "talent_level": vet.talent_level,
        "scenario_id": vet.scenario_id, "fans": vet.fans, "wins": vet.wins, "locked": int(vet.locked),
        "created_at": vet.created_at, "fingerprint": vet.fingerprint(), "source": SOURCE, "import_id": import_id,
    }
    cols = list(values)
    conn.execute(
        f"INSERT INTO roster_veterans (account_id, trained_chara_id, {', '.join(cols)}) "
        f"VALUES (?, ?, {', '.join('?' for _ in cols)}) "
        f"ON CONFLICT (account_id, trained_chara_id) DO UPDATE SET "
        f"{', '.join(f'{c} = excluded.{c}' for c in cols)}, updated_at = {NOW}",
        (*key, *values.values()))
    for table in ("roster_veteran_skills", "roster_veteran_factors", "roster_veteran_ancestors",
                  "roster_veteran_saddles", "roster_veteran_deck"):
        conn.execute(f"DELETE FROM {table} WHERE account_id = ? AND trained_chara_id = ?", key)
    conn.executemany("INSERT INTO roster_veteran_skills VALUES (?, ?, ?, ?)",
                     [(*key, s.skill_id, s.level) for s in vet.skills])
    factors = [(*key, 0, f.factor_id, f.level) for f in vet.factors]
    saddles = [(*key, 0, s) for s in vet.saddles]
    for anc in vet.ancestors:
        factors += [(*key, anc.position_id, f.factor_id, f.level) for f in anc.factors]
        saddles += [(*key, anc.position_id, s) for s in anc.saddles]
    conn.executemany("INSERT OR IGNORE INTO roster_veteran_factors VALUES (?, ?, ?, ?, ?)", factors)
    conn.executemany("INSERT OR IGNORE INTO roster_veteran_saddles VALUES (?, ?, ?, ?)", saddles)
    conn.executemany("INSERT INTO roster_veteran_ancestors VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     [(*key, a.position_id, a.card_id, a.rank, a.rarity, a.talent_level, a.lender_viewer_id)
                      for a in vet.ancestors])
    conn.executemany("INSERT OR IGNORE INTO roster_veteran_deck VALUES (?, ?, ?, ?, ?, ?)",
                     [(*key, d.slot, d.support_card_id, d.limit_break_count, d.exp) for d in vet.deck])


def _upsert(conn: sqlite3.Connection, table: str, key_col: str, account_id: int, ident: int,
            values: dict[str, Any], import_id: int) -> None:
    values = {**values, "source": SOURCE, "import_id": import_id}
    cols = list(values)
    conn.execute(
        f"INSERT INTO {table} (account_id, {key_col}, {', '.join(cols)}) "
        f"VALUES (?, ?, {', '.join('?' for _ in cols)}) "
        f"ON CONFLICT (account_id, {key_col}) DO UPDATE SET "
        f"{', '.join(f'{c} = excluded.{c}' for c in cols)}, updated_at = {NOW}",
        (account_id, ident, *values.values()))


def apply(conn: sqlite3.Connection, account_id: int, parsed: ParsedExport, origin: str) -> dict[str, Any]:
    """Applique l'export au roster du compte dans la transaction ouverte par l'appelant et journalise l'import.
    origin : "sync" (script de synchronisation) ou "manual" (dépôt sur la page d'import)."""
    if origin not in ORIGINS:
        raise ValueError(f"Origine d'import inconnue : {origin!r} (attendu : sync ou manual)")
    plan = _plan(conn, account_id, parsed)
    import_id = int(conn.execute(
        "INSERT INTO roster_imports (account_id, origin, card_sha256, support_sha256, trained_sha256) "
        "VALUES (?, ?, ?, ?, ?)",
        (account_id, origin, parsed.hashes.get(CARD_FILE), parsed.hashes.get(SUPPORT_FILE),
         parsed.hashes.get(TRAINED_FILE))).lastrowid)
    for uma in plan.umas_upsert:
        _upsert(conn, "roster_umas", "card_id", account_id, uma.card_id, _uma_row(uma), import_id)
    conn.executemany("DELETE FROM roster_umas WHERE account_id = ? AND card_id = ?",
                     [(account_id, i) for i in plan.umas_remove])
    for card in plan.supports_upsert:
        _upsert(conn, "roster_supports", "support_card_id", account_id, card.support_card_id, _support_row(card),
                import_id)
    conn.executemany("DELETE FROM roster_supports WHERE account_id = ? AND support_card_id = ?",
                     [(account_id, i) for i in plan.supports_remove])
    for vet in plan.veterans_write:
        _write_veteran(conn, account_id, vet, import_id)
    conn.executemany(f"UPDATE roster_veterans SET left_at = {NOW}, import_id = ?, updated_at = {NOW} "
                     "WHERE account_id = ? AND trained_chara_id = ?",
                     [(import_id, account_id, i) for i in plan.veterans_left])
    conn.executemany(f"UPDATE roster_veterans SET left_at = NULL, import_id = ?, updated_at = {NOW} "
                     "WHERE account_id = ? AND trained_chara_id = ?",
                     [(import_id, account_id, i) for i in plan.veterans_restored])
    imported_at = conn.execute("SELECT imported_at FROM roster_imports WHERE id = ?", (import_id,)).fetchone()[0]
    if plan.capture_plan is not None:
        block = captures.apply_plan(conn, account_id, plan.capture_plan, import_id, imported_at)
        plan.summary["captures"] = {**block, "message": captures.message(
            len(block["replaced"]), len(block["unmatched"]), len(block["ambiguous"]), preview=False)}
    conn.execute("UPDATE roster_imports SET summary = ? WHERE id = ?",
                 (json.dumps(plan.summary, ensure_ascii=False), import_id))
    return {**plan.summary, "import_id": import_id, "imported_at": imported_at, "origin": origin}
