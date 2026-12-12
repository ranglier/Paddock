# Provenance du socle

Le dossier `core/` reprend des fichiers de Maze (https://github.com/ranglier/Maze, licence MIT, même auteur).
Commit de référence : `15efcb8dac637a1301c9ea357a683b9674499244` (20 novembre 2026).

Chaque brique a été examinée avant d'être reprise : garder, adapter ou abandonner. Ce tableau sert à reporter
les correctifs de Maze.

| Fichier Paddock | Fichier Maze | Verdict | Modifications |
|---|---|---|---|
| `core/db.py` | `backend/maze/db.py` | Adapter | Retrait de l'extraction de texte HTML et de la traduction des messages ; variables d'environnement `PADDOCK_*` ; ensembles `JSON_COLUMNS` et `BOOL_COLUMNS` vides, complétés par les domaines |
| `migrations/001_users.sql` | `migrations/003_users.sql`, `007_session_key.sql` | Adapter | Rôles `admin` et `user` ; pas de table des campagnes |
| `migrations/002_core_sessions.sql` | `migrations/029_login_addresses.sql` | Garder | Table `login_addresses` seule, sans `IF NOT EXISTS` (aucune base antérieure à reprendre) |
| `migrations/003_core_connector.sql` | `migrations/015_claude_connector.sql`, `024`, `033` | Adapter | Plus de `mcp_grants` (droits par campagne) ni de client unique de l'instance : table `mcp_clients`, un client OAuth par compte ; `mcp_tokens` et `mcp_log` rattachés au compte (`account_id`, cascade) ; connecteur coupé par défaut |
| `core/config.py` | `backend/maze/config.py` | Adapter | Variables `PADDOCK_*` lues dans un dictionnaire passé en paramètre (tests sans modifier l'environnement) ; retrait du mot de passe de premier démarrage, de la langue, des réglages du temps réel, des images, de la mise à jour et de l'adresse des sources ; clé de session créée avec les droits 0600 dès l'ouverture ; `PADDOCK_BACKUP_KEEP` |
| `core/auth.py` | `backend/maze/auth.py` | Adapter | scrypt et vérification factice gardés tels quels ; retrait des droits par campagne (`visible_campaign_ids`, `can_access`), de la langue du compte et de `bootstrap_admin` (création par commande) |
| `core/throttle.py` | `backend/maze/throttle.py` | Garder | Algorithme inchangé (fenêtre par adresse, délai croissant par compte, adresses connues, essai unique hors file) ; messages en français sans i18n ; numéro de migration |
| `core/limits.py` | `backend/maze/limits.py` | Adapter | Table des routes de Maze (images, imports, textes longs) remplacée par `ROUTE_LIMITS`, que les domaines complètent ; /mcp 4 Mio, routes publiques 64 Kio, autres 2 Mio |
| `core/web.py` | `backend/maze/api.py` (utilitaires) | Adapter | `tx`, `threaded`, `in_tx`, `parse`, `parse_body`, `loads`, `path_id`, `RequestValidationError` repris ; routes des campagnes et des fiches abandonnées |
| `core/middleware.py` | `backend/maze/app.py` (AuthMiddleware, SecurityHeadersMiddleware, ProxyCheckMiddleware) | Adapter | Accès refusé par défaut sous /api/ (seules les routes publiques listées échappent à la session) ; nouveau `OriginCheckMiddleware` (CSRF : en-tête Origin, ou Referer, exigé et comparé à `PADDOCK_PUBLIC_URL` sur toute requête modifiante, sauf /mcp et /oauth/token) ; CSP sans `blob:` |
| `core/accounts.py` | `backend/maze/api.py` (login, logout, change_password, auth_status), `backend/maze/admin.py` (comptes), `backend/maze/schemas.py` (modèles des comptes) | Adapter | Plus de route `/api/auth/setup` ; rôles `admin` et `user` ; plus d'appartenance aux campagnes ni de langue ; `create_account` commun à la commande et à l'API ; `check_password` partagé par la connexion et l'autorisation OAuth ; perte d'accès (désactivation, suppression, mot de passe) révoque aussi les jetons du connecteur (`ACCESS_LOST_HOOKS`) |
| `core/connector.py` | `backend/maze/connector.py` | Adapter | Connecteur ouvert à tout compte actif (plus de `valid_admin`, plus d'identité « Claude » restreinte aux campagnes) ; client OAuth par compte (`new_client`, `find_client`) ; jetons liés au client et au compte ; routes du compte (`/api/connector`) et de l'administration (`/api/admin/connector` : activer, couper, révoquer les jetons d'un compte) |
| `core/oauth.py` | `backend/maze/oauth.py` | Adapter | Tout compte actif peut autoriser, mais seulement le compte propriétaire du client ; page d'autorisation en français, aux couleurs de Paddock, sans liste de campagnes ; codes liés au client ; vérification du client avant d'émettre les jetons |
| `core/mcp.py` | `backend/maze/mcp.py` | Adapter | Transport JSON-RPC, lots, 401 avec `resource_metadata` et journal repris ; outils de Maze abandonnés ; outils génériques `overview`, `search`, `list`, `get` sur `toolkit.KINDS`, outils de `toolkit.TOOLS`, outil de test `ping` ; transaction ouverte par le socle (lecture seule sauf `write=True`), écriture refusée en clair ; plus d'appels internes à l'API REST (`Context.api`) |
| `core/guide.py` | `backend/maze/mcp_guide.py` | Adapter | Une seule ressource (`paddock://guide`) composée à partir des registres, sans invites ; règles du projet (pas de mémoire, Global, sources, statuts, unique et Reference Document) |
| `core/backup.py` | `backend/maze/backup.py` | Adapter | Sauvegarde seule : copie SQLite cohérente, écrite en `.part` puis renommée, rotation ; plus d'archive tar ni d'images, de restauration depuis l'interface, de fusion des comptes ni de contrôle d'espace disque (restauration à la main, docs/fr/installation.md) |
| `app.py` | `backend/maze/app.py` | Adapter | Fabrique `app_factory`, verrou du dossier de données, migration au démarrage, `/api/health`, service de l'interface ; découverte des domaines (`paddock/<domaine>/tools.py` et `api.py`) ; plus de temps réel, médias, Foundry, corbeille, i18n, restauration ni contrôle du proxy |
| `__main__.py` | `backend/maze/backup.py` (`__main__`) | Adapter | Commandes `create-admin` (mot de passe saisi sans écho ou lu dans un fichier, jamais en argument) et `backup` |
| `frontend/build.mjs`, `index.html`, `package.json` | `frontend/build.mjs`, `index.html`, `package.json` | Adapter | Sans empreinte du schéma de l'éditeur ni catalogues de traduction ; dépendances réduites à react, react-dom et esbuild (mêmes versions) |
| `frontend/src/api.js` | `frontend/src/api.js` | Adapter | Client `fetch` réduit (pas d'envoi de fichiers, pas d'en-tête de version, pas d'i18n) |
| `frontend/src/*` (autres) | - | Nouveau | Écrans du socle : connexion, accueil, connecteur Claude, administration ; thème sombre de Paddock |
| `Dockerfile` | `Dockerfile` | Adapter | Mêmes images de base épinglées ; sans police pour les cartes ni module Foundry ; sans WebSocket |
| `docker-compose.example.yml` | `docker-compose.yml` | Adapter | Générique (exemple) ; sans mot de passe initial ; montages `./control` et `./status:ro` de la mise à jour |
| `.github/workflows/ci.yml` | `.github/workflows/ci.yml` | Adapter | Tests du serveur, ruff et construction de l'interface ; sans Playwright, Foundry ni contrôle du verrou npm |

| `core/updater.py` | `backend/maze/admin.py` (« Mise à jour » : `_read`, `_operation_alive`, `_updater_status`, `system_status`, `_request_action`) | Adapter | Lecture dans `status/` seulement (sans repli sur `control/`) ; lectures bornées (64 Kio d'info, 256 Kio de commits et de fin de journal), fichiers ordinaires ouverts sans suivre de lien, clés d'info et états dans des listes fermées ; demande écrite sans suivre de lien ; `help` quand le service n'est pas installé ; sans traduction ni avertissement de proxy |
| `core/config.py` (`control_dir`, `status_dir`) | `backend/maze/config.py` | Adapter | `PADDOCK_CONTROL_DIR`, `PADDOCK_STATUS_DIR` ; version déjà lue dans `PADDOCK_VERSION` |
| `core/backup.py` (`suffix`), `__main__.py` (`backup --suffix`) | `backend/maze/backup.py` (`--suffix`) | Adapter | Copie SQLite `paddock-<date>-maj.db`, rotation à part (3) ; la rotation quotidienne ne compte plus que les copies sans suffixe et ne touche jamais aux `-avant-restauration` |
| `deploy/update.sh` | `deploy/update.sh` | Adapter | Service `paddock`, `PADDOCK_VERSION`, `paddock:previous`, `PADDOCK_GID`, verrou `.git/paddock-update.lock` ; branche par argument, `PADDOCK_BRANCH` ou main, nom vérifié ; plus de secret obligatoire, mais `docker-compose.yml` exigé et ses montages signalés ; restauration du retour arrière par `sh` dans un conteneur jetable (copie de `backups/`, base migrée gardée en `-avant-restauration`), indépendante de l'image, au lieu de `maze.backup --restore --exact` ; unités comparées par `install-updater.sh --check` ; codes 0/1/3/4/5 inchangés |
| `deploy/paddock-updater.sh` | `deploy/maze-updater.sh` | Adapter | Mêmes protections (sens unique, renommage sans suivre de lien, fichier ordinaire, 512 octets, liste fermée, nom filtré, verrou `flock`, écritures atomiques) ; `adopt_legacy` abandonnée ; `control/` doit aussi ne pas être un lien ; `PADDOCK_BRANCH` vérifiée |
| `deploy/install-updater.sh` | - (marche à suivre de `docs/fr/guide.md`) | Nouveau | Installation unique : `control/`, contrôle du compose, unités rendues pour le dossier et le propriétaire du dépôt, activation ; `--check` pour `update.sh` |
| `deploy/systemd/paddock-updater.{path,service,timer}` | `deploy/systemd/maze-updater.*` | Adapter | Chemin `/opt/paddock` et `User=`/`Group=` génériques, remplacés à l'installation |
| `frontend/src/screens/Updates.jsx` | `frontend/src/components/AdminPage.jsx` (`UpdatesSection`) | Adapter | Sans i18n ni notifications ; confirmation par `window.confirm` ; mise en page pour téléphone |
| `backend/tests/test_deploy.py` | `backend/tests/test_deploy.py` | Adapter | Mêmes scénarios avec docker, sudo et systemctl simulés ; plus la restauration exécutée par `sh`, la branche, le compose et l'installation ; sans tests de transition |

### Fichiers de Maze abandonnés

| Fichier Maze | Raison |
|---|---|
| `backend/maze/collab.py` | Édition en temps réel (WebSocket) : pas d'éditeur dans Paddock |
| `comments.py`, `documents.py`, `docsections.py`, `versions.py`, `templates.py` | Fiches rédigées, commentaires, versions et modèles : propres aux campagnes de Maze |
| `entries.py`, `entry_history.py`, `places.py`, `search.py`, `timeline.py` | PNJ, factions, lieux, recherche et chronologie des campagnes ; la recherche passe par les Kind des domaines |
| `maps.py`, `scenemap.py`, `mcp_maps.py` | Cartes : hors périmètre |
| `imaging.py`, `image_copy.py`, `htmlimg.py`, `media_admin.py`, `mediafiles.py`, `mcp_images.py` | Images : Paddock n'en stocke pas |
| `uploads.py`, `mcp_upload.py` | Dépôt d'images demandé par Claude ; le principe (lien de dépôt à usage unique) est à reprendre au jalon J3 pour les fichiers d'import |
| `fetch.py` | Téléchargement d'images par adresse : hors périmètre |
| `foundry.py`, `foundry_html.py`, `foundry_module/` | Module Foundry VTT : hors périmètre |
| `trash.py` | Corbeille des fiches : sans objet |
| `transfer.py` | Export et import de campagnes : sans objet |
| `defaults.py`, `demo.py` | Données par défaut et démonstration des campagnes |
| `i18n/` | Paddock est en français seulement (cadrage, section 1) |
| `schemas.py` | Modèles des campagnes ; ceux des comptes sont dans `core/accounts.py` |
| `mcp_tools.py` | Outils d'écriture par lots des campagnes ; remplacés par le contrat `core/toolkit.py` |
| `admin.py` (sauvegardes, comptes, campagnes) | Sauvegarde reprise en commande ; comptes dans `core/accounts.py` ; la partie « Mise à jour » est portée dans `core/updater.py` (tableau ci-dessous) |
| `deploy/Caddyfile.maze`, `deploy/installation-debian.md`, `maze-backup.service`, `maze-backup.timer` | Reverse proxy et machine propres à l'instance de Maze ; la sauvegarde quotidienne est une ligne de crontab (docs/fr/installation.md) |
| `backend/tests/fixtures/deploy-avant-lot2`, `TransitionTest`, `adopt_legacy` de `maze-updater.sh`, repli de lecture dans `control/` (`_status_source`) | Transition propre à Maze (anciens scripts qui écrivaient leur état dans `control/`) : Paddock n'a jamais eu ce service |
| `MigrationMarkerTest` de `test_deploy.py` | Déjà couvert par les tests de `core/db.py` (marque `.migration-en-cours`) |
| `app.py` (SchemaVersionMiddleware, RestoringMiddleware, nettoyage des fichiers temporaires) | Affichage de l'avertissement de proxy dans l'administration (journal seulement, revue B4), versions de l'éditeur, restauration en ligne et fichiers temporaires d'import : sans objet en J1 |
