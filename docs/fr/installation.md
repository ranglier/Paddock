# Installation de Paddock

Paddock tourne dans un seul conteneur Docker : serveur Python (Starlette, uvicorn), base SQLite dans un volume,
interface servie par le même processus. Il se place derrière un reverse proxy qui fournit le HTTPS (Caddy, nginx…).

## 1. Construire et lancer

Prérequis : Docker avec le plugin compose, un nom de domaine pointant vers le reverse proxy.

```sh
git clone https://github.com/ranglier/Paddock.git paddock
cd paddock
cp docker-compose.example.yml docker-compose.yml
```

Créer à côté un fichier `.env` (il ne va jamais dans le dépôt) :

```sh
# Adresse publique, en HTTPS, sans barre finale.
PADDOCK_PUBLIC_URL=https://paddock.example.org
# Facultatif : port local d'écoute (8000 par défaut), adresse du reverse proxy si elle est connue.
# PADDOCK_PORT=8000
# FORWARDED_ALLOW_IPS=<adresse du reverse proxy>
```

Puis :

```sh
docker compose build
docker compose up -d
docker compose logs -f paddock     # « Paddock prêt » puis Ctrl+C
```

Le reverse proxy relaie tout le domaine vers `127.0.0.1:8000` (ou le port choisi), en transmettant les en-têtes
`X-Forwarded-For` et `X-Forwarded-Proto`. Exemple Caddy : `paddock.example.org { reverse_proxy 127.0.0.1:8000 }`.

`FORWARDED_ALLOW_IPS` : uvicorn ne croit les en-têtes `X-Forwarded-*` que des adresses listées. La valeur par défaut
(tous les réseaux privés et locaux) fonctionne partout mais fait confiance à tout conteneur ou poste du réseau local,
qui pourrait alors choisir son adresse apparente et contourner la limitation des tentatives de connexion. Valeur
recommandée : l'adresse exacte du reverse proxy telle que le conteneur la voit (proxy sur l'hôte : passerelle du
réseau Docker du conteneur, donnée par `docker network inspect` ; proxy en conteneur : son adresse sur le réseau
commun). Si une requête HTTPS arrive d'un proxy non listé, Paddock l'écrit une fois dans son journal avec la valeur à
ajouter (« Requête HTTPS relayée par … »).

`PADDOCK_PUBLIC_URL` est obligatoire et doit être exacte (schéma et hôte, sans chemin) : elle sert d'adresse aux
points OAuth du connecteur Claude et d'origine attendue pour toute requête qui modifie des données (une requête venue
d'une autre origine est refusée). Sans elle, le serveur refuse de démarrer : ces adresses viendraient sinon de
l'en-tête `Host` de chaque requête. `PADDOCK_TEST_MODE=1` lève cette exigence ; il ne sert qu'aux tests.

### Variables

| Variable | Rôle | Défaut |
|---|---|---|
| `PADDOCK_DATA_DIR` | dossier des données (base, clé de session, sauvegardes) | `/data` dans l'image |
| `PADDOCK_PUBLIC_URL` | adresse publique HTTPS (obligatoire) | aucun : démarrage refusé |
| `PADDOCK_COOKIE_SECURE` | cookie de session réservé à HTTPS (`false` seulement pour un essai en HTTP local) | `true` |
| `PADDOCK_SESSION_DAYS` | durée d'une session | 30 |
| `PADDOCK_SECRET_KEY` ou `PADDOCK_SECRET_KEY_FILE` | clé de signature des cookies | générée une fois dans le volume |
| `PADDOCK_BACKUP_KEEP` | sauvegardes gardées | 14 |
| `FORWARDED_ALLOW_IPS` | proxys de confiance pour uvicorn (régler l'adresse exacte du proxy, voir plus haut) | réseaux privés et locaux |
| `PADDOCK_BIND`, `PADDOCK_PORT` | adresse et port publiés par Docker (exemple compose) | `127.0.0.1`, 8000 |
| `PADDOCK_STATIC_DIR` | dossier de l'interface construite | `/app/static` dans l'image |
| `PADDOCK_DB_WRITE_THREADS`, `PADDOCK_DB_READ_THREADS` | fils réservés à SQLite (écritures, lectures) | 5, 11 |
| `PADDOCK_REF_UPLOAD` | qui peut envoyer `master.mdb` : `admin` ou `any` (tout compte) | `admin` |
| `PADDOCK_WATCH_ENABLED` | facultatif : fixe l'activation de la veille (sinon Administration > Réglages) | non fixé |
| `PADDOCK_WATCH_INTERVAL_HOURS` | facultatif : fixe l'intervalle de la veille, plancher 1 | non fixé |
| `PADDOCK_NOTIFY_URL` | facultatif : fixe l'adresse de notification (POST de texte, type ntfy) | non fixée |
| `PADDOCK_NOTIFY_TOKEN_FILE` | facultatif : fichier du jeton de notification (`Authorization: Bearer`) | non fixé |
| `PADDOCK_DOC_HOSTS` | hôtes autorisés pour les documents de référence, en plus de `docs.google.com` (virgules) | aucun |
| `PADDOCK_UMAMOE_API_KEY_FILE` ou `PADDOCK_UMAMOE_API_KEY` | facultatif : fixe la clé API uma.moe | non fixée |
| `PADDOCK_ART_ENABLED` | récupération des illustrations (`false` : aucun appel, cache servi) | `true` |
| `PADDOCK_ART_PRELOAD` | préchargement lent des illustrations en tâche de fond | `true` |
| `PADDOCK_ART_PRELOAD_INTERVAL` | secondes entre deux images préchargées, plancher 5 | 20 |
| `PADDOCK_ART_PER_MINUTE`, `PADDOCK_ART_PER_DAY` | plafonds de téléchargement d'illustrations | 20, 1000 |
| `PADDOCK_ART_HOSTS` | hôtes permis pour les illustrations, en plus de `assets.uma.moe` (virgules) | aucun |

Toute variable `PADDOCK_X` secrète peut être lue dans un fichier avec `PADDOCK_X_FILE` (secret Docker). La veille, la
notification et la clé uma.moe se règlent normalement dans **Administration > Réglages** (section 6) ; leurs
variables, facultatives, priment sur l'écran quand elles sont fournies (le réglage s'y affiche alors « fixé par la
configuration du serveur »). Une variable vide ou égale au défaut (`false`, `24`) ne fixe rien.

## 2. Créer le premier compte

Aucune page ne permet de créer un compte sans être administrateur. Le premier administrateur se crée en ligne de
commande ; le mot de passe est saisi au clavier sans écho (deux fois), jamais en argument :

```sh
docker compose exec -it paddock python -m paddock create-admin <identifiant>
```

Variante sans saisie (automatisation) : lire le mot de passe dans un fichier de secret monté dans le conteneur,
`--password-file /run/secrets/<fichier>`. Supprimer ensuite ce fichier s'il ne sert qu'à cette création.

Se connecter ensuite sur l'adresse publique. Les autres comptes (un par joueur) se créent dans **Administration >
Nouveau compte**. Rôles : `admin` (gère les comptes et le connecteur de l'instance, ne voit pas les données des
autres comptes) et `user` (joueur).

## 3. Brancher le connecteur dans claude.ai

1. Un administrateur active le connecteur pour l'instance : **Administration > Connecteur Claude de l'instance**.
2. Chaque joueur, connecté à son propre compte, ouvre l'onglet **Claude** et clique sur **Générer mes
   identifiants**. Le secret n'est affiché qu'une fois : le copier tout de suite.
3. Dans claude.ai : Paramètres > Connecteurs > Ajouter un connecteur personnalisé.
   - Adresse du serveur : celle affichée par Paddock, `https://paddock.example.org/mcp`.
   - Paramètres avancés : identifiant client et secret du client générés à l'étape 2.
4. Cliquer sur Se connecter : une page de Paddock s'ouvre ; saisir l'identifiant et le mot de passe **du compte qui
   a généré ces identifiants**, puis Autoriser.

Claude ne voit alors que les données de ce compte. Révocation : onglet **Claude > Tout révoquer** (par le joueur),
ou **Administration > Révoquer Claude** sur la ligne du compte. Changer son mot de passe, être désactivé ou supprimé
révoque aussi les accès de Claude. Générer de nouveaux identifiants remplace les anciens et déconnecte Claude.

Le journal des appels de Claude est visible par chaque joueur (ses appels, avec leur cible et leur message d'erreur) et
par l'administrateur (tous les comptes : compte, outil, réussite et date seulement ; ni requête ni message d'erreur).

## 4. Première synchronisation

Paddock ne connaît rien du jeu avant le premier envoi de `master.mdb` (référentiel commun à l'instance) et ne
connaît un roster qu'après l'envoi des fichiers d'export d'umadump du compte.

1. Chaque joueur crée son jeton d'envoi dans l'interface (onglet du roster, ou `POST /api/roster/token`). Il n'est
   affiché qu'une fois ; Paddock n'en garde que l'empreinte. Il ne sert qu'à l'envoi des fichiers.
2. Sur le PC Windows du joueur : copier `deploy/sync/paddock-sync.config.example.json` en
   `%APPDATA%\Paddock\paddock-sync.config.json`, y mettre l'adresse publique, le dossier de l'export et le chemin
   de `master.mdb`, puis lancer une première fois
   `powershell -NoProfile -ExecutionPolicy Bypass -File paddock-sync.ps1 -SaveToken` (jeton saisi masqué, gardé
   chiffré pour l'utilisateur Windows).
3. Le premier envoi d'un administrateur avec `master.mdb` remplit le référentiel. Les joueurs non administrateurs
   lancent le script avec `-SkipMaster` (sauf `PADDOCK_REF_UPLOAD=any`) : sinon `master.mdb` est ignoré et signalé,
   les fichiers d'export étant traités quand même.

Variante sans script : le référentiel peut être importé sur le serveur, le fichier copié dans le conteneur (un
fichier copié par `docker compose cp` appartient à root : le retirer avec `-u root`, le serveur tournant sous
l'utilisateur `paddock` ; un fichier en 0600 sur l'hôte doit d'abord être rendu lisible :
`docker compose exec -u root paddock chmod 644 /tmp/master.mdb`) :

```sh
docker compose cp <chemin local>/master.mdb paddock:/tmp/master.mdb
docker compose exec paddock python -m paddock import-ref /tmp/master.mdb
docker compose exec -u root paddock rm /tmp/master.mdb
```

Chaque import garde une copie dans `/data/reference/master.mdb` et la précédente dans `master.previous.mdb` ; à
partir du deuxième, la comparaison des deux crée une alerte « référentiel modifié » et signale à revoir les faits
de la base de connaissance qui citent un objet modifié. Contrat de l'envoi : `docs/fr/roster.md`.

Claude peut aussi demander un lien de dépôt (outil `request_upload`, 10 minutes, une seule fois) : le joueur y
dépose ses fichiers depuis son navigateur.

## 5. Document de référence

Le Umamusume Global Reference Document (licence CC BY-NC) n'est pas fourni avec Paddock. Il se charge depuis son
adresse publique, sans rien copier sur le serveur, et se met à jour tout seul.

Voie normale, dans l'interface, avec un compte administrateur :

1. Plus > Documents de référence ;
2. « Ajouter une source » : titre (proposé : « Umamusume Global Reference Document »), adresse du document telle
   qu'affichée par Google Docs (`https://docs.google.com/document/d/…/edit…`, toute forme du lien convient),
   intervalle de vérification (7 jours par défaut, 1 au minimum) ;
3. « Ajouter et vérifier » : Paddock récupère l'export texte du document et l'importe par sections. Le résultat
   s'affiche en haut de l'écran (nombre de sections, ou message d'erreur).

Ensuite, Paddock revérifie le document à chaque échéance (décalage aléatoire de quelques minutes) et ne réimporte
que s'il a changé ; un changement crée une alerte « document de référence modifié » et signale à revoir les faits
tirés des sections modifiées ou disparues. « Vérifier maintenant » force une vérification ; Claude peut la demander
aussi (outil `doc_refresh`, administrateurs). Le document doit être partagé en lecture pour « tous les utilisateurs
disposant du lien » : sinon la vérification échoue avec « le document n'est pas accessible publiquement ».

Le serveur doit pouvoir joindre `docs.google.com` et `*.googleusercontent.com` en HTTPS (port 443). Aucun réglage
n'est nécessaire : c'est la déclaration d'une source qui met la vérification en route. Seul `docs.google.com` est
accepté ; un autre hôte public s'ajoute par `PADDOCK_DOC_HOSTS`.

Document sans adresse publique : « Envoyer un fichier texte » sur le même écran (titre, version, date facultative,
fichier texte UTF-8 de 8 Mio au plus). Il ne se met pas à jour seul.

Voies de secours, en ligne de commande sur le serveur :

```sh
docker compose exec paddock python -m paddock doc-source add --title "Umamusume Global Reference Document" \
  --url "https://docs.google.com/document/d/<identifiant>/edit"
docker compose exec paddock python -m paddock doc-source list
docker compose exec paddock python -m paddock doc-source check [--id <n°>]
```

et, pour un fichier déjà présent dans le conteneur, `python -m paddock import-doc <fichier> --title … --version …
[--date AAAA-MM-JJ] [--url …]`.

## 6. Veille, notification et uma.moe

Tout se règle dans l'interface, avec un compte administrateur, sans redémarrage : **Plus > Administration >
Réglages** (ou le lien « L'activer » de l'Accueil quand la veille est coupée).

1. **Veille du jeu** : cocher « Relever la version du jeu », puis « Vérifier maintenant » pour un premier relevé ;
   le résultat s'affiche sous le bouton (version relevée, ou erreur lisible).
2. **Notification** (facultative) : adresse du service (type ntfy), jeton s'il en faut un, puis « Envoyer un essai ».
3. **uma.moe** : coller la clé d'API, « Enregistrer », puis « Tester la clé » (un seul appel, compté dans les
   plafonds). La recherche de parents (outil `parent_search` de Claude) fonctionne dès qu'une clé est acceptée.

4. **Skills d'événements** (facultatif) : « Actualiser » relève sur GameTora les skills que les événements des cartes
   support peuvent donner en indice (un relevé par 24 h au plus) ; cocher « Relever chaque semaine » pour l'automatique,
   coupé par défaut. Limites de cette source : `docs/fr/referentiel.md`.

Le serveur doit pouvoir joindre `uma.moe` en HTTPS (port 443), `gametora.com` pour le point 4, et le service de
notification s'il y en a un. Les secrets ne sont jamais réaffichés ; ils se remplacent ou s'effacent. Plafonds, règles
de bon usage et variables d'environnement facultatives : `docs/fr/veille.md`.

## 7. Sauvegarde

```sh
docker compose exec paddock python -m paddock backup
```

La commande écrit une copie cohérente de la base dans `/data/backups/paddock-<date>.db` (possible pendant que
Paddock tourne) et garde les `PADDOCK_BACKUP_KEEP` plus récentes. Pour une sauvegarde quotidienne, une ligne de
crontab de l'hôte suffit, par exemple `15 3 * * * cd <dossier de paddock> && docker compose exec -T paddock python
-m paddock backup`. Ces copies restent dans le volume : les recopier hors de la machine. La base et les sauvegardes
sont créées en 0600 (dossier `backups` en 0700), lisibles du seul compte du serveur ; une base existante plus
ouverte est resserrée au démarrage. Le cache des illustrations (`/data/art`) n'est pas sauvegardé : il se
reconstruit depuis la source (`docs/fr/images.md`).

Restauration (Paddock arrêté) :

```sh
docker compose stop paddock
docker compose run --rm --no-deps --entrypoint sh paddock -c \
  'cp /data/backups/<sauvegarde>.db /data/paddock.db && rm -f /data/paddock.db-wal /data/paddock.db-shm'
docker compose up -d
```

Toutes les sessions et les autorisations de Claude postérieures à la sauvegarde sont perdues.

La sauvegarde ne contient que la base (comptes, rosters, préparations, connaissance, référentiel importé). Restent
à part, dans le volume : `.secret_key` (clé des cookies ; perdue, toutes les sessions de l'interface sont fermées,
rien d'autre), `reference/master.mdb` (copie du dernier import ; perdue, le prochain import ne peut pas signaler
ce qui a changé) et `settings/` (réglages de l'administration et secrets : clé uma.moe, jeton de notification ;
volontairement hors de la sauvegarde, pour qu'aucun secret ne quitte la machine avec elle). Pour restaurer sur une
autre machine, recopier aussi ces fichiers si possible ; à défaut, ressaisir dans Administration > Réglages la clé
uma.moe, le jeton et l'adresse de notification, l'activation et l'intervalle de la veille, les plafonds uma.moe, le
relevé des skills d'événements.
Vérifié par l'essai de bout en bout : une base restaurée seule dans un dossier de données vide redémarre avec toutes
les données ; seule une nouvelle connexion est demandée. Le nom du fichier porte l'heure UTC
(`paddock-AAAAMMJJ-HHMMSS.db`). Les sauvegardes faites avant une mise à jour (`paddock-…-maj.db`, section 8)
tournent à part : les 3 plus récentes sont gardées.

## 8. Mises à jour

Deux façons, qui passent par le même script `deploy/update.sh` : le bouton **Administration > Mise à jour**
(après l'installation unique du service de l'hôte, ci-dessous), ou la commande, dans le dossier de Paddock :

```sh
./deploy/update.sh            # branche PADDOCK_BRANCH, main par défaut ; FORCE=1 pour reconstruire quand même
```

Le script :

1. prend un verrou (`.git/paddock-update.lock`) : une seule mise à jour à la fois, bouton et commande compris ;
2. vérifie l'espace disque (1,5 Go libres au moins, `MIN_FREE_MB`) et la présence de `docker-compose.yml` ;
3. récupère le code (`git fetch`, puis `git merge --ff-only` de la branche suivie) ; « Déjà à jour » seulement si
   la version **en service** (`PADDOCK_VERSION` du conteneur) est le dernier commit ;
4. garde l'image en service sous l'étiquette `paddock:previous`, construit la nouvelle image ;
5. fait la sauvegarde `paddock-<date>-maj.db` juste avant le redémarrage (3 gardées, à part des sauvegardes
   quotidiennes) ;
6. redémarre et attend que `/api/health` réponde (`HEALTH_TIMEOUT`, 180 s ; le temps des migrations de la base ne
   compte pas, dans la limite de `MIGRATION_TIMEOUT`, 1200 s) ;
7. en cas d'échec, revient automatiquement à la version précédente (voir les codes plus bas).

Les migrations de la base s'appliquent au démarrage de la nouvelle version.

### Installer la mise à jour depuis l'interface (une seule fois, sur l'hôte)

Principe : le conteneur n'a aucun accès à Docker (ce serait un accès root à la machine depuis le web). Le bouton
dépose une demande (`check` ou `update`) dans le dossier `control/` du dépôt, seul endroit où le conteneur peut
écrire ; un service systemd de l'hôte, `paddock-updater`, la prend, lance `deploy/update.sh` et publie l'état et le
journal dans `status/`, monté **en lecture seule** dans le conteneur. Le service n'écrit jamais dans `control/`, n'y
suit aucun lien symbolique, ne lit que les 512 premiers octets de la demande et n'accepte que ces deux actions. Un
minuteur vérifie chaque nuit les modifications disponibles : il **vérifie**, il ne met jamais à jour. Le connecteur
Claude n'a aucun outil pour lancer une mise à jour.

Le service tourne sous le compte propriétaire du dossier de Paddock, qui doit pouvoir lancer `docker` (groupe
`docker`) : cela équivaut à un accès root à la machine ; n'utiliser qu'un compte d'administration réservé à cet
usage. Il faut aussi `sudo` pour cette installation (copie des unités dans `/etc/systemd/system`).

Étapes, avec ce compte, dans le dossier de Paddock (installation existante comprise) :

1. Récupérer la version qui contient ce mécanisme, à la main une dernière fois :

   ```sh
   cd <dossier de paddock>
   git pull --ff-only
   ```

2. Ajouter à `docker-compose.yml` (copie locale de l'exemple, que git ne met pas à jour) les lignes de
   `docker-compose.example.yml` qui concernent la mise à jour, dans le service `paddock` :

   ```yaml
       environment:
         PADDOCK_CONTROL_DIR: /control
         PADDOCK_STATUS_DIR: /status
       volumes:
         - paddock-data:/data
         - ./control:/control
         - ./status:/status:ro
   ```

   Aucun socket Docker ne doit être monté dans le conteneur.

3. Installer le service. Le script crée `control/` (groupe 1000 de l'utilisateur du conteneur, `PADDOCK_GID`
   sinon ; il corrige aussi un `control/` créé par Docker en root), vérifie les lignes de l'étape 2, rend les unités
   de `deploy/systemd` pour ce dossier et ce compte (le chemin `/opt/paddock` et `User=`/`Group=` des fichiers du
   dépôt ne sont que des exemples), les copie et les active, puis lance une première vérification :

   ```sh
   ./deploy/install-updater.sh
   ```

4. Reconstruire et relancer Paddock avec les montages (sauvegarde d'abord) :

   ```sh
   docker compose exec paddock python -m paddock backup
   PADDOCK_VERSION=$(git rev-parse --short HEAD) docker compose up -d --build
   ```

5. Vérifier : `cat status/state status/info`, puis **Administration > Mise à jour** affiche la version en service,
   la dernière version publiée et les boutons.

Branche suivie autre que `main` : `sudo systemctl edit paddock-updater.service`, puis `[Service]` et
`Environment=PADDOCK_BRANCH=<branche>`. La branche suivie doit contenir la version installée : sinon la vérification
l'annonce en échec et la mise à jour est refusée avant tout changement (une installation faite depuis une autre
branche que `main` doit donc régler `PADDOCK_BRANCH` avant le premier usage du bouton). Journal du service : `journalctl -u paddock-updater -n 50`. Si les unités du
dépôt changent un jour, `deploy/update.sh` le signale à chaque mise à jour : relancer `./deploy/install-updater.sh`
(`./deploy/install-updater.sh --check` compare sans rien changer). Désinstallation : `sudo systemctl disable --now
paddock-updater.path paddock-updater.timer`, puis supprimer les trois fichiers `paddock-updater.*` de
`/etc/systemd/system`.

Le retour automatique ne vaut qu'à partir de la mise à jour qui suit l'installation de cette version (celle qui
l'apporte est encore faite à la main, étape 4). Tant que la version en service ne connaît pas `backup --suffix`, le
script fait une sauvegarde ordinaire à la place de la sauvegarde `-maj`.

### Résultats et que faire

Codes de sortie de `deploy/update.sh`, repris par l'écran :

- **0, « Dernière mise à jour réussie »** : nouvelle version en service, ou déjà à jour. Recharger la page.
- **1, « échec avant le redémarrage »** : récupération du code, modification locale en conflit, construction,
  sauvegarde, espace disque, ou autre mise à jour en cours. La version précédente est toujours en service et le
  code est remis à sa version. Lire le journal, corriger la cause (`git status` pour une modification locale,
  `docker builder prune -af` pour l'espace), relancer.
- **3, « Mise à jour annulée : retour à la version précédente »** : la nouvelle version ne répondait pas, ou
  redémarrait en boucle. L'image `paddock:previous` est relancée, le code remis au commit d'avant ; si la nouvelle
  version avait migré la base, la sauvegarde `-maj` a été restaurée (copie exacte : comptes, sessions et accès de
  Claude de ce moment-là) et la base migrée gardée en `paddock-…-avant-restauration.db`. Paddock fonctionne ; lire
  le journal (il contient les derniers journaux de la nouvelle version) avant de réessayer.
- **4, « intervention nécessaire »** : le retour automatique n'a pas abouti (version précédente qui ne répond pas,
  rien en service avant la mise à jour, ou version de la base inconnue). Sur le serveur : `docker compose ps`,
  `docker compose logs paddock`, `status/update.log` ; retour manuel ci-dessous.
- **5, « intervention requise », Paddock arrêté** : la nouvelle version avait migré la base, qui n'a pas pu être
  remise en l'état (restauration en échec, pas de sauvegarde `-maj`, ou version de la base illisible). Paddock est
  laissé **arrêté** plutôt que relancé sur une base que l'ancien code ne connaît pas ; il n'y a plus d'interface.
  Suivre la marche à suivre affichée à la fin de `status/update.log` (aussi dans `journalctl -u paddock-updater`) :
  soit corriger la cause, garder une copie de la base, restaurer à la main la sauvegarde `-maj` et lancer
  `docker compose up -d --no-build` ; soit relancer la nouvelle version sur la base migrée une fois l'échec compris
  (`git reset --keep <nouveau commit> && PADDOCK_VERSION=<abrégé> docker compose up -d --build`).
- **« Opération interrompue »** : le service s'est arrêté sans écrire son résultat (redémarrage de la machine,
  disque plein, arrêt forcé ; l'interface le voit au verrou `status/.lock` libéré). Lire le journal, vérifier
  `docker compose ps`, relancer.

Retour manuel à la version d'avant la dernière mise à jour réussie (`paddock:previous` est gardée jusqu'à la
suivante) :

```sh
git reset --keep <commit d'avant>
docker image tag paddock:previous paddock:latest
docker compose up -d --no-build --force-recreate
```

Si cette mise à jour avait migré la base, restaurer aussi la dernière sauvegarde `-maj` (section 7, Restauration)
avant `up` : un ancien code ne démarre pas sur une base plus récente (« base au schéma … plus récent que ce code »).

Ménage : après une mise à jour réussie, le script supprime les images sans étiquette et le cache de construction
inutilisé depuis 24 h ; `paddock:previous` reste (compter une image de plus sur le disque). Copies
`-avant-restauration` : jamais supprimées automatiquement, à retirer à la main de `/data/backups` une fois vérifiées.

## 9. Développement sans Docker

Python 3.13 et Node 22. Depuis la racine du dépôt :

```sh
cd frontend && npm install && npm run build && cd ..      # interface dans frontend/dist (ou npm run watch)
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export PADDOCK_DATA_DIR=../data PADDOCK_STATIC_DIR=../frontend/dist
# Essai en HTTP sur le poste : adresse locale exacte (même port qu'uvicorn) et cookie non réservé à HTTPS ;
# sinon le serveur refuse de démarrer, ou le navigateur ne renvoie pas le cookie de session.
export PADDOCK_PUBLIC_URL=http://127.0.0.1:8000 PADDOCK_COOKIE_SECURE=false
python -m paddock create-admin <identifiant>
uvicorn paddock.app:app_factory --factory --host 127.0.0.1 --port 8000 --reload
```

Ouvrir `http://127.0.0.1:8000` (pas `localhost` : l'origine des requêtes doit être exactement
`PADDOCK_PUBLIC_URL`, sinon toute modification est refusée). Les commandes `python -m paddock` (create-admin, backup,
import-ref, import-doc) lisent les mêmes variables : les lancer dans le même terminal. Tests du serveur :
`cd backend && python -m unittest discover -s tests -t .`.
