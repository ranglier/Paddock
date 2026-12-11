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
- La reconnaissance de l'utilisateur se fait fichier par fichier : un ancêtre dont le propriétaire vaut le
  `viewer_id` du fichier des vétérans perd ce propriétaire.

## Tables (migration 005)

| Table | Contenu |
|---|---|
| `roster_imports` | journal : date, origine (`sync` ou `manual`), SHA-256 des fichiers reçus, résumé |
| `roster_umas` | umas possédées, clé (compte, carte) |
| `roster_supports` | cartes support possédées, clé (compte, carte) |
| `roster_veterans` | vétérans, clé (compte, `trained_chara_id`) ; `left_at` : sorti du jeu |
| `roster_veteran_skills`, `_factors`, `_ancestors`, `_saddles`, `_deck` | tables filles (position 0 : le vétéran) |
| `roster_veteran_notes` | annotations : `keep_parent`, `candidate`, `reserve`, note, `prep_id` |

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
- Fichier mal formé : `parser.ParseError` avec un message en français (fichier, élément, clé) ; rien n'est écrit.

Résumé renvoyé : `families`, `changes` (nombre de lignes touchées), et par famille `new`, `changed` (avec valeurs
avant et après pour les étoiles, l'éveil, le niveau et les limit breaks), `removed` ; pour les vétérans `new`,
`changed`, `left`, `restored`. `apply` ajoute `import_id`, `imported_at`, `origin`.

## Connecteur

Kinds de portée `account` (`roster/tools.py`) : `owned_uma`, `owned_support`, `veteran` (list, get, search).
Filtres de `veteran` : `status` (`in_game` par défaut, `left`, `all`), `card_id`, `min_score`, `distance` et
`distance_min`, `style` et `style_min`, `ground` et `ground_min` (lettre ou nombre, A par défaut), `tag`,
`skill_id`, `factor_id` (facteur propre). Tri par identifiant, jamais par une note.

Outils : `annotate_veteran` (écriture : `id`, `tags`, `note`, `prep_id`) et `roster_status` (volumes, date et
origine du dernier import de chaque famille). Chaque réponse porte un bloc `freshness` (date du dernier import
contenant le fichier de la famille).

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

### Contrat HTTP attendu (route à brancher à l'intégration)

- `POST /api/roster/upload`
- En-tête `Authorization: Bearer <jeton d'envoi>` : jeton propre au compte, réservé à l'envoi (ni session, ni jeton
  OAuth du connecteur), révocable. Il désigne le compte ; aucun paramètre de compte n'est accepté.
- Corps `multipart/form-data` : une partie `files` par fichier, le nom de fichier de la partie étant
  `card_data.json`, `support_card_data.json`, `trained_chara_data.json` ou `master.mdb`. Au moins un fichier
  d'export ; tout autre nom est refusé.
- Limites proposées : 32 Mio par fichier JSON (contrôlé aussi par `receive_upload`), 256 Mio pour master.mdb.
- Traitement : `roster.upload.receive_upload(conn, account_id, files, "sync")` dans une transaction d'écriture ;
  master.mdb, signalé dans `not_handled`, est remis au référentiel.
- Réponses (JSON) :
  - 200 : résumé de l'import (voir ci-dessus) avec `not_handled` ;
  - 400 : `{"error": "<message du parseur>"}`, fichier mal formé, rien n'est écrit ;
  - 401 : jeton absent ou invalide ; 403 : compte désactivé ;
  - 413 : fichier trop gros ;
  - 503 : base occupée, réessayer.

La page de dépôt manuel utilise `roster.upload.preview_upload` pour l'aperçu, puis `receive_upload(..., "manual")`
après confirmation.
