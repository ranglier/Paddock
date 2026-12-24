# Référentiel du jeu (J2)

Le référentiel est lu dans `master.mdb`, la base SQLite installée par le jeu (serveur Global). Il remplit les tables
`ref_*` (migration 004), communes à tous les comptes, et les expose au connecteur par des kinds de portée « ref ».

Code : `backend/paddock/ref/` (`importer.py`, `conditions.py`, `queries.py`, `tools.py`).

## Import

```
python -m paddock.ref.importer --db <base Paddock> <master.mdb> [--resource-version <version>]
```

- `master.mdb` est ouvert en lecture seule et en mode défensif (`core.db.open_untrusted` : chemin échappé dans
  l'URI `file:…?mode=ro`, `trusted_schema=OFF`, `SQLITE_DBCONFIG_DEFENSIVE`, `query_only`). Son empreinte SHA-256
  et sa taille sont journalisées dans `ref_imports`, avec la durée, le résumé par table et les avertissements. Un
  `master.mdb` envoyé n'est importé que pour un administrateur (sauf `PADDOCK_REF_UPLOAD=any`).
- Upsert table par table, dans une seule transaction : ligne ajoutée, modifiée, inchangée, ou retirée. Une ligne
  disparue de `master.mdb` n'est pas supprimée : `retired_at` est renseigné ; si elle revient, il est remis à NULL
  (comptée « modifiée »). Les lectures ignorent les lignes retirées.
- Chaque ligne porte `import_id` (dernier import qui l'a ajoutée ou modifiée) et `updated_at`.
- Réimporter le même fichier ne modifie aucune ligne ; le résumé l'indique (`changed: false`). L'import est quand
  même journalisé : la date du dernier import vaut date de vérification pour la fraîcheur.
- Tolérance : une table source absente saute la table `ref_*` qui en dépend (avertissement, aucune ligne retirée) ;
  une colonne absente donne un avertissement et laisse la valeur déjà connue en place (NULL pour une ligne neuve).
  Si `text_data` manque, noms et textes déjà connus sont conservés.
- `master.mdb` ne porte pas de version des ressources (aucune table ni colonne trouvée) : `resource_version` reste
  vide, sauf si l'appelant la donne (option `--resource-version`, par exemple depuis la veille J6).

## Tables lues et tables écrites

| Table écrite | Clé | Tables lues dans master.mdb |
|---|---|---|
| `ref_characters` | id | chara_data ; text_data 6 (nom) |
| `ref_uma_cards` | id | card_data, card_rarity_data (aptitudes, unique), skill_set ; text_data 4 (nom), 5 (titre) |
| `ref_uma_card_rarities` | card_id, rarity | card_rarity_data, skill_set |
| `ref_uma_card_skills` | card_id, skill_id | card_data.available_skill_set_id, available_skill_set |
| `ref_skills` | id | skill_data, single_mode_skill_need_point (coût) ; text_data 47 (nom), 48 (description) |
| `ref_skill_conditions` | skill_id, idx | skill_data : precondition_N, condition_N, float_ability_time_N, … |
| `ref_skill_effects` | skill_id, idx, slot | skill_data : ability_type_N_M, float_ability_value_N_M, target_*… |
| `ref_support_cards` | id | support_card_data ; text_data 75 (nom), 76 (titre), 55 (libellé du type d'entraînement) |
| `ref_support_card_effects` | effect_table_id, effect_type | support_card_effect_table ; text_data 151 |
| `ref_support_card_unique_effects` | id | support_card_unique_effect ; text_data 155 |
| `ref_support_card_hints` | id | single_mode_hint_gain |
| `ref_factors` | id | succession_factor ; text_data 147 (nom), 172 (description) |
| `ref_succession_relations` | relation_type | succession_relation |
| `ref_succession_relation_members` | id | succession_relation_member |
| `ref_succession_relation_ranks` | relation_rank | succession_relation_rank |
| `ref_win_saddles` | id | single_mode_wins_saddle ; text_data 111 |
| `ref_race_tracks` | id | race_track ; text_data 34 (nom), 35 (nom court) |
| `ref_race_courses` | id | race_course_set, race_course_set_status |
| `ref_races` | id | race ; text_data 32 |
| `ref_race_instances` | id | race_instance ; text_data 28 |
| `ref_cms` | id | champions_schedule ; text_data 206 |
| `ref_cm_rounds` | id | champions_round_schedule |
| `ref_cm_races` | cm_id, round_id | champions_race_condition, race_condition |
| `ref_scenarios` | id | single_mode_scenario ; text_data 119 (nom), 120 (description) |
| `ref_scenario_cards` | scenario_id, support_card_id | single_mode_special_chara, support_card_data, card_data, … |
| `ref_scenario_restricted_cards` | scenario_id, support_card_id | single_mode_restrict_support |

Dates : les horodatages Unix du jeu sont convertis en ISO 8601 UTC ; 0 devient NULL.

## Lectures et kinds

`queries.py` sert les outils et les autres domaines : `skill`, `uma_card`, `support_card`, `support_card_hints`,
`cards_giving_hint`, `umas_with_skill`, `umas_with_unique`, `find_skill_ids`, `factor`, `character`, `race`,
`race_instance`, `cm`, `scenario`, `support_card_event_skills`, `cards_with_event_skill`, `scenario_cards`,
`scenario_restricted_cards`, `last_import`.

Kinds (`tools.py`) : `skill`, `uma`, `character`, `support_card`, `factor`, `race`, `cm`, `scenario`. `list` est
paginé (`offset`, `limit` borné à 100) et refuse un filtre inconnu ; `get` renvoie l'objet complet ; `search`
cherche dans le nom. Chaque réponse porte `freshness` (date, SHA-256 et numéro du dernier import). Un résultat de
`search` porte `kind`, `id`, `label`, `snippet` et, pour les badges de l'interface, `rarity` (skill), `rarity`,
`type_label` et `support_card_type` (support_card), `default_rarity` (uma).

Tris de `list` (`sort`, `direction`, voir `architecture.md` ; sans tri : ordre par identifiant, par date de début
pour `cm`, par `sort_id` pour `scenario`) :

- `skill` : `name` (croissant), `rarity` (décroissant), `cost` coût en points de skill (`need_skill_point`, croissant ;
  sans coût, comme les uniques, en dernier)
- `uma` : `name` (personnage, puis nom complet), `rarity` étoiles de départ (décr.)
- `support_card` : `name` (personnage, puis nom complet), `rarity` (décr.), `type` (Speed, Stamina, Power, Guts, Wit,
  Pal, Group ; types non libellés en dernier)
- `character` : `name`
- `factor` : `name`, `stars` (décr.)
- `race` : `name`, `distance` (croissant)
- `cm` : `start_at` (décr.), `name`
- `scenario` : `name`, `start_at` (décr.)

Non offerts : grade d'une course (code brut, ordre non établi), date de sortie d'une uma ou d'une carte
(`start_at` de master.mdb, non vérifiée pour le serveur Global). `doc_section` n'a pas de tri (ordre du document).
Filtre de nom et tri se combinent : le filtre réduit la liste, le tri la range ; `search` garde son ordre propre
(identifiant) et ne trie pas. Temps mesurés sur le référentiel réel (1007 skills, 1721 courses) : 3 ms par page.

Les listes `uma` et `support_card` portent `owned` pour chaque objet : ce que le compte du contexte en possède
(`rarity` et `talent_level` ; `limit_break_count`, `level`, `max_level`), `null` sinon, lu dans le roster de ce seul
compte ; absent sans compte (tâche du serveur).

- `skill` : `get` accepte l'identifiant ou le nom exact ; un nom porté par plusieurs skills (unique et sa version
  héritée) renvoie la liste `matches`. La réponse ajoute `own_skill_of` (umas qui l'ont en propre, avec le rang),
  `unique_of`, `hint_from` (cartes qui le donnent en indice) et `event_from` (section « Skills d'événements »). Filtres
  `style`, `distance`, `surface` : la condition exige cette valeur (seule ou parmi d'autres).
- `support_card` : avec `style`, `distance` ou `surface`, chaque carte listée porte `hints_total`,
  `hints_compatible` et les indices incompatibles avec le terme contraire.

## Conditions et classe de fiabilité

Syntaxe (Reference Document, section Skills ; statut : document) : `@` sépare des branches (ou), `&` des termes
(et), `&` prioritaire. La précondition est combinée en « et » à la condition.

`condition_profile` est factuel : liste des variables présentes et drapeaux dérivés de leurs seuls noms.

- `depends_on_position` : order, order_rate, distance_diff_top, distance_diff_top_float, distance_diff_rate,
  `order_rate_*`, `change_order_*`, `bashin_diff_*`
- `depends_on_other_runner` : `bashin_diff_*`, `blocked_*`, `overtake_target*`, `behind_near_lane_time*`,
  `temptation_opponent_*`, `running_style_temptation_opponent_*`, `running_style_count_*`, near_count, is_surrounded,
  is_overtake, is_exist_chara_id, same_skill_horse_count, compete_fight_count,
  is_other_character_activate_advantage_skill, running_style_equal_popularity_one, infront_near_lane_time,
  is_temptation
- `position_in_all_cases`, `other_runner_in_all_cases` : vrai si chaque branche (`@`) de chaque bloc porte une
  variable de la liste ; faux si un des cas s'en passe, ou si la liste est vide
- `random_point` : toute variable dont le nom contient `random` (phase_random, corner_random, random_lot…)
- `track_or_course` : track_id, rotation, is_basis_distance, is_dirtgrade, grade
- `race_environment` : season, weather, ground_condition, time
- `style_required`, `distance_required`, `surface_required` : valeurs de running_style, distance_type, ground_type
  exigées (`==`) par toutes les branches ; null sinon

`conditions.counter_requirements` lit les déclenchements de skills exigés : un terme `activate_count_*` avec `>=` ou `>`
donne un minimum. Par compteur : `needs` (minimums distincts d'une branche ou d'un bloc à l'autre) et `in_all_cases`.
Les autres termes de déclenchement (`==`, `<=`, `is_activate_*`) et les termes illisibles restent bruts (`unparsed`). Le
nom du compteur n'établit pas quels skills il compte (voir « Bloc unique_chain » dans `preparations.md`).

Ces listes classent des noms ; elles ne disent pas qu'un skill est bon ou mauvais. Une variable absente des listes
n'est classée nulle part mais figure dans `variables`.

Indices compatibles : un indice est compatible avec un style, une distance et une surface si un bloc de sa
condition a au moins une branche sans terme `running_style`, `distance_type` ou `ground_type` contraire. Les autres
variables ne comptent pas.

## Vérifié, déduit, non établi

- Codes running_style 1 Front, 2 Pace, 3 Late, 4 End ; distance_type 1 Sprint, 2 Mile, 3 Medium, 4 Long ; ground_type
  1 Turf, 2 Dirt : vérifié dans master.mdb : concordance des conditions à un seul terme avec les descriptions des
  skills (aucun contre-exemple pour les styles ; quelques descriptions citent aussi un autre mot, « Medium » dans un
  autre sens) ; les noms des facteurs d'aptitude suivent la même numérotation
- rotation 1 droite, 2 gauche ; `turn` de race_course_set lu de la même façon : rotation : concordance avec les
  descriptions ; `turn` : même codage supposé (cohérent avec les hippodromes), non vérifié en jeu
- Valeurs d'effet / 10000 : brief du projet ; cohérent avec le document (+40 et +60 des skills verts, -0,25 m/s des
  débuffs dorés, 5,5 % des récupérations dorées)
- Durée de base / 10000 en secondes ; en course, x distance / 1000 : document (section des calculs de skills) ; -1 =
  permanent, 0 = instantané (lecture des skills verts et des skills de départ)
- Type d'effet 1 Speed, 2 Stamina : document (Left-Handed, Fall : +40 Speed ; Standard Distance : +40 Stamina)
- Types 3 Power, 4 Guts, 5 Wit : déduits de l'ordre des icônes cité par le document, non vérifiés
- Types 9, 10, 21, 22, 27, 28, 31 : brief du projet ; unités du document pour 9, 21, 27, 31 ; le type 21 sert aussi à
  des skills négatifs sur soi (la cible le dit)
- Types 6, 8, 13, 14, 29, 32, 35, 37, 501 à 503 : non établis : libellé « Type non établi » ou déduit des
  descriptions, valeur brute / 10000
- target_type 1 = soi : lecture des skills ; les autres codes (4, 9, 10, 18 à 23) et target_value ne sont pas établis,
  renvoyés bruts
- value_usage, value_level_usage, additional_activate_type : sens non établi, renvoyés bruts
- Rareté des skills 3 à 5 = uniques (selon les étoiles de la carte) : lecture des données ; 1 blanc et 2 doré selon
  l'usage, non vérifié ; rareté 6 non établie
- Unique d'une carte = premier skill du skill_set de card_rarity_data (niveau : skill_level1) : lecture des données ;
  skill hérité : `unique_skill_id_1` du skill pointe vers l'unique
- need_rank 0, puis 2 à 5 : rang de potentiel requis pour un skill propre ; 0 = disponible d'emblée (lecture des
  données)
- Aptitudes 1 à 8 = G à S : usage courant, non vérifié dans la base (master.mdb ne porte pas les lettres)
- Rareté d'un facteur = nombre d'étoiles : vérifié le 11 décembre (cadrage)
- factor_type (1 à 7) : non libellé : les noms des facteurs suffisent ; codes renvoyés bruts
- Paliers des cartes support : bruts : -1 = palier non défini, stocké NULL ; l'interpolation entre paliers n'est pas
  vérifiée, aucune valeur intermédiaire n'est calculée
- support_card_type 1 (entraînement, libellé par text_data 55 sur command_id), 2 = Pal, 3 = Group
  (cartes sans entraînement, command_id 0 ; termes du jeu, texte 296/411 ; correspondance relevée sur les données)
- Rareté des cartes support 1, 2, 3 : R, SR, SSR selon l'usage, cohérent avec le premier chiffre de l'identifiant ;
  non vérifié
- Effet unique d'une carte support (type_N, values_N) : bruts ; sens des types et des valeurs non établi
- single_mode_hint_gain, gain_type 1 : gain de stat (value_1 stat, value_2 quantité), lecture des données, non vérifié
- race_course_set.inout, fence_set, float_lane_max, finish_time_* : sens non établi, bruts
- race_course_set_status : status_stat_1 et 2 : stats ciblées par la piste (codes 1 à 5), sens non vérifié
- race.grade, race.race_group, race_instance.date et time : codes bruts ; date probablement « mois x 100 + jour » du
  calendrier de carrière, non vérifié
- race_condition : season, weather, ground_condition (CM) : codes bruts. Dans les conditions de skills, weather 1 à 4
  (Sunny, Cloudy, Rainy, Snowy), season 2 à 4 (Summer, Fall, Winter) et ground_condition 1 (Firm) concordent avec
  les descriptions ; que race_condition suive le même codage n'est pas vérifié
- Manches d'un CM (round, round_detail) : bruts
- Victoires : win_saddle_type, condition : bruts

## Carte d'un scénario (migration 019)

master.mdb ne porte aucune colonne « carte du scénario » (recherche dans toutes les tables). Règle de l'import, statut
« relevé sur les données », non vérifiée en jeu :

- un personnage du scénario (`single_mode_special_chara`) qui n'a aucune carte d'uma (`card_data`) est relié à ses
  cartes support (`support_card_data.chara_id`, `via` `card`) et aux cartes de groupe dont il est membre
  (`support_card_group`, `via` `group`) ;
- une carte interdite dans ce scénario (`single_mode_restrict_support`) n'est pas reliée ; ces interdictions sont
  aussi gardées dans `ref_scenario_restricted_cards`.

Le filtre « sans carte d'uma » écarte les umas du scénario (Unity Cup et Grand Concert en listent quatre chacun), dont
les membres de Team Sirius, carte justement interdite dans ces deux scénarios. Sur le master.mdb Global de décembre
2026, la règle redonne URA > Aoi Kiryuin (R et SR), Unity Cup > Riko Kashimoto, Grand Concert > Light Hello,
Grandmasters > Progenitors and Guides (carte de groupe) ; TS Climax n'a aucune carte. Toutes les cartes reliées sont
de type Pal ou Group. Tolérance : sans `single_mode_special_chara`, la table n'est pas mise à jour ; sans
`support_card_group`, seules les cartes reliées par personnage sont gardées (avertissement).

Lecture : `queries.scenario_cards`, `queries.scenario_restricted_cards` ; `get` du kind `scenario` ajoute `cards`,
`cards_rule` et `restricted_cards`. Le bloc `deck_check` des préparations s'en sert.

## Skills d'événements des cartes support (GameTora, migration 023)

Les événements d'une carte support peuvent donner des skills en indice. Le jeu en montre la liste sur la fiche de la
carte, mais l'import de master.mdb ne lit que les indices d'entraînement (`single_mode_hint_gain`). En complément,
Paddock relève le jeu de données public « support-cards » de GameTora (`ref/event_skills.py`). Statut : « guide ».

- Adresses : `https://gametora.com/data/manifests/umamusume.json` (objet clé > empreinte), puis, seulement si
  l'empreinte de `support-cards` ou la version du lecteur a changé,
  `https://gametora.com/data/umamusume/support-cards.<empreinte>.json`.
- Champs lus : `support_id`, `event_skills`, `event_skills_en`. Rien d'autre n'est lu ni gardé.
- `ref_support_card_event_skills` (carte, skill, `source_field`) : couples dont la carte et le skill sont au
  référentiel, seuls servis. Remplacée en une transaction. Les couples écartés vont dans
  `ref_support_card_event_skills_unknown`, jamais servie : ils entrent quand un import de master.mdb apporte la carte et
  le skill, sans nouvel appel (l'empreinte de GameTora peut ne pas changer ce jour-là).
- `ref_support_card_event_skills_replaced` : liste `event_skills` des cartes où `event_skills_en` l'a remplacée, gardée
  pour comparaison, jamais servie.
- `ref_event_skill_reads` : une ligne par jeu de données lu (date, empreinte, version du lecteur, couples lus, gardés,
  écartés ; les écartés comptent aussi les cartes illisibles). Dates, échéance et dernière erreur : `watch_schedule`,
  tâche `event_skills:gametora` ; résultat du dernier essai : `ref_event_skill_attempt`.
- Version du lecteur (`READER_VERSION`) : à augmenter à chaque changement des règles de lecture. Des données déjà lues
  par une autre version sont relues au relevé suivant, même à empreinte identique.

Relevé :

- automatique une fois par semaine, dans la boucle des documents de référence, si un administrateur l'a activé
  (**Administration > Réglages > Skills d'événements** ; coupé par défaut, comme la veille : aucun appel automatique à
  un tiers sans décision d'un administrateur) ;
- à la demande par le bouton « Actualiser », même quand le relevé automatique est coupé ;
- un relevé (deux requêtes) par 24 h au plus, manuel ou automatique, même après un échec. Deux exceptions : une heure
  d'attente si GameTora n'a rien répondu (nom, pare-feu) ; un seul essai anticipé, sans attendre l'échéance, si le
  dernier a échoué sur le format et que la version du lecteur a augmenté depuis. L'essai est réservé en base avant
  l'appel, donc tenu entre processus ; une requête à la fois,
  aucune relance, `Retry-After` respecté, aucune redirection suivie, adresses internes refusées, 30 s et 5 Mio au plus,
  `User-Agent` de Paddock. Appels notés dans `outbound_calls` (service `gametora`) ;
- réponse illisible ou format changé (liste absente, plus d'une carte sur dix illisible, moins de la moitié des
  couples du relevé précédent, aucun couple connu) ou erreur de la base : la table précédente reste, une alerte
  `event_skills_failed` est créée et notifiée, une fois par série d'échecs.

Lecture (faits, aucun classement) :

- `get` de `support_card` : `event_skills` : `state` (`fetched`, ou `not_fetched` « non renseigné » : `skills` vaut
  alors `null`), `source`, `status`, `read_at` (lecture des données), `checked_at` (dernière vérification réussie),
  `source_field`, `skills` (`skill_id`, `name`, `rarity`, `need_skill_point`, `compatible`, `conflicts`, même règle que
  `hints`), `note` ;
- `get` de `skill` : `event_from` : même provenance, `cards` (cartes dont un événement peut donner le skill) ;
- préparations et `cm_brief` : `preparations.md` (`event_hints`, `event_cards`, `event_skills`).

Limites :

- source tierce sans conditions d'utilisation publiées : d'où la légèreté du relevé et l'interrupteur ;
- format interne à GameTora, qui peut changer sans préavis ;
- `event_skills_en`, présent sur certaines cartes seulement, est lu comme la liste du serveur Global et remplace
  `event_skills` s'il n'est pas vide : hypothèse non vérifiée. `source_field` garde le champ qui a servi ;
- les seuils (une carte sur dix, la moitié des couples) sont des choix de prudence, pas des mesures ;
- quatre cartes seulement ont été comparées à la fiche du jeu Global (24 décembre 2026, listes identiques) ;
- « peut donner », jamais « donne » : une chaîne d'événements peut ne pas aller au bout, et le skill reste à acheter ;
- le détail par événement (choix, tirage) est hors périmètre ;
- une liste vide veut dire « aucun dans ce relevé » : une carte absente de GameTora ne s'en distingue pas.

## Écart avec le relevé manuel des indices

Le relevé manuel du projet (part compatible Pace Chaser / Medium) donnait 5 sur 9 pour l'une des cartes relevées.
La règle mécanique en trouve 6 : l'un de ses skills a pour condition « Mile ou Medium » (deux branches), donc
compatible Medium. Les cinq autres cartes du relevé redonnent exactement les valeurs manuelles.
