# Illustrations des umas et des cartes support

Paddock affiche l'illustration des umas et des cartes support pour qu'on les reconnaisse plus vite en jeu. Code :
`backend/paddock/art/` (domaine), `frontend/src/art.jsx` (composants), migration `014_art`.

## Provenance et statut

- Source : uma.moe, hôte `assets.uma.moe`, images du serveur Global (`/en/art/...`), jamais de repli vers le serveur
  japonais (`/jp/...`) : une image absente du Global est traitée comme absente. Adresses relevées dans le code public
  du site uma.moe (décembre 2026) ; leur forme n'est pas garantie par uma.moe et peut changer.
- Les illustrations appartiennent à l'éditeur du jeu. Paddock en fait un usage privé, derrière la connexion : elles
  ne sont jamais dans le dépôt (ni dans les tests, qui fabriquent de minuscules fichiers WebP factices), jamais
  servies sans session, jamais publiées.
- Les images sont publiques chez uma.moe : aucune clé d'API, aucun cookie, aucun en-tête d'authentification n'est
  envoyé (la clé de `parent_search` ne sert qu'à l'API de recherche).

| `kind` | Identifiant | `thumb` (vignette) | `full` (grande image) |
|---|---|---|---|
| `uma` | `ref_uma_cards.id` (`card_id`) | `umas/<id>/portrait.webp` | `umas/<id>/stand.webp` |
| `support_card` | `ref_support_cards.id` | `support-cards/<id>/half.webp` | `support-cards/<id>/card.webp` |

Paddock ne redimensionne rien : il sert les variantes publiées par la source. Une grande image absente (certaines
tenues n'ont que le portrait) est remplacée par la vignette (en-tête de réponse `X-Paddock-Art: thumb`).

## Fonctionnement

`GET /api/art/{kind}/{id}/{variant}`, sous la session comme toute route `/api/` (pas d'accès anonyme) :

1. `kind` et `variant` dans des listes fermées, `id` entier positif en chiffres ASCII : sinon 400 ;
2. `id` présent dans le référentiel, sinon 404 sans aucun appel (Paddock ne sert pas de relais et le volume est
   borné par le référentiel) ;
3. fichier `<données>/art/<kind>/<id>/<variant>.webp` présent : servi (`image/webp`, `Cache-Control: private,
   max-age=604800`, `ETag`, 304 sur `If-None-Match`, `X-Content-Type-Options: nosniff`). Le chemin n'est construit
   qu'à partir de ces valeurs validées ;
4. sinon téléchargement, une seule fois par image même si plusieurs demandes arrivent ensemble (les autres attendent
   puis lisent le cache), deux au plus en même temps pour l'instance, hors de la boucle d'événements et des fils de
   SQLite, sans verrou d'écriture pendant l'appel ; écriture atomique (fichier provisoire puis renommage) ;
5. réponses d'échec : 404 si l'image est absente de la source, 503 avec le message et `Retry-After` quand il est
   connu si la récupération est impossible maintenant (coupure, pause, plafond, échec).

Garde-fous du téléchargement (`art/images.py`), sur le modèle des documents de référence :

- HTTPS, port 443, hôte `assets.uma.moe` ou hôte ajouté par `PADDOCK_ART_HOSTS` (noms publics seulement) ; une
  redirection n'est suivie que vers un hôte autorisé, deux au plus ;
- transport réel commun avec les documents (`knowledge.fetch.bounded_transport`) : le nom doit se résoudre vers des
  adresses publiques, aucune redirection suivie par urllib, lecture interrompue au-delà de 2 Mio, délai de 10 s ;
- `Content-Type: image/webp` et signature WebP (`RIFF....WEBP`, taille RIFF égale à celle du fichier) exigés ;
- en-têtes envoyés : `User-Agent: Paddock/<version> (+adresse du dépôt)` et `Accept: image/webp`, rien d'autre ;
- 404 ou 410 : absence mémorisée 7 jours ; autre échec : cette image n'est pas redemandée avant une heure ;
- 429 ou 503 : pause de tous les téléchargements (Retry-After respecté, 10 minutes sans lui, 7 jours au plus) ;
- 5 échecs de suite : pause de 30 minutes, signalée dans l'administration ;
- plafonds de l'instance : 20 téléchargements par minute, 1000 par jour (variables) ; aucune relance automatique ;
- chaque appel est noté dans `outbound_calls` (service `art`, route sans identifiant, par exemple
  `assets.uma.moe/umas/portrait.webp`).

Préchargement (`art.images.run_preload`, désactivable par `PADDOCK_ART_PRELOAD=false`) : quelques minutes après le
démarrage, une image toutes les 20 s au plus, d'abord vignette et grande image des umas et cartes possédées par un
compte, puis les vignettes du reste du référentiel ; il s'arrête à 80 % du plafond quotidien (le reste est gardé
pour l'interface), se repose une heure quand il n'a rien à faire, et s'arrête avec l'application. Au démarrage, les
fichiers provisoires laissés par un arrêt brutal sont retirés.

## Administration

Bloc « Illustrations » de l'écran Administration (`GET`/`PUT /api/admin/art`, `POST /api/admin/art/reset`,
administrateurs seulement) :

- interrupteur de l'instance : coupé, plus aucun appel ; les images déjà en cache restent servies ;
- nombre d'images en cache, absentes, en échec, taille sur disque, pause en cours et sa raison, dernière erreur
  (message lisible, par exemple « type de contenu inattendu (text/html) : image/webp attendu ») ;
- « Relancer les échecs » : oublie les échecs et lève la pause due aux échecs répétés (pas celle demandée par la
  source) ; « Oublier aussi les absences » (dans « En savoir plus ») redemandera les images absentes ;
- dans « En savoir plus » : source, plafonds, consommation sur 24 h, dix derniers échecs.

Premier essai réel : ouvrir l'écran « Codes couleur » (section Illustrations) puis l'administration. Si rien ne
s'affiche, la dernière erreur dit pourquoi (hôte injoignable, adresse changée, 403, type ou signature inattendus).

## Couper la fonction

- Depuis l'interface : Administration, Illustrations, décocher l'interrupteur (le cache reste servi).
- Pour l'instance, de façon ferme : `PADDOCK_ART_ENABLED=false` dans `.env`, puis redémarrer.
- Pour retirer les images : Paddock arrêté, supprimer le dossier `art` du volume de données.

## Sauvegarde

Le cache n'est pas sauvegardé : `python -m paddock backup` ne copie que la base SQLite (qui garde l'état du cache,
quelques lignes). Après une restauration ou une perte du dossier `art`, les images se téléchargent de nouveau à la
demande.
