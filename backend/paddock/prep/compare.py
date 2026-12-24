"""run_compare : vétérans rattachés à une run face à ses cibles de stats et à sa règle de conservation.

Des faits : valeurs, écarts, conditions remplies ou non, skills attendus présents ou absents. Aucun score global,
aucun classement ; ordre de sortie : date de rattachement.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from paddock.prep import common, model, rules
from paddock.races import field


def expected_skills(purchases: list[dict[str, Any]], keep_rule: list[dict[str, Any]],
                    names: common.Names) -> list[dict[str, Any]]:
    found: dict[int, list[str]] = {}
    for purchase in sorted(purchases, key=lambda p: p["rank"]):
        for skill in purchase["skills"]:
            found.setdefault(skill["skill_id"], [])
            if "purchases" not in found[skill["skill_id"]]:
                found[skill["skill_id"]].append("purchases")
    for cond in keep_rule:
        for skill_id in cond.get("skill_ids", []):
            found.setdefault(skill_id, [])
            if "keep_rule" not in found[skill_id]:
                found[skill_id].append("keep_rule")
    return [{"skill_id": s, "name": names.skill(s), "from": origin} for s, origin in found.items()]


def _present(skill: dict[str, Any], covers: dict[int, int], names: common.Names) -> dict[str, Any]:
    """Skill attendu présent ; held_as quand le vétéran le tient par un niveau supérieur (double, doré)."""
    out = {"skill_id": skill["skill_id"], "name": skill["name"]}
    holder = covers[skill["skill_id"]]
    if holder != skill["skill_id"]:
        out["held_as"] = {"skill_id": holder, "name": names.skill(holder)}
    return out


def run_compare(conn: sqlite3.Connection, account_id: int, run_id: Any, offset: int, limit: int) -> dict[str, Any]:
    row = model.run_row(conn, account_id, run_id)
    reader = model.Reader(conn, account_id)
    names = reader.names
    targets = json.loads(row["stat_targets_json"])
    keep_rule = json.loads(row["keep_rule_json"])
    expected = expected_skills(json.loads(row["purchases_json"]), keep_rule, names)
    card_id = row["candidate_card_id"] if row["kind"] == "build" else row["card_id"]
    total = conn.execute("SELECT COUNT(*) FROM prep_run_veterans WHERE run_id = ? AND account_id = ?",
                         (row["id"], account_id)).fetchone()[0]
    links = conn.execute("SELECT * FROM prep_run_veterans WHERE run_id = ? AND account_id = ? "
                         "ORDER BY created_at, id LIMIT ? OFFSET ?",
                         (row["id"], account_id, limit, offset)).fetchall()
    items = []
    for link in links:
        facts = rules.veteran_facts(conn, account_id, link["trained_chara_id"], names)
        stats = {}
        for stat in common.STATS:
            value = facts["stats"][stat] if facts else None
            target = targets.get(stat)
            gap = value - target if value is not None and target is not None else None
            stats[stat] = {"value": value, "target": target, "gap": gap}
        results = [{"index": i, **rules.evaluate(cond, facts)} for i, cond in enumerate(keep_rule)]
        covers = facts["covers"] if facts else {}
        present = [s for s in expected if s["skill_id"] in covers]
        absent = [s for s in expected if facts and s["skill_id"] not in covers]
        items.append({
            "veteran_id": link["trained_chara_id"], "label": link["label"], "label_text": model.LABELS[link["label"]],
            "note": link["note"], "revision": link["revision"], "attached_at": link["created_at"],
            "found": facts is not None,
            "veteran": common.veteran_summary(facts["row"], names) if facts else None,
            "stats": stats, "rule": results, "rule_satisfied": rules.satisfied(results),
            "skills": {"present": [_present(s, covers, names) for s in present],
                       "absent": [{"skill_id": s["skill_id"], "name": s["name"]} for s in absent]},
        })
    return {
        "run": {"id": row["id"], "kind": row["kind"], "label": row["label"], "card_id": card_id,
                "uma": names.uma(card_id), "candidate_id": row["candidate_id"],
                "preparation_id": row["preparation_id"]},
        "stat_targets": targets,
        "opponents": field.for_run(conn, account_id, row["preparation_id"]),
        "keep_rule": [rules.decorate(c, names) for c in keep_rule],
        "expected_skills": expected,
        "unique_chain": reader.unique_chain(row, card_id),
        "veterans": {"items": items, "total": total, "offset": offset, "limit": limit},
        "freshness": reader.freshness(),
    }
