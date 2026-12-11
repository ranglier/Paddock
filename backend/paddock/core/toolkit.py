"""Contrat entre les domaines (référentiel, roster, connaissance…) et le connecteur MCP.

Un domaine n'écrit jamais de code MCP. Il déclare :
- des « kinds » : familles d'objets lisibles par les outils génériques search, list et get ;
- des outils propres (cm_brief, calc…), quand un outil générique ne suffit pas.

Le socle (core.mcp) lit ces registres pour publier les outils. Règles communes :
- le compte servi vient du contexte (ToolContext.account_id), jamais d'un paramètre ;
- une réponse est un dict sérialisable en JSON, borné en taille (pagination par offset / limit) ;
- un outil ne renvoie que des faits : jamais de score, de classement ni de recommandation.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Any
from collections.abc import Callable

MAX_LIMIT = 100
DEFAULT_LIMIT = 25


class ToolError(Exception):
    """Erreur à renvoyer telle quelle à l'appelant (message en français, sans détail interne)."""


@dataclass
class ToolContext:
    """Contexte d'un appel. conn : connexion dans une transaction ouverte par le socle (écriture si l'outil ou
    le kind le demande). account_id : compte du jeton OAuth ; None seulement pour les tâches du serveur."""

    conn: sqlite3.Connection
    account_id: int | None


@dataclass(frozen=True)
class Kind:
    """Famille d'objets exposée par search, list et get.

    scope : "ref" (référentiel commun à tous les comptes) ou "account" (données du compte : les fonctions
    doivent filtrer sur ctx.account_id et refuser un contexte sans compte).
    list(ctx, filters, offset, limit) -> {"items": [...], "total": int}
    get(ctx, ident) -> dict, ou ToolError si introuvable
    search(ctx, query, limit) -> [{"kind", "id", "label", "snippet"}], facultatif
    filters : nom du filtre -> description (publiée dans le guide du connecteur).
    """

    name: str
    scope: str
    description: str
    list: Callable[[ToolContext, dict[str, Any], int, int], dict[str, Any]]
    get: Callable[[ToolContext, Any], dict[str, Any]]
    search: Callable[[ToolContext, str, int], list[dict[str, Any]]] | None = None
    filters: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Tool:
    """Outil propre à un domaine. input_schema : schéma JSON des arguments. write : ouvre une transaction
    en écriture et exige un compte autorisé à écrire."""

    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[ToolContext, dict[str, Any]], dict[str, Any]]
    write: bool = False


KINDS: dict[str, Kind] = {}
TOOLS: dict[str, Tool] = {}


def register_kind(kind: Kind) -> Kind:
    if kind.scope not in ("ref", "account"):
        raise ValueError(f"Kind {kind.name} : scope inconnu {kind.scope!r}")
    if kind.name in KINDS:
        raise ValueError(f"Kind déjà déclaré : {kind.name}")
    KINDS[kind.name] = kind
    return kind


def register_tool(tool: Tool) -> Tool:
    if tool.name in TOOLS:
        raise ValueError(f"Outil déjà déclaré : {tool.name}")
    TOOLS[tool.name] = tool
    return tool


def clamp_limit(limit: Any) -> int:
    try:
        value = int(limit)
    except (TypeError, ValueError):
        return DEFAULT_LIMIT
    return max(1, min(MAX_LIMIT, value))


def require_account(ctx: ToolContext) -> int:
    if ctx.account_id is None:
        raise ToolError("Cette donnée appartient à un compte : aucun compte dans ce contexte")
    return ctx.account_id
