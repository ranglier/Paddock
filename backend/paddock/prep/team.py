"""Bloc « team » d'une préparation : l'équipe de Champions Meeting déduite des rattachements, sans saisie nouvelle.

Pour chaque candidate (ordre des positions), la vétérane retenue est le rattachement d'étiquette « candidate » d'une
de ses runs build. Plusieurs : le rattachement le plus récemment modifié, signalé (ambiguous) ; aucun choix selon une
valeur. Contrôle de fait : un même personnage deux fois dans l'équipe (règle du jeu donnée par le propriétaire du
projet : une uma ne figure qu'une fois dans une équipe). Contrat : docs/fr/preparations.md, « Bloc team ».
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from paddock.prep import common, rules

TEAM_SIZE = 3
KEEP_SKILLS_MAX = 20     # skills de la règle de conservation détaillés par vétérane de l'équipe
OTHERS_MAX = 10          # autres rattachements « candidate » listés pour une candidate ambiguë


def team_target(target: dict[str, Any]) -> dict[str, Any]:
    """Surface et catégorie de distance de la cible : description libre d'abord, sinon CM du référentiel."""
    desc = target.get("description") or {}
    cm = target.get("cm") or {}
    surface = desc.get("surface") or cm.get("surface")
    category = desc.get("distance_category")
    distance = desc.get("distance") or cm.get("distance")
    if category is None and isinstance(distance, int) and distance > 0:
        category = common.distance_category(distance)
    return {"surface": surface, "distance_category": category}


def _keep_skills(conn: sqlite3.Connection, keep_rule: list[dict[str, Any]], held: set[int],
                 names: common.Names) -> tuple[list[dict[str, Any]], int]:
    wanted: list[int] = []
    for cond in keep_rule:
        for skill_id in cond.get("skill_ids", []):
            if skill_id not in wanted:
                wanted.append(skill_id)
    covers = rules.covering(conn, held)
    out = []
    for skill_id in wanted[:KEEP_SKILLS_MAX]:
        item: dict[str, Any] = {"skill_id": skill_id, "name": names.skill(skill_id), "present": skill_id in covers}
        if skill_id in covers and covers[skill_id] != skill_id:
            item["held_as"] = {"skill_id": covers[skill_id], "name": names.skill(covers[skill_id])}
        out.append(item)
    return out, len(wanted)


class TeamReader:
    def __init__(self, conn: sqlite3.Connection, account_id: int, names: common.Names) -> None:
        self.conn = conn
        self.account_id = account_id
        self.names = names

    def chara(self, card_id: int | None) -> int | None:
        if card_id is None:
            return None
        row = self.conn.execute("SELECT chara_id FROM ref_uma_cards WHERE id = ?", (card_id,)).fetchone()
        return row["chara_id"] if row is not None else None

    def chara_name(self, chara_id: int) -> str | None:
        row = self.conn.execute("SELECT name FROM ref_characters WHERE id = ?", (chara_id,)).fetchone()
        return row["name"] if row is not None else None

    def veteran(self, link: sqlite3.Row, style: str | None, target: dict[str, Any],
                detail: bool) -> dict[str, Any] | None:
        """Vétérane retenue ; detail faux (candidates hors équipe) : identité, score et run seulement."""
        row = common.veteran_row(self.conn, self.account_id, link["trained_chara_id"])
        if row is None:
            return None
        summary = common.veteran_summary(row, self.names)
        out: dict[str, Any] = {
            "id": summary["id"], "card_id": summary["card_id"], "chara_id": self.chara(summary["card_id"]),
            "name": summary["name"], "title": summary["title"], "rank_score": summary["rank_score"],
            "provenance": summary["provenance"],
            "run": {"id": link["run_id"], "label": link["run_label"], "position": link["run_position"]},
        }
        if not detail:
            return out
        keys = [k for k in (target["surface"], target["distance_category"], style) if k]
        held = {r[0] for r in self.conn.execute("SELECT skill_id FROM roster_veteran_skills WHERE account_id = ? "
                                                "AND trained_chara_id = ?", (self.account_id, row["trained_chara_id"]))}
        keep, keep_total = _keep_skills(self.conn, json.loads(link["keep_rule_json"]), held, self.names)
        return {
            **out, "stats": summary["stats"], "aptitudes": {k: summary["aptitudes"].get(k) for k in keys},
            "status": summary["status"], "capture": summary["capture"], "created_at": summary["created_at"],
            "note": link["note"], "attached_at": link["created_at"], "attachment_updated_at": link["updated_at"],
            "keep_skills": keep, "keep_skills_total": keep_total,
        }

    def entry(self, cand: sqlite3.Row, target: dict[str, Any], detail: bool = True) -> dict[str, Any]:
        links = self.conn.execute(
            "SELECT v.*, r.label AS run_label, r.position AS run_position, r.keep_rule_json "
            "FROM prep_run_veterans v JOIN prep_runs r ON r.id = v.run_id "
            "WHERE r.candidate_id = ? AND r.account_id = ? AND v.account_id = ? AND r.kind = 'build' "
            "AND v.label = 'candidate' ORDER BY v.updated_at DESC, v.id DESC",
            (cand["id"], self.account_id, self.account_id)).fetchall()
        uma = self.names.uma(cand["card_id"]) or {}
        chosen = links[0] if links else None
        others = [{"veteran_id": r["trained_chara_id"], "run_id": r["run_id"], "updated_at": r["updated_at"]}
                  for r in links[1:] if r["trained_chara_id"] != chosen["trained_chara_id"]]
        others_total = len(others)
        return {
            "candidate": {"id": cand["id"], "card_id": cand["card_id"], "name": uma.get("name"),
                          "title": uma.get("title"), "role": cand["role"], "style": cand["style"],
                          "position": cand["position"]},
            "veteran": self.veteran(chosen, cand["style"], target, detail) if chosen is not None else None,
            "ambiguous": bool(others), "others": others[:OTHERS_MAX] if detail else [], "others_total": others_total,
        }

    def duplicates(self, members: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[int]]:
        by_chara: dict[int, list[dict[str, Any]]] = {}
        unknown = []
        for member in members:
            vet = member["veteran"]
            if vet is None:
                continue
            if vet["chara_id"] is None:
                unknown.append(vet["id"])
                continue
            by_chara.setdefault(vet["chara_id"], []).append(member)
        out = [{"chara_id": chara, "name": self.chara_name(chara),
                "veteran_ids": [m["veteran"]["id"] for m in group],
                "candidate_ids": [m["candidate"]["id"] for m in group]}
               for chara, group in by_chara.items() if len(group) > 1]
        return out, unknown


def team(conn: sqlite3.Connection, account_id: int, names: common.Names, prep_id: int,
         target: dict[str, Any]) -> dict[str, Any]:
    """Bloc team d'une préparation du compte (target : bloc target déjà construit de la préparation)."""
    goal = team_target(target)
    reader = TeamReader(conn, account_id, names)
    candidates = conn.execute("SELECT * FROM prep_candidates WHERE preparation_id = ? AND account_id = ? "
                              "ORDER BY position, id", (prep_id, account_id)).fetchall()
    entries = [reader.entry(c, goal, n < TEAM_SIZE) for n, c in enumerate(candidates)]
    members, extra = entries[:TEAM_SIZE], entries[TEAM_SIZE:]
    duplicates, unknown = reader.duplicates(members)
    return {
        "size": TEAM_SIZE, "target": goal, "members": members, "empty_slots": TEAM_SIZE - len(members),
        "extra": extra, "duplicates": duplicates, "chara_unknown": unknown,
        "rule": ("Déduit : par candidate (ordre des positions, trois au plus), le rattachement « candidate » d'une "
                 "run build ; plusieurs : le plus récemment modifié (ambiguous). duplicates : un même personnage "
                 "plusieurs fois parmi les vétéranes retenues (une uma ne figure qu'une fois dans une équipe)."),
    }
