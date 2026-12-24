# Roster d'un compte

Le roster d'un compte (umas, cartes support, vétérans) est alimenté par l'import des trois fichiers produits par
umadump. Code : `backend/paddock/roster/`, migration `005_roster.sql`, script d'envoi `deploy/sync/`.

Paddock stocke les identifiants du jeu tels quels. Leur traduction en noms (carte, skill, facteur, victoire,
scénario) relève du référentiel (tables `ref_*`, lues dans master.mdb).

## Format des fichiers d'export

Établi le 11 décembre 2026 sur un export réel du serveur Global. Chaque fichier est une liste JSON d'objets (UTF-8,
BOM toléré). Les clés inconnues sont ignorées : une version plus récente d'umadump peut en ajouter. Dates du jeu au
format `AAAA-MM-JJ HH:MM:SS`, stockées en `AAAA-MM-JJTHH:MM:SS` sans fuseau (fuseau horaire non vérifié).

### card_data.json : umas possédées

| Clé | Type | Sens |
|---|---|---|
| `card_id` | entier | carte d'uma ; unique dans le fichier |
| `rarity` | entier 1 à 5 | étoiles |
| `talent_level` | entier 1 à 5 | niveau d'éveil |
| `create_time` | date | obtention |
| `skill_data_array` | liste de `{skill_id, level}` | souvent vide ; gardée telle quelle (sens non établi) |

Pas d'identifiant de joueur dans ce fichier.

### support_card_data.json : cartes support possédées

| Clé | Type | Sens |
|---|---|---|
| `viewer_id` | entier | compte de jeu de l'utilisateur : lu, jamais gardé |
| `support_card_id` | entier | carte ; unique dans le fichier |
| `limit_break_count` | entier 0 à 4 | limit breaks |
| `exp` | entier | expérience |
| `extra_data.level`, `extra_data.max_level` | entiers | niveau et niveau maximal (selon les limit breaks) |
| `stock` | entier | gardé tel quel (exemplaires en réserve, sens non vérifié) |
| `favorite_flag` | 0 ou 1 | favori |
| `possess_time` | date | obtention |
| `create_time`, `extra_data.best_training` | | ignorés |

### trained_chara_data.json : vétérans

Un objet par uma entraînée. Clés retenues :

| Clé | Sens |
|---|---|
| `trained_chara_id` | identifiant du vétéran dans le compte ; unique |
| `card_id` | carte d'uma |
| `speed`, `stamina`, `power`, `guts`, `wiz` | stats |
| `proper_ground_turf`, `proper_ground_dirt` | aptitudes de terrain |
| `proper_distance_short`, `_mile`, `_middle`, `_long` | aptitudes de distance |
| `proper_running_style_nige`, `_senko`, `_sashi`, `_oikomi` | aptitudes de style (front, pace, late, end) |
| `running_style` | style retenu, 1 à 4 (gardé tel quel) |
| `rank_score`, `rank` | score d'évaluation et rang (rang : table `single_mode_rank` de master.mdb) |
| `chara_grade`, `rarity`, `talent_level` | gardés tels quels |
| `scenario_id` | scénario (table `single_mode_scenario`) |
| `fans`, `wins` | fans, nombre de victoires |
| `is_locked` | verrou dans le jeu |
| `create_time` | date de la run |
| `skill_array` | `{skill_id, level}` |
| `factor_info_array` | facteurs propres `{factor_id, level}` (`level` : 0 partout dans l'export observé) |
| `win_saddle_id_array` | victoires (table `single_mode_wins_saddle`) ; ce n'est pas `wins` |
| `support_card_list` | deck de la run : `{position 1 à 6, support_card_id, limit_break_count, exp}` |
| `succession_chara_array` | lignée, six objets (voir ci-dessous) |

Rareté d'un facteur : table `succession_factor` du référentiel.

Aptitudes : entiers 1 à 8, 1 = G, 2 = F, 3 = E, 4 = D, 5 = C, 6 = B, 7 = A, 8 = S. Les réponses du connecteur les
donnent en lettres.

`succession_chara_array` : `position_id` 10 et 20 pour les parents, 11 et 12 pour les parents de 10, 21 et 22 pour
ceux de 20. Chaque objet porte `card_id`, `rank`, `rarity`, `talent_level`, `factor_info_array`,
`win_saddle_id_array` et `owner_viewer_id` (propriétaire de l'ancêtre : 0, ou l'identifiant d'un joueur).

Clés lues mais non gardées : `viewer_id`, `owner_viewer_id` du vétéran (0 dans l'export observé),
`owner_trained_chara_id`, `single_mode_chara_id`, `chara_seed`, `succession_trained_chara_id_1` et `_2` (0),
`use_type`, `route_id`, `arrive_route_race_id`, `succession_num`, `is_saved`, `race_cloth_id`, `nickname_id`,
`nickname_id_array`, `register_time`, `icon_type`, `memo` (vide), `factor_extend_array` (vide),
`race_result_list` (courses de la run : `turn`, `program_id`, `weather`, `ground_condition`, `running_style`,
`popularity`, `result_rank`, `result_time`, `prize_money` ; non gardé, aucun usage en préparation de CM).

## Identifiants de joueur

- L'identifiant du compte de jeu de l'utilisateur (`viewer_id`, et `owner_viewer_id` quand il lui est égal) n'est
  jamais stocké, ni journalisé, ni renvoyé. Le parseur le lit pour le reconnaître puis l'oublie ; aucun message
  d'erreur ne cite sa valeur. Un test balaie toutes les tables après import pour vérifier qu'il n'y figure pas.
- `owner_viewer_id` d'un ancêtre, quand il est non nul et différent de l'utilisateur, est gardé dans
  `roster_veteran_ancestors.lender_viewer_id`. Pour un parent (10, 20), c'est le prêteur du parent emprunté. Pour un
  grand-parent, c'est le propriétaire enregistré par le jeu (non vérifié s'il s'agit du prêteur ou de l'entraîneur
  d'origine). Visible du seul compte concerné.
- La reconnaissance de l'utilisateur réunit les `viewer_id` de tous les fichiers de l'envoi (cartes support et
  vétérans) : un ancêtre dont le propriétaire vaut l'un d'eux perd ce propriétaire. Si aucun `viewer_id` n'est
  lisible (export d'une version d'umadump qui ne le porterait plus), aucun propriétaire n'est gardé et le résumé le
  signale dans `warnings` : l'identifiant de l'utilisateur ne pourrait pas être distingué de celui d'un prêteur.

## Tables (migration 005)

| Table | Contenu |
|---|---|
| `roster_imports` | journal : date, origine (`sync` ou `manual`), SHA-256 des fichiers reçus, résumé |
| `roster_umas` | umas possédées, clé (compte, carte) |
| `roster_supports` | cartes support possédées, clé (compte, carte) |
| `roster_veterans` | vétérans, clé (compte, `trained_chara_id`) ; `left_at` : sorti du jeu |
| `roster_veteran_skills`, `_factors`, `_ancestors`, `_saddles`, `_deck` | tables filles (position 0 : le vétéran) |
| `roster_veteran_notes` | annotations : `keep_parent`, `candidate`, `reserve`, note ; `prep_id` obsolète (voir plus bas) |
| `roster_veteran_captures` | migration 015 : vétéranes saisies par capture (voir plus bas) |

Chaque ligne d'import porte `source` (`umadump`), `import_id` (dernier import qui l'a modifiée) et `updated_at`.

## Import

Deux temps (`roster/importer.py`) : `preview(conn, account_id, parsed)` calcule le résumé des différences sans rien
écrire ; `apply(conn, account_id, parsed, origin)` l'applique et journalise.

- Idempotent : réappliquer le même export ne change aucune ligne du roster ; le journal reçoit une entrée, qui date
  la fraîcheur.
- Partiel : un ou deux fichiers sur trois ; seules les familles fournies sont touchées.
- Umas et cartes absentes d'un export de leur famille : retirées (résumé : `removed`).
- Vétéran absent : `left_at` renseigné, jamais supprimé, tables filles conservées ; réapparu : rétabli.
- Vétéran modifié : reconnu par une empreinte de son contenu, tables filles réécrites.
- Annotations jamais touchées par un import.
- Fichier mal formé (JSON trop imbriqué compris) : `parser.ParseError` avec un message en français (fichier,
  élément, clé) ; rien n'est écrit.

Résumé renvoyé : `families`, `changes` (nombre de lignes touchées), `warnings` (avertissements en français, liste
souvent vide), et par famille `new`, `changed` (avec valeurs
avant et après pour les étoiles, l'éveil, le niveau et les limit breaks), `removed` ; pour les vétérans `new`,
`changed`, `left`, `restored`. Chaque famille porte aussi `names` : `{identifiant: nom du référentiel}` des objets
cités (200 au plus ; un vétéran est nommé par sa carte), vide sans référentiel. `apply` ajoute `import_id`,
`imported_at`, `origin`.

## Connecteur

Kinds de portée `account` (`roster/tools.py`) : `owned_uma`, `owned_support`, `veteran` (list, get, search).
Filtres de `veteran` : `status` (`in_game` par défaut, `left`, `all`), `card_id`, `min_score`, `distance` et
`distance_min`, `style` et `style_min`, `ground` et `ground_min` (lettre ou nombre, A par défaut), `tag`,
`skill_id`, `factor_id` (facteur propre). `style` accepte plusieurs valeurs séparées par des virgules (`front,pace`) :
au moins un des styles atteint `style_min`.
`owned_uma` (`list` et `get`) porte `base_aptitudes` : les dix aptitudes de base de la carte, en lettres, lues dans le
référentiel sous les mêmes clés que `aptitudes` d'un vétéran (`turf`, `dirt`, `short`, `mile`, `middle`, `long`,
`front`, `pace`, `late`, `end`) ; `null` si la carte est absente du référentiel.
Les trois kinds acceptent aussi `name` (nom de la carte, de la tenue ou du personnage contient) ; la recherche
accepte un identifiant ou un nom. Filtres de niveau : `owned_support` accepte `min_level` et `max_level` (niveau de
la carte, entiers de 1 à 999, minimum au plus égal au maximum) et `at_max_level` (`yes` : `level` = `max_level`,
niveau maximal permis par les limit breaks actuels ; `no` : pas encore), en plus de `min_limit_break`, `rarity`,
`type`, `hint_skill_id` ; `owned_uma` accepte `min_rarity` (étoiles) et `min_talent_level` (éveil), de 1 à 5.

Tris (`sort`, `direction` de l'outil `list` ; voir `architecture.md`). Sans tri, ordre par identifiant. Un tri porte
sur une valeur stockée ou lue dans le référentiel, jamais sur une note calculée par Paddock ; égalités départagées par
identifiant, valeurs absentes (nom d'une carte sans référentiel) en dernier.

- `veteran` : `rank_score` score du jeu (décroissant), `created_at` date de la run (décr.), `name` (croissant), `speed`,
  `stamina`, `power`, `guts`, `wiz` (décr., groupe « Stat »), `stats_total` somme des cinq (décr.), `apt_turf`,
  `apt_dirt`, `apt_short`, `apt_mile`, `apt_middle`, `apt_long`, `apt_front`, `apt_pace`, `apt_late`, `apt_end` (décr. :
  S d'abord, groupe « Aptitude »), `best_distance` et `best_style` (meilleure lettre parmi les quatre distances ou les
  quatre styles, décr.)
- `owned_uma` : `name`, `rarity` étoiles (décr.), `talent_level` éveil (décr.), `obtained_at` (décr.)
- `owned_support` : `name`, `rarity` (décr.), `type` (ordre Speed, Stamina, Power, Guts, Wit, Pal, Group ; types non
  libellés en dernier), `limit_break` (décr.), `level` (décr.), `obtained_at` (décr.)

Nom : celui du personnage, puis le nom complet de la carte (qui commence par la tenue entre crochets), casse
ignorée ; trier sur le nom complet seul rangerait les cartes par tenue. Les aptitudes sont stockées en entiers
1 (G) à 8 (S) : le tri décroissant met S d'abord. Temps mesurés sur une base réelle (109 vétérans, 218 cartes,
43 umas) : 2 à 5 ms par page de 50, tri par nom compris ; aucun index ajouté.

Noms (`roster/names.py`) : chaque réponse garde les identifiants et ajoute à côté les noms lus dans le référentiel :
carte (`name`, `title`, `chara_id`, `chara_name`), skills (`name`), facteurs (`name`, `factor_type` brut, `stars`),
scénario (`scenario_name`), cartes du deck, victoires nommées (`win_saddles` : `saddle_id`, `name`, `win_saddle_type`),
de même pour chaque ancêtre ; `wins` reste le nombre de victoires du vétéran (entier). Un bloc `reference` indique si le
référentiel est importé et sa date ; sans référentiel, les noms valent `null` et la réponse reste valide.

Outils : `annotate_veteran` (écriture : `id`, `tags`, `note` ; `prep_id` refusé) et `roster_status` (volumes, date et
origine du dernier import de chaque famille). Chaque réponse porte un bloc `freshness` (date du dernier import
contenant le fichier de la famille).

Rattachement d'un vétéran à une préparation : par les outils de préparation (`prep_attach_veteran`, table
`prep_run_veterans`), qui font foi. La colonne `roster_veteran_notes.prep_id` est obsolète : ni lue ni écrite, gardée
en base (pas de migration destructive). `annotate_veteran` refuse `prep_id` (il n'était pas vérifié comme
appartenant au compte : revue de sécurité, B3).

## Vétéranes saisies par capture

Entre deux exports du PC, le joueur entraîne sur téléphone et n'a que des captures d'écran. Claude les lit et saisit
une vétérane provisoire par le connecteur ; Paddock la reconnaît au prochain import et la remplace par la vraie. Pas
de formulaire de saisie dans l'interface : la saisie passe par Claude, qui relit sa saisie contre les captures.

Modèle : ligne de `roster_veterans`, `source = 'capture'`, identifiant négatif (voir `docs/fr/architecture.md`).
Saisi : carte (`card_id`), score (`rank_score`), cinq stats, dix aptitudes (lettres G à S), skills (identifiants,
niveau facultatif), scénario s'il est connu, date de la capture. Inconnus, affichés « inconnu (capture) » et lus
`null`, jamais comme absents : lignée, étincelles (facteurs), deck, victoires, fans, rang, style retenu, rareté,
éveil, verrou, niveau des skills non donné. Le connecteur donne `provenance` (`import` ou `capture`), le bloc
`capture` (`captured_at`, `state`, `state_text`, `checked_at`, `revision`, `label`) et `unknown` (liste des champs
inconnus). Filtre `provenance` du kind `veteran` : `all` (défaut), `import`, `capture`. Une saisie n'est pas un
vétéran sorti du jeu (`status`) : elle est toujours `in_game`.

Validation à la saisie (référentiel importé requis) : carte et skills présents dans le référentiel, score de 1 à
1 000 000, stats de 1 à 3000, les dix aptitudes, pas deux niveaux du même skill (même `group_id`), date au format
AAAA-MM-JJ et vraisemblable, scénario connu du référentiel ; doublon exact (même signature) d'une vétérane du
compte, importée ou saisie, refusé avec son identifiant ; 50 saisies au plus par compte.

Outils (compte du contexte, `write` sauf `capture_list`) :

- `capture_create` (`card_id`, `rank_score`, `stats`, `aptitudes`, `skills`, `captured_at`, `scenario_id`
  facultatif) : crée la saisie, renvoie la fiche et un rappel de relecture ;
- `capture_update` (`id`, `base_revision`, champs à corriger) : corrige et remet l'état à `pending` ;
- `capture_delete` (`id`, `base_revision`) : supprime une saisie (jamais une vétérane importée), son annotation et ses
  rattachements, et libère ses places de Team Trials (`removed_from_trials`) ; refusé tant qu'elle est le parent
  possédé d'une run ;
- `capture_list` (`state`, `offset`, `limit`) : saisies, état, correspondances (`matches`) et vétéranes proches
  (`candidates`) ;
- `capture_confirm` (`id`, `veteran_id`, `base_revision`) : fusion décidée par le joueur avec une vétérane importée
  de la même carte ; renvoie les écarts.

Annotation (`annotate_veteran`) et rattachement aux runs (`prep_attach_veteran`) s'appliquent à une saisie comme à un
vétéran. Pont HTTP : mêmes outils par `POST /api/t/<outil>` ; écran Import (traitement manuel) et fiche du roster.

### Rapprochement à l'import

Seulement quand l'envoi contient `trained_chara_data.json`, et seulement si le compte a des saisies (sinon le résumé
est exactement celui d'avant). Signature exacte : même carte, même score, mêmes cinq stats, mêmes dix aptitudes,
même ensemble de skills (niveaux ignorés). Vérifié sur un export réel : (carte, score) suffit déjà à distinguer ses
109 vétérans ; aucun n'y porte deux niveaux d'un même skill.

- Une seule vétérane de l'export a cette signature (et aucune autre saisie ne la vise) : elle remplace la saisie et
  hérite de son annotation (étiquettes, note) et de ses rattachements aux runs (étiquette, note, ordre) et du parent
  possédé des runs, ainsi que de ses places de Team Trials (`trials_places`) ; la saisie disparaît. Si la vraie a déjà
  une annotation, ou un rattachement à la même run, rien n'est écrasé : l'existant est gardé, la donnée de la saisie
  abandonnée, et le résumé le dit (`kept_existing`).
- Aucune : la saisie reste, état `unmatched`, « non retrouvée dans l'export du <date> ».
- Plusieurs (ou une vraie visée par deux saisies) : état `ambiguous`, `matches` liste les vétéranes ; aucune fusion.

Jamais de fusion sur une ressemblance. Pour `unmatched` et `ambiguous`, `capture_list` donne jusqu'à cinq vétéranes
importées de la même carte avec les écarts champ par champ (`differences`, `differing_fields`), les moins
différentes d'abord : un ordre de proximité de saisie, pas une note. Le joueur confirme (`capture_confirm`) ou
supprime. Chaque import du fichier des vétérans refait le rapprochement de toutes les saisies.

Résumé de l'aperçu et de l'import : bloc `captures` {`total`, `replaced` [{`id`, `veteran_id`, `card_id`,
`captured_at`, `inherited` {`annotation`, `attachments`, `owned_parent_of_runs`}, `kept_existing`}], `unmatched`,
`ambiguous` [{…, `matches`}], `message`} (par exemple « 2 vétéranes saisies par capture remplacées, 1 non
retrouvée »), gardé dans le journal ; `changes` compte les remplacements. `roster_status` ajoute `captures`
(nombres par état, `last_check` : bilan du dernier rapprochement) ; ses compteurs `in_game` et `left` ne comptent
que les vétérans importés. La fusion a lieu dans la transaction de l'import : un import qui échoue ne fusionne rien.

Limites : une saisie ne sert pas de parent dans un calcul d'affinité (lignée inconnue, refusé) ; filtre `factor_id`
jamais vérifié sur une saisie ; une erreur de lecture d'un seul point empêche la fusion automatique (voulu).

## Envoi des fichiers

### Script côté PC

`deploy/sync/paddock-sync.ps1`, Windows PowerShell 5.1 ou PowerShell 7, sans dépendance. Lancé à la main ou par le
lanceur après l'export d'umadump.

1. Copier `paddock-sync.config.example.json` en `%APPDATA%\Paddock\paddock-sync.config.json` et le remplir.
2. Premier lancement : `powershell -NoProfile -ExecutionPolicy Bypass -File paddock-sync.ps1 -SaveToken` ; le jeton
   est saisi masqué et enregistré chiffré pour l'utilisateur Windows (DPAPI).
3. Lancements suivants : sans argument. `-SkipMaster` n'envoie que les fichiers d'export.

Le jeton n'est jamais passé en argument ni écrit en clair. L'adresse doit être en https (sauf boucle locale).
Codes de sortie : 0 accepté, 1 configuration ou fichier local manquant, 2 jeton refusé, 3 fichier refusé,
4 Paddock injoignable ou en erreur.

### Jeton d'envoi

Un jeton par compte, créé dans l'interface (ou `POST /api/roster/token`, session du compte) et montré une seule fois ;
Paddock n'en garde que l'empreinte (SHA-256, table `roster_upload_tokens`, migration 009). En créer un nouveau
remplace l'ancien. Révocation : `DELETE /api/roster/token`, changement de mot de passe, désactivation ou suppression
du compte. `GET /api/roster/token` donne `exists`, `created_at`, `last_used_at`, jamais le jeton.

Le jeton d'envoi ne vaut que pour `POST /api/roster/preview` et `POST /api/roster/upload` : il n'ouvre ni session,
ni le pont `/api/k`, `/api/t`, ni le connecteur `/mcp` ; un jeton OAuth du connecteur ne vaut pas jeton d'envoi.

### Contrat HTTP (`roster/api.py`)

- `POST /api/roster/preview` (aperçu, rien n'est écrit) et `POST /api/roster/upload` (import).
- Authentification : en-tête `Authorization: Bearer <jeton d'envoi>` (script ; la session est alors ignorée et
  l'en-tête Origin n'est pas exigé), ou session de l'interface (en-tête Origin exigé). Le compte vient du jeton ou de
  la session ; aucun paramètre de compte n'est accepté. Origine de l'import : `sync` (jeton), `manual` (session).
- Corps `multipart/form-data` : une partie `files` par fichier, nommée `card_data.json`, `support_card_data.json`,
  `trained_chara_data.json` ou `master.mdb`. Au moins un fichier ; tout autre nom, un nom répété ou un autre champ
  est refusé (400).
- Limites : 64 Mio pour tout le corps (`core.limits.ROUTE_LIMITS`), 32 Mio par fichier JSON.
- Ordre : `master.mdb` est d'abord reconnu (base SQLite du jeu, sinon 400 et rien n'est écrit) ; les fichiers
  d'export sont importés (`receive_upload`, ou `preview_upload` pour l'aperçu) dans une transaction ; puis
  `master.mdb` est remis à la chaîne du référentiel (`ref/pipeline.py`, voir `docs/fr/architecture.md`).
- `master.mdb` : le référentiel est commun à l'instance, son envoi est réservé aux administrateurs. Réglage
  `PADDOCK_REF_UPLOAD=any` pour l'ouvrir à tout compte (`admin` par défaut). Envoyé par un autre compte, il est
  ignoré et signalé (`reference.status = "refused"`) ; les fichiers d'export sont traités quand même. Un joueur
  non administrateur lance le script avec `-SkipMaster`.
- Réponses (JSON) :
  - 200 : résumé de l'import (voir ci-dessus, absent si seul `master.mdb` est envoyé), `not_handled` (liste vide),
    `reference` : `null` sans `master.mdb` ; sinon `{"status": "imported", "import", "warnings", "comparison",
    "alert_id", "flagged_notes", "notified"}`, `{"status": "refused", "reason"}`, ou pour l'aperçu
    `{"status": "will_import"}` ;
  - 400 : `{"detail": "<message>"}`, fichier mal formé ou refusé, rien n'est écrit ;
  - 401 : jeton absent, invalide ou révoqué, ou pas de session ; 403 : origine refusée (session sans Origin) ;
  - 413 : envoi ou fichier trop gros ;
  - 503 : base occupée, réessayer.

Le script `paddock-sync.ps1` suit ce contrat : codes de sortie 2 sur 401 ou 403, 3 sur 400, 413 ou 422 (message
`detail` affiché), 4 sinon ; l'état du référentiel est affiché après le résumé.

### Lien de dépôt demandé par Claude

Voir `request_upload` dans `docs/fr/architecture.md` : page de dépôt servie par Paddock, même traitement que
`POST /api/roster/upload` (origine `manual`), même règle pour `master.mdb`.
