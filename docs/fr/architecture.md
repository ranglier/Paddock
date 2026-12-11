# Architecture de Paddock

## Vue d'ensemble

Un seul conteneur : serveur Starlette, base SQLite, interface servie par le même processus. Le connecteur MCP
(serveur sous `/mcp`, autorisation OAuth par compte) expose à Claude le référentiel du jeu et les données du compte.

```
backend/paddock/
  core/         socle repris de Maze : base, comptes, sessions, OAuth, transport MCP (voir core/PROVENANCE.md)
  migrations/   migrations SQL numérotées, une seule suite pour toute l'appli
  ref/          référentiel du jeu, lu dans master.mdb (tables ref_*)
  roster/       données du compte : umas, cartes support, vétérans (import des exports)
  calc/         calculs déterministes, chacun avec sa formule, sa source et son statut
  knowledge/    base de connaissance : sources, faits, règles, hygiène
  prep/         préparations de Champions Meeting
  watch/        veille des changements du jeu
backend/tests/  tests unittest
frontend/       interface React, construite par esbuild
deploy/         fichiers de déploiement génériques
docs/fr/        documentation
```

## Base de données

Une base SQLite. Accès par `paddock.core.db` : `transaction(db_path, write=...)` pour toute lecture ou écriture,
`run_db(fn, ...)` depuis une route asynchrone, `migrate(db_path)` au démarrage.

Trois familles de tables :

- socle : `users` et ce qui s'y rattache ;
- référentiel, préfixe `ref_` : commun à tous les comptes, rempli par import, mis à jour par upsert, jamais
  reconstruit à la main ; chaque import est tracé (date, empreinte du fichier source) ;
- données d'un compte : colonne `account_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE`, présente dans
  la clé ou dans un index ; toute requête filtre sur ce compte.

Dates : texte ISO 8601 en UTC (`strftime('%Y-%m-%dT%H:%M:%SZ', 'now')`).

### Numéros de migration

| Numéro | Domaine |
|---|---|
| 001 à 003 | socle (comptes, sessions, connecteur) |
| 004 | référentiel |
| 005 | roster |
| 006 | connaissance |
| 007 | veille |
| 008 | préparations |

Les numéros suivants sont pris dans l'ordre des fusions.

## Contrat des domaines avec le connecteur

Un domaine n'écrit pas de code MCP. Dans son module `tools.py`, il déclare auprès de `paddock.core.toolkit` :

- des `Kind` : familles d'objets servies par les outils génériques `search`, `list` et `get` ;
- des `Tool` : outils propres (`cm_brief`, `calc`…).

Le socle publie ces registres. Chaque fonction reçoit un `ToolContext` (connexion dans une transaction ouverte,
compte du jeton). Voir les docstrings de `core/toolkit.py`.

Règles :

- le compte servi ne vient jamais d'un argument ;
- réponses bornées, paginées par `offset` et `limit` ;
- des faits, jamais de score ni de classement ;
- chaque réponse de données de compte ou de référentiel indique sa fraîcheur (date du dernier import).

## Données qui n'entrent jamais dans le dépôt

`master.mdb`, les exports de compte et tout secret. Les tests construisent des bases factices. Un test peut se
servir d'un vrai fichier s'il est indiqué par une variable d'environnement (`PADDOCK_TEST_MASTER_MDB`,
`PADDOCK_TEST_EXPORT_DIR`) et s'ignore sinon.
