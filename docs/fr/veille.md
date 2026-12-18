# Veille des changements du jeu

Quand le jeu (serveur Global) reçoit une mise à jour, des connaissances notées dans Paddock peuvent devenir
fausses. La veille s'en aperçoit et crée une alerte, pour que le joueur et Claude aillent vérifier. Elle ne lit pas
le texte des annonces : cette lecture reste humaine.

## Ce que fait la veille

- **Relevé de la version** (`paddock.watch.versions`) : une fois par jour (une fois activé dans **Administration >
  Réglages**), Paddock demande à uma.moe la version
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
  adresse réglée dans **Administration > Réglages** (bouton « Envoyer un essai »).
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
sa date, et le statut « guide » (données communautaires, jamais « vérifié »). L'identifiant de joueur des prêteurs
trouvés est renvoyé (il sert à les ajouter dans le jeu) mais n'est pas stocké. Les filtres `trainer_id` et
`trainer_name` ne sont pas proposés : l'identifiant du compte du joueur n'est jamais envoyé ni stocké. Une seule page
par appel : une autre page se demande explicitement (`page`). Sans clé, ou recherche coupée par un administrateur,
l'outil renvoie une erreur qui mène à **Administration > Réglages** (section uma.moe).

## Règles de bon usage de uma.moe

uma.moe est un service communautaire tiers. Paddock s'impose :

- de n'appeler que des routes documentées dans la définition d'API publique de uma.moe : `/api/ver`,
  `/api/v3/search` et `/api/v3/count` ;
- un en-tête `User-Agent` explicite : `Paddock/<version> (+https://github.com/ranglier/paddock)` ;
- un délai d'attente court (10 secondes) et **aucune relance** : une erreur attend la prochaine échéance normale ;
- sur un statut 429 ou 503, le respect de `Retry-After` : aucun appel avant la date indiquée (une heure si l'en-tête
  manque, pour la recherche) ;
- pour la version : une fois par jour par défaut, **jamais plus d'une fois par heure** (plancher codé en dur), avec un
  décalage aléatoire de quelques minutes ; l'échéance suivante est réservée avant l'appel, si bien qu'un redémarrage
  ne provoque pas d'appel supplémentaire ;
- pour la version : relevé manuel (« Vérifier maintenant ») possible, mais pas deux à moins de dix minutes, et
  jamais avant la date d'un `Retry-After` ;
- pour la recherche et l'essai de la clé (appels qui portent la clé) :
  - uniquement à la demande (un appel d'outil, ou le bouton « Tester la clé ») ;
  - **un seul appel à la fois** pour l'instance : un second est refusé, pas mis en file ;
  - **30 requêtes par heure au plus** pour l'instance, dont 10 au plus pour un même compte (codés en dur, en
    mémoire) ;
  - plafonds réglables dans l'administration, comptés dans `outbound_calls` (donc gardés au redémarrage) : **par 24 h
    glissantes** (30 par défaut, **100 au plus**) et **par minute** (2 par défaut, **5 au plus**) ; ces maxima sont
    codés en dur (`umamoe.client.HARD_MAX_PER_DAY`, `HARD_MAX_PER_MINUTE`) et l'écran ne peut pas les dépasser ;
  - sur 429 ou 503 : plus aucun appel avant `Retry-After` (une heure s'il manque), blocage gardé en base
    (`watch_schedule`, tâche `umamoe:api`) ;
  - aucune relance, aucune boucle, aucune pagination automatique ;
- la clé du joueur (en-tête `X-API-Key`) n'est jamais journalisée, jamais renvoyée, jamais placée dans une URL ni
  dans un message d'erreur.

Pourquoi ces plafonds : d'après le code public de uma.moe (commit du 17 décembre 2026, lu, non vérifié par un appel),
une clé jugée abusive passe en « mode leurre » : elle reçoit des données fausses, **sans erreur**. Seuils relevés :
environ 10 000 recherches ou 40 000 requêtes par 24 h, 12 000 profils distincts par 24 h, ou un pic de dix fois
l'usage habituel au-delà de 10 000 requêtes. Paddock reste deux ordres de grandeur en dessous. « Tester la clé » ne
peut pas détecter ce mode.

Chaque appel sortant est noté dans `outbound_calls` (date, service, route sans paramètre, statut, durée), purgé
au-delà de 2000 lignes.

## Réglages

Voie normale : **Administration > Réglages**, avec un compte administrateur, sans redémarrage ni accès au serveur.

| Section | Réglage | Défaut | Limites |
|---|---|---|---|
| Veille du jeu | relevé activé | désactivé | |
| | intervalle (heures) | 24 | 1 à 720 (plancher codé en dur) |
| | bouton « Vérifier maintenant » | | un relevé manuel par dix minutes, `Retry-After` respecté |
| Notification | adresse (POST de texte, titre en en-tête `Title`, type ntfy) | aucune | http ou https, sans identifiants |
| | jeton (`Authorization: Bearer`), en écriture seule | aucun | |
| | bouton « Envoyer un essai » | | un essai par 30 secondes |
| uma.moe | clé d'API, en écriture seule | aucune | |
| | recherche de parents activée | activée (si une clé existe) | |
| | plafond par 24 h | 30 | 1 à 100 |
| | plafond par minute | 2 | 1 à 5 |
| | bouton « Tester la clé » | | un appel `/api/v3/search` d'un seul résultat, compté dans les plafonds |

L'écran montre aussi le dernier succès, la dernière erreur et la version connue de la veille, et pour uma.moe le
nombre d'appels avec la clé sur 24 h et sur 7 jours, les relevés de version sur 7 jours, l'attente demandée par
uma.moe. Résultats de « Tester la clé » : clé acceptée, clé refusée (401/403), limite atteinte (429/503, avec la date),
source injoignable, plafond de Paddock atteint, appel déjà en cours, autre statut.

Prise d'effet : la boucle de la veille relit ses réglages à chaque réveil (chaque minute quand elle est coupée, au
plus tard toutes les cinq minutes quand elle est activée) ; un nouvel intervalle replanifie l'échéance depuis le
dernier relevé. La recherche de parents et la notification lisent leurs réglages à chaque appel.

Le connecteur ne peut ni lire ni changer un réglage : aucun outil ne le permet. `watch_status` et le bloc `watch`
d'`overview` disent si la veille est activée et par quoi (`enabled_by` : configuration du serveur ou Administration >
Réglages).

### Stockage et sauvegarde

Les réglages ne sont pas dans la base, mais dans le dossier `settings/` du volume de données (0700) :
`instance.json` pour les valeurs ordinaires, un fichier par secret (`umamoe_api_key`, `notify_token`), tous en 0600,
écrits par renommage atomique ; « Effacer » supprime le fichier. La sauvegarde (`python -m paddock backup`) ne
contient que la base : **ni les secrets ni les réglages ne quittent la machine avec elle**. Après une restauration
sur une autre machine, recopier `settings/` ou ressaisir dans Administration > Réglages : la clé uma.moe, le jeton de
notification, l'adresse de notification, l'activation et l'intervalle de la veille, les plafonds.

### Configuration du serveur (facultative)

Les variables restent acceptées et **priment** : le réglage correspondant s'affiche « fixé par la configuration du
serveur » et ne se modifie plus à l'écran. Une installation qui les utilise déjà ne change pas de comportement.

| Variable | Réglage fixé |
|---|---|
| `PADDOCK_WATCH_ENABLED` | relevé activé (`true`, `1`, `oui`…) |
| `PADDOCK_WATCH_INTERVAL_HOURS` | intervalle, plancher 1 |
| `PADDOCK_NOTIFY_URL` | adresse de notification |
| `PADDOCK_NOTIFY_TOKEN_FILE` | jeton de notification (fichier, secret Docker) |
| `PADDOCK_UMAMOE_API_KEY_FILE`, à défaut `PADDOCK_UMAMOE_API_KEY` | clé uma.moe |

Exception de compatibilité : une variable vide ou égale à la valeur par défaut (`PADDOCK_WATCH_ENABLED=false`,
`PADDOCK_WATCH_INTERVAL_HOURS=24`, que l'ancien exemple compose passait toujours) ne fixe rien. Couper la veille
par la configuration n'est donc pas possible : la couper à l'écran.

## Ce qui n'est pas couvert

- Le texte des annonces officielles n'est pas lu par une machine : il n'existe pas, à ce jour, de source lisible par
  une machine dont les conditions sont vérifiées (le site officiel est une page dynamique). Chaque alerte renvoie à
  la page des annonces du jeu, https://umamusume.com/news/, à lire par un humain.
- La veille ne dit pas quelles connaissances sont fausses : elle signale les objets touchés ; la vérification revient
  au joueur et à Claude.
- La version relevée vient de uma.moe, pas de Cygames : un retard ou une erreur de uma.moe retarde l'alerte.
- Le plafond horaire de la recherche est tenu en mémoire et repart de zéro au redémarrage ; les plafonds par 24 h
  et par minute et le blocage après 429/503 sont gardés en base.
- Le mode leurre de uma.moe ne se voit pas : une clé qui y passerait recevrait des résultats faux sans erreur.
- Les seuils de uma.moe cités plus haut sont lus dans son code, pas vérifiés par un appel.
