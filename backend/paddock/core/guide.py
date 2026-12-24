"""Consignes servies à Claude par le connecteur : instructions du serveur (réponse à initialize, courtes) et guide
détaillé (ressource paddock://guide, composé à partir des registres de core/toolkit.py).

Les règles reprennent celles du projet : ne jamais répondre de mémoire sur le jeu, raisonner sur le serveur Global,
citer la source et donner le statut de chaque affirmation, lire la condition de l'unique et le document de référence
avant de proposer des skills.
"""

from __future__ import annotations

from . import toolkit

GUIDE_URI = "paddock://guide"

RULES = (
    "Règles (toujours) :\n"
    "- Ne jamais répondre de mémoire sur les mécaniques, la méta ou les données du jeu : s'appuyer sur les outils "
    "de Paddock, sur le Umamusume Global Reference Document (mécaniques) et sur uma.moe (méta).\n"
    "- Raisonner sur le serveur Global, jamais sur le serveur japonais.\n"
    "- Citer la source de chaque affirmation et donner son statut : vérifié en jeu, document, guide ou "
    "heuristique ; signaler ce qui n'est pas vérifié.\n"
    "- Avant de proposer des skills ou d'écrire une règle de conservation : lire la condition de l'unique de l'uma, "
    "celle de chaque skill et la section concernée du Reference Document.\n"
    "- Paddock fournit des faits datés et des calculs ; Claude fait la synthèse et rédige ; le joueur décide. "
    "Dire la date de mise à jour des données utilisées."
)

# Méthode de préparation : version courte dans les instructions du serveur (la lecture des conditions est déjà dans
# RULES), version longue dans le guide.
METHOD_SHORT = (
    "- Cibles de stats : deux sources datées pour chacune, dont les fiches adverses si elles existent.\n"
    "- CM Data de uma.moe (cm_data) : à lire au début d'une préparation.\n"
    "- Un risque relevé change la fiche de run, ou la fiche dit pourquoi on l'accepte."
)
METHOD = (
    "- Lire la condition de l'unique et celle de chaque skill avant d'écrire une règle de conservation.\n"
    "- Appuyer chaque cible de stat sur deux sources datées, dont les fiches adverses quand elles existent.\n"
    "- Lire les CM Data de uma.moe (cm_data) au début d'une préparation, pas après les premières courses.\n"
    "- Un risque relevé change la fiche de run, ou la fiche dit pourquoi on l'accepte (reasons)."
)

INSTRUCTIONS = (
    "Paddock : roster Umamusume Pretty Derby (serveur Global) du compte connecté et préparation des Champions "
    "Meetings. Les données servies sont celles du seul compte qui a autorisé ce connecteur.\n"
    "Outils : overview (état du compte, familles de données, volumes), search (plein texte), list (une famille, "
    "filtres, offset, limit), get (un objet complet), ping (compte connecté), plus les outils propres listés par "
    f"tools/list. Guide détaillé : ressource {GUIDE_URI}.\n"
    f"{RULES}\n{METHOD_SHORT}\n"
    "- Skills d'événements des cartes support (event_skills) : source GameTora, statut guide ; un événement "
    "« peut donner » un indice, jamais « donne » ; état non renseigné : le dire, ce n'est pas une absence.\n"
    "Répondre dans la langue du joueur (français par défaut)."
)


def guide_text() -> str:
    """Guide complet : règles, familles de données (kinds) et leurs filtres, outils propres des domaines."""
    lines = ["# Guide du connecteur Paddock", "", RULES, "", "## Méthode de préparation", METHOD, "",
             "## Familles de données (kind)"]
    if not toolkit.KINDS:
        lines.append("Aucune pour l'instant.")
    for kind in sorted(toolkit.KINDS.values(), key=lambda k: k.name):
        scope = "référentiel commun" if kind.scope == "ref" else "données du compte"
        lines.append(f"- {kind.name} ({scope}) : {kind.description}")
        for name, description in sorted(kind.filters.items()):
            lines.append(f"  - filtre {name} : {description}")
        for sort in kind.sorts:
            lines.append(f"  - tri {sort.key} : {sort.label} ({toolkit.DIRECTION_LABELS[sort.direction]} par défaut)")
    lines += ["", "## Outils propres"]
    if not toolkit.TOOLS:
        lines.append("Aucun pour l'instant.")
    for tool in sorted(toolkit.TOOLS.values(), key=lambda t: t.name):
        marks = [m for m, on in (("écriture", tool.write), ("administrateurs", tool.admin_only)) if on]
        suffix = " (" + ", ".join(marks) + ")" if marks else ""
        lines.append(f"- {tool.name}{suffix} : {tool.description}")
    for title, text in toolkit.GUIDE_SECTIONS.items():
        lines += ["", f"## {title}", text]
    lines += ["", "## Pagination", f"list : offset et limit (au plus {toolkit.MAX_LIMIT}, {toolkit.DEFAULT_LIMIT} par "
              "défaut) ; total donne le nombre d'objets. Préférer filtres et search à de longues listes.",
              "Tri : sort (une clé « tri » de la famille ci-dessus) et direction (asc ou desc, sinon le sens par "
              "défaut de la clé). Le tri s'applique à toute la liste filtrée avant la pagination ; égalités "
              "départagées par identifiant, valeurs absentes en dernier. Sans sort, ordre par défaut de la famille. "
              "Un tri est un ordre sur une valeur servie, pas un classement : le présenter comme tel. search garde "
              "son propre ordre et ne trie pas."]
    return "\n".join(lines)
