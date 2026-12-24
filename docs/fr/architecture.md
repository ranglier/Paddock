# Architecture de Paddock

## Vue d'ensemble

Un seul conteneur : serveur Starlette, base SQLite, interface servie par le même processus. Le connecteur MCP
(serveur sous `/mcp`, autorisation OAuth par compte) expose à Claude le référentiel du jeu et les données du compte ;
le pont HTTP (`/api/k`, `/api/t`…) expose les mêmes registres à l'interface.

```
backend/paddock/
  core/         socle repris de Maze : base, comptes, sessions, OAuth, transport MCP, pont HTTP (core/PROVENANCE.md)
  migrations/   migrations SQL numérotées, une seule suite pour toute l'appli
  ref/          référentiel du jeu, lu dans master.mdb (tables ref_*) ; chaîne d'import d'un master.mdb reçu
  roster/       données du compte : umas, cartes support, vétérans ; envoi des fichiers, jeton d'envoi, dépôt
  calc/         calculs déterministes, chacun avec sa formule, sa source et son statut
  knowledge/    base de connaissance : sources, faits, règles, hygiène
  prep/         préparations de Champions Meeting
  races/        relevés de course d'une préparation et « face au peloton » (docs/fr/releves-course.md)
  trials/       Team Trials : équipe de 15 places et file de runs (docs/fr/team-trials.md)
  watch/        veille des changements du jeu
  umamoe/       recherche de parents et CM Data sur uma.moe, à la demande
  art/          illustrations des umas et des cartes support, cache dans le volume (docs/fr/images.md)
  settings/     réglages de l'instance (Administration > Réglages) : valeurs et secrets hors de la base
backend/tests/  tests unittest
frontend/       interface React, construite par esbuild (docs/fr/interface.md)
deploy/         déploiement générique : mise à jour (update.sh, paddock-updater.sh, install-updater.sh, systemd/),
                script de synchronisation (deploy/sync)
status/         état publié par le service de mise à jour de l'hôte (contenu jamais suivi par git)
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

| Numéro | Fichier | Domaine |
|---|---|---|
| 001 à 003 | `001_users`, `002_core_sessions`, `003_core_connector` | socle (comptes, sessions, connecteur) |
| 004 | `004_ref` | référentiel |
| 005 | `005_roster` | roster |
| 006 | `006_knowledge` | connaissance |
| 007 | `007_watch` | veille |
| 008 | `008_prep` | préparations |
| 009 | `009_roster_upload_tokens` | jeton d'envoi du roster |
| 010 | `010_upload_tickets` | liens de dépôt demandés par Claude (`request_upload`) |
| 011 | `011_users_web_epoch` | déconnexion de toutes les sessions de l'interface |
| 012 | `012_core_refresh_replay` | détection du rejeu d'un jeton de rafraîchissement du connecteur |
| 013 | `013_knowledge_doc_sources` | sources des textes de référence (adresses vérifiées périodiquement) |
| 014 | `014_art` | état du cache des illustrations (absences, échecs, plafonds, interrupteur) |
| 015 | `015_roster_captures` | vétéranes saisies depuis une capture d'écran (`roster_veteran_captures`) |
| 016 | `016_umamoe_lender_parents` | parent partagé d'un prêteur relevé sur uma.moe, gardé avec sa date |
| 018 | `018_umamoe_cm_data` | CM Data de uma.moe (liste et résumés de snapshots), cache commun à l'instance |
| 019 | `019_ref_scenario_cards` | référentiel : cartes Pal ou Group d'un scénario, cartes interdites par scénario |
| 021 | `021_race_entries` | relevés de course : entrées, courses, coureuses alignées, fiches adverses, leurs skills |
| 022 | `022_trials` | Team Trials : places de l'équipe (`trials_slots`) et file de runs (`trials_queue`) |
| 023 | `023_ref_event_skills` | référentiel : skills d'événements des cartes support, relevés sur GameTora |

Les numéros suivants sont pris dans l'ordre des fusions, sans trou ni doublon.

## Découverte des domaines

Au démarrage, `app.load_domains()` parcourt les paquets de `paddock/` (sauf `core`) et importe, s'ils existent :

- `<domaine>/tools.py` : déclarations auprès de `paddock.core.toolkit` (kinds, outils, blocs d'état) ;
- `<domaine>/api.py` : liste `routes` de routes HTTP, et ensemble facultatif `BEARER_PATHS` de routes qui acceptent
  aussi le jeton propre du domaine (aujourd'hui : l'envoi du roster).

Toute route sous `/api/` exige une session (middleware `AuthMiddleware`), sauf les routes publiques du socle et une
requête portant `Authorization: Bearer` sur une route de `BEARER_PATHS` (la route authentifie alors ce jeton seul).
Toute requête modifiante doit porter l'en-tête `Origin` de l'interface (`OriginCheckMiddleware`), sauf `/mcp`,
`/oauth/token` et les requêtes Bearer sur `BEARER_PATHS`. Un domaine qui reçoit un gros corps déclare sa limite
dans `core.limits.ROUTE_LIMITS`. Une erreur d'import d'un module empêche le démarrage.

## Contrat des domaines (`core/toolkit.py`)

Un domaine n'écrit pas de code MCP ni de route générique. Dans `tools.py`, il déclare :

- des `Kind` : familles d'objets servies par `search`, `list` et `get` (`name`, `scope` « ref » ou « account »,
  `description`, `list`, `get`, `search` facultatif, `filters`, `freshness` facultatif, `sorts` facultatif) ;
- des `Tool` : outils propres (`name`, `description`, `input_schema`, `handler`, `write`, `admin_only`,
  `outbound`) ; `outbound` : l'outil fait un appel réseau long, le socle ne lui ouvre qu'une transaction en lecture
  et l'outil écrit par ses propres transactions courtes sur `ctx.db_path` (le verrou d'écriture n'est pas tenu
  pendant l'appel ; `write` garde son sens pour les droits et l'annotation `readOnlyHint`) ;
- leurs erreurs : `ToolError`, ou ses sous-classes `NotFound` (introuvable dans ce compte) et `Conflict` (révision
  périmée) ;
- des blocs d'état de l'outil overview : `register_overview(nom, fn(ctx))` ;
- des sections du guide du connecteur (`paddock://guide`) : `register_guide_section(titre, texte)`, pour tout ce que
  Claude doit savoir pour remplir les arguments d'un outil (il ne lit pas `docs/`).

Chaque fonction reçoit un `ToolContext` :

| Champ | Contenu |
|---|---|
| `conn` | connexion dans une transaction ouverte par le socle : lecture seule, sauf outil `write=True` |
| `account_id` | compte du jeton OAuth (connecteur) ou de la session (pont HTTP) ; jamais un argument |
| `db_path` | chemin de la base, pour écrire hors de la transaction (journal d'un appel sortant) |
| `is_admin` | rôle du compte |
| `base_url` | adresse publique de Paddock, pour construire un lien |

Règles :

- `Kind.list` renvoie `{"items", "total", ...}` ; `Kind.search` une liste ou `{"items": [...], ...}` ;
- `Kind.freshness(ctx)` renvoie la date de mise à jour des données du kind ; overview la reprend ;
- tris : `Kind.sorts` est une liste fermée de `Sort(key, label, direction, group)` (clé, libellé français, sens par
  défaut `asc` ou `desc`, groupe facultatif pour l'interface, par exemple « Aptitude »). Le socle valide le tri
  demandé (`toolkit.resolve_sort` : clé inconnue, sens inconnu ou sens sans clé : `ToolError`, jamais de repli) et
  appelle alors `list(ctx, filters, offset, limit, sort=SortChoice)` ; sans tri, l'appel est inchangé et l'ordre
  par défaut du kind reste. Le kind traduit la clé en une expression écrite dans son code (`toolkit.sql_order`,
  ou `toolkit.sort_items` pour une liste en mémoire) : jamais de SQL construit à partir de la valeur reçue ; valeurs
  absentes en dernier, égalités départagées par identifiant (pagination stable). Le tri porte sur toute la liste
  filtrée, avant la pagination ; `search` ne trie pas. La réponse de `list` porte `sort` (`key`, `direction`,
  `label`, ou `null`) ;
- `admin_only` : l'outil n'est publié qu'aux administrateurs et refusé aux autres, par le connecteur comme par le
  pont ;
- réponses bornées, paginées par `offset` et `limit` (100 au plus) ;
- des faits, jamais de score ni de classement ;
- chaque réponse de données de compte ou de référentiel indique sa fraîcheur.

Vocabulaire commun : `core/vocab.py`, `STATUSES` (`verified_in_game`, `document`, `guide`, `heuristic`), repris par
la base de connaissance et par les calculs.

Points d'extension branchés à l'intégration : `calc.loaders.set_affinity_loader` (chargeur par défaut
`calc.loaders.load_affinity`, posé par `calc/tools.py`) et `knowledge.hygiene.set_cm_end_loader`
(`ref.queries.cm_end_dates`, posé par `knowledge/tools.py`).

## Connecteur MCP (`core/mcp.py`)

`POST /mcp`, JSON-RPC 2.0 sans état, jeton OAuth du compte. Outils génériques : `overview`, `search`, `list`, `get`,
`ping`. Outils des domaines :

| Outil | Domaine | Transaction | Réservé |
|---|---|---|---|
| `annotate_veteran` | roster | écriture | |
| `roster_status` | roster | lecture | |
| `capture_create`, `capture_update`, `capture_delete`, `capture_confirm` | roster | écriture | |
| `capture_list` | roster | lecture | |
| `request_upload` | roster | écriture | |
| `calc` | calc | lecture | |
| `doc_search`, `doc_sources`, `notes_for`, `notes_to_review` | knowledge | lecture | |
| `doc_refresh` | knowledge | écriture par transactions courtes (`outbound`) | administrateurs |
| `note_create`, `note_update`, `note_review` | knowledge | écriture | |
| `entry_create`, `entry_update`, `entry_remove` | races | écriture | |
| `entry_list`, `opponent_stats` | races | lecture | |
| `watch_status` | watch | lecture | |
| `watch_ack` | watch | écriture | administrateurs |
| `trials_team` | trials | lecture | |
| `trials_slot_set`, `trials_queue_add`, `trials_queue_update`, `trials_queue_reorder` | trials | écriture | |
| `parent_search` | umamoe | lecture (journal et relevés de prêteurs hors transaction) | |
| `cm_data` | umamoe | lecture, cache par transactions courtes (`outbound`) | `diagnostic` : administrateurs |

Kinds : `skill`, `uma`, `character`, `support_card`, `factor`, `race`, `cm`, `scenario`, `doc_section` (portée
« ref ») ; `owned_uma`, `owned_support`, `veteran`, `note` (portée « account »).

`list` accepte `sort` (clé de tri du kind) et `direction` (`asc` ou `desc`). Le guide `paddock://guide` liste les
tris de chaque kind avec leur libellé et leur sens par défaut.

`overview` renvoie le compte, chaque kind (portée, description, filtres, clés de tri, total, fraîcheur), les outils
visibles du compte et les blocs d'état (`notes_to_review` : nombre de notes à revoir ; `reference_documents` :
titre, version et date de dernière vérification de chaque texte de référence ; `watch` : veille activée, dernière
version relevée, alertes ouvertes ; `veteran_captures` : nombre de vétéranes saisies par capture par état). Un bloc
en erreur vaut `null`. L'interrupteur de l'instance (Administration)
suspend le connecteur ; chaque appel est journalisé.

## Pont HTTP (`core/bridge.py`)

Toutes les routes sont sous `/api/`, donc protégées par la session ; le compte servi est celui de la session.

| Route | Effet |
|---|---|
| `GET /api/k/{kind}?offset=&limit=&sort=&direction=&<filtres>` | `Kind.list` : `{"items", "total", "sort", ...}` |
| `GET /api/k/{kind}/{id}` | `Kind.get` |
| `GET /api/search?q=&kinds=a,b&limit=` | `Kind.search` : `{"items", "searched", "found", "truncated"}` (tour à tour par kind) |
| `POST /api/t/{tool}` (arguments en JSON) | `Tool.handler` ; réponse = résultat de l'outil |
| `GET /api/registry` | kinds (nom, portée, description, filtres, tris) et outils visibles (schéma, écriture, réservé) |
| `GET /api/overview` | même contenu que l'outil overview |

Mêmes règles que le connecteur : transaction en lecture seule sauf outil `write=True`, `admin_only` appliqué, compte
jamais pris dans un paramètre (un filtre inconnu est refusé). Erreurs : `{"detail": "message en français"}` avec 400
(`ToolError`, paramètre invalide), 403 (outil réservé, origine refusée), 404 (kind ou outil inconnu,
`toolkit.NotFound`), 409 (`toolkit.Conflict` : révision périmée, l'objet a changé depuis sa lecture), 500 si un outil
en lecture seule tente d'écrire. Le connecteur rend ces deux sous-classes de `ToolError` comme toute erreur d'outil
(`isError`, message en français). L'interrupteur du connecteur ne coupe pas le pont et les appels du pont ne vont pas
au journal du connecteur.

## Envoi des fichiers, de bout en bout

Trois voies, un seul traitement (`roster.api.process`) :

- script de synchronisation (`deploy/sync/paddock-sync.ps1`) : `POST /api/roster/upload` avec le jeton d'envoi du
  compte (`Authorization: Bearer`, origine `sync`) ;
- interface : `POST /api/roster/preview` puis `POST /api/roster/upload` avec la session (origine `manual`) ;
- lien de dépôt demandé par Claude (`request_upload`) : page `/depot/<jeton>`, aperçu puis import (origine
  `manual`), dans le compte du jeton du connecteur.

Étapes :

1. Authentification (jeton d'envoi, session, ou ticket de dépôt), puis lecture du multipart : noms permis
   `card_data.json`, `support_card_data.json`, `trained_chara_data.json`, `master.mdb` ; 64 Mio au plus en tout.
   `master.mdb` est écrit dans un fichier temporaire du dossier de données (nom choisi par le serveur), seulement si
   le compte peut l'importer : sinon il n'est ni écrit ni ouvert, et la réponse le signale (`refused`). Les fichiers
   temporaires laissés par un arrêt brutal sont retirés au démarrage.
2. `master.mdb` reconnu comme base du jeu (`ref.pipeline.check_master`), sinon 400 et rien n'est écrit.
3. Fichiers d'export : `roster.upload.receive_upload` (ou `preview_upload`) dans une transaction d'écriture ; un
   fichier mal formé donne 400 et rien n'est écrit.
4. `master.mdb`, si le compte peut l'envoyer (administrateur, ou tout compte avec `PADDOCK_REF_UPLOAD=any`) :
   `ref.pipeline.install_master` :
   1. `ref.importer.import_master` charge le fichier dans les tables `ref_*`, puis `ref.event_skills.promote` fait
      entrer les skills d'événements dont la carte et le skill sont désormais connus (un échec y est journalisé, sans
      interrompre l'import) ;
   2. la copie courante devient `<données>/reference/master.previous.mdb`, le fichier reçu `master.mdb` ;
   3. s'il y avait une copie : `watch.diff.compare(ancienne, nouvelle)`, `watch.diff.record_reference_change`
      (alerte « référentiel modifié »), `knowledge.hygiene.flag_after_reference_change` sur les objets modifiés ;
   4. `watch.notify.notify_pending` ; un échec de notification ne fait jamais échouer l'envoi.
   Sinon le fichier est ignoré et signalé (`reference.status = "refused"`).
5. Réponse : résumé de l'import du roster et bloc `reference` (voir `docs/fr/roster.md`).

La commande `python -m paddock import-ref <master.mdb>` passe par la même chaîne (étape 4). Un seul import à la
fois, entre processus aussi : verrou de fichier `<données>/reference/.import.lock` (`fcntl.flock`) pris de l'import
jusqu'à l'alerte comprise, en plus du verrou du serveur ; une commande lancée pendant un envoi attend sa fin.

Lien de dépôt : ticket haché (table `upload_tickets`), valable 10 minutes, à usage unique ; le lien suffit, sans
session, et ne permet que le dépôt dans le compte qui l'a demandé (compte désactivé : lien mort ; mot de passe changé ou
compte supprimé : liens en attente expirés). Pages et réponses du dépôt en `Cache-Control: no-store` et
`Referrer-Policy: no-referrer` ; le jeton est masqué (`/depot/<jeton>`) dans le journal d'accès d'uvicorn. Un dépôt
refusé (fichier mal formé) rend le ticket ; Claude rappelle `request_upload` avec `ticket` pour connaître le résultat.

## Textes de référence, de bout en bout

Aucun fichier n'est copié sur le serveur. Un administrateur déclare l'adresse du document (interface, `POST
/api/admin/docs/sources`, ou `python -m paddock doc-source add`) ; `knowledge.fetch.check_source` la vérifie
aussitôt, puis la boucle de fond `knowledge.fetch.run_forever` à chaque échéance :

1. réservation de l'échéance suivante (transaction courte) ;
2. récupération hors de toute transaction : contrôle de l'adresse (liste blanche), export texte de Google Docs et sa
   seule redirection permise vers `*.googleusercontent.com`, contrôles du contenu (`docs/fr/connaissance.md`) ;
3. journal des appels, puis, si l'empreinte a changé, `knowledge.docs.import_document`, alerte
   `reference_doc_changed` et mise à jour de la source, dans une même transaction ;
4. `watch.notify.notify_pending` s'il y a une alerte (un échec ne fait rien échouer).

Un document sans adresse publique s'envoie en fichier texte (`POST /api/admin/docs/upload`) et passe par les mêmes
étapes 3 et 4. `python -m paddock import-doc` reste comme voie de secours.

## Illustrations

`GET /api/art/{kind}/{id}/{variant}` (session exigée) sert une image WebP du cache `<données>/art/`, ou la
télécharge une fois depuis uma.moe (`art.images.get_image`, hors de la boucle et des fils de SQLite, sans verrou
d'écriture pendant l'appel). Transport commun avec les documents (`knowledge.fetch.bounded_transport`). Règles,
plafonds, état et administration : `docs/fr/images.md`. Le connecteur n'expose rien pour les images.

## Sessions et jetons

| Accès | Lié à | Fermé par |
|---|---|---|
| cookie de session de l'interface | `users.session_epoch`, `session_key`, `web_epoch` | « Se déconnecter » (`web_epoch`, toutes les sessions du compte), changement de mot de passe, désactivation |
| jetons du connecteur Claude | `users.session_key` | révocation (page Connecteur, administration), changement de mot de passe, désactivation, nouveau client OAuth |
| jeton d'envoi du roster | compte | révocation, changement de mot de passe, désactivation |

La déconnexion ne coupe donc ni Claude ni le script de synchronisation : ils se révoquent à part. Un jeton de
rafraîchissement du connecteur ne sert qu'une fois ; son empreinte est gardée jusqu'à son échéance, et son rejeu
(jeton copié) révoque tous les jetons du client de ce compte : Claude doit alors être autorisé de nouveau.

## Réglages de l'instance (`settings/`)

Valeurs ordinaires et secrets réglés par un administrateur, hors de la base, dans `<données>/settings/` (dossier
0700) : `instance.json` (veille, intervalle, adresse de notification, recherche uma.moe, plafonds, relevé des skills
d'événements) et un fichier par secret (`umamoe_api_key`, `notify_token`), en 0600, écrits par renommage atomique,
effacés par suppression. Hors de la base, donc hors de la sauvegarde ; aucune migration. `settings.store.resolve` donne
la valeur effective et son origine : la configuration du serveur (variable d'environnement, secret Docker) prime et fixe
le réglage, sauf une valeur vide ou égale au défaut. Lus à chaque usage : `watch.settings.load(db_path)`,
`umamoe.tools.usage_guard`, `store.read_secret` (seul accès à la valeur d'un secret, réservé à l'envoi au service).

Routes, réservées aux administrateurs (session et contrôle d'origine comme toute route modifiante) :

| Route | Effet |
|---|---|
| `GET /api/admin/settings` | sections `watch`, `notify`, `umamoe`, `event_skills` (contenu sous le tableau) |
| `PATCH /api/admin/settings` | réglages ordinaires ; 400 hors limites (rien n'est écrit), 409 si fixé par la configuration |
| `PUT`, `DELETE /api/admin/settings/secrets/{umamoe_api_key,notify_token}` | remplace ou efface un secret ; la réponse ne le contient jamais |
| `POST /api/admin/settings/watch/check` | relevé manuel (`versions.check_now`) |
| `POST /api/admin/settings/notify/test` | notification d'essai (`notify.send_test`) |
| `POST /api/admin/settings/umamoe/test` | un appel d'essai de la clé (`UmamoeClient.test_key`) |
| `POST /api/admin/settings/event-skills/check` | relevé des skills d'événements (`ref.event_skills.check`) |

`GET /api/admin/settings` donne pour chaque section : chaque réglage (`value`, `source`, `locked`, `env`, limites),
l'état des secrets sans leur valeur (`defined`, `set_at`, `locked`), l'état de la veille et du relevé des skills
d'événements, les compteurs d'appels uma.moe.

Aucun outil du connecteur ni du pont ne lit ou ne change un réglage.

## Tâches de fond

Le cycle de vie de l'application lance `watch.versions.run_forever` (relevé de la version du jeu ; relit son
réglage à chaque réveil, chaque minute quand la veille est coupée, au plus tard toutes les cinq minutes sinon : activer
ou couper la veille ne demande aucun redémarrage) et `knowledge.fetch.run_forever` (vérification des sources de textes
de référence activées, et relevé hebdomadaire des skills d'événements s'il est activé ; sinon, une lecture de la base
par quart d'heure) et `art.images.run_preload`
(préchargement lent des illustrations, sans effet avec `PADDOCK_ART_PRELOAD=false`), les garde dans
`app.state.background_tasks` et les annule à l'arrêt.

## Mise à jour depuis l'administration (`core/updater.py`, `deploy/`)

Le conteneur n'a aucun accès à Docker. Deux dossiers du dépôt sur l'hôte, montés dans le conteneur, à sens unique :

| Dossier | Conteneur | Hôte (service `paddock-updater`) |
|---|---|---|
| `control/` (`PADDOCK_CONTROL_DIR`) | écrit seulement `request` (`check` ou `update`, demandeur, date), par renommage atomique | retire `request` par un renommage vers `status/` (aucun lien suivi), refuse tout ce qui n'est pas un fichier ordinaire, lit 512 octets, action dans une liste fermée ; n'y écrit jamais |
| `status/` (`PADDOCK_STATUS_DIR`, lecture seule) | lit `state`, `info`, `commits.tsv`, `update.log`, `.lock` : fichiers ordinaires seulement, lectures bornées | seul à écrire ; verrou `flock` sur `.lock` pendant toute l'opération |

Routes, réservées aux administrateurs, sous la session et le contrôle d'origine comme toute route modifiante :

| Route | Effet |
|---|---|
| `GET /api/admin/system` | `{"version", "updater"}` : `installed` (faux avec `help` si les dossiers ne sont pas montés ou si le service n'a rien publié), `state` (`idle`, `checking`, `updating`, `success`, `failed`, `rolledback`, `interrupted` si l'opération en cours a perdu son verrou), `pending`, `current`, `available`, `branch`, dates, `message`, `check_message`, `check_failed`, `commits` (100 au plus), `log` (200 dernières lignes) |
| `POST /api/admin/system/check` | dépose la demande de vérification ; 202, 409 si une opération est en cours ou attendue, 503 si le service n'est pas installé ou `control/` non accessible |
| `POST /api/admin/system/update` | idem pour la mise à jour |

Aucun outil du connecteur ne touche à la mise à jour : Claude ne peut pas redémarrer le serveur. Côté hôte,
`paddock-updater.sh` (déclenché par `paddock-updater.path` à l'arrivée d'une demande, et par `paddock-updater.timer`
pour la vérification quotidienne, qui ne met jamais à jour) lance `deploy/update.sh` : sauvegarde
`python -m paddock backup --suffix maj`, image `paddock:previous`, contrôle de santé sur `/api/health`, retour
automatique avec restauration de la base si la nouvelle version l'a migrée (`PRAGMA user_version` et marque
`.migration-en-cours` de `core/db.py`). Codes de sortie et marche à suivre : `docs/fr/installation.md`, section 8.

## Vétéranes saisies par capture : modèle

Une vétérane lue par Claude sur des captures d'écran (runs faites sur téléphone, entre deux exports du PC) est une
ligne de `roster_veterans` du compte, `source = 'capture'`, d'identifiant négatif `-roster_veteran_captures.id`
(compteur AUTOINCREMENT jamais réutilisé ; un identifiant du jeu est toujours positif : aucune collision). Choix
retenu plutôt qu'une table séparée : `roster_veteran_notes` et `prep_run_veterans` (clé étrangère composée vers
`roster_veterans`) la référencent sans changement, et toutes les lectures filtrent déjà sur le compte. Les colonnes
que la capture ne montre pas valent 0 en base et sont lues `null` pour `source = 'capture'` ; ses tables filles
(facteurs, lignée, victoires, deck) restent vides et sont lues `null`. `roster_veteran_captures` (migration 015)
porte la date de capture, l'état du rapprochement et la révision ; supprimée en cascade avec la ligne.
L'import ignore ces lignes pour ses différences (jamais « sorties du jeu ») et les rapproche dans sa transaction
(`roster/captures.py`, détail dans `docs/fr/roster.md`) : un import qui échoue ne fusionne rien. La fusion touche
`roster_veteran_notes`, `prep_run_veterans`, `prep_runs.parents_json`, `race_runners` et `trials_slots` par du SQL
simple, sans importer les domaines prep, races et trials. `calc` refuse une saisie comme parent d'un calcul d'affinité
(lignée inconnue).

## Données qui n'entrent jamais dans le dépôt

`master.mdb`, les exports de compte et tout secret. Les tests construisent des bases factices. Un test peut se
servir d'un vrai fichier s'il est indiqué par une variable d'environnement (`PADDOCK_TEST_MASTER_MDB`,
`PADDOCK_TEST_EXPORT_DIR`, `PADDOCK_TEST_AFFINITY_NOTES`, `PADDOCK_TEST_REFDOC`) et s'ignore sinon.
