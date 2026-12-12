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
from pathlib import Path
from typing import Any
from collections.abc import Callable

from .vocab import STATUSES  # noqa: F401  (vocabulaire des statuts, réexporté pour les domaines)

MAX_LIMIT = 100
DEFAULT_LIMIT = 25


class ToolError(Exception):
    """Erreur à renvoyer telle quelle à l'appelant (message en français, sans détail interne)."""


class NotFound(ToolError):
    """Objet introuvable dans ce compte (ou inexistant) : 404 par le pont HTTP, erreur d'outil pour le connecteur."""


class Conflict(ToolError):
    """Révision périmée ou état incompatible : l'objet a changé depuis sa lecture, le relire avant de réessayer.
    409 par le pont HTTP, erreur d'outil pour le connecteur."""


@dataclass
class ToolContext:
    """Contexte d'un appel. conn : connexion dans une transaction ouverte par le socle (écriture si l'outil ou
    le kind le demande). account_id : compte du jeton OAuth (ou de la session pour le pont HTTP) ; None seulement
    pour les tâches du serveur. db_path : chemin de la base, pour un outil qui doit écrire hors de sa transaction
    (journal d'un appel sortant) ; None dans les tests qui n'en ont pas besoin. is_admin : rôle du compte.
    base_url : adresse publique de Paddock (PADDOCK_PUBLIC_URL, ou déduite de la requête), pour un lien."""

    conn: sqlite3.Connection
    account_id: int | None
    db_path: Path | None = None
    is_admin: bool = False
    base_url: str | None = None


@dataclass(frozen=True)
class Kind:
    """Famille d'objets exposée par search, list et get.

    scope : "ref" (référentiel commun à tous les comptes) ou "account" (données du compte : les fonctions
    doivent filtrer sur ctx.account_id et refuser un contexte sans compte).
    list(ctx, filters, offset, limit) -> {"items": [...], "total": int}
    get(ctx, ident) -> dict, ou ToolError si introuvable
    search(ctx, query, limit) -> [{"kind", "id", "label", "snippet"}] ou {"items": [...], ...}, facultatif
    filters : nom du filtre -> description (publiée dans le guide du connecteur).
    freshness(ctx) -> dict : date de mise à jour des données du kind (repris par overview), facultatif.
    """

    name: str
    scope: str
    description: str
    list: Callable[[ToolContext, dict[str, Any], int, int], dict[str, Any]]
    get: Callable[[ToolContext, Any], dict[str, Any]]
    search: Callable[[ToolContext, str, int], list[dict[str, Any]] | dict[str, Any]] | None = None
    filters: dict[str, str] = field(default_factory=dict)
    freshness: Callable[[ToolContext], dict[str, Any]] | None = None


@dataclass(frozen=True)
class Tool:
    """Outil propre à un domaine. input_schema : schéma JSON des arguments. write : ouvre une transaction
    en écriture et exige un compte autorisé à écrire. admin_only : réservé aux administrateurs (le socle le masque
    aux autres comptes et refuse l'appel). outbound : l'outil fait un appel réseau long ; le socle ne lui ouvre
    qu'une transaction en lecture (contrôles, lectures) et l'outil écrit par ses propres transactions courtes sur
    ctx.db_path, pour ne pas tenir le verrou d'écriture de la base pendant l'appel (write garde son sens pour les
    droits et l'annotation readOnlyHint)."""

    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[ToolContext, dict[str, Any]], dict[str, Any]]
    write: bool = False
    admin_only: bool = False
    outbound: bool = False


KINDS: dict[str, Kind] = {}
TOOLS: dict[str, Tool] = {}
# Blocs d'état ajoutés à l'outil overview (et à /api/registry) : nom -> fn(ctx) -> valeur sérialisable.
# Exemples : notes à revoir (knowledge), état de la veille (watch). Une erreur d'un bloc donne None.
OVERVIEW: dict[str, Callable[[ToolContext], Any]] = {}
# Sections propres d'un domaine dans le guide du connecteur (ressource paddock://guide) : titre -> texte.
GUIDE_SECTIONS: dict[str, str] = {}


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


def register_overview(name: str, fn: Callable[[ToolContext], Any]) -> None:
    if name in OVERVIEW:
        raise ValueError(f"Bloc d'état déjà déclaré : {name}")
    OVERVIEW[name] = fn


def register_guide_section(title: str, text: str) -> None:
    """Section du guide du connecteur : ce que Claude doit savoir pour remplir les arguments d'un outil."""
    if title in GUIDE_SECTIONS:
        raise ValueError(f"Section du guide déjà déclarée : {title}")
    GUIDE_SECTIONS[title] = text


def search_items(result: Any) -> list[dict[str, Any]]:
    """Résultats d'un Kind.search, qu'il renvoie une liste ou un dict {"items": [...], ...}."""
    if isinstance(result, dict):
        return list(result.get("items") or [])
    return list(result or [])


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
