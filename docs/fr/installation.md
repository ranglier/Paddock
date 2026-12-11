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

`PADDOCK_PUBLIC_URL` doit être exacte : elle sert d'adresse aux points OAuth du connecteur Claude et d'origine
attendue pour toute requête qui modifie des données (une requête venue d'une autre origine est refusée).

### Variables

| Variable | Rôle | Défaut |
|---|---|---|
| `PADDOCK_DATA_DIR` | dossier des données (base, clé de session, sauvegardes) | `/data` dans l'image |
| `PADDOCK_PUBLIC_URL` | adresse publique HTTPS | déduite de chaque requête |
| `PADDOCK_COOKIE_SECURE` | cookie de session réservé à HTTPS | `true` dans l'exemple compose |
| `PADDOCK_SESSION_DAYS` | durée d'une session | 30 |
| `PADDOCK_SECRET_KEY` ou `PADDOCK_SECRET_KEY_FILE` | clé de signature des cookies | générée une fois dans le volume |
| `PADDOCK_BACKUP_KEEP` | sauvegardes gardées | 14 |
| `FORWARDED_ALLOW_IPS` | proxys de confiance pour uvicorn | réseaux privés et locaux |

Toute variable `PADDOCK_X` secrète peut être lue dans un fichier avec `PADDOCK_X_FILE` (secret Docker).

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

Le journal des appels de Claude est visible par chaque joueur (ses appels) et par l'administrateur (tous).

## 4. Sauvegarde

```sh
docker compose exec paddock python -m paddock backup
```

La commande écrit une copie cohérente de la base dans `/data/backups/paddock-<date>.db` (possible pendant que
Paddock tourne) et garde les `PADDOCK_BACKUP_KEEP` plus récentes. Pour une sauvegarde quotidienne, une ligne de
crontab de l'hôte suffit, par exemple `15 3 * * * cd <dossier de paddock> && docker compose exec -T paddock python
-m paddock backup`. Ces copies restent dans le volume : les recopier hors de la machine.

Restauration (Paddock arrêté) :

```sh
docker compose stop paddock
docker compose run --rm --no-deps --entrypoint sh paddock -c \
  'cp /data/backups/<sauvegarde>.db /data/paddock.db && rm -f /data/paddock.db-wal /data/paddock.db-shm'
docker compose up -d
```

Toutes les sessions et les autorisations de Claude postérieures à la sauvegarde sont perdues.

## 5. Mise à jour

```sh
git pull
docker compose build
docker compose exec paddock python -m paddock backup
docker compose up -d
```

Les migrations de la base s'appliquent au démarrage. La mise à jour depuis l'interface (bouton, sauvegarde et retour
arrière automatiques, comme dans Maze) n'existe pas encore : elle est prévue au jalon J6.

## 6. Développement sans Docker

```sh
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
PADDOCK_DATA_DIR=../data python -m paddock create-admin <identifiant>
PADDOCK_DATA_DIR=../data PADDOCK_STATIC_DIR=../frontend/dist uvicorn paddock.app:app_factory --factory --reload
```

Interface : `cd frontend && npm install && npm run build` (ou `npm run watch`). Tests du serveur :
`cd backend && python -m unittest discover -s tests -t .`.
