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
| `PADDOCK_WATCH_ENABLED` | active la veille de la version du jeu (`true`, `1`, `oui`…) | désactivée |
| `PADDOCK_WATCH_INTERVAL_HOURS` | intervalle entre deux relevés de version, plancher 1 | 24 |
| `PADDOCK_NOTIFY_URL` | adresse de notification des alertes (POST de texte, type ntfy) | aucune |
| `PADDOCK_NOTIFY_TOKEN_FILE` | fichier du jeton de notification (`Authorization: Bearer`) | aucun |
| `PADDOCK_DOC_HOSTS` | hôtes autorisés pour les documents de référence, en plus de `docs.google.com` (virgules) | aucun |
| `PADDOCK_UMAMOE_API_KEY_FILE` ou `PADDOCK_UMAMOE_API_KEY` | clé API uma.moe (outil `parent_search`) | aucune |

Toute variable `PADDOCK_X` secrète peut être lue dans un fichier avec `PADDOCK_X_FILE` (secret Docker). Les
variables de la veille, de la notification, de uma.moe et de `PADDOCK_REF_UPLOAD` sont passées par l'exemple
compose ; les secrets (jeton de notification, clé uma.moe) se montent comme la clé de session.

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

## 6. Activation de la veille

La veille relève une fois par jour la version publiée du jeu (serveur Global) sur la route publique de uma.moe et
crée une alerte quand elle change. Désactivée par défaut ; pour l'activer, dans `.env` :

```sh
PADDOCK_WATCH_ENABLED=true
# Facultatif : notification des alertes (service de type ntfy).
# PADDOCK_NOTIFY_URL=https://notifications.example.org/<sujet>
```

puis `docker compose up -d`. Le relevé tourne dans le serveur (jamais plus d'une fois par heure, plancher codé en
dur) ; l'outil `watch_status` et le bloc `watch` de `overview` en donnent l'état. Détail : `docs/fr/veille.md`.

## 7. Sauvegarde

```sh
docker compose exec paddock python -m paddock backup
```

La commande écrit une copie cohérente de la base dans `/data/backups/paddock-<date>.db` (possible pendant que
Paddock tourne) et garde les `PADDOCK_BACKUP_KEEP` plus récentes. Pour une sauvegarde quotidienne, une ligne de
crontab de l'hôte suffit, par exemple `15 3 * * * cd <dossier de paddock> && docker compose exec -T paddock python
-m paddock backup`. Ces copies restent dans le volume : les recopier hors de la machine. La base et les sauvegardes
sont créées en 0600 (dossier `backups` en 0700), lisibles du seul compte du serveur ; une base existante plus
ouverte est resserrée au démarrage.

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
rien d'autre) et `reference/master.mdb` (copie du dernier import ; perdue, le prochain import ne peut pas signaler
ce qui a changé). Pour restaurer sur une autre machine, recopier aussi ces deux fichiers si possible. Vérifié par
l'essai de bout en bout : une base restaurée seule dans un dossier de données vide redémarre avec toutes les
données ; seule une nouvelle connexion est demandée. Le nom du fichier porte l'heure UTC
(`paddock-AAAAMMJJ-HHMMSS.db`).

## 8. Mise à jour

```sh
git pull
docker compose build
docker compose exec paddock python -m paddock backup
docker compose up -d
```

Les migrations de la base s'appliquent au démarrage. La mise à jour depuis l'interface (bouton, sauvegarde et retour
arrière automatiques, comme dans Maze) n'existe pas encore : elle est prévue au jalon J6.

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
