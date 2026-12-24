"""Contrôle de deck d'une run (bloc deck_check) : des faits sur le deck saisi, hors indices de skills seuls.

Origine : un deck choisi sur les seuls indices de skills écarte toujours les cartes Pal et Group (elles n'en ont
aucun) et ne voit ni le niveau des cartes ni l'éveil de l'uma. Le bloc rassemble ces faits, déduits sans saisie
nouvelle du deck, du référentiel et du roster du compte. Chaque fait porte un niveau (info, ou notice quand il
s'écarte de l'attendu), un texte et sa source ; jamais de note, de classement ni de conseil.
Contrat : docs/fr/preparations.md, « Bloc deck_check ».
"""

from __future__ import annotations

import sqlite3
from typing import Any

from paddock.prep import common
from paddock.ref import conditions as ref_conditions
from paddock.ref import queries as ref_queries

DECK_SIZE = 6
KEEP_SKILLS_MAX = 20     # skills de la règle de conservation contrôlés
LOCKED_MAX = 10          # skills propres verrouillés listés
SCENARIO_CARDS_MAX = 6   # cartes reliées au scénario listées
EVENT_CARDS_SHOWN = 3    # cartes nommées par skill possible par événement (event_cards les porte toutes)
MAX_BYTES = 20_000       # taille du bloc au pire cas (mesurée par les tests)

# Étincelles roses de distance : groupe de facteur 31 à 34 = Sprint, Mile, Medium, Long (noms des facteurs de
# master.mdb ; même numérotation que distance_type ; statut : relevé sur les données).
PINK_DISTANCE_GROUPS = {31: "sprint", 32: "mile", 33: "medium", 34: "long"}
DISTANCE_LABELS = {"sprint": "Sprint", "mile": "Mile", "medium": "Medium", "long": "Long"}

SRC_DECK = "deck saisi dans la run (6 emplacements dans le jeu)"
SRC_SCENARIO = ("référentiel : lien scénario-carte déduit de master.mdb (single_mode_special_chara, "
                "support_card_data, support_card_group ; statut : relevé sur les données, non vérifié en jeu) ; "
                "niveaux : roster du compte")
SRC_RESTRICTED = "master.mdb, single_mode_restrict_support (statut : relevé sur les données)"
SRC_RD_RESTRICTIONS = ("Umamusume Global Reference Document, « Support Card Restrictions » (statut : document) ; "
                       "personnage des cartes : master.mdb")
SRC_CARD = ("roster du compte (niveau, niveau maximal selon le limit break : export du jeu) ; niveau de déblocage "
            "de l'effet unique : master.mdb, support_card_unique_effect")
SRC_TYPES = "référentiel : type des cartes (master.mdb)"
SRC_HINTS = ("indices : master.mdb, single_mode_hint_gain (identifiant exact du skill) ; skill propre : "
             "available_skill_set.need_rank comparé à l'éveil du roster (statut : lecture des données)")
SRC_POSITION = ("condition des skills : master.mdb, skill_data ; dépendance à la position : tirée des noms de "
                "variables de la condition (statut : lecture des données)")
SRC_LOCKED = "master.mdb, available_skill_set.need_rank ; éveil : roster du compte (statut : lecture des données)"
SRC_PARENT_ROSTER = ("lignée d'un vétéran du compte entraîné avec ce parent (export du jeu) ; catégorie de la cible : "
                     "description de la préparation, sinon course du CM ; groupe de facteur 31 à 34 = distance "
                     "(relevé sur les données)")
SRC_PARENT_UNKNOWN = ("lignée des vétérans du compte (aucune trace de ce parent) ; le relevé uma.moe gardé ne porte "
                      "pas les étincelles")

RULE = ("Faits déduits du deck saisi, du référentiel et du roster du compte, sans saisie nouvelle. level : info, ou "
        "notice quand le fait s'écarte de l'attendu (6 cartes, une carte du scénario, aucun conflit de personnage, "
        "carte à son niveau maximal, skill propre disponible, étincelle rose de la distance de la cible). Des constats "
        "sans note ni classement : le joueur décide.")


def keep_skill_ids(keep_rule: list[dict[str, Any]]) -> list[int]:
    """Skills nommés par la règle de conservation (skills_all, skills_count), dans l'ordre, sans doublon, bornés."""
    out: list[int] = []
    for cond in keep_rule:
        for skill_id in cond.get("skill_ids") or []:
            if skill_id not in out:
                out.append(skill_id)
    return out[:KEEP_SKILLS_MAX]


def _keep_total(keep_rule: list[dict[str, Any]]) -> int:
    return len({s for cond in keep_rule for s in cond.get("skill_ids") or []})


def _fact(code: str, notice: bool, text: str, source: str, **data: Any) -> dict[str, Any]:
    return {"code": code, "level": "notice" if notice else "info", "text": text, "source": source, **data}


class DeckChecker:
    def __init__(self, conn: sqlite3.Connection, account_id: int, names: common.Names) -> None:
        self.conn = conn
        self.account_id = account_id
        self.names = names

    # --- Lectures --------------------------------------------------------------------------------------------

    def _card(self, card_id: int) -> dict[str, Any]:
        row = self.conn.execute("SELECT name, chara_id, type_label, support_card_type, unique_effect_id "
                                "FROM ref_support_cards WHERE id = ?", (card_id,)).fetchone()
        return dict(row) if row is not None else {}

    def _owned(self, card_id: int) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT level, max_level, limit_break_count FROM roster_supports "
                                "WHERE account_id = ? AND support_card_id = ?", (self.account_id, card_id)).fetchone()
        return dict(row) if row is not None else None

    def _unlock_level(self, unique_effect_id: int | None) -> int | None:
        if not unique_effect_id:
            return None
        row = self.conn.execute("SELECT unlock_level FROM ref_support_card_unique_effects WHERE id = ?",
                                (unique_effect_id,)).fetchone()
        return row[0] if row is not None else None

    def _uma_chara(self, card_id: int | None) -> int | None:
        if card_id is None:
            return None
        row = self.conn.execute("SELECT chara_id FROM ref_uma_cards WHERE id = ?", (card_id,)).fetchone()
        return row[0] if row is not None else None

    def _talent(self, card_id: int | None) -> int | None:
        if card_id is None:
            return None
        row = self.conn.execute("SELECT talent_level FROM roster_umas WHERE account_id = ? AND card_id = ?",
                                (self.account_id, card_id)).fetchone()
        return row[0] if row is not None else None

    def _own_skills(self, card_id: int | None) -> list[sqlite3.Row]:
        if card_id is None:
            return []
        return self.conn.execute("SELECT skill_id, need_rank FROM ref_uma_card_skills WHERE card_id = ? "
                                 "AND retired_at IS NULL ORDER BY need_rank, skill_id", (card_id,)).fetchall()

    def _name(self, card_id: int, info: dict[str, Any]) -> str:
        return info.get("name") or f"carte {card_id}"

    # --- Faits -----------------------------------------------------------------------------------------------

    def deck_size(self, deck: list[dict[str, Any]]) -> dict[str, Any]:
        count, borrowed = len(deck), sum(d["source"] == "borrowed" for d in deck)
        return _fact("deck_size", count != DECK_SIZE,
                     f"{count} carte{'s' if count > 1 else ''} sur {DECK_SIZE}, dont {borrowed} empruntée"
                     f"{'s' if borrowed > 1 else ''}", SRC_DECK, count=count, expected=DECK_SIZE, borrowed=borrowed)

    def scenario_card(self, scenario_id: int | None, deck_ids: list[int]) -> dict[str, Any]:
        if scenario_id is None:
            return _fact("scenario_card", True, "Scénario non renseigné : carte du scénario non contrôlée",
                         SRC_SCENARIO, state="no_scenario", scenario_id=None, cards=[])
        linked_any = self.conn.execute("SELECT 1 FROM ref_scenario_cards LIMIT 1").fetchone() is not None
        if not common.ref_loaded(self.conn) or not linked_any:
            return _fact("scenario_card", False, "Lien scénario-carte absent du référentiel (master.mdb à importer)",
                         SRC_SCENARIO, state="unknown", scenario_id=scenario_id, cards=[])
        scenario = " ".join(((self.names.scenario(scenario_id) or {}).get("name") or f"scénario {scenario_id}")
                            .split())
        cards = []
        for item in ref_queries.scenario_cards(self.conn, scenario_id)[:SCENARIO_CARDS_MAX]:
            card_id = item["support_card_id"]
            cards.append({"support_card_id": card_id, "name": item["name"], "type_label": item["type_label"],
                          "in_deck": card_id in deck_ids, "owned": self._owned(card_id)})
        if not cards:
            return _fact("scenario_card", False, f"Aucune carte Pal ou Group reliée au scénario {scenario} dans le "
                         "référentiel", SRC_SCENARIO, state="none_linked", scenario_id=scenario_id, cards=[])
        present = [c for c in cards if c["in_deck"]]
        if present:
            names = ", ".join(c["name"] or f"carte {c['support_card_id']}" for c in present)
            return _fact("scenario_card", False, f"Carte du scénario {scenario} dans le deck : {names}", SRC_SCENARIO,
                         state="present", scenario_id=scenario_id, cards=cards)
        described = []
        for c in cards:
            owned = c["owned"]
            state = (f"possédée, niveau {owned['level']} sur {owned['max_level']}" if owned else "non possédée")
            described.append(f"{c['name'] or 'carte ' + str(c['support_card_id'])} ({state})")
        return _fact("scenario_card", True, f"Aucune carte Pal ou Group du scénario {scenario} dans le deck ; "
                     f"reliée(s) : {', '.join(described)}", SRC_SCENARIO, state="absent", scenario_id=scenario_id,
                     cards=cards)

    def restricted(self, scenario_id: int | None, deck_ids: list[int]) -> dict[str, Any] | None:
        if scenario_id is None:
            return None
        banned = [c for c in deck_ids if c in set(ref_queries.scenario_restricted_cards(self.conn, scenario_id))]
        if not banned:
            return None
        names = ", ".join(self._name(c, self._card(c)) for c in banned)
        return _fact("scenario_restricted", True, f"Carte interdite dans ce scénario : {names}", SRC_RESTRICTED,
                     cards=banned)

    def characters(self, deck_ids: list[int], uma_chara: int | None,
                   infos: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
        own = [c for c in deck_ids if uma_chara is not None and infos[c].get("chara_id") == uma_chara]
        if uma_chara is None:
            own_fact = _fact("own_character", False, "Personnage de l'uma inconnu du référentiel : non contrôlé",
                             SRC_RD_RESTRICTIONS, cards=[], checked=False)
        elif own:
            names = ", ".join(self._name(c, infos[c]) for c in own)
            own_fact = _fact("own_character", True, f"Carte du personnage de l'uma entraînée (inutilisable avec "
                             f"elle) : {names}", SRC_RD_RESTRICTIONS, cards=own, checked=True)
        else:
            own_fact = _fact("own_character", False, "Aucune carte du personnage de l'uma entraînée",
                             SRC_RD_RESTRICTIONS, cards=[], checked=True)
        by_chara: dict[int, list[int]] = {}
        for card in deck_ids:
            chara = infos[card].get("chara_id")
            if chara is not None:
                by_chara.setdefault(chara, []).append(card)
        groups = [{"chara_id": chara, "cards": cards} for chara, cards in by_chara.items() if len(cards) > 1]
        unknown = [c for c in deck_ids if infos[c].get("chara_id") is None]
        if groups:
            text = "Même personnage sur plusieurs cartes (une seule permise) : " + " ; ".join(
                ", ".join(self._name(c, infos[c]) for c in g["cards"]) for g in groups)
        else:
            text = "Aucun personnage en double dans le deck"
        if unknown:
            text += f" ({len(unknown)} carte(s) inconnue(s) du référentiel, non contrôlée(s))"
        return [own_fact, _fact("same_character", bool(groups), text, SRC_RD_RESTRICTIONS, groups=groups,
                                unknown=unknown)]

    def card(self, item: dict[str, Any], info: dict[str, Any]) -> dict[str, Any]:
        card_id, source = item["support_card_id"], item["source"]
        name = self._name(card_id, info)
        unlock = self._unlock_level(info.get("unique_effect_id"))
        base = {"support_card_id": card_id, "name": info.get("name"), "source_kind": source}
        if source == "borrowed":
            return _fact("card", False, f"{name} : empruntée, niveau non connu", SRC_CARD, **base, card_level=None,
                         max_level=None, gap=None, limit_break_count=None,
                         unique_effect=None if unlock is None else {"unlock_level": unlock, "unlocked": None})
        owned = self._owned(card_id)
        if owned is None:
            return _fact("card", True, f"{name} : déclarée possédée mais absente du roster", SRC_CARD, **base,
                         card_level=None, max_level=None, gap=None, limit_break_count=None, unique_effect=None)
        level, maximum = owned["level"], owned["max_level"]
        gap = max(maximum - level, 0) if maximum is not None else None
        text = f"{name} : niveau {level} sur {maximum} (LB{owned['limit_break_count']})"
        if gap:
            text += f", {gap} niveau{'x' if gap > 1 else ''} sous le maximum"
        unique = None
        if unlock is not None:
            unique = {"unlock_level": unlock, "unlocked": level >= unlock}
            text += (f" ; effet unique débloqué (niveau {unlock})" if unique["unlocked"]
                     else f" ; effet unique verrouillé jusqu'au niveau {unlock}")
        notice = bool(gap) or (unique is not None and not unique["unlocked"])
        return _fact("card", notice, text, SRC_CARD, **base, card_level=level, max_level=maximum, gap=gap,
                     limit_break_count=owned["limit_break_count"], unique_effect=unique)

    def types(self, deck_ids: list[int], infos: dict[int, dict[str, Any]]) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for card in deck_ids:
            label = infos[card].get("type_label") or "inconnu"
            counts[label] = counts.get(label, 0) + 1
        text = ", ".join(f"{label} {n}" for label, n in counts.items()) or "deck vide"
        return _fact("types", False, f"Types : {text}", SRC_TYPES, counts=counts)

    def _event_text(self, cards: list[int]) -> str:
        shown = ", ".join(self._name(c, self._card(c)) for c in cards[:EVENT_CARDS_SHOWN])
        more = len(cards) - EVENT_CARDS_SHOWN
        named = f" ({shown}{f' et {more} de plus' if more > 0 else ''})" if cards else ""
        return f" ; indice possible par événement sur {len(cards)} carte{'s' if len(cards) > 1 else ''}{named}"

    def keep_skills(self, keep_rule: list[dict[str, Any]], deck_ids: list[int], talent: int | None,
                    own: dict[int, int], with_events: bool = True) -> list[dict[str, Any]]:
        out = []
        skill_ids = keep_skill_ids(keep_rule)
        meta = ref_queries.event_skills_meta(self.conn)
        fetched = with_events and meta["state"] == "fetched"
        absent = (" (événements de carte non renseignés)" if meta["state"] != "fetched"
                  else " (événements de carte non repris)")
        events = ref_queries.deck_event_skills(self.conn, deck_ids, skill_ids) if fetched else {}
        source = SRC_HINTS
        if fetched:
            day = "/".join(reversed(meta["read_at"][:10].split("-")))
            source += f" ; événements : GameTora (statut : guide, relevé du {day})"
        for skill_id in skill_ids:
            hinted = {r[0] for r in self.conn.execute(
                "SELECT DISTINCT card_id FROM ref_support_card_hints WHERE skill_id = ? AND retired_at IS NULL",
                (skill_id,))}
            cards = [c for c in deck_ids if c in hinted]
            name = self.names.skill(skill_id) or f"skill {skill_id}"
            text = f"{name} : indice sur {len(cards)} carte{'s' if len(cards) > 1 else ''} du deck"
            event_cards = events.get(skill_id, []) if fetched else None
            text += self._event_text(event_cards) if fetched else absent
            own_skill = None
            if skill_id in own:
                rank = own[skill_id]
                available = None if talent is None else (rank or 0) <= talent
                own_skill = {"need_rank": rank, "available": available}
                if available is None:
                    text += f" ; skill propre de l'uma au rang {rank}, éveil inconnu (uma absente du roster)"
                elif available:
                    text += f" ; skill propre de l'uma (rang {rank}), disponible à l'éveil {talent}"
                else:
                    text += f" ; skill propre de l'uma au rang {rank}, verrouillé à l'éveil actuel {talent}"
            out.append(_fact("keep_skill", own_skill is not None and own_skill["available"] is False, text,
                             source, skill_id=skill_id, name=self.names.skill(skill_id), hint_cards=cards,
                             event_cards=event_cards, own_skill=own_skill))
        return out

    def keep_position(self, keep_rule: list[dict[str, Any]]) -> dict[str, Any] | None:
        """Skills de la règle de conservation dont la condition porte sur la position ; None s'il n'y en a pas."""
        skills = []
        for skill_id in keep_skill_ids(keep_rule):
            flags = self.names.skill_condition(skill_id)["flags"] or {}
            names = set(flags.get("depends_on_position") or [])
            if not names:
                continue
            terms = [f"{t[0]}{t[1]}{t[2]}" for pre, cond in ref_queries.skill_blocks(self.conn, skill_id)
                     for branch in ref_conditions.effective_branches(pre, cond) for t in branch
                     if isinstance(t, tuple) and t[0] in names]
            skills.append({"skill_id": skill_id, "name": self.names.skill(skill_id),
                           "terms": list(dict.fromkeys(terms)), "in_all_cases": flags["position_in_all_cases"]})
        if not skills:
            return None
        shown = ", ".join(f"{s['name'] or 'skill ' + str(s['skill_id'])} "
                          f"({'' if s['in_all_cases'] else 'dans un des cas : '}{', '.join(s['terms'])})"
                          for s in skills)
        return _fact("keep_position", False, "Skills de la règle de conservation dont la condition dépend de la "
                     f"position : {shown}", SRC_POSITION, skills=skills)

    def locked(self, talent: int | None, own_rows: list[sqlite3.Row]) -> dict[str, Any]:
        if talent is None:
            return _fact("locked_skills", False, "Éveil de l'uma inconnu (uma absente du roster) : skills propres "
                         "verrouillés non contrôlés", SRC_LOCKED, talent_level=None, skills=[], total=0)
        locked = [r for r in own_rows if (r["need_rank"] or 0) > talent]
        skills = [{"skill_id": r["skill_id"], "name": self.names.skill(r["skill_id"]), "need_rank": r["need_rank"]}
                  for r in locked[:LOCKED_MAX]]
        if not locked:
            text = f"Aucun skill propre verrouillé à l'éveil {talent}"
        else:
            text = f"Skills propres verrouillés à l'éveil actuel {talent} : " + ", ".join(
                f"{s['name'] or 'skill ' + str(s['skill_id'])} (rang {s['need_rank']})" for s in skills)
        return _fact("locked_skills", bool(locked), text, SRC_LOCKED, talent_level=talent, skills=skills,
                     total=len(locked))

    def borrowed_parent(self, lent: dict[str, Any] | None, category: str | None) -> dict[str, Any] | None:
        if not lent:
            return None
        used = common.used_lender(lent)
        lender, who = common.lender_number(used["lender_id"]), used["label"]
        row = None
        if lender:
            sql = ("SELECT a.trained_chara_id, a.position_id, a.card_id, v.created_at FROM roster_veteran_ancestors a "
                   "JOIN roster_veterans v ON v.account_id = a.account_id AND v.trained_chara_id = a.trained_chara_id "
                   "WHERE a.account_id = ? AND a.lender_viewer_id = ? AND a.position_id IN (10, 20)")
            params: list[Any] = [self.account_id, lender]
            if used["card_id"] is not None:
                sql += " AND a.card_id = ?"
                params.append(used["card_id"])
            row = self.conn.execute(sql + " ORDER BY v.created_at DESC, a.trained_chara_id DESC LIMIT 1",
                                    params).fetchone()
        target = DISTANCE_LABELS.get(category or "", None)
        if row is None:
            return _fact("borrowed_parent", False, f"Étincelle rose du parent emprunté inconnue, {who} : aucun "
                         "vétéran du compte entraîné avec ce parent", SRC_PARENT_UNKNOWN, state="unknown", lender=who,
                         target_category=category, pink=None, observed_at=None)
        pink = []
        for (factor_id,) in self.conn.execute(
                "SELECT factor_id FROM roster_veteran_factors WHERE account_id = ? AND trained_chara_id = ? "
                "AND position_id = ? ORDER BY factor_id", (self.account_id, row["trained_chara_id"],
                                                           row["position_id"])):
            info = self.names.factor(factor_id)
            if info is not None and info["factor_type"] == common.PINK_FACTOR_TYPE:
                pink.append({"factor_id": factor_id, "name": info["name"], "stars": info["rarity"],
                             "distance": PINK_DISTANCE_GROUPS.get(info["group_id"])})
        shown = ", ".join(f"{p['name']} {p['stars']}★" for p in pink) or "aucune"
        base = {"lender": who, "target_category": category, "pink": pink, "observed_at": row["created_at"]}
        if category is None:
            return _fact("borrowed_parent", False, f"Étincelle rose du parent emprunté, {who} : {shown} ; "
                         "distance de la cible inconnue", SRC_PARENT_ROSTER, state="unknown_target", **base)
        match = any(p["distance"] == category for p in pink)
        text = (f"Étincelle rose du parent emprunté, {who} : {shown} ; {'' if match else 'pas '}{target} (distance "
                "de la cible)")
        return _fact("borrowed_parent", not match, text, SRC_PARENT_ROSTER, state="match" if match else "other",
                     **base)

    # --- Bloc ------------------------------------------------------------------------------------------------

    def check(self, run: dict[str, Any], card_id: int | None, distance_category: str | None,
              with_events: bool = True) -> dict[str, Any]:
        """run : scenario_id, deck, keep_rule (stockés), parents ; card_id : uma entraînée par la run. with_events :
        faux pour une run trop lourde, les skills d'événements ne sont alors pas repris (et le texte le dit)."""
        deck = run["deck"]
        deck_ids = [d["support_card_id"] for d in deck]
        infos = {c: self._card(c) for c in deck_ids}
        uma_chara = self._uma_chara(card_id)
        talent = self._talent(card_id)
        own_rows = self._own_skills(card_id)
        facts = [self.deck_size(deck), self.scenario_card(run["scenario_id"], deck_ids)]
        banned = self.restricted(run["scenario_id"], deck_ids)
        if banned:
            facts.append(banned)
        facts += self.characters(deck_ids, uma_chara, infos)
        facts += [self.card(item, infos[item["support_card_id"]]) for item in deck]
        facts.append(self.types(deck_ids, infos))
        facts += self.keep_skills(run["keep_rule"], deck_ids, talent,
                                  {r["skill_id"]: r["need_rank"] for r in own_rows}, with_events)
        position = self.keep_position(run["keep_rule"])
        if position:
            facts.append(position)
        facts.append(self.locked(talent, own_rows))
        parent = self.borrowed_parent((run.get("parents") or {}).get("borrowed"), distance_category)
        if parent:
            facts.append(parent)
        return {
            "uma": {"card_id": card_id, "chara_id": uma_chara, "talent_level": talent},
            "scenario_id": run["scenario_id"], "target_category": distance_category,
            "notices": sum(f["level"] == "notice" for f in facts), "facts": facts,
            "keep_skills_total": _keep_total(run["keep_rule"]), "summary": False, "rule": RULE,
        }


def shorten(block: dict[str, Any], run_id: int) -> dict[str, Any]:
    """Résumé pour la lecture d'une préparation (budget de get) : nombre de faits notice par code."""
    codes: dict[str, int] = {}
    for fact in block["facts"]:
        if fact["level"] == "notice":
            codes[fact["code"]] = codes.get(fact["code"], 0) + 1
    return {"summary": True, "notices": block["notices"], "notice_codes": codes, "facts_total": len(block["facts"]),
            "more": f"contrôles du deck en entier : get (kind preparation, id run:{run_id})"}
