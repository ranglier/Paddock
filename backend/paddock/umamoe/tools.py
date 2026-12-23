"""Outil parent_search : recherche de parents (héritage) sur uma.moe, à la demande.

Lecture seule pour la base, mais appelle le réseau : chaque appel compte dans les plafonds de l'instance (horaire
codé en dur, par 24 h et par minute réglés dans Administration > Réglages). Clé et activation : configuration du
serveur, sinon Administration > Réglages (paddock.settings.store).
Les filtres trainer_id et trainer_name ne sont pas proposés : l'identifiant du compte du joueur n'est jamais envoyé.
L'identifiant de joueur des prêteurs trouvés est renvoyé (c'est le but de la recherche) et gardé, avec la lignée
de leur parent partagé, dans les relevés de prêteurs du compte (paddock.umamoe.lender.keep_search_records), pour que
la fiche de run et calc affinity se résolvent ensuite sans appel.
Format des filtres et des réponses : lu dans le code public de uma.moe (paddock.umamoe.factors, docs/fr/veille.md).
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from paddock.core.toolkit import Tool, ToolContext, ToolError, register_guide_section, register_tool, require_account
from paddock.core.vocab import STATUSES
from paddock.roster.names import Names
from paddock.settings import store
from paddock.umamoe import client as umamoe, cm_data, factors, lender
from paddock.watch import http

log = logging.getLogger("paddock.umamoe")

TRANSPORT: http.Transport = http.urllib_transport
MAX_RESULTS = 20
DEFAULT_RESULTS = 10
EXCLUDED = {"trainer_id", "trainer_name", "limit"}
LIST_ITEMS_MAX = 30
INHERITANCE_FIELDS = (
    "inheritance_id", "main_parent_id", "parent_left_id", "parent_right_id", "parent_rank", "parent_rarity",
    "blue_sparks", "pink_sparks", "green_sparks", "white_sparks", "win_count", "white_count", "main_blue_factors",
    "main_pink_factors", "main_green_factors", "main_white_factors", "main_white_count", "affinity_score",
    # Renvoyés d'après le code du service, absents du schéma OpenAPI (non documentés) ; souvent vides.
    "main_win_saddles", "left_win_saddles", "right_win_saddles",
)
# Facteurs propres des deux parents du parent partagé : modèle Inheritance du service (serde default), absents du
# schéma OpenAPI et de la requête de la base de secours ; rendus seulement s'ils sont présents dans la réponse.
OPTIONAL_FIELDS = tuple(f"{side}_{color}_factors" for side in ("left", "right")
                        for color in ("blue", "pink", "green", "white"))
SPARKS_NOTE = ("sparks : étincelles décodées par le référentiel de Paddock. own : facteurs propres du parent partagé "
               "(main_*_factors, 1 à 3 étoiles) ; lineage : totaux de la lignée (*_sparks : parent et ses deux "
               "parents, étoiles additionnées par facteur, 1 à 9) ; left, right : facteurs propres de ses deux "
               "parents, seulement si uma.moe les renvoie. value : valeur brute ; nom null avec unknown si le "
               "référentiel ne connaît pas le facteur. cards : cartes du parent (main) et de ses deux parents.")
KEPT_NOTE = ("kept_lenders : prêteurs dont la lignée est gardée pour ce compte (date de la recherche, mêmes règles "
             "que le relevé de profil : 7 jours de fraîcheur, nouveau relevé par calc borrowed.refresh) ; leur "
             "lender_id dans une run ou dans calc affinity se résout ensuite sans appel.")
AFFINITY_NOTE = ("affinity : affinité du trio (uma affinity_with.trainee_card_id, vétéran affinity_with.parent_id, "
                 "parent partagé du résultat), calculée sans autre appel ; victoires lues dans des champs non "
                 "documentés et souvent vides (inconnues) : fourchette dans ce cas (min, max, rank_certain).")
SUPPORT_FIELDS = ("support_card_id", "limit_break_count", "experience")
NOT_CONFIGURED = ("Recherche de parents non configurée : clé d'API uma.moe absente ou mal formée. Un administrateur "
                  "la saisit dans Paddock, Administration > Réglages (section uma.moe).")
DISABLED = ("Recherche de parents coupée par un administrateur : à régler dans Paddock, Administration > Réglages "
            "(section uma.moe).")
SOURCE_STATUS = "guide"


_LINEAGE = ("lignée du parent (lui et ses deux parents, étoiles additionnées par facteur) : chaînes de chiffres, "
            "chacune un groupe OU séparé par des virgules, les chaînes en ET ; valeur = identifiant de base du "
            "facteur × 10 + total d'étoiles 1 à 9 (identifiant de base = id de la famille factor sans son dernier "
            "chiffre : 3303 -> 330, donc \"3309\" = ce facteur à 9 étoiles sur la lignée)")
_WILDCARD = " ; joker \"1\" à \"9\" = n'importe quel facteur avec ce total exact"
_MAIN = ("facteur propre du parent partagé : chaînes de chiffres (groupe OU séparé par des virgules ; chaînes en "
         "ET) ; valeur = id de la famille factor du référentiel (list kind factor), 1 à 3 étoiles, ex. \"3303\"")
_MAIN_WILDCARD = " ; joker \"1\" à \"3\" = au moins ce nombre d'étoiles dans cette couleur"
_CARD = "identifiants de cartes d'uma du référentiel (kind uma, ex. 6 chiffres) ; plusieurs = OU"
PARAM_DOCS: dict[str, str] = {
    "page": "page, à partir de 0",
    "search_type": "inheritance pour des parents (valeur envoyée par le site) ; sans effet constaté dans le code "
                   "public (clé de cache seulement), effet sur le service principal non vérifié",
    "max_follower_num": "abonnés du prêteur au plus ; 999 par défaut chez uma.moe (prêteur qui peut encore "
                        "accepter une demande d'ami)",
    "main_parent_id": "carte du parent partagé : " + _CARD,
    "exclude_main_parent_id": "exclut ces cartes du parent partagé : " + _CARD,
    "parent_id": "carte de l'un des deux parents du parent partagé (gauche ou droite) : " + _CARD,
    "parent_left_id": "comme parent_id (le code de uma.moe compare aux deux côtés)",
    "parent_right_id": "comme parent_id (le code de uma.moe compare aux deux côtés)",
    "exclude_parent_id": "exclut si l'un des deux parents porte une de ces cartes",
    "parent_rank": "minimum du champ parent_rarity de la réponse (inversion présente dans le code de uma.moe) ; "
                   "le site envoie 1",
    "parent_rarity": "minimum du champ parent_rank de la réponse, moins 1 (inversion présente dans le code de "
                     "uma.moe)",
    **{f"{c}_sparks": f"étincelles {label} de la " + _LINEAGE + _WILDCARD
       for c, label in (("blue", "bleues"), ("pink", "roses"), ("green", "vertes"))},
    "white_sparks": "étincelles blanches de la " + _LINEAGE + " ; pas de joker pour les blanches",
    "blue_sparks_9star": "true : un facteur de stat à 9 étoiles sur la lignée (valeurs 109 à 609 de blue_sparks)",
    "pink_sparks_9star": "teste les valeurs 109 à 609 dans pink_sparks : effet réel non vérifié, préférer "
                         "pink_sparks",
    "green_sparks_9star": "teste les valeurs 109 à 609 dans green_sparks : effet réel non vérifié, préférer "
                          "green_sparks",
    **{f"main_parent_{c}_sparks": f"{label}, " + _MAIN + _MAIN_WILDCARD
       for c, label in (("blue", "bleue"), ("pink", "rose"), ("green", "verte"))},
    "main_parent_white_sparks": "blanches, " + _MAIN + " ; pas de joker",
    "main_white_factors": "blanches propres du parent, même format que main_parent_white_sparks",
    "min_main_blue_factors": "compare la valeur codée du facteur propre (pas un nombre de facteurs) : préférer "
                             "main_parent_blue_sparks",
    "min_main_pink_factors": "compare la valeur codée du facteur propre : préférer main_parent_pink_sparks",
    "min_main_green_factors": "compare la valeur codée du facteur propre : préférer main_parent_green_sparks",
    "min_main_white_count": "nombre minimal de facteurs blancs propres du parent (main_white_count)",
    **{f"{m}_{c}_stars_sum": f"{'minimum' if m == 'min' else 'maximum'} de la somme des étoiles {label} de la "
                             f"lignée (somme des derniers chiffres de {c}_sparks)"
       for m in ("min", "max") for c, label in (("blue", "bleues"), ("pink", "roses"), ("green", "vertes"),
                                                ("white", "blanches"))},
    "min_win_count": "minimum du champ win_count de la réponse (victoires)",
    "min_white_count": "minimum du champ white_count de la réponse (facteurs blancs ; périmètre exact non vérifié)",
    "optional_white_sparks": "identifiants de base (id de facteur sans son dernier chiffre, finit par 0) : garde "
                             "les parents qui en ont au moins un dans la lignée ; tri sort_by white_sparks_score",
    "optional_main_white_factors": "identifiants de base (finit par 0) : comme optional_white_sparks, sur les "
                                   "facteurs propres du parent",
    "support_card_id": "carte support prêtée (id de la famille support_card) ; recherche de cartes, pas de parents",
    "min_limit_break": "avec support_card_id : niveau de limit break minimal",
    "max_limit_break": "carte support : limit break maximal (effet dans la base de secours non vérifié)",
    "min_experience": "carte support : expérience minimale (effet dans la base de secours non vérifié)",
    "sort_by": "tri de uma.moe (absent ou inconnu : affinity_score) : affinity_score, win_count, white_count, "
               "parent_rank, last_updated, follower_num, trending, main_blue_factors, main_pink_factors, "
               "main_green_factors, main_white_count, white_sparks_score, main_white_factors_score, experience, "
               "limit_break_count ; le site envoie aussi blue_stars_sum, pink_stars_sum, green_stars_sum, "
               "white_stars_sum (non vérifié)",
    "sort_order": "desc par défaut (asc par défaut pour follower_num)",
    "player_chara_id": "personnage de l'uma à entraîner (chara_id, ou carte d'uma ramenée à son personnage) : "
                       "affinity_score de uma.moe calculé pour lui",
    "player_chara_id_2": "non lu par le code public de la recherche : effet non vérifié",
    "desired_main_chara_id": "remplace player_chara_id pour affinity_score ; n'est plus un filtre dans le code "
                             "public",
}


def _schema() -> dict[str, Any]:
    properties: dict[str, Any] = {}
    for name, kind in umamoe.SEARCH_PARAMS.items():
        if name in EXCLUDED:
            continue
        if isinstance(kind, tuple):
            properties[name] = {"type": "string", "enum": list(kind)}
        elif kind.endswith("[]"):
            item = "integer" if kind == "int[]" else "string"
            properties[name] = {"type": "array", "items": {"type": item}, "maxItems": umamoe.LIST_MAX}
        else:
            properties[name] = {"type": {"int": "integer", "bool": "boolean", "str": "string"}[kind]}
        if name in PARAM_DOCS:
            properties[name]["description"] = PARAM_DOCS[name]
    properties["affinity_with"] = {
        "type": "object", "additionalProperties": False, "required": ["trainee_card_id", "parent_id"],
        "description": "facultatif : affinité de chaque résultat avec cette uma et ce parent possédé (sans appel "
                       "supplémentaire)",
        "properties": {"trainee_card_id": {"type": "integer"}, "parent_id": {"type": "integer",
                                                                             "description": "vétéran du compte"}}}
    properties["limit"] = {"type": "integer", "minimum": 1, "maximum": MAX_RESULTS,
                           "description": f"résultats par page, {DEFAULT_RESULTS} par défaut"}
    return {"type": "object", "properties": properties, "additionalProperties": False}


def usage_guard(db_path: Path, values: dict[str, Any] | None = None) -> umamoe.UsageGuard:
    """Plafonds réglés dans l'administration (bornés par les maxima durs du client)."""
    values = values or store.resolve(Path(db_path).parent)
    return umamoe.UsageGuard(Path(db_path), values["umamoe_max_per_day"]["value"],
                             values["umamoe_max_per_minute"]["value"])


def _shorten(value: Any) -> Any:
    return value[:LIST_ITEMS_MAX] if isinstance(value, list) else value


def _item(record: dict[str, Any]) -> dict[str, Any]:
    inheritance = record.get("inheritance") if isinstance(record.get("inheritance"), dict) else None
    support = record.get("support_card") if isinstance(record.get("support_card"), dict) else None
    return {
        "trainer_id": record.get("account_id"),
        "trainer_name": record.get("trainer_name"),
        "follower_num": record.get("follower_num"),
        "last_updated": record.get("last_updated"),
        "inheritance": ({**{k: _shorten(inheritance.get(k)) for k in INHERITANCE_FIELDS},
                         **{k: _shorten(inheritance[k]) for k in OPTIONAL_FIELDS if k in inheritance}}
                        if inheritance else None),
        "support_card": {k: support.get(k) for k in SUPPORT_FIELDS} if support else None,
    }


def _affinity_with(ctx: ToolContext, value: Any) -> tuple[int, int] | None:
    """(carte de l'uma, vétéran possédé) validés avant tout appel."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - {"trainee_card_id", "parent_id"}:
        raise ToolError("affinity_with : objet {trainee_card_id, parent_id} attendu")
    try:
        card, parent = int(value["trainee_card_id"]), int(value["parent_id"])
    except (KeyError, TypeError, ValueError):
        raise ToolError("affinity_with : trainee_card_id et parent_id entiers obligatoires") from None
    if ctx.account_id is None or ctx.conn.execute(
            "SELECT 1 FROM roster_veterans WHERE account_id = ? AND trained_chara_id = ?",
            (ctx.account_id, parent)).fetchone() is None:
        raise ToolError(f"affinity_with.parent_id : vétéran {parent} introuvable dans ce compte")
    return card, parent


def _affinity(ctx: ToolContext, record: Any, trio: tuple[int, int], requested_at: str) -> dict[str, Any]:
    from paddock.calc import borrowed
    resolved = borrowed.from_search_record(ctx.conn, record, requested_at)
    if isinstance(resolved, str):
        return borrowed.unavailable([resolved])
    assert ctx.account_id is not None
    return borrowed.trio_with(ctx.conn, ctx.account_id, trio[0], trio[1], *resolved)


def _cards(names: Names, inheritance: dict[str, Any]) -> dict[str, Any]:
    """Cartes du parent partagé (main) et de ses deux parents, nommées par le référentiel ; None pour 0 ou absent."""
    out: dict[str, Any] = {}
    for side, key in (("main", "main_parent_id"), ("left", "parent_left_id"), ("right", "parent_right_id")):
        value = inheritance.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            out[side] = None
            continue
        card = {"card_id": value, **names.uma_card(value)}
        if card["name"] is None:
            card["unknown"] = ("carte absente du référentiel importé" if names.available
                               else "référentiel jamais importé")
        out[side] = card
    return out


def _keep(db_path: Path, account_id: int | None, records: list[dict[str, Any]], fetched_at: str) -> int | None:
    """Lignée de chaque prêteur gardée pour le compte ; None si l'écriture a échoué (la recherche reste servie)."""
    if account_id is None:
        return 0
    try:
        return lender.keep_search_records(db_path, account_id, records, fetched_at)
    except sqlite3.Error:
        log.warning("Relevés de prêteurs non gardés après une recherche (base indisponible)")
        return None


def parent_search(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    refused = sorted(set(args) & (EXCLUDED - {"limit"}))
    if refused:
        raise ToolError(f"Filtre non proposé par Paddock : {', '.join(refused)}")
    args = dict(args)
    for name in factors.SPARK_FILTERS:
        if args.get(name) is not None:
            try:
                factors.check_filter(name, args[name])
            except ValueError as exc:
                raise ToolError(str(exc)) from None
    trio = _affinity_with(ctx, args.pop("affinity_with", None))
    db_path = Path(ctx.db_path) if ctx.db_path else store.data_dir_of(ctx.conn) / "paddock.db"
    values = store.resolve(db_path.parent)
    if not values["umamoe_search_enabled"]["value"]:
        raise ToolError(DISABLED)
    key = store.read_secret(db_path.parent, "umamoe_api_key")
    if not key:
        raise ToolError(NOT_CONFIGURED)
    guard = usage_guard(db_path, values)
    try:
        api = umamoe.UmamoeClient(key, TRANSPORT, umamoe.QUOTA, account_id=ctx.account_id, guard=guard)
    except ValueError:
        raise ToolError(NOT_CONFIGURED) from None
    try:
        limit = max(1, min(MAX_RESULTS, int(args.get("limit") or DEFAULT_RESULTS)))
    except (TypeError, ValueError):
        raise ToolError("limit : entier attendu") from None
    params = {k: v for k, v in args.items() if k != "limit"}
    params["limit"] = limit
    requested_at = datetime.now(timezone.utc)
    try:
        pairs = umamoe._encode(params, umamoe.SEARCH_PARAMS)
        data = api.search(params)
    except umamoe.UmamoeError as exc:
        raise ToolError(str(exc)) from None
    records = [r for r in data.get("items", []) if isinstance(r, dict)]
    items = [_item(r) for r in records[:limit]]
    names = Names(ctx.conn)
    factor_names = factors.FactorNames(ctx.conn, names.available)
    for item in items:
        if item["inheritance"] is not None:
            item["cards"] = _cards(names, item["inheritance"])
            item["sparks"] = factors.decode_inheritance(factor_names, item["inheritance"], LIST_ITEMS_MAX)
    kept = _keep(db_path, ctx.account_id, records[:limit], http.iso(requested_at))
    extra: dict[str, Any] = {}
    if trio is not None:
        for item, record in zip(items, records, strict=False):
            item["affinity"] = _affinity(ctx, record, trio, http.iso(requested_at))
        extra["affinity_note"] = AFFINITY_NOTE
    return {
        "configured": True,
        "requested_at": http.iso(requested_at),
        "source": {
            "service": "uma.moe (données communautaires, à citer)",
            "site": umamoe.BASE_URL,
            "url": umamoe.UmamoeClient.url(umamoe.SEARCH_ROUTE, pairs),
            "requested_at": http.iso(requested_at),
            "status": SOURCE_STATUS,
            "status_label": STATUSES[SOURCE_STATUS],
        },
        "reference": names.reference(),
        "total": data.get("total"),
        "page": data.get("page"),
        "total_pages": data.get("total_pages"),
        "items": items,
        "truncated": len(records) > len(items),
        "quota": {"max_per_hour": umamoe.MAX_CALLS_PER_HOUR,
                  "max_per_account_per_hour": umamoe.MAX_CALLS_PER_ACCOUNT_PER_HOUR,
                  "remaining": umamoe.QUOTA.remaining(datetime.now(timezone.utc), ctx.account_id),
                  "max_per_day": guard.per_day, "max_per_minute": guard.per_minute,
                  "remaining_today": guard.usage(datetime.now(timezone.utc))["remaining_today"]},
        "kept_lenders": kept,
        "note": "trainer_id : identifiant de joueur du prêteur sur uma.moe, à saisir dans le jeu pour l'ajouter. "
                "Une seule page par appel : une autre page (page) se demande explicitement. total : chaîne, "
                "nombre ou « over 10000 ».",
        "sparks_note": SPARKS_NOTE,
        "kept_note": KEPT_NOTE,
        **extra,
    }


PARENT_SEARCH = register_tool(Tool(
    name="parent_search",
    description="Recherche de parents prêtés (héritage) sur uma.moe, serveur Global, à la demande. Filtres de "
                "l'API de uma.moe : cartes d'uma (main_parent_id, parent_id : id du kind uma) ; étincelles en "
                "chaînes de chiffres = identifiants de la famille factor du référentiel (facteur propre : "
                "main_parent_pink_sparks [\"3303\"] = facteur 3303, 3 étoiles ; lignée : pink_sparks [\"3309\"] = "
                "identifiant de base 330 à 9 étoiles sur le parent et ses deux parents) ; virgule = OU, plusieurs "
                "chaînes = ET ; filtre mal formé refusé avant tout appel. Réponse : valeurs brutes, sparks décodées "
                "(own, lineage) et cards nommées par le référentiel ; la lignée de chaque prêteur est gardée pour "
                "la fiche de run et calc affinity (sans autre appel). Appelle le réseau : plafonds stricts de "
                "l'instance (par heure, par 24 h, par minute ; un appel à la fois), au plus "
                f"{MAX_RESULTS} résultats et une seule page par appel. Renvoie l'adresse de la source à citer, la "
                "date de la requête et le statut « guide » (données communautaires, non vérifiées). Formats, "
                "exemple et limites : ressource paddock://guide, section « Recherche de parents (parent_search) ». "
                "Clé et activation : Administration > Réglages de Paddock.",
    input_schema=_schema(),
    handler=parent_search,
))


def cm_data_tool(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    account = require_account(ctx)
    db_path = Path(ctx.db_path) if ctx.db_path else store.data_dir_of(ctx.conn) / "paddock.db"
    return cm_data.consult(db_path, account, args, is_admin=ctx.is_admin)


CM_DATA = register_tool(Tool(
    name="cm_data",
    description="CM Data de uma.moe (serveur Global) : méta mesurée d'un Champions Meeting par simulation d'équipes "
                "relevées en Room Matches. Sans argument : liste des snapshots publiés (CM, piste, date de capture, "
                "échantillon). Avec snapshot_id (ou cm_id : snapshot le plus récent de ce CM) : par style et par uma "
                "× style, part du terrain, part des victoires, taux de victoire et intervalles à 95 %, dans l'ordre "
                "de la source ; filtres style et card_id. Cache commun à l'instance (12 h pour le dernier snapshot "
                "d'un CM, 30 jours pour un snapshot remplacé) ; refresh: true force un appel. Chaque appel réel "
                "compte dans les plafonds uma.moe de l'instance. Statut « guide » ; données simulées, pas des "
                "résultats de CM. diagnostic: true (administrateurs) : un appel qui rend seulement la forme reçue.",
    input_schema={
        "type": "object", "additionalProperties": False,
        "properties": {
            "snapshot_id": {"type": "string", "description": "identifiant donné par la liste (cmNN-AAAA-MM-JJ)"},
            "cm_id": {"type": "string", "description": "identifiant de CM donné par la liste (cmNN) : son snapshot "
                                                       "le plus récent"},
            "style": {"type": "integer", "minimum": 1, "maximum": 6,
                      "description": "filtre des umas : 1 front, 2 pace, 3 late, 4 end, 5 runaway, 6 debuffer"},
            "card_id": {"type": "integer", "minimum": 1, "description": "filtre des umas : carte (référentiel)"},
            "offset": {"type": "integer", "minimum": 0},
            "limit": {"type": "integer", "minimum": 1, "maximum": cm_data.UMAS_MAX,
                      "description": f"liste : {cm_data.LIST_DEFAULT} par défaut ; umas du détail : "
                                     f"{cm_data.UMAS_DEFAULT} par défaut"},
            "refresh": {"type": "boolean", "description": "ignorer le cache (un appel compté dans les plafonds)"},
            "diagnostic": {"type": "boolean", "description": "administrateurs : un appel, forme seule (manifest, "
                                                             "ou résumé avec snapshot_id)"},
        },
    },
    handler=cm_data_tool,
    outbound=True,
))

register_guide_section("CM Data de uma.moe (cm_data)", (
    "cm_data sans argument liste les snapshots (un par jour de capture et par CM) et, dans cms, le plus récent de "
    "chaque CM. Le détail se demande avec snapshot_id, ou cm_id pour le plus récent d'un CM. styles : un par style "
    "d'analyse de uma.moe (1 front, 2 pace, 3 late, 4 end, 5 runaway, 6 debuffer). umas : paires uma × style, "
    "paginées (offset, limit), filtrables par style ou card_id. field_share : part du terrain simulé ; win_share : "
    "part des victoires ; win_rate : taux de l'uma (neutre 11,1 %) ; team_win_rate : taux de l'équipe (neutre "
    "33,3 %) ; *_ci : intervalle de Wilson à 95 %. Données simulées sur des équipes relevées en Room Matches, sans "
    "ligue : statut « guide », à citer avec l'adresse et la date de source. Lire warnings (réponse vide ou "
    "incohérente : possible leurre). Ne pas demander refresh sans raison : chaque appel réel compte dans les "
    "plafonds de l'instance."))


register_guide_section("Recherche de parents (parent_search)", f"""\
Formats lus dans le code public de uma.moe (dépôts umamoe-backend, commit cca2aad du 17 décembre 2026, et
umamoe-frontend, commit 6e3f8e3 du 18 décembre 2026) : établis par ce code, sauf mention « observé » ou « non
vérifié ». Statut des résultats : guide (données communautaires).
Étincelles : valeur = identifiant de base du facteur × 10 + étoiles. L'identifiant de base est l'id de la famille
factor du référentiel sans son dernier chiffre (3303 -> 330). Pour 1 à 3 étoiles, la valeur est donc l'id du facteur
(list kind factor, filtres name, stars, group_id). Trouver l'id : list kind factor avec name et stars.
- Facteur propre du parent partagé (1 à 3 étoiles) : main_parent_blue_sparks, main_parent_pink_sparks,
  main_parent_green_sparks, main_parent_white_sparks, main_white_factors. Joker \"1\" à \"3\" (bleu, rose, vert) :
  au moins ce nombre d'étoiles dans cette couleur.
- Lignée (le parent et ses deux parents, étoiles additionnées par facteur, 1 à 9) : blue_sparks, pink_sparks,
  green_sparks, white_sparks. \"3309\" = facteur de base 330 avec 9 étoiles au total. Joker \"1\" à \"9\" (bleu,
  rose, vert) : n'importe quel facteur avec exactement ce total (dans le code public, seulement pour les
  identifiants de base jusqu'à 100, soit les bleues : effet sur les autres couleurs non vérifié).
- Chaque chaîne est un groupe : valeurs séparées par des virgules = OU ; plusieurs chaînes = ET.
- optional_white_sparks, optional_main_white_factors : identifiants de base (finissent par 0) ; gardent les parents
  qui en ont au moins un, tri sort_by white_sparks_score.
- Un filtre mal formé (nom au lieu d'identifiant, chiffre d'étoiles hors limites, joker sur les blanches) est refusé
  par Paddock avant l'appel, avec le format attendu.
Cartes : main_parent_id, exclude_main_parent_id, parent_id, exclude_parent_id = id de cartes d'uma (kind uma) ;
parent_left_id et parent_right_id comparent aux deux côtés, comme parent_id. parent_rank et parent_rarity sont
inversés dans le code de uma.moe (parent_rank filtre parent_rarity, parent_rarity filtre parent_rank - 1).
min_main_blue_factors, min_main_pink_factors, min_main_green_factors comparent la valeur codée : préférer
main_parent_*_sparks. player_chara_id : personnage de l'uma à entraîner, pour affinity_score de uma.moe.
sort_by (absent ou inconnu : affinity_score) : affinity_score, win_count, white_count, parent_rank, last_updated,
follower_num, trending, main_blue_factors, main_pink_factors, main_green_factors, main_white_count,
white_sparks_score, main_white_factors_score ; le site envoie aussi blue_stars_sum… (non vérifié). sort_order : desc
par défaut. search_type : inheritance pour des parents (sans effet constaté dans le code public).
Exemple : parent_search {{"search_type": "inheritance", "main_parent_pink_sparks": ["3303"], "blue_sparks": ["209"],
"limit": 10, "affinity_with": {{"trainee_card_id": <carte de l'uma>, "parent_id": <vétéran possédé>}}}} : parents
dont le facteur propre est le facteur 3303 et dont la lignée totalise 9 étoiles du facteur de base 20.
Réponse, par résultat : trainer_id (identifiant du prêteur, à saisir dans le jeu), inheritance (valeurs brutes),
cards (main, left, right : carte nommée par le référentiel, null si absente, unknown si le référentiel ne la connaît
pas), sparks.own (facteurs propres : main_*_factors), sparks.lineage (totaux : *_sparks), sparks.left et
sparks.right (facteurs propres des deux parents, seulement si uma.moe les renvoie : champs non documentés),
affinity (avec affinity_with ; fourchette si des victoires manquent). Chaque étincelle : color, value (brute),
name, stars ; name null et unknown si le facteur n'est pas dans le référentiel : ne pas deviner.
total : chaîne, « over 10000 » au-delà de 10 000 résultats d'une recherche filtrée. Une page par appel (page, à
partir de 0), {MAX_RESULTS} résultats au plus.
kept_lenders : la lignée de chaque prêteur trouvé est gardée pour ce compte (relevé daté, statut guide) ; son
lender_id dans une run (parents.borrowed) ou dans calc affinity se résout ensuite sans appel. Un relevé du profil
qui connaît plus de victoires du même parent n'est pas remplacé.
Plafonds : par heure, par 24 h et par minute pour toute l'instance, un appel à la fois ; quota dans la réponse.
Ne pas relancer une recherche sans raison. Une clé trop utilisée passe en mode leurre chez uma.moe : réponses
plausibles mais fausses, sans erreur.
Non vérifié : service de recherche principal de uma.moe (non public : le code lu est sa base de secours) ; sens
exact de parent_rank, parent_rarity, white_count ; correspondance des identifiants pour toutes les familles de
facteurs blancs (vérifiée pour les stats par un test du site, observée une fois pour 3303).""")
