"""Outil calc du connecteur : aiguille sur un calcul déterministe par son nom."""

from __future__ import annotations

from typing import Any

from paddock.calc import affinity, aptitude, loaders, speed
from paddock.core.toolkit import Tool, ToolContext, ToolError, register_tool

CATALOG = [
    {"name": "affinity", "status": "verified_in_game",
     "args": "trainee_card_id (carte d'uma) ou trainee_chara_id, parent1_id, parent2_id (trained_chara_id de deux "
             "vétérans du compte)",
     "description": "Affinité d'un trio uma - parent 1 - parent 2 et palier (cercle, double cercle)."},
    {"name": "speed_skill_gain", "status": "document",
     "args": "speed_mps, base_duration_s, course_length_m",
     "description": "Gain en mètres d'un skill de vitesse actif toute sa durée."},
    {"name": "aptitude_effect", "status": "document",
     "args": "kind (surface, distance, style), rank (S à G)",
     "description": "Effet en pourcentage d'une lettre d'aptitude et grandeur touchée."},
]


def _affinity(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    loader = loaders.affinity_loader()
    if loader is None:
        raise ToolError("Calcul d'affinité indisponible : le chargement du référentiel et des vétérans n'est pas "
                        "encore branché")
    data = dict(loader(ctx.conn, ctx.account_id, args))
    freshness = data.pop("freshness", None)
    out = affinity.affinity(data.pop("trainee"), data.pop("parent1"), data.pop("parent2"), **data)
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


loaders.set_affinity_loader(loaders.load_affinity)

HANDLERS = {"affinity": _affinity, "speed_skill_gain": _speed, "aptitude_effect": _aptitude}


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
                "document…) et limites. name : affinity, speed_skill_gain, aptitude_effect, ou list pour le "
                "catalogue. Citer la source et le statut du résultat.",
    input_schema={"type": "object", "required": ["name"], "properties": {
        "name": {"type": "string", "enum": ["list", *HANDLERS]},
        "args": {"type": "object"}}},
    handler=calc,
))
