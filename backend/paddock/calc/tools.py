"""Outil calc du connecteur : aiguille sur un calcul déterministe par son nom."""

from __future__ import annotations

from typing import Any

from paddock.calc import activation, affinity, aptitude, borrowed, loaders, speed
from paddock.core.toolkit import Tool, ToolContext, ToolError, register_guide_section, register_tool

CATALOG = [
    {"name": "affinity", "status": "verified_in_game",
     "args": "trainee_card_id (carte d'uma) ou trainee_chara_id, parent1_id, et parent2_id (trained_chara_id de "
             "deux vétérans du compte) ou borrowed {lender_id, card_id, declared, refresh, fetch} (parent emprunté)",
     "description": "Affinité d'un trio uma - parent 1 - parent 2 et palier (cercle, double cercle) ; avec un "
                    "parent emprunté : source de chaque élément, ce qui manque, fourchette si des victoires "
                    "manquent."},
    {"name": "speed_skill_gain", "status": "document",
     "args": "speed_mps, base_duration_s, course_length_m",
     "description": "Gain en mètres d'un skill de vitesse actif toute sa durée."},
    {"name": "aptitude_effect", "status": "document",
     "args": "kind (surface, distance, style), rank (S à G)",
     "description": "Effet en pourcentage d'une lettre d'aptitude et grandeur touchée."},
    {"name": "skill_activation", "status": "heuristic",
     "args": "wit (entier, Wit de la fiche), count (1 à 6, défaut 1), min_count (facultatif, défaut : tous)",
     "description": "Chance qu'un skill soumis au test de Wit parte, p = max(20 %, 1 - 90 / Wit), formule déduite "
                    "des tableaux du Reference Document ; pour n skills : tous, au moins k, loi du nombre parti. "
                    "Ne tient pas compte des conditions des skills ; les verts ne sont pas soumis au test."},
]


def _affinity(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    loader = loaders.affinity_loader()
    if loader is None:
        raise ToolError("Calcul d'affinité indisponible : le chargement du référentiel et des vétérans n'est pas "
                        "encore branché")
    fetched = None
    if args.get("borrowed") is not None and ctx.account_id is not None:
        fetched = borrowed.prefetch(ctx.conn, ctx.account_id, args["borrowed"], ctx.db_path)
    token = borrowed.FETCHED.set(fetched)
    try:
        data = dict(loader(ctx.conn, ctx.account_id, args))
    finally:
        borrowed.FETCHED.reset(token)
    freshness = data.pop("freshness", None)
    provenance = data.pop("borrowed", None)
    if provenance is None:
        out = affinity.affinity(data.pop("trainee"), data.pop("parent1"), data.pop("parent2"), **data)
    else:
        out = affinity.affinity_range(data.pop("trainee"), data.pop("parent1"), data.pop("parent2"), **data)
        out["borrowed"] = provenance
        out["missing"] = provenance.get("missing", [])
    if freshness is not None:
        out["freshness"] = freshness
    return out


def _speed(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    missing = [k for k in ("speed_mps", "base_duration_s", "course_length_m") if k not in args]
    if missing:
        raise ToolError(f"Arguments manquants : {', '.join(missing)}")
    return speed.speed_skill_gain(args["speed_mps"], args["base_duration_s"], args["course_length_m"])


def _aptitude(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    return aptitude.aptitude_effect(args.get("kind"), args.get("rank"))


def _activation(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    if "wit" not in args:
        raise ToolError("Argument manquant : wit")
    return activation.skill_activation(args["wit"], args.get("count", 1), args.get("min_count"))


loaders.set_affinity_loader(loaders.load_affinity)

HANDLERS = {"affinity": _affinity, "speed_skill_gain": _speed, "aptitude_effect": _aptitude,
            "skill_activation": _activation}


def calc(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    name = args.get("name")
    if name == "list":
        return {"calculations": CATALOG}
    handler = HANDLERS.get(name)
    if handler is None:
        raise ToolError(f"Calcul inconnu : {name!r} (disponibles : {', '.join(HANDLERS)} ; « list » les décrit)")
    try:
        out = handler(ctx, dict(args.get("args") or {}))
    except (ValueError, LookupError, TypeError) as exc:
        raise ToolError(str(exc)) from None
    return {"name": name, **out}


register_tool(Tool(
    name="calc",
    description="Calcul déterministe avec valeur, détail, formule en clair, source et statut (vérifié en jeu, "
                "document…) et limites. name : affinity, speed_skill_gain, aptitude_effect, "
                "skill_activation (chance d'activation selon le Wit, heuristique), ou list pour le "
                "catalogue. Citer la source et le statut du résultat. affinity avec un parent emprunté : args "
                "{trainee_card_id, parent1_id, borrowed: {lender_id, card_id}} ; résolu par la lignée des vétérans, "
                "puis uma.moe (un appel au plus par prêteur, gardé), puis borrowed.declared ; value nulle et "
                "fourchette (detail.total_min, total_max, rank_certain) si des victoires manquent.",
    input_schema={"type": "object", "required": ["name"], "properties": {
        "name": {"type": "string", "enum": ["list", *HANDLERS]},
        "args": {"type": "object"}}},
    handler=calc,
))


register_guide_section("Affinité avec un parent emprunté", """\
calc {"name": "affinity", "args": {"trainee_card_id": <carte de l'uma>, "parent1_id": <vétéran possédé>, \
"borrowed": {"lender_id": "<identifiant du prêteur>", "card_id": <carte du parent emprunté>}}}
- card_id est facultatif, obligatoire si le prêteur a prêté plusieurs parents différents (l'erreur liste les cartes).
- Résolution dans l'ordre : lignée d'un vétéran du compte déjà entraîné avec ce parent (source roster, aucun appel) ; \
relevé uma.moe gardé pour ce compte, fait par une recherche parent_search ou par le profil du prêteur (source \
umamoe, statut guide ; sinon un appel au profil au plus par prêteur, gardé ; champs de victoires non documentés) ; \
borrowed.declared {card_id, wins: [identifiants win_saddle], grandparents: [{card_id, wins}, {card_id, wins}]} \
(source declared, non vérifié). Champ omis = inconnu ; liste vide = aucune victoire.
- refresh: true redemande uma.moe (seulement si le joueur le demande) ; fetch: false interdit tout appel.
- Réponse : borrowed (source, date, statut, cartes, notes, tried : sources essayées), missing (ce qui manque). Si \
des éléments manquent, value est nulle : citer detail.total_min et detail.total_max, le palier sûr \
(rank_certain) et le palier possible (rank_possible_max) ; ne jamais présenter la fourchette comme un total exact.
- cm_brief (rubrique affinities), la fiche de run (parents.affinity) et parent_search (affinity_with) donnent la \
même affinité sans appel réseau.""")
