# Veille des changements du jeu

Quand le jeu (serveur Global) reçoit une mise à jour, des connaissances notées dans Paddock peuvent devenir
fausses. La veille s'en aperçoit et crée une alerte, pour que le joueur et Claude aillent vérifier. Elle ne lit pas
le texte des annonces : cette lecture reste humaine.

## Ce que fait la veille

- **Relevé de la version** (`paddock.watch.versions`) : une fois par jour, Paddock demande à uma.moe la version
  publiée du jeu (`GET https://uma.moe/api/ver?region=global`, route publique et sans authentification de la
  définition d'API de uma.moe ; réponse : `app_version`, `resource_version`, `updated_at`). Chaque version distincte
  est enregistrée (`watch_versions`). Si l'une des deux versions diffère de la dernière observée, une alerte
  « version du jeu changée » est créée. La toute première observation ne crée pas d'alerte.
- **Comparaison des référentiels** (`paddock.watch.diff`) : deux fichiers `master.mdb` (ancien, nouveau) sont
  comparés en lecture seule. Pour chaque table suivie : lignes ajoutées, supprimées et modifiées (clé primaire,
  colonnes changées avec anciennes et nouvelles valeurs, en exemples bornés), et la liste des objets touchés par type
  (`skill`, `support_card`, `uma`, `factor`). Lancée par l'import du référentiel, elle crée une alerte « référentiel
  modifié » (`record_reference_change`).
- **Document de référence modifié** (`paddock.knowledge.fetch`) : quand un texte de référence déjà importé change
  (vérification d'une adresse déclarée ou envoi d'un fichier), une alerte « document de référence modifié »
  (`reference_doc_changed`) donne le titre, la version et le nombre de sections ajoutées, modifiées et disparues
  (`docs/fr/connaissance.md`). Le premier chargement d'un document ne crée pas d'alerte.
- **Notification** (`paddock.watch.notify`), facultative : chaque nouvelle alerte peut être envoyée une fois à une
  adresse configurée.
- **Outils du connecteur** : `watch_status` (dernière version, état du relevé, alertes non traitées) et `watch_ack`
  (marquer une alerte vue ou traitée, réservé à un administrateur). Les alertes sont communes à l'instance.

Tables suivies par défaut : `skill_data`, `single_mode_skill_need_point`, `support_card_effect_table`,
`support_card_unique_effect`, `single_mode_hint_gain`, `available_skill_set`, `card_data`, `succession_factor`.
La comparaison fonctionne sur toute table SQLite ayant une clé primaire :

```
cd backend
python -m paddock.watch.diff ancien.mdb nouveau.mdb               # tables suivies
python -m paddock.watch.diff ancien.mdb nouveau.mdb --all         # toutes les tables
python -m paddock.watch.diff ancien.mdb nouveau.mdb --tables skill_data,card_data --max-samples 20
```

Rattachement des lignes aux objets : identifiant de la ligne pour `skill_data`, `single_mode_skill_need_point`
(skill), `support_card_effect_table`, `support_card_unique_effect` (carte support), `card_data` (uma),
`succession_factor` (facteur) ; `single_mode_hint_gain` donne la carte support et, quand `hint_gain_type` vaut 0,
le skill de `hint_value_1` (relevé empirique sur le fichier de décembre 2026) ; `available_skill_set` donne le skill
et, par `card_data.available_skill_set_id`, l'uma.

## Recherche de parents sur uma.moe

L'outil `parent_search` interroge `GET https://uma.moe/api/v3/search` avec les filtres documentés par la définition
d'API de uma.moe (personnages, sparks, étoiles…). Il renvoie au plus 20 résultats, l'adresse de la requête à citer et
sa date. L'identifiant de joueur des prêteurs trouvés est renvoyé (il sert à les ajouter dans le jeu) mais n'est pas
stocké. Les filtres `trainer_id` et `trainer_name` ne sont pas proposés : l'identifiant du compte du joueur n'est
jamais envoyé ni stocké. Sans clé configurée, l'outil répond que la recherche n'est pas configurée.

Option `affinity_with {trainee_card_id, parent_id}` : chaque résultat reçoit l'affinité du trio (uma, vétéran
possédé, parent partagé du résultat), calculée sans autre appel. Les victoires (`main_win_saddles`,
`left_win_saddles`, `right_win_saddles`) sont désormais rendues : elles ne figurent pas dans le schéma OpenAPI et
la base de secours du service les renvoie vides ; vide = inconnu, d'où une fourchette.

## Parent emprunté : profil du prêteur sur uma.moe

Quand l'affinité d'un trio porte sur un parent emprunté que la lignée du roster ne connaît pas
(`docs/fr/calculs.md`), l'outil `calc` peut lire `GET https://uma.moe/api/v4/user/profile/{account_id}` (route
documentée, operationId `getProfile`, identifiant de 9 à 12 chiffres). Ce que donne chaque route, d'après le code
public du service (dépôt `umamoe-backend`, commit `cca2aad` du 17 décembre 2026) :

- `/api/v4/user/profile/{account_id}` (documentée) : `trainer.account_id` ; `inheritance.main_parent_id`,
  `parent_left_id`, `parent_right_id` (cartes du parent partagé et de ses deux parents, champs documentés) ;
  `main_win_saddles`, `left_win_saddles`, `right_win_saddles` (victoires des trois, lues en base, champs non
  documentés) ;
- `/api/v3/search` (documentée) : mêmes champs ; victoires non documentées, et vides quand la base de secours du
  service répond ;
- `/api/v4/user/profile/veterans/{id}` (documentée) : un vétéran publié par un joueur (identifiant UUID) ; non
  utilisée ;
- `/api/v4/affinity/tree` et `/api/v4/affinity/data` (non documentées) : relais opaques vers un service de recherche
  dont le code n'est pas public ; non utilisées.

Correspondances déduites du code du site, non documentées : identifiants = `card_id` ; `left` = position 10 et
`right` = position 20 de la lignée du parent partagé.

Garde-fous :

- un appel par prêteur et par compte au plus ; la réponse est gardée (`umamoe_lender_parents`) avec sa date et
  réutilisée ; au-delà de 7 jours elle est signalée périmée, jamais rafraîchie d'office : nouvel appel seulement avec
  `refresh: true`, à la demande du joueur ;
- une réponse reçue mais inexploitable (404, profil sans parent visible, forme inattendue) est gardée et bloque un
  nouvel essai automatique pendant un jour ; une erreur qui ne tient pas au prêteur (réseau, 429, 5xx, clé
  refusée) n'est pas gardée ;
- validation stricte : `trainer.account_id` et `inheritance.account_id` égaux au prêteur demandé, cartes et
  victoires entières, listes bornées, carte connue du référentiel ; sinon la réponse est ignorée et le calcul passe à
  la source suivante ;
- `cm_brief`, la fiche de run et `parent_search` n'appellent jamais cette route ; aucun appel en boucle ;
- plafonds, hôte, absence de redirection et secret de la clé : ceux du client (ci-dessous) ; le journal note la
  route sans l'identifiant (`/api/v4/user/profile/{account_id}`) ;
- données marquées source uma.moe, date du relevé, statut `guide`, et la mention « champs non documentés, peuvent
  changer ».

Limite connue : uma.moe peut servir à une clé jugée abusive des données leurres sans erreur ; pour le profil, le code
du service brouille les identifiants internes mais pas les cartes ni les victoires. Rien ne permet de détecter un
leurre : c'est une raison de plus de limiter les appels. Une réponse de plus de 2 Mo (profil chargé de vétérans) est
tronquée par le transport et donc ignorée.

## Règles de bon usage de uma.moe

uma.moe est un service communautaire tiers. Paddock s'impose :

- de n'appeler que des routes documentées dans la définition d'API publique de uma.moe : `/api/ver`,
  `/api/v3/search`, `/api/v3/count` et `/api/v4/user/profile/{account_id}` ;
- un en-tête `User-Agent` explicite : `Paddock/<version> (+https://github.com/ranglier/paddock)` ;
- un délai d'attente court (10 secondes) et **aucune relance** : une erreur attend la prochaine échéance normale ;
- sur un statut 429 ou 503, le respect de `Retry-After` : aucun appel avant la date indiquée (une heure si l'en-tête
  manque, pour la recherche) ;
- pour la version : une fois par jour par défaut, **jamais plus d'une fois par heure** (plancher codé en dur), avec un
  décalage aléatoire de quelques minutes ; l'échéance suivante est réservée avant l'appel, si bien qu'un redémarrage
  ne provoque pas d'appel supplémentaire ;
- pour la recherche : appels uniquement à la demande (un appel d'outil), **30 requêtes par heure au plus** pour
  l'instance, dont 10 au plus pour un même compte (plafonds codés en dur, remis à zéro au redémarrage), arrêt sur
  429 ;
- la clé du joueur (en-tête `X-API-Key`) n'est jamais journalisée, jamais renvoyée, jamais placée dans une URL ni
  dans un message d'erreur.

Chaque appel sortant est noté dans `outbound_calls` (date, service, route sans paramètre, statut, durée), purgé
au-delà de 2000 lignes.

## Configuration

| Variable | Effet | Défaut |
|---|---|---|
| `PADDOCK_WATCH_ENABLED` | active le relevé quotidien de la version (`true`, `1`, `oui`…) | désactivé |
| `PADDOCK_WATCH_INTERVAL_HOURS` | intervalle entre deux relevés, plancher 1 | 24 |
| `PADDOCK_NOTIFY_URL` | adresse de notification (POST de texte, titre en en-tête `Title`, type ntfy) | vide |
| `PADDOCK_NOTIFY_TOKEN_FILE` | fichier contenant un jeton, envoyé en `Authorization: Bearer` | aucun |
| `PADDOCK_UMAMOE_API_KEY_FILE` | fichier contenant la clé API uma.moe du joueur (prioritaire) | aucun |
| `PADDOCK_UMAMOE_API_KEY` | clé API uma.moe (à défaut de fichier) | aucune |

Les secrets restent dans la configuration du serveur, jamais dans le dépôt, une conversation ou une URL. Préférer les
variables `_FILE` (secret monté en fichier).

## Ce qui n'est pas couvert

- Le texte des annonces officielles n'est pas lu par une machine : il n'existe pas, à ce jour, de source lisible par
  une machine dont les conditions sont vérifiées (le site officiel est une page dynamique). Chaque alerte renvoie à
  la page des annonces du jeu, https://umamusume.com/news/, à lire par un humain.
- La veille ne dit pas quelles connaissances sont fausses : elle signale les objets touchés ; la vérification revient
  au joueur et à Claude.
- La version relevée vient de uma.moe, pas de Cygames : un retard ou une erreur de uma.moe retarde l'alerte.
- Le plafond de la recherche est tenu en mémoire : il repart de zéro au redémarrage du serveur.
