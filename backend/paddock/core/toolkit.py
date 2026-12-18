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

import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from collections.abc import Callable

from .vocab import STATUSES  # noqa: F401  (vocabulaire des statuts, réexporté pour les domaines)

MAX_LIMIT = 100
DEFAULT_LIMIT = 25
SORT_DIRECTIONS = ("asc", "desc")
DIRECTION_LABELS = {"asc": "croissant", "desc": "décroissant"}
_SORT_KEY = re.compile(r"^[a-z][a-z0-9_]{0,40}$")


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
class Sort:
    """Tri offert par un kind. key : clé fermée (le kind la traduit en une expression écrite dans son code, jamais
    à partir de la valeur reçue) ; label : libellé français ; direction : sens par défaut (asc ou desc) ; group :
    regroupement facultatif pour l'interface (« Aptitude »)."""

    key: str
    label: str
    direction: str = "asc"
    group: str | None = None


@dataclass(frozen=True)
class SortChoice:
    """Tri validé par le socle (resolve_sort), transmis à Kind.list en argument nommé sort."""

    key: str
    direction: str
    label: str

    @property
    def descending(self) -> bool:
        return self.direction == "desc"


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
    sorts : tris offerts. Un kind qui en déclare accepte list(..., sort=SortChoice) ; le socle ne passe sort que si
    un tri est demandé (sans tri : ordre par défaut du kind, inchangé). Le tri départage toujours par identifiant
    (pagination stable) et range les valeurs absentes en dernier.
    """

    name: str
    scope: str
    description: str
    list: Callable[[ToolContext, dict[str, Any], int, int], dict[str, Any]]
    get: Callable[[ToolContext, Any], dict[str, Any]]
    search: Callable[[ToolContext, str, int], list[dict[str, Any]] | dict[str, Any]] | None = None
    filters: dict[str, str] = field(default_factory=dict)
    freshness: Callable[[ToolContext], dict[str, Any]] | None = None
    sorts: tuple[Sort, ...] = ()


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
    keys = [s.key for s in kind.sorts]
    if len(set(keys)) != len(keys) or not all(_SORT_KEY.match(k) for k in keys):
        raise ValueError(f"Kind {kind.name} : clés de tri invalides ou en double")
    if any(s.direction not in SORT_DIRECTIONS for s in kind.sorts):
        raise ValueError(f"Kind {kind.name} : sens de tri attendu parmi {', '.join(SORT_DIRECTIONS)}")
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


# --- Tris ------------------------------------------------------------------------------------------------------

def describe_sorts(kind: Kind) -> list[dict[str, Any]]:
    """Tris d'un kind tels que publiés (registre du pont, guide) : clé, libellé, sens par défaut, groupe."""
    return [{"key": s.key, "label": s.label, "direction": s.direction, "group": s.group} for s in kind.sorts]


def resolve_sort(kind: Kind, key: Any, direction: Any) -> SortChoice | None:
    """Valide un tri demandé contre la liste fermée du kind. Rien de demandé : None (ordre par défaut). Clé ou sens
    inconnu : ToolError, jamais de repli silencieux."""
    if key in (None, ""):
        if direction not in (None, ""):
            raise ToolError("direction sans sort : préciser aussi la clé de tri")
        return None
    sorts = {s.key: s for s in kind.sorts}
    if not isinstance(key, str) or key not in sorts:
        known = ", ".join(sorts) or "aucun"
        raise ToolError(f"Tri inconnu pour {kind.name} : {str(key)[:40]!r} (tris disponibles : {known})")
    if direction in (None, ""):
        direction = sorts[key].direction
    if not isinstance(direction, str) or direction.lower() not in SORT_DIRECTIONS:
        raise ToolError("direction : asc (croissant) ou desc (décroissant)")
    return SortChoice(key, direction.lower(), sorts[key].label)


def sort_summary(choice: SortChoice | None) -> dict[str, str] | None:
    return None if choice is None else {"key": choice.key, "direction": choice.direction, "label": choice.label}


def sql_order(choice: SortChoice | None, expressions: dict[str, str | tuple[str, ...]], tiebreak: str,
              default: str) -> str:
    """Clause ORDER BY : default sans tri ; sinon l'expression (ou les expressions successives) écrite dans le code
    pour cette clé, dans le sens demandé, valeurs absentes en dernier, puis tiebreak (identifiant) pour une
    pagination stable."""
    if choice is None:
        return default
    expression = expressions.get(choice.key)
    if expression is None:
        raise ToolError(f"Tri {choice.key} indisponible pour cette liste")
    parts = (expression,) if isinstance(expression, str) else expression
    direction = "DESC" if choice.descending else "ASC"
    return ", ".join([*(f"{part} {direction} NULLS LAST" for part in parts), tiebreak])


def sort_items(items: list[Any], choice: SortChoice | None, keys: dict[str, Callable[[Any], Any]],
               tiebreak: Callable[[Any], Any]) -> list[Any]:
    """Même règle que sql_order pour une liste déjà en mémoire : départage par tiebreak (croissant), valeurs
    absentes en dernier. Sans tri : liste inchangée."""
    if choice is None:
        return items
    key = keys.get(choice.key)
    if key is None:
        raise ToolError(f"Tri {choice.key} indisponible pour cette liste")
    ordered = sorted(items, key=tiebreak)
    present = [i for i in ordered if key(i) is not None]
    present.sort(key=key, reverse=choice.descending)   # tri stable : l'ordre du départage est gardé
    return present + [i for i in ordered if key(i) is None]
