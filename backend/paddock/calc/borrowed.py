"""Parent emprunté à un autre joueur : résolution de son personnage, de ses deux parents et de leurs victoires.

Ordre de résolution (le premier qui aboutit l'emporte) :
1. roster : lignée d'un vétéran du compte entraîné avec ce même parent (ancêtre en position 10 ou 20 portant
   l'identifiant du prêteur, ses parents en 11-12 ou 21-22) ; aucun appel réseau ;
2. uma.moe : parent partagé actuel du prêteur, relevé gardé localement (paddock.umamoe.lender) ; un appel par
   prêteur au plus, seulement par l'outil calc, si la recherche uma.moe est configurée ;
3. déclaration : parent décrit à la main (argument declared), marqué comme tel.
Chaque élément manquant (personnage d'un grand-parent, victoires) est rendu inconnu : le calcul donne alors une
fourchette (paddock.calc.affinity.affinity_range).
"""

from __future__ import annotations

import sqlite3
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from paddock.core.vocab import STATUSES
from paddock.umamoe import client as umamoe
from paddock.umamoe import lender as remote

# Relevé uma.moe obtenu par l'outil calc pendant l'appel en cours (la transaction de lecture de l'outil ne voit pas
# l'écriture faite à part) : {"record": …} ou {"error": "message"}.
FETCHED: ContextVar[dict[str, Any] | None] = ContextVar("paddock_borrowed_fetched", default=None)

SPEC_KEYS = ("lender_id", "card_id", "declared", "refresh", "fetch")
LENDER_MAX_DIGITS = 20
DECLARED_STATUS = {"status": "declared", "status_label": "déclaré (saisie, non vérifié)"}
ROSTER_LABEL = "Lignée d'un vétéran du compte entraîné avec ce parent (export du jeu)"
DECLARED_LABEL = "Parent décrit dans l'appel (saisie de Claude ou du joueur), non vérifié"


class UnresolvedParent(LookupError):
    """Aucune source ne connaît ce parent. player : phrase pour le joueur, le message reste technique (Claude)."""
    player = ("Lignée du parent emprunté encore inconnue de Paddock, {who} : aucune vétérane du roster entraînée avec "
              "lui, aucun relevé uma.moe utilisable. Claude peut faire ce relevé ; l'affinité sera alors calculée.")


class SeveralParents(ValueError):
    """Le roster connaît plusieurs parents de ce prêteur et la carte n'est pas précisée."""
    player = ("Plusieurs parents connus dans le roster, {who} : l'uma du parent emprunté reste à préciser "
              "dans la run.")


def _int(value: Any, name: str) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(f"{name} : entier attendu")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} : entier attendu") from None


def lender_key(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("borrowed.lender_id : identifiant de joueur en chiffres attendu")
    text = str(value).strip()
    if not (text.isascii() and text.isdigit() and len(text) <= LENDER_MAX_DIGITS) or not 0 < int(text) < 2 ** 63:
        raise ValueError("borrowed.lender_id : identifiant de joueur en chiffres attendu")
    return str(int(text))


def parse_spec(value: Any) -> dict[str, Any]:
    """{"lender_id", "card_id", "declared", "refresh", "fetch"} validé."""
    if not isinstance(value, dict):
        raise ValueError("borrowed : objet {lender_id, card_id, declared, refresh, fetch} attendu")
    extra = sorted(set(value) - set(SPEC_KEYS))
    if extra:
        raise ValueError(f"borrowed : champs inconnus {', '.join(extra)}")
    spec = {"lender_id": lender_key(value.get("lender_id")), "card_id": _int(value.get("card_id"), "borrowed.card_id"),
            "declared": value.get("declared"), "refresh": value.get("refresh") is True,
            "fetch": value.get("fetch") is not False}
    if spec["lender_id"] is None and spec["declared"] is None:
        raise ValueError("borrowed : lender_id (identifiant du prêteur) ou declared (parent décrit) obligatoire")
    return spec


# --- Personnages -----------------------------------------------------------------------------------------------

def _ref_chara(conn: sqlite3.Connection, card_id: int | None) -> int | None:
    """Personnage d'une carte présente dans le référentiel, sinon None (carte inconnue)."""
    if card_id is None:
        return None
    row = conn.execute("SELECT chara_id FROM ref_uma_cards WHERE id = ?", (card_id,)).fetchone()
    return int(row[0]) if row and row[0] is not None else None


def _roster_chara(conn: sqlite3.Connection, card_id: int) -> int:
    from paddock.calc.loaders import chara_of_card
    return chara_of_card(conn, card_id)


# --- 1. Roster -------------------------------------------------------------------------------------------------

def _saddles(conn: sqlite3.Connection, account_id: int, trained_id: int, position: int) -> list[int]:
    return [r[0] for r in conn.execute(
        "SELECT saddle_id FROM roster_veteran_saddles WHERE account_id = ? AND trained_chara_id = ? "
        "AND position_id = ? ORDER BY rowid", (account_id, trained_id, position))]


def from_roster(conn: sqlite3.Connection, account_id: int, lender: str,
                card_id: int | None) -> tuple[dict[str, Any], dict[str, Any]] | str:
    """(parent, provenance) lus dans la lignée des vétérans du compte, ou la raison de l'échec (texte)."""
    sql = ("SELECT a.trained_chara_id, a.position_id, a.card_id, v.created_at FROM roster_veteran_ancestors a "
           "JOIN roster_veterans v ON v.account_id = a.account_id AND v.trained_chara_id = a.trained_chara_id "
           "WHERE a.account_id = ? AND a.lender_viewer_id = ? AND a.position_id IN (10, 20)")
    params: list[Any] = [account_id, int(lender)]
    rows = conn.execute(sql, params).fetchall()
    if not rows:
        return "aucun vétéran du compte entraîné avec un parent de ce prêteur"
    cards = sorted({r["card_id"] for r in rows})
    if card_id is not None:
        rows = [r for r in rows if r["card_id"] == card_id]
        if not rows:
            return f"aucun parent de carte {card_id} de ce prêteur dans la lignée des vétérans (cartes vues : " \
                   f"{', '.join(map(str, cards))})"
    elif len(cards) > 1:
        raise SeveralParents(f"Prêteur {lender} : plusieurs parents connus dans le roster (cartes "
                         f"{', '.join(map(str, cards))}) : préciser borrowed.card_id")
    variants: dict[tuple, dict[str, Any]] = {}
    for r in rows:
        vet, pos = r["trained_chara_id"], r["position_id"]
        lineage = {a["position_id"]: a["card_id"] for a in conn.execute(
            "SELECT position_id, card_id FROM roster_veteran_ancestors WHERE account_id = ? AND trained_chara_id = ? "
            "AND position_id IN (?, ?)", (account_id, vet, pos + 1, pos + 2))}
        gps = [(lineage[p], _saddles(conn, account_id, vet, p)) for p in (pos + 1, pos + 2) if p in lineage]
        wins = _saddles(conn, account_id, vet, pos)
        signature = (r["card_id"], tuple(sorted(wins)), tuple((c, tuple(sorted(w))) for c, w in gps))
        entry = variants.setdefault(signature, {"card_id": r["card_id"], "wins": wins, "gps": gps, "veterans": [],
                                                "observed_at": r["created_at"]})
        entry["veterans"].append(vet)
        entry["observed_at"] = max(entry["observed_at"], r["created_at"])
    chosen = max(variants.values(), key=lambda e: (e["observed_at"], max(e["veterans"])))
    parent = {"chara_id": _roster_chara(conn, chosen["card_id"]), "wins": chosen["wins"],
              "grandparents": [{"chara_id": _roster_chara(conn, c), "wins": w} for c, w in chosen["gps"]]}
    notes = []
    if len(variants) > 1:
        notes.append(f"{len(variants)} versions différentes de ce parent dans la lignée des vétérans (le prêteur l'a "
                     "changé) : la plus récente est retenue.")
    if len(chosen["gps"]) < 2:
        notes.append("Lignée du parent incomplète dans l'export : grand-parent(s) absent(s).")
    provenance = {
        "source": "roster", "source_label": ROSTER_LABEL, "status": "verified_in_game",
        "status_label": STATUSES["verified_in_game"] + " (données de l'export du jeu)",
        "date": chosen["observed_at"], "date_meaning": "date de la run du vétéran qui a utilisé ce parent",
        "card_id": chosen["card_id"], "grandparent_card_ids": [c for c, _ in chosen["gps"]],
        "from_veterans": sorted(chosen["veterans"]), "variants": len(variants), "notes": notes,
    }
    return parent, provenance


# --- 2. uma.moe -------------------------------------------------------------------------------------------------

def from_umamoe(conn: sqlite3.Connection, record: dict[str, Any] | None,
                card_id: int | None) -> tuple[dict[str, Any], dict[str, Any]] | str:
    if record is None:
        return "aucun relevé gardé"
    when = record.get("fetched_at")
    if record["outcome"] != "ok":
        return f"relevé du {when} inexploitable : {record['message']} (nouvel essai : refresh)"
    if card_id is not None and record["card_id"] != card_id:
        return (f"le parent partagé visible sur uma.moe le {when} est la carte {record['card_id']}, pas {card_id} "
                "(le prêteur l'a peut-être changé)")
    chara = _ref_chara(conn, record["card_id"])
    if chara is None:
        return f"carte {record['card_id']} renvoyée par uma.moe inconnue du référentiel : relevé ignoré"
    notes, missing = [remote.UNDOCUMENTED], []
    grandparents = []
    for side, label in (("left", "grand-parent 1"), ("right", "grand-parent 2")):
        gcard = record.get(f"{side}_card_id")
        gchara = _ref_chara(conn, gcard)
        if gchara is None:
            missing.append(f"personnage du {label} du parent emprunté"
                           + (f" (carte {gcard} inconnue du référentiel)" if gcard else ""))
        wins = (record.get("wins") or {}).get(side)
        if wins is None:
            missing.append(f"victoires du {label} du parent emprunté")
        grandparents.append({"chara_id": gchara, "wins": wins})
    wins = (record.get("wins") or {}).get("main")
    if wins is None:
        missing.append("victoires du parent emprunté")
    if remote.is_stale(record):
        notes.append(f"Relevé de plus de {remote.FRESH_FOR.days} jours : nouveau relevé sur demande (refresh).")
    from_search = record.get("route") == umamoe.SEARCH_ROUTE
    provenance = {
        "source": "umamoe", "source_label": remote.source_label(record), "status": remote.STATUS,
        "status_label": STATUSES[remote.STATUS], "date": when,
        "date_meaning": "date de la recherche sur uma.moe" if from_search else "date du relevé sur uma.moe",
        "url": None if from_search else umamoe.BASE_URL + umamoe.PROFILE_ROUTE.format(account_id=record["lender_id"]),
        "route_documented": True, "fields_documented": False,
        "card_id": record["card_id"], "grandparent_card_ids": [record.get("left_card_id"),
                                                               record.get("right_card_id")],
        "missing": missing, "notes": notes,
    }
    return {"chara_id": chara, "wins": wins, "grandparents": grandparents}, provenance


# --- 3. Déclaration ----------------------------------------------------------------------------------------------

def _declared_wins(value: Any, name: str) -> list[int] | None:
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > remote.WINS_MAX:
        raise ValueError(f"{name} : liste d'identifiants de victoires (win_saddle) attendue")
    return [_int(v, name) for v in value]


def from_declared(conn: sqlite3.Connection, declared: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    if not isinstance(declared, dict):
        raise ValueError("borrowed.declared : objet {card_id, wins, grandparents} attendu")
    extra = sorted(set(declared) - {"card_id", "wins", "grandparents"})
    if extra:
        raise ValueError(f"borrowed.declared : champs inconnus {', '.join(extra)}")
    card = _int(declared.get("card_id"), "borrowed.declared.card_id")
    if card is None:
        raise ValueError("borrowed.declared.card_id : carte du parent emprunté obligatoire")
    chara = _ref_chara(conn, card)
    if chara is None:
        raise ValueError(f"borrowed.declared.card_id : carte {card} inconnue du référentiel")
    missing = []
    wins = _declared_wins(declared.get("wins"), "borrowed.declared.wins")
    if wins is None:
        missing.append("victoires du parent emprunté")
    raw_gps = declared.get("grandparents") or []
    if not isinstance(raw_gps, list) or len(raw_gps) > 2:
        raise ValueError("borrowed.declared.grandparents : liste de deux objets {card_id, wins} au plus")
    grandparents, gcards = [], []
    for index in range(2):
        gp = raw_gps[index] if index < len(raw_gps) else {}
        if not isinstance(gp, dict) or set(gp) - {"card_id", "wins"}:
            raise ValueError("borrowed.declared.grandparents : objets {card_id, wins} attendus")
        name = f"borrowed.declared.grandparents[{index}]"
        gcard = _int(gp.get("card_id"), f"{name}.card_id")
        gchara = _ref_chara(conn, gcard)
        if gcard is not None and gchara is None:
            raise ValueError(f"{name}.card_id : carte {gcard} inconnue du référentiel")
        if gchara is None:
            missing.append(f"personnage du grand-parent {index + 1} du parent emprunté")
        gwins = _declared_wins(gp.get("wins"), f"{name}.wins")
        if gwins is None:
            missing.append(f"victoires du grand-parent {index + 1} du parent emprunté")
        grandparents.append({"chara_id": gchara, "wins": gwins})
        gcards.append(gcard)
    provenance = {"source": "declared", "source_label": DECLARED_LABEL, **DECLARED_STATUS, "date": None,
                  "card_id": card, "grandparent_card_ids": gcards, "missing": missing, "notes": []}
    return {"chara_id": chara, "wins": wins, "grandparents": grandparents}, provenance


# --- Résolution ---------------------------------------------------------------------------------------------------

def resolve(conn: sqlite3.Connection, account_id: int, value: Any,
            fetched: dict[str, Any] | None = None) -> dict[str, Any]:
    """{"parent": pour affinity_range, "provenance": source, date, statut, ce qui manque, essais}. Lève LookupError si
    aucune source n'aboutit. Aucun appel réseau : un relevé fait par l'outil calc arrive par fetched."""
    spec = parse_spec(value)
    lender, card = spec["lender_id"], spec["card_id"]
    tried: list[dict[str, str]] = []
    found = None
    if lender is not None:
        outcome = from_roster(conn, account_id, lender, card)
        if isinstance(outcome, str):
            tried.append({"source": "roster", "result": outcome})
        else:
            found = outcome
        if found is None:
            record = (fetched or {}).get("record") or remote.read_cached(conn, account_id, lender)
            outcome = from_umamoe(conn, record, card)
            if isinstance(outcome, str):
                error = (fetched or {}).get("error")
                tried.append({"source": "umamoe", "result": f"{error} ; {outcome}" if error else outcome})
            else:
                found = outcome
    if found is None and spec["declared"] is not None:
        found = from_declared(conn, spec["declared"])
    if found is None:
        detail = " ; ".join(f"{t['source']} : {t['result']}" for t in tried)
        raise UnresolvedParent(f"Parent emprunté non résolu ({detail}). Décrire le parent dans borrowed.declared "
                               "(card_id, wins, grandparents) ou activer la recherche uma.moe.")
    parent, provenance = found
    provenance.setdefault("missing", [])
    if provenance["source"] == "roster" and len(parent["grandparents"]) < 2:
        provenance["missing"].append("grand-parent(s) du parent emprunté absent(s) de la lignée")
    if provenance["source"] == "umamoe" and (fetched or {}).get("record") is not None:
        provenance["notes"].append("Relevé fait pendant cet appel (un appel compté dans le plafond horaire).")
    return {"parent": parent, "provenance": {"lender_id": lender, "requested_card_id": card, **provenance,
                                             "tried": tried}}


def prefetch(conn: sqlite3.Connection, account_id: int, value: Any, db_path: Path | None) -> dict[str, Any] | None:
    """Appel à uma.moe si, et seulement si : prêteur désigné, fetch non refusé, recherche configurée, et refresh
    demandé ou ni lignée dans le roster ni relevé gardé (un relevé inexploitable bloque l'appel un jour).
    Renvoie {"record": …}, {"error": …} ou None (aucun appel)."""
    try:
        spec = parse_spec(value)
    except ValueError:
        return None
    lender = spec["lender_id"]
    if lender is None or db_path is None or not spec["fetch"]:
        return None
    if not spec["refresh"]:
        if not isinstance(from_roster_safe(conn, account_id, lender, spec["card_id"]), str):
            return None
        cached = remote.read_cached(conn, account_id, lender)
        if cached is not None and not remote.retry_allowed(cached):
            return None
    if not remote.remote_enabled(db_path):
        return {"error": "recherche uma.moe coupée ou clé absente (Administration > Réglages)"}
    try:
        return {"record": remote.fetch(db_path, account_id, lender)}
    except umamoe.UmamoeError as exc:
        return {"error": str(exc)}


def from_roster_safe(conn: sqlite3.Connection, account_id: int, lender: str, card: int | None) -> Any:
    try:
        return from_roster(conn, account_id, lender, card)
    except ValueError:
        return ()   # plusieurs cartes : le roster connaît le prêteur, l'outil demandera card_id


def summary(result: dict[str, Any], provenance: dict[str, Any] | None) -> dict[str, Any]:
    """Forme courte d'un calcul d'affinité (dossier de CM, fiche de run, recherche de parents)."""
    detail = result["detail"]
    exact = detail.get("exact", True)
    total_min = detail.get("total_min", result["value"])
    total_max = detail.get("total_max", result["value"])
    out = {"available": True, "exact": exact, "value": result["value"], "min": total_min, "max": total_max,
           "rank_certain": detail.get("rank_certain", detail.get("rank")),
           "symbol_certain": detail.get("symbol_certain", detail.get("symbol")),
           "rank_possible_max": detail.get("rank_possible_max", detail.get("rank")),
           "symbol_possible_max": detail.get("symbol_possible_max", detail.get("symbol")),
           "status": result["status"], "status_label": result["status_label"], "warnings": result["warnings"]}
    if provenance is not None:
        out["borrowed_source"] = {k: provenance.get(k) for k in ("source", "source_label", "status", "status_label",
                                                                 "date", "card_id")}
        out["missing"] = list(provenance.get("missing") or [])
    return out


def unavailable(reasons: list[str]) -> dict[str, Any]:
    return {"available": False, "missing": reasons}


def trio(conn: sqlite3.Connection, account_id: int, trainee_card_id: int, owned_veteran_id: int,
         borrowed: dict[str, Any], who: str = "prêteur désigné") -> dict[str, Any]:
    """Affinité courte d'un trio (uma, vétéran possédé, parent emprunté), sans aucun appel réseau. Parent possédé
    ou emprunté inutilisable : missing porte une phrase pour le joueur (fiche de run), detail le message technique.
    who : le prêteur dont on parle."""
    from paddock.calc import affinity, loaders
    try:
        data = loaders.load_affinity(conn, account_id, {"trainee_card_id": trainee_card_id,
                                                        "parent1_id": owned_veteran_id,
                                                        "borrowed": {**borrowed, "fetch": False}})
    except (UnresolvedParent, SeveralParents, loaders.OwnedParentError) as exc:
        return {**unavailable([exc.player.format(who=who)]), "detail": str(exc)}
    except (LookupError, ValueError) as exc:
        return unavailable([str(exc)])
    data.pop("freshness", None)
    provenance = data.pop("borrowed")
    result = affinity.affinity_range(data.pop("trainee"), data.pop("parent1"), data.pop("parent2"), **data)
    return summary(result, provenance)



def trio_with(conn: sqlite3.Connection, account_id: int, trainee_card_id: int, owned_veteran_id: int,
              parent: dict[str, Any], provenance: dict[str, Any]) -> dict[str, Any]:
    """Affinité courte avec un parent emprunté déjà résolu (résultat de recherche uma.moe), sans appel réseau."""
    from paddock.calc import affinity, loaders
    from paddock.ref import queries as ref_queries
    if ref_queries.last_import(conn) is None:
        return unavailable(["référentiel jamais importé"])
    try:
        owned = loaders.owned_parent(conn, account_id, owned_veteran_id, "parent_id")
        result = affinity.affinity_range(loaders.chara_of_card(conn, trainee_card_id), owned, parent,
                                         **loaders.affinity_reference(conn))
    except loaders.OwnedParentError as exc:
        return {**unavailable([exc.player]), "detail": str(exc)}
    except (LookupError, ValueError) as exc:
        return unavailable([str(exc)])
    return summary(result, provenance)


def from_search_record(conn: sqlite3.Connection, record: Any, requested_at: str) -> tuple[dict, dict] | str:
    """Parent partagé d'un résultat de /api/v3/search (même schéma Inheritance que le profil)."""
    if not isinstance(record, dict):
        return "résultat de forme inattendue"
    lender = str(record.get("account_id") or "")
    try:
        parsed = remote.parse_inheritance(record.get("inheritance"), lender or None)
    except remote.ShapeError as exc:
        return f"résultat de forme inattendue ({exc})"
    return from_umamoe(conn, {"lender_id": lender, "outcome": "ok", "fetched_at": requested_at,
                              "route": umamoe.SEARCH_ROUTE, **parsed}, None)
