"""Outil cm_brief du connecteur. Contrat JSON : docs/fr/preparations.md, section 6."""

from __future__ import annotations

from typing import Any

from paddock.brief import brief
from paddock.core.toolkit import Tool, ToolContext, register_tool, require_account
from paddock.prep import common


def cm_brief(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    return brief.cm_brief(ctx.conn, require_account(ctx), args or {})


def _page(maximum: int, default: int) -> dict[str, Any]:
    return {"type": "object", "properties": {
        "offset": {"type": "integer", "minimum": 0},
        "limit": {"type": "integer", "minimum": 1, "maximum": maximum,
                  "description": f"{default} par défaut, {maximum} au plus (au-delà : ramené à {maximum})"}}}

register_tool(Tool(
    name="cm_brief",
    description="Dossier d'une cible en un appel : un CM du référentiel (cm_id) ou une cible libre (target : "
                "surface, distance en mètres, catégorie de distance facultative), style visé facultatif. Renvoie la "
                "piste et les dates (avec leur statut), les umas possédées (aptitudes de base pour la cible, "
                "condition et drapeaux de l'unique, skills propres), les cartes support possédées (niveau, limit "
                "breaks, indices compatibles et incompatibles avec la cible, nombre de skills que ses "
                "événements peuvent donner en indice), les vétérans en jeu ayant les "
                "aptitudes de la cible avec étincelles et lignée, les notes de connaissance liées (âge, état), "
                "l'affinité des runs préparées pour ce CM avec le parent possédé et le parent emprunté (source, ce "
                "qui manque, fourchette ; rubrique affinities, sans appel réseau), les "
                "déclenchements de skills demandés par l'unique des runs préparées pour ce CM et les skills prévus "
                "qui comptent (rubrique unique_chains), la "
                "fraîcheur des données et ce qui manque. Des faits triés par identifiant : aucun score ni "
                "classement. Rubriques paginées (page.<rubrique>.offset / limit, total et next_offset) ; "
                "sections pour n'en demander que certaines. Lire l'unique et le Reference Document avant de "
                "proposer des skills.",
    input_schema={
        "type": "object", "additionalProperties": False,
        "properties": {
            "cm_id": {"type": "integer", "minimum": 1},
            "target": {"type": "object", "required": ["surface", "distance"], "additionalProperties": False,
                       "properties": {"surface": {"type": "string", "enum": list(common.SURFACES)},
                                      "distance": {"type": "integer", "minimum": 1000, "maximum": 4000},
                                      "distance_category": {"type": "string",
                                                            "enum": list(common.DISTANCE_CATEGORIES)},
                                      "style": {"type": "string", "description": "comme style ci-dessous "
                                                                                 "(front, pace, late, end)"}}},
            "style": {"type": "string", "description": "front, pace, late, end (ou Pace Chaser…)"},
            "min_aptitude": {"type": "string", "enum": list(common.LETTERS),
                             "description": "lettre minimale des vétérans retenus (A par défaut)"},
            "sections": {"type": "array", "items": {"type": "string", "enum": list(brief.SECTIONS)}},
            "page": {"type": "object", "additionalProperties": False,
                     "properties": {k: _page(m, d) for k, (d, m) in brief.PAGES.items()}},
        },
    },
    handler=cm_brief,
))
