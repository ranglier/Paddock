# Préparations de Champions Meeting et dossier d'une cible

## Changements depuis la première version

- `cm_brief` : plafonds par défaut réduits à `umas` 10, `supports` 20, `veterans` 6, `knowledge` 10 (maximums 30,
  60, 15, 30) et budget de taille de la réponse (60 000 octets) : au-delà, les rubriques les plus lourdes sont
  raccourcies, marquées `size_trimmed`, et `next_offset` reprend au premier élément retiré. `knowledge.objects` est
  borné à 30 objets (`objects_total`, `objects_truncated`). Dans `lineage`, plus de `title` (déjà compris dans `name`).
- `cm_brief` : `target.cm.found` vaut `true` pour un CM trouvé ; `sparks.unclassified` liste des identifiants de
  facteurs ; `distance_category_source` vaut `fournie` quand la catégorie est donnée.
- `run_compare` : à date de rattachement égale, ordre d'insertion (et non identifiant du vétéran).
- `name` d'une uma ou d'une carte : nom complet du référentiel, tenue comprise.
- `get` d'une préparation renvoie le bloc `team` : l'équipe déduite des rattachements (section « Bloc team »).
- Chaque run détaillée porte le bloc `deck_check` : contrôles du deck faits de constats, en entier par `get` de
  `run:<id>`, résumé dans `get` d'une préparation (section « Bloc deck_check »).
- `parents.borrowed` : prêteurs structurés (`lender_name`, `score`, `alternates`, `chosen_lender_id`), sans migration :
  la colonne `parents_json` les porte, une run déjà enregistrée se lit telle quelle (section « Prêteurs »).
- `get` de `run:<id>` : chaque skill des achats et de la règle de conservation porte son coût de base, sa condition
  brute et trois drapeaux (section « Faits des skills ») ; fait `keep_position` dans `deck_check`.
- Relevés de course : `get` d'une préparation porte `entries` (`total`, `opponents_total`, `more`) ; `get` accepte
  `entry:<id>` ; `get` de `run:<id>` (à côté de `item`) et `run_compare` portent `opponents`, les stats des fiches
  adverses relevées, ou `null`. Formats, outils `entry_*` et `opponent_stats` : `releves-course.md`.
- `unique_chain` : déclenchements de skills demandés par la condition de l'unique, face aux skills prévus (section
  « Bloc unique_chain »), dans `get` de `run:<id>`, `run_compare` et `cm_brief` (rubrique `unique_chains`).

Code : `backend/paddock/prep/` (modèle, kind `preparation`, outils d'écriture, `run_compare`) et
`backend/paddock/brief/` (outil `cm_brief`). Migration `008_prep.sql`. Cadrage : sections 2, 4.4 et 6.

Ce document est le contrat JSON des kinds et des outils, pour le connecteur et pour l'interface (pont HTTP
`/api/k/preparation`, `/api/t/<outil>`). Toutes les réponses sont des faits : aucun score calculé par Paddock,
aucun classement, aucune désignation de « meilleure » run. Le seul nombre d'évaluation renvoyé est le score
d'évaluation du jeu (`rank_score`) d'un vétéran, tel qu'il figure dans l'export.

## 1. Modèle

Une préparation appartient à un compte (le compte du jeton ou de la session, jamais un argument). C'est un arbre :

```
préparation
  candidate (une carte d'uma, un rôle, un style visé)
    run planifiée (kind "build" : la candidate ; kind "parent" : un vétéran sur mesure)
      vétérans obtenus rattachés (étiquette candidate / reserve / discarded, note)
```

- Chaque nœud (préparation, candidate, run, rattachement) porte une `revision` (entier, 1 à la création, +1 à chaque
  modification du nœud lui-même). Toute modification et toute suppression fournit `base_revision` ; si le nœud a changé
  entre-temps, l'outil refuse avec le message « Révision périmée … » (`toolkit.Conflict` : 409 par le pont HTTP, erreur
  d'outil pour le connecteur). Relire, puis réessayer. Un nœud d'un autre compte ou inexistant donne `toolkit.NotFound`
  (404 par le pont).
- Modifier un enfant ne change pas la révision du parent, mais met à jour `updated_at` de la préparation (date de
  modification affichée dans la liste).
- Supprimer une préparation supprime ses candidates, leurs runs et les rattachements (cascade). Les vétérans
  eux-mêmes ne sont jamais touchés.
- Les textes sont du texte brut : jamais interprétés comme HTML. Les caractères de contrôle autres que le saut de
  ligne et la tabulation sont refusés.
- Ordre des candidates et des runs : champ `position` (entier), puis identifiant. À l'ajout, `position` vaut le
  plus grand existant + 1. Pour réordonner, modifier `position`.

### Vocabulaire (valeurs internes en anglais)

| Champ | Valeurs |
|---|---|
| état d'une préparation `state` | `draft` (brouillon), `in_progress` (en cours), `done` (terminée) |
| `style` | `front`, `pace`, `late`, `end` (Front Runner, Pace Chaser, Late Surger, End Closer) |
| `surface` | `turf`, `dirt` |
| catégorie de distance | `sprint`, `mile`, `medium`, `long` (en entrée, `short` et `middle` sont convertis) |
| aptitude (lettre) | `S`, `A`, `B`, `C`, `D`, `E`, `F`, `G` |
| stat | `speed`, `stamina`, `power`, `guts`, `wiz` |
| kind d'une run | `build`, `parent` |
| source d'une carte du deck | `owned` (possédée), `borrowed` (empruntée) |
| étiquette d'un rattachement `label` | `candidate`, `reserve`, `discarded` (candidate, réserve, écarté) |
| statut des dates `date_status` | `estimated` (estimée), `confirmed` (confirmée) |
| `direction` (sens) | `right`, `left` |
| `season` | `spring`, `summer`, `fall`, `winter` |
| `weather` | `sunny`, `cloudy`, `rainy`, `snowy` |
| `ground_condition` | `firm`, `good`, `soft`, `heavy` |

Les réponses donnent aussi des libellés français (`state_label`, `label_text`).

Catégorie de distance déduite d'une distance en mètres : `sprint` jusqu'à 1400, `mile` de 1401 à 1800, `medium`
de 1801 à 2400, `long` au-delà. Statut : usage courant de la communauté, non vérifié dans master.mdb (aucune table
ne la donne pour une course). Une catégorie fournie explicitement l'emporte.

### Limites

| Élément | Limite |
|---|---|
| titre | 1 à 200 caractères |
| `role`, `label` d'une run, libellé d'une condition, libellé et catégorie d'achat | 200 caractères |
| `notes`, `reasons`, raison d'un achat | 10 000 caractères |
| note d'un rattachement, note d'un skill acheté, description d'un parent emprunté | 2 000 caractères |
| deck | 6 cartes au plus, sans doublon |
| prêteurs remplaçants d'une run (`alternates`) | 10 au plus, note de 500 caractères |
| règle de conservation | 20 conditions au plus, 50 skills par liste |
| achats | 20 catégories au plus, 50 skills par catégorie |
| cibles de stats | entiers de 0 à 3 000 |
| candidates d'une préparation | 8 au plus |
| runs d'une candidate | 6 au plus |
| vétérans rattachés à une run | 60 au plus (détacher les vétérans écartés) |

Lecture bornée (`get`) : une réponse du connecteur ne dépasse pas 80 000 octets. `get` d'une préparation ne donne
que les 5 premiers rattachements de chaque run (`veterans`), avec `veterans_total` et `veterans_more` (texte qui dit
comment lire la suite, `null` si tout est là). Au-delà de 55 000 octets de runs, les runs suivantes sont réduites
(`detail` : `false` ; identifiant, kind, label, uma, révision, `veterans_total`) et `trimmed` le signale (sinon
`null`). Une run entière (tous ses rattachements) : `get` avec l'identifiant `run:<id>` ; une candidate :
`candidate:<id>` ; réponse `{"node", "item", "freshness"}`, plus `opponents` pour une run. `limits` rappelle ces plafonds. `run_compare` pagine
les rattachements et donne leur `revision`.

## 2. Objets renvoyés

### Préparation (réponse de `get`)

```json
{
  "id": 12,
  "title": "CM de test, Pace Chaser",
  "state": "in_progress", "state_label": "en cours",
  "notes": "texte libre",
  "revision": 3,
  "created_at": "2026-12-11T10:00:00Z", "updated_at": "2026-12-11T12:30:00Z",
  "target": {
    "cm_id": 22,
    "cm": {"id": 22, "name": "Test Cup", "start_at": "2026-11-17T22:00:00Z", "end_at": "2026-11-27T21:59:59Z",
           "date_status": "confirmed", "date_source": "master.mdb", "found": true,
           "track_name": "Test Racecourse", "distance": 1600, "surface": "dirt", "turn_label": "left"},
    "description": {
      "racecourse": "Testville", "surface": "turf", "distance": 2400, "distance_category": "medium",
      "direction": "left", "season": "spring", "weather": "sunny", "ground_condition": "firm",
      "start_at": "2027-01-10", "end_at": "2027-01-20", "date_status": "estimated"
    }
  },
  "team": "<bloc team, voir plus bas>",
  "counts": {"candidates": 1, "runs": 2, "veterans": 3},
  "candidates": [ "<candidate>" ],
  "trimmed": null,
  "limits": {"candidates": 8, "runs_per_candidate": 6, "veterans_per_run": 60, "veterans_shown_per_run": 5},
  "freshness": {"reference": {"imported_at": "…", "sha256": "…", "source": "master.mdb"},
                "veterans": {"family": "veterans", "last_import_at": "…", "source": "umadump", "origin": "sync"}}
}
```

- `target.cm` est `null` si `cm_id` est `null`. Si `cm_id` est renseigné mais absent du référentiel (référentiel
  vide ou CM inconnu), `cm` vaut `{"id": 22, "found": false}`. Les dates d'un CM du référentiel viennent de
  master.mdb : `date_status` `confirmed`, `date_source` `master.mdb`.
- `target.description` : la cible libre ; toutes les clés sont présentes, `null` si non renseignées.

### Bloc `team` (équipe déduite)

En Champions Meeting, on aligne trois umas. `team` les lit dans l'arbre, sans aucune saisie ni table nouvelle
(`backend/paddock/prep/team.py`) :

```json
{
  "size": 3,
  "target": {"surface": "turf", "distance_category": "medium"},
  "members": [
    {
      "candidate": {"id": 40, "card_id": 900101, "name": "[Dawn Test] Alpha Runner", "title": "[Dawn Test]",
                    "role": "as", "style": "pace", "position": 1},
      "veteran": {
        "id": 5001, "card_id": 900101, "chara_id": 9001, "name": "[Dawn Test] Alpha Runner", "title": "[Dawn Test]",
        "rank_score": 12000, "provenance": "import",
        "run": {"id": 77, "label": "run principale", "position": 1},
        "stats": {"speed": 1100, "stamina": 800, "power": 900, "guts": 400, "wiz": 600},
        "aptitudes": {"turf": "A", "medium": "A", "pace": "A"},
        "status": "in_game", "capture": null, "created_at": "2026-02-01T20:00:00",
        "note": "la bonne", "attached_at": "…", "attachment_updated_at": "…",
        "keep_skills": [{"skill_id": 290001, "name": "Front Push", "present": true},
                        {"skill_id": 290004, "name": "Test Corner", "present": true,
                         "held_as": {"skill_id": 290005, "name": "Test Corner ◎"}},
                        {"skill_id": 290003, "name": "Mile Corner Test", "present": false}],
        "keep_skills_total": 3
      },
      "ambiguous": false, "others": [], "others_total": 0
    },
    {"candidate": {"id": 41, "…": "…"}, "veteran": null, "ambiguous": false, "others": [], "others_total": 0}
  ],
  "empty_slots": 1,
  "extra": [],
  "duplicates": [{"chara_id": 9001, "name": "Alpha Runner", "veteran_ids": [5001, 5003], "candidate_ids": [40, 42]}],
  "chara_unknown": [],
  "rule": "Déduit : par candidate (ordre des positions, trois au plus), …"
}
```

Règles :

- `members` : les trois premières candidates dans l'ordre des positions (puis identifiant) ; `extra` : les suivantes,
  même forme, mais leur vétérane est réduite (identité, score, provenance, run) et `others` y est vide (seul
  `others_total` est donné). `empty_slots` : places libres quand il y a moins de trois candidates.
- Vétérane retenue d'une candidate : un rattachement d'étiquette `candidate` sur l'une de ses runs `build`, lu dans
  toute la table (jamais limité aux 5 rattachements que `get` détaille par run). Les runs `parent` n'entrent pas
  dans l'équipe : elles produisent des parents d'une autre uma. Aucun : `veteran` vaut `null`.
- Plusieurs rattachements `candidate` (vétéranes différentes) : le plus récemment modifié (`updated_at`, puis le
  dernier inséré) est montré, `ambiguous` vaut `true` et `others` liste les autres (`veteran_id`, `run_id`,
  `updated_at` ; 10 au plus, `others_total`). Ce choix est une date, pas une préférence : pour trancher, passer les
  autres en `reserve` par `prep_attach_veteran`. Une même vétérane rattachée à deux runs n'est pas ambiguë.
- `aptitudes` : lettres de la surface et de la catégorie de distance de la cible (description libre d'abord, sinon
  course du CM du référentiel ; catégorie déduite de la distance comme dans la section 1) et du style de la
  candidate ; une clé inconnue est omise.
- `keep_skills` : skills nommés par les conditions `skills_all` et `skills_count` de la règle de conservation de la
  run d'origine, dans l'ordre de la règle, 20 au plus (`keep_skills_total`) ; `present` suit la règle des niveaux de
  `run_compare` (`held_as` quand un niveau supérieur le couvre). Les autres conditions restent dans `run_compare`.
- `duplicates` : personnages (`ref_uma_cards.chara_id` de la carte de la vétérane) présents plus d'une fois parmi
  les vétéranes retenues de `members`. Règle du jeu posée par le propriétaire du projet : une uma ne figure qu'une
  fois dans une équipe (statut : règle donnée par le propriétaire, non vérifiée dans master.mdb). `chara_unknown` :
  vétéranes dont la carte manque au référentiel, non contrôlées.
- Toute lecture filtre sur le compte (runs et rattachements) ; taille bornée (moins de 20 000 octets au pire cas de
  8 candidates, mesuré par les tests), hors du budget des runs de `get`.

Ce que `team` ne fait pas : il ne choisit pas les candidates, ne compare pas les vétéranes entre elles, ne juge pas
la composition (rôles, styles) et ne contrôle pas les doublons parmi les candidates sans vétérane.

### Candidate

```json
{
  "id": 40, "preparation_id": 12, "card_id": 900101,
  "uma": {"name": "Alpha Runner", "title": "[Dawn Test]"},
  "owned": true,
  "role": "as", "style": "pace", "position": 1,
  "revision": 1, "created_at": "…", "updated_at": "…",
  "runs": [ "<run>" ]
}
```

`uma` est `null` si la carte est absente du référentiel ; `owned` dit si la carte figure dans le roster du compte.

### Run planifiée

```json
{
  "id": 77, "candidate_id": 40, "preparation_id": 12,
  "kind": "build", "label": "run principale",
  "card_id": 900101, "uma": {"name": "Alpha Runner", "title": "[Dawn Test]"},
  "scenario_id": 1, "scenario": {"name": "Test Scenario"},
  "deck": [
    {"support_card_id": 30901, "source": "owned", "name": "Beta Comet", "title": "[Test Card]",
     "type_label": "Speed", "owned": {"level": 50, "limit_break_count": 4}},
    {"support_card_id": 30902, "source": "borrowed", "name": "Gamma Star", "title": "[Other Card]",
     "type_label": "Stamina", "owned": null}
  ],
  "stat_targets": {"speed": 1200, "stamina": 800, "power": 1000, "guts": 400, "wiz": 600},
  "keep_rule": [
    {"type": "aptitude_min", "aptitude": "medium", "min": "S", "label": "Medium S"},
    {"type": "stat_min", "stat": "speed", "min": 1150, "label": ""},
    {"type": "skills_all", "skill_ids": [290001], "skills": [{"skill_id": 290001, "name": "Front Push"}],
     "label": "skill clé"},
    {"type": "skills_count", "skill_ids": [290002, 290003], "min": 1,
     "skills": [{"skill_id": 290002, "name": "Pressure Wave"}, {"skill_id": 290003, "name": "Mile Corner Test"}],
     "label": "un débuff au moins"},
    {"type": "factor_min", "factor_group_id": 1, "min_stars": 3, "factor_name": "Speed",
     "label": "étincelle Speed 3 étoiles"}
  ],
  "purchases": [
    {"category": "accel", "label": "Accélération", "rank": 1, "reason": "pourquoi cet ordre",
     "skills": [{"skill_id": 290001, "name": "Front Push", "note": "si l'indice tombe"}]}
  ],
  "parents": {
    "owned": {"veteran_id": 5001, "veteran": "<résumé de vétéran>"},
    "borrowed": {"lender_id": "123456789012", "lender_name": "Dresseur factice", "card_id": 900201, "score": 18000,
                 "uma": {"name": "[Iron Test] Beta Comet", "title": "[Iron Test]"}, "lender": null,
                 "description": "3 étoiles Stamina, 3 étoiles Medium",
                 "alternates": [{"lender_id": "123456789013", "lender_name": "Autre factice", "card_id": 900101,
                                 "score": 17000, "affinity": 151, "note": "si le premier est plein",
                                 "uma": {"…": "…"}, "lender": null}],
                 "chosen_lender_id": "123456789013"},
    "affinity": {"available": true, "exact": true, "value": 172, "min": 172, "max": 172,
                 "rank_certain": 3, "symbol_certain": "double cercle", "rank_possible_max": 3,
                 "symbol_possible_max": "double cercle", "status": "verified_in_game",
                 "borrowed_source": {"source": "roster", "date": "…", "card_id": 100201, "…": "…"},
                 "missing": [], "warnings": []}
  },
  "reasons": "raisons rédigées",
  "position": 1, "revision": 4, "created_at": "…", "updated_at": "…", "detail": true,
  "veterans": [ "<rattachement>" ], "veterans_total": 1, "veterans_more": null
}
```

- `card_id` : pour une run `build`, toujours la carte de la candidate (le champ n'est pas modifiable) ; pour une run
  `parent`, la carte de l'uma entraînée comme parent (obligatoire).
- `deck` : dans l'ordre saisi. `owned` : niveau et limit breaks de la carte dans le roster, `null` si non possédée.
- `stat_targets` : seules les stats renseignées.
- `purchases` : triés par `rank`, puis dans l'ordre saisi.
- `parents.owned` et `parents.borrowed` : `null` si non renseignés. `veteran` vaut `null` si le vétéran n'est plus
  dans la base. Contenu de `parents.borrowed` : section « Prêteurs » ci-dessous.
- `parents.affinity` : affinité du trio (uma de la run, parent possédé, parent du prêteur utilisé), calculée sans
  appel réseau (lignée du roster ou relevé uma.moe déjà gardé, `docs/fr/calculs.md`) ; `null` sans aucun parent ;
  `{"available": false, "missing": [...]}` si un élément manque (phrases pour le joueur ; `detail` : message
  technique quand un parent n'est pas utilisable). `lender` (`lender_id`, `name`, `role` `main` ou `alternate`,
  `label`) dit de quel prêteur il s'agit : `chosen_lender_id`, sinon le principal. Si des victoires manquent :
  `exact: false`, `value: null`, fourchette `min` / `max`, palier sûr `rank_certain` et palier
  possible `rank_possible_max`.
- `deck_check` : contrôles du deck (section suivante) ; résumé dans `get` d'une préparation, absent d'une run réduite
  (`detail: false`).
- Noms (`name`, `title`, `type_label`, `factor_name`, `scenario`) : traduits par le référentiel s'il est chargé,
  sinon `null`. `name` est le nom complet du référentiel (pour une carte, il comprend la tenue, comme
  `[Dawn Test] Alpha Runner`), `title` la tenue seule.

### Faits des skills

Dans `get` de `run:<id>` (et la réponse de `prep_add` ou `prep_update` sur une run), chaque skill de `purchases` et des
conditions `skills_all` et `skills_count` de `keep_rule` porte en plus :

```json
{"skill_id": 290001, "name": "Front Push", "note": "", "need_skill_point": 180,
 "conditions": [{"precondition": null, "condition": "running_style==2&order_rate<=50"}],
 "flags": {"depends_on_position": ["order_rate"], "position_in_all_cases": true, "depends_on_other_runner": [],
           "other_runner_in_all_cases": false, "random_point": []}}
```

- `need_skill_point` : coût de base du référentiel, hors indices ; `null` si inconnu.
- `conditions` : condition brute de chaque bloc. `flags` : variables de la condition rangées par leur seul nom
  (`condition_profile`, listes dans `referentiel.md`) ; une liste vide veut dire « aucune ». Ni l'un ni l'autre ne dit
  qu'un skill est fiable ou non. `*_in_all_cases` : faux si une branche `@` ou un bloc s'en
  passe. Les deux valent `null` pour un skill absent du référentiel ou sans condition active (skill retiré).
- Taille : 15 000 caractères de conditions au plus par run (règle d'abord, puis achats), moins quand le reste de la
  run est lourd (77 000 caractères visés en tout) ; au-delà, `conditions` et
  `flags` valent `null` et `skills_trimmed` (sinon `null`) dit où les lire.
- `get` d'une préparation ou de `candidate:<id>` ne les reprend pas (budget de la réponse), comme le détail de
  `deck_check`.

### Bloc `event_hints` (indices possibles par événement)

Dans `get` de `run:<id>` seulement : skills de la règle de conservation et des achats qu'un événement d'une carte du
deck peut donner en indice. `skills` ne liste que ceux qui ont au moins une carte ; `null` avec `state` `not_fetched` si
le relevé n'a jamais abouti. Source, limites et formulation : `referentiel.md`, « Skills d'événements ».

```json
{"state": "fetched", "state_label": "relevé", "source": "GameTora", "status": "guide", "read_at": "…",
 "checked_at": "…", "skills": [{"skill_id": 290007, "cards": [30901, 30902]}], "skills_total": 1, "trimmed": null}
```

Liste bornée à 6 000 caractères, moins si la run est lourde : `skills_total` donne le compte entier, `trimmed` dit la
coupe (`null` sinon). Si la run dépasse 77 000 caractères, `deck_check` ne reprend pas non plus les événements
(`event_cards` vaut `null`, « événements de carte non repris »).

### Bloc `unique_chain` (chaîne de l'unique)

Certains uniques ne partent qu'après un nombre de skills déclenchés (par exemple `activate_count_heal>=3`). Le bloc
rapproche ce nombre des skills prévus par la run (`backend/paddock/prep/unique_chain.py`), sans appréciation :

```json
{"unique": "Fake Miracle", "counter": "activate_count_heal", "needs": 3, "planned": 1, "planned_max": 3, "spare": -2,
 "counted_skills": [{"skill_id": 291010, "name": "Calm Front Half", "position_dependent": true, "choice": true},
                    {"skill_id": 291020, "name": "Random Breather", "position_dependent": false, "choice": true},
                    {"skill_id": 291030, "name": "Corner Breather", "position_dependent": false, "choice": true}],
 "position_dependent": ["Calm Front Half"], "counts": {"position": 1}, "wit_only_chance": null, "wit_used": 1100,
 "ignores": "position", "conditions": ["activate_count_heal>=3&distance_rate>=50"],
 "status": {"counts": "données du jeu", "wit_only_chance": "heuristique"}, "rule": "planned : …"}
```

(Règle de conservation de l'exemple : au moins 1 parmi ces trois skills, sans achat.)

- `null` si la condition de l'unique ne porte aucun compteur `activate_count_*`, si l'unique est inconnu, ou pour une
  run `parent` (elle ne court pas en CM).
- `counter`, `needs` : compteur et minimum lus dans la condition (`counter_requirements`, `referentiel.md`) ; les
  récupérations d'abord quand plusieurs compteurs sont exigés, les autres dans `other_counters` (`counter`, `needs`).
- Selon les cas de la condition (branches « @ » ou blocs) : `needs_by_case` (`[3, 1]`) quand les minimums diffèrent,
  `needs` vaut alors `null` ; `in_all_cases: false` quand un des cas n'en donne pas. Dans ces deux situations, `spare`
  et `wit_only_chance` valent `null`.
- `planned` : récupérations prévues d'office : skills obligatoires de `keep_rule` (`skills_all`, ou `skills_count` dont
  `min` est la liste entière), `purchases`, et ce qu'une liste « au moins n » impose au minimum une fois ses autres
  skills pris (deux listes qui partagent une récupération ne s'ajoutent pas). `planned_max` : listes prises en entier.
  `spare` = `planned` - `needs`.
- Récupération : `ability_type` 9, valeur positive (une baisse d'endurance n'en est pas une). Quand deux niveaux d'un
  même skill sont prévus, un seul compte (même règle que `run_compare`).
- Seul `activate_count_heal` est rapproché de skills prévus. Pour un autre compteur (`activate_count_middle`…), les
  skills qu'il compte ne sont pas établis : `planned`, `planned_max` et `spare` valent `null`, `unverified` le dit.
- `counted_skills` : 12 au plus. `choice: true` : ne vient que d'une liste au choix. `position_dependent` : d'après les
  seuls blocs de condition qui portent la récupération, `null` si la condition est inconnue ;
  `position_in_all_cases: false` si un des cas s'en passe ; `unverified: true` si le compte par le jeu n'est pas établi.
- `counts` : calculé sur la liste entière (`planned_max`), clés nulles omises : `position` (dépend de la position),
  `position_some_cases` (dans un des cas), `position_unknown` (condition inconnue), `unverified`.
- `wit_only_chance` : chance que `needs` skills donnés partent tous au seul test de Wit, d'après la formule de
  `calculs.md` et la cible de Wit de la run (`wit_used`). Avec des skills en plus, la chance d'en voir partir au moins
  `needs` est plus haute : ce n'est pas ce nombre. `null` sans cible, ou si `spare` est `null` ou négatif. `ignores` :
  la position n'est pas modélisée, ni aucune autre condition.
- `status` : les comptes viennent des données du jeu, la chance est une heuristique.
- `unverified` (effet mixte ou autre cible, skill absent du référentiel) et `unparsed` (termes non lus, bruts) :
  présents seulement s'il y a lieu.
- `get` d'une préparation ne le reprend pas ; `cm_brief` l'allège de `conditions`, `status` et `rule` (environ 500 à 550
  caractères pour trois skills comptés).

### Prêteurs (`parents.borrowed`)

| Champ | Sens |
|---|---|
| `lender_id` | identifiant du prêteur principal, à saisir dans le jeu (chiffres, de 1 à 2^63 - 1) |
| `lender_name` | nom du dresseur, tel qu'affiché dans le jeu (200 caractères) |
| `card_id` | uma du parent emprunté (carte), utile aussi quand le prêteur en a prêté plusieurs |
| `score` | score du parent dans le jeu (entier) : c'est par lui qu'on le retrouve |
| `description` | texte libre (étincelles, remarques) |
| `alternates` | remplaçants, dans l'ordre d'essai (champs : `lender_id`, `card_id`, `score`, `affinity`, `note`…) |
| `chosen_lender_id` | prêteur réellement utilisé : le principal ou l'un des remplaçants, refusé sinon |

- Tout est facultatif, sauf `lender_id` d'un remplaçant. Un champ absent ou `null` n'est pas stocké et n'apparaît pas
  en lecture : une run enregistrée avant ces champs garde sa forme (`lender_id`, `description`).
- Un identifiant est gardé sans zéros de tête. `card_id` doit exister dans le référentiel ; une carte déjà enregistrée
  dans la run peut être renvoyée telle quelle.
- Un prêteur ne figure qu'une fois (principal et remplaçants confondus).
- En lecture seulement, sur le principal et chaque remplaçant : `uma` (nom de la carte, `null` si inconnue) et `lender`
  (nom du prêteur `name` et score de son parent partagé `parent_rank`, avec `source`, `status` `guide` et `date`,
  tirés du relevé gardé de uma.moe, `docs/fr/veille.md`, sans appel réseau ; `null` sans relevé, ou si le prêteur
  partage aujourd'hui une autre carte que `card_id`). Ces deux blocs sont tolérés au retour et jamais stockés.
- Remplaçant : `lender_id`, `lender_name`, `card_id`, `score`, `affinity` (entier de 0 à 999), `note`. `affinity` est
  une valeur saisie (résultat de `calc affinity` ou de `parent_search`), pas un calcul
  de la lecture. `parents.affinity` et le fait `borrowed_parent` du contrôle de deck portent sur le prêteur utilisé
  (`chosen_lender_id`, sinon le principal) et le nomment ; sa lignée inconnue, ils le disent, sans reprendre le
  principal.
- Ces identifiants ne sont visibles que du compte qui les a saisis. Celui du compte de jeu du joueur n'est jamais
  enregistré.

### Bloc `deck_check` (contrôles du deck d'une run)

Origine : un deck choisi sur les seuls indices de skills écarte toujours les cartes Pal et Group (aucune n'a
d'indice) et ne voit ni le niveau des cartes ni l'éveil de l'uma. Le bloc rassemble ces faits, déduits sans saisie
nouvelle du deck saisi, du référentiel et du roster du compte (`backend/paddock/prep/deck_check.py`). Il dit
« aucune carte Pal ou Group de ce scénario dans le deck », jamais « ajoutez-la ».

```json
{
  "uma": {"card_id": 900101, "chara_id": 9001, "talent_level": 2},
  "scenario_id": 1, "target_category": "medium", "notices": 3, "keep_skills_total": 2, "summary": false,
  "facts": [
    {"code": "deck_size", "level": "notice", "text": "5 cartes sur 6, dont 0 empruntée",
     "source": "deck saisi dans la run (6 emplacements dans le jeu)", "count": 5, "expected": 6, "borrowed": 0},
    {"code": "scenario_card", "level": "notice", "state": "absent", "scenario_id": 1,
     "text": "Aucune carte Pal ou Group du scénario Test Scenario dans le deck ; reliée(s) : [Guide] Test Pal (…)",
     "source": "référentiel : lien scénario-carte déduit de master.mdb (…)",
     "cards": [{"support_card_id": 10901, "name": "[Guide] Test Pal", "type_label": "Pal", "in_deck": false,
                "owned": {"level": 30, "max_level": 35, "limit_break_count": 2}}]},
    {"code": "scenario_restricted", "level": "notice", "cards": [30902], "text": "…", "source": "…"},
    {"code": "own_character", "level": "info", "cards": [], "checked": true, "text": "…", "source": "…"},
    {"code": "same_character", "level": "info", "groups": [], "unknown": [], "text": "…", "source": "…"},
    {"code": "card", "level": "notice", "support_card_id": 30904, "name": "[Test] Beta Comet",
     "source_kind": "owned", "card_level": 1, "max_level": 50, "gap": 49, "limit_break_count": 4,
     "unique_effect": {"unlock_level": 25, "unlocked": false},
     "text": "[Test] Beta Comet : niveau 1 sur 50 (LB4), 49 niveaux sous le maximum ; effet unique verrouillé "
             "jusqu'au niveau 25", "source": "roster du compte (…) ; master.mdb, support_card_unique_effect"},
    {"code": "types", "level": "info", "counts": {"Speed": 3, "Wit": 2}, "text": "Types : Speed 3, Wit 2",
     "source": "…"},
    {"code": "keep_skill", "level": "notice", "skill_id": 290002, "name": "Pressure Wave",
     "hint_cards": [30901], "event_cards": [], "own_skill": {"need_rank": 3, "available": false}, "text": "…",
     "source": "…"},
    {"code": "locked_skills", "level": "notice", "talent_level": 2, "total": 1,
     "skills": [{"skill_id": 290002, "name": "Pressure Wave", "need_rank": 3}], "text": "…", "source": "…"},
    {"code": "borrowed_parent", "level": "info", "state": "match", "target_category": "medium",
     "pink": [{"factor_id": 3301, "name": "Medium", "stars": 1, "distance": "medium"}],
     "observed_at": "2026-02-01T20:00:00", "text": "…", "source": "…"}
  ],
  "rule": "Faits déduits du deck saisi, du référentiel et du roster du compte, … le joueur décide."
}
```

Chaque fait porte `code`, `level`, `text` (phrase française prête à afficher), `source` et ses données. `level` vaut
`info`, ou `notice` quand le fait s'écarte de l'attendu ; ce n'est jamais un jugement de qualité. `notices` : nombre
de faits `notice`. Ordre : taille du deck, carte du scénario, carte interdite, personnages, une ligne par carte (ordre
du deck), types, skills de la règle de conservation, ceux qui dépendent de la position, skills propres
verrouillés, parent emprunté.

Les faits, avec leur cas `notice` et leur source :

- `deck_size` : nombre de cartes (`count`, `expected` 6) et de cartes empruntées (`borrowed`, dit sans jugement).
  `notice` si `count` diffère de 6. Source : deck saisi.
- `scenario_card` : `state` vaut `present` (laquelle), `absent` (cartes reliées, possédées ou non, avec leur
  niveau), `no_scenario`, `none_linked` (aucune carte reliée, comme TS Climax) ou `unknown` (lien absent du
  référentiel) ; 6 cartes listées au plus. `notice` pour `absent` et `no_scenario`. Source : `ref_scenario_cards`
  (règle dans `referentiel.md`, statut : relevé sur les données) ; niveaux : roster.
- `scenario_restricted` : cartes du deck interdites dans ce scénario, toujours `notice` ; absent s'il n'y en a pas.
  Source : `single_mode_restrict_support`.
- `own_character` : cartes du même personnage que l'uma entraînée (`checked` faux si son personnage est inconnu).
  `notice` dès une carte. Source : Reference Document, « Support Card Restrictions » (statut : document) ;
  personnages : master.mdb.
- `same_character` : personnages présents sur plusieurs cartes (`groups`), cartes au personnage inconnu (`unknown`).
  `notice` dès un groupe. Source : même section (une carte d'un personnage déjà présent est refusée par le jeu).
- `card` : une par carte, dans l'ordre du deck : `card_level`, `max_level` (plafond du limit break, export du jeu),
  `gap`, `limit_break_count`, `unique_effect` (`unlock_level`, `unlocked`). Carte empruntée (`source_kind`
  `borrowed`) : niveau non connu, `info`. `notice` si la carte est sous son maximum, si son effet unique est
  verrouillé, ou si une carte déclarée possédée manque au roster. Source : roster ; `support_card_unique_effect.lv`.
- `types` : `counts` par `type_label` (Speed, Stamina, Power, Guts, Wit, Pal, Group ; `inconnu` hors référentiel),
  toujours `info`.
- `keep_skill` : un par skill des conditions `skills_all` et `skills_count` de la règle de conservation (20 au plus ;
  `keep_skills_total`) : cartes du deck qui le donnent en indice (`hint_cards`, identifiant exact du skill) et skill
  propre de l'uma (`own_skill` : `need_rank`, `available`, `null` si l'éveil est inconnu ; `own_skill` `null` si ce
  n'est pas un skill propre). `event_cards` : cartes du deck dont un événement peut donner le skill en indice, trois
  nommées au plus dans le texte (« indice possible par événement sur 1 carte ») ; `null` et « événements de carte non
  renseignés » si GameTora n'a jamais été relevé ; source : GameTora, statut guide, avec la date. `notice` si c'est un
  skill propre verrouillé par l'éveil actuel. Source : `single_mode_hint_gain`, `available_skill_set.need_rank`, éveil
  du roster.
- `keep_position` : skills de la règle de conservation dont la condition porte sur la position (`skills` : `terms`, les
  termes concernés, par exemple `order_rate<=50`, et `in_all_cases`), toujours `info` ; absent s'il n'y en a pas.
  Source : `skill_data`, noms de variables de la condition (statut : lecture des données).
- `locked_skills` : skills propres dont le rang requis dépasse l'éveil du compte (`talent_level` ; 10 listés au plus,
  `total`) ; éveil inconnu si l'uma n'est pas dans le roster. `notice` dès un skill. Règle : disponible si
  `need_rank` est au plus l'éveil, 0 d'emblée (statut : lecture des données).
- `borrowed_parent` : étincelles roses propres du parent emprunté (`pink`, avec leur `distance`) et catégorie de la
  cible ; `state` vaut `match`, `other`, `unknown` (parent absent de la lignée des vétérans du compte) ou
  `unknown_target` ; absent sans parent emprunté. `notice` pour `other`. Source : lignée du vétéran du compte le plus
  récent entraîné avec ce parent (filtre `card_id` s'il est donné) ; groupes de facteur 31 à 34 = Sprint, Mile,
  Medium, Long (relevé sur les données).

Règles :

- Toute lecture filtre sur le compte du contexte (roster, éveil, lignée) ; l'identifiant du prêteur n'est pas répété
  dans le bloc.
- Catégorie de la cible : comme le bloc `team` (description libre, sinon course du CM ; déduite de la distance).
- Bloc entier dans `get` de `run:<id>` (`summary` faux) : moins de 20 000 caractères au pire cas mesuré par les tests
  (6 cartes, 20 skills) ; 5 à 6 Ko pour un deck réel.
- Dans `get` d'une préparation, chaque run détaillée porte un résumé, pour tenir le budget de la réponse :
  `{"summary": true, "notices": 3, "notice_codes": {"scenario_card": 1, "card": 2}, "facts_total": 12,
  "more": "contrôles du deck en entier : get (kind preparation, id run:77)"}`. Mesure sur les vrais fichiers
  (`tests/test_sizes_real.py`, trois candidates chargées) : 48 300 octets, contre 64 200 avec les blocs entiers.
- Sans référentiel, les faits qui en dépendent valent « inconnu » ; rien n'échoue.

Ce que `deck_check` ne fait pas : il ne note pas le deck, ne propose aucune carte, ne compare pas deux decks, ne
calcule ni gain d'entraînement ni Race Bonus, ne lit pas les effets des cartes au palier atteint (voir le kind
`support_card`), ne contrôle pas les doublons de carte (refusés à la saisie) ni l'appartenance de l'uma à un groupe
d'une carte de groupe (non documenté). Le relevé uma.moe d'un prêteur ne porte pas d'étincelles : un parent connu par
lui seul reste « inconnu ».

### Résumé de vétéran

```json
{
  "id": 5001, "card_id": 900101, "name": "Alpha Runner", "title": "[Dawn Test]",
  "rank_score": 12000, "rank": 16, "scenario_id": 1,
  "stats": {"speed": 1100, "stamina": 800, "power": 900, "guts": 400, "wiz": 600},
  "aptitudes": {"turf": "A", "dirt": "G", "sprint": "G", "mile": "C", "medium": "A", "long": "D",
                "front": "F", "pace": "C", "late": "A", "end": "E"},
  "created_at": "2026-02-01T20:00:00", "status": "in_game"
}
```

`status` : `in_game` ou `left` (sorti du jeu ; le vétéran reste lisible). `created_at` : date de la run (heure de
l'export, sans fuseau, voir `docs/fr/roster.md`).

`provenance` : `import` (export du PC) ou `capture` (vétérane provisoire saisie par Claude depuis une capture
d'écran, `docs/fr/roster.md`, « Vétéranes saisies par capture »). Pour une saisie, `id` est négatif, `capture` porte
`captured_at` (date de la capture, reprise aussi dans `created_at`), `state`, `checked_at`, `revision` et `label`
(« saisie depuis une capture du … ») ; `rank` vaut `null` et `scenario_id` aussi s'il n'a pas été saisi. Pour un
vétéran importé, `capture` vaut `null`. Ne pas confondre avec `status` : une saisie est toujours `in_game`.

Une saisie se rattache à une run (`prep_attach_veteran`), sert de parent possédé (`parents.owned`) et se compare
(`run_compare`) comme un vétéran. Au prochain import qui la retrouve (ou par `capture_confirm`), la vétérane
importée reprend ses rattachements (étiquette, note, ordre de rattachement ; révision du rattachement + 1) et le
parent possédé des runs (révision de la run + 1). Si la vraie était déjà rattachée à la même run, son rattachement
est gardé et celui de la saisie retiré ; le résumé de l'import le signale (`kept_existing`).

### Rattachement d'un vétéran à une run

```json
{
  "run_id": 77, "veteran_id": 5003, "label": "reserve", "label_text": "réserve", "note": "texte",
  "revision": 1, "created_at": "…", "updated_at": "…",
  "veteran": "<résumé de vétéran>"
}
```

## 3. Kind `preparation` (portée account)

- `list(filters, offset, limit)` → `{"items": [...], "total": n, "offset": 0, "limit": 25}` ; tri par date de
  modification décroissante, puis identifiant. Filtre : `state` (`draft`, `in_progress`, `done`). Tris (`sort`,
  `direction`, voir `architecture.md`) : `updated_at` (décroissant), `title` (casse ignorée), `cm_date` (date de
  début de la cible libre, sinon du CM du référentiel ; décroissant ; sans date en dernier).

  ```json
  {"id": 12, "title": "CM de test, Pace Chaser", "state": "in_progress", "state_label": "en cours",
   "target": {"cm_id": 22, "cm_name": "Test Cup", "racecourse": null, "surface": "turf", "distance": 2400,
              "start_at": "2026-11-17T22:00:00Z", "end_at": "2026-11-27T21:59:59Z", "date_status": "confirmed"},
   "candidates": 1, "runs": 2, "revision": 3, "created_at": "…", "updated_at": "…"}
  ```

  Dans le résumé, `surface`, `distance`, dates et `date_status` viennent de la description libre si elle les
  donne, sinon du CM du référentiel.
- `get(id)` → la préparation complète (section 2). Une préparation d'un autre compte est « introuvable ».
- `search(query, limit)` → `[{"kind": "preparation", "id", "label": titre, "snippet": état et cible}]`, sur le
  titre et les notes.

## 4. Outils d'écriture (write = true)

Toutes les réponses d'écriture contiennent `preparation_id` et `preparation_updated_at`. Erreurs : `ToolError`
(HTTP 400 par le pont) avec un message en français.

### `prep_create`

```json
{"title": "CM de test", "cm_id": 22, "target": {"surface": "turf", "distance": 2400, "date_status": "estimated"},
 "state": "draft", "notes": ""}
```

`title` obligatoire ; le reste facultatif (`state` vaut `draft` par défaut). `cm_id` : refusé s'il est inconnu alors
que le référentiel est chargé. Réponse : `{"preparation": <préparation complète>, "preparation_id",
"preparation_updated_at"}`.

### `prep_update`

```json
{"node": "preparation", "id": 12, "base_revision": 3, "changes": {"state": "in_progress"}}
```

`node` : `preparation`, `candidate` ou `run`. `changes` : champs partiels, seuls les champs fournis changent.

- `preparation` : `title`, `cm_id` (`null` pour retirer), `target` (fusion : chaque clé fournie remplace, `null`
  efface la clé), `state`, `notes` ;
- `candidate` : `card_id`, `role`, `style` (`null` pour retirer), `position` ;
- `run` : `kind`, `label`, `card_id` (run `parent` seulement), `scenario_id`, `deck`, `stat_targets`, `keep_rule`,
  `purchases`, `parents`, `reasons`, `position`. `deck`, `stat_targets`, `keep_rule`, `purchases` et `parents` sont
  remplacés en entier.

Passer une run de `parent` à `build` remet `card_id` sur la carte de la candidate ; passer de `build` à `parent`
exige `card_id` dans le même appel.

Réponse : `{"node": "candidate", "item": <nœud complet, enfants compris>, "preparation_id",
"preparation_updated_at"}`.

### `prep_add`

```json
{"node": "candidate", "parent_id": 12, "fields": {"card_id": 900101, "role": "as", "style": "pace"}}
{"node": "run", "parent_id": 40, "fields": {"kind": "parent", "card_id": 900201, "label": "parent Stamina",
                                            "scenario_id": 1, "deck": [{"support_card_id": 30901, "source": "owned"}]}}
```

`parent_id` : la préparation pour une candidate, la candidate pour une run. `fields` : mêmes champs que
`prep_update` ; obligatoires : `card_id` (candidate), `kind` (run), et `card_id` pour une run `parent`. Réponse :
`{"node", "item", "preparation_id", "preparation_updated_at"}`.

### `prep_remove`

```json
{"node": "run", "id": 77, "base_revision": 4}
```

Supprime le nœud et ses descendants. Réponse : `{"removed": {"node": "run", "id": 77}, "preparation_id",
"preparation_updated_at"}` (`preparation_updated_at` `null` si la préparation elle-même est supprimée).

### `prep_attach_veteran`

```json
{"run_id": 77, "veteran_id": 5003, "label": "reserve", "note": "Medium S mais Speed courte"}
```

Rattache un vétéran du compte à une run (`label` : `candidate` par défaut). Si le vétéran est déjà rattaché à
cette run, l'appel modifie l'étiquette et la note et exige `base_revision` (révision du rattachement). Un même
vétéran peut être rattaché à plusieurs runs. Réponse : `{"item": <rattachement>, "preparation_id",
"preparation_updated_at"}`.

### `prep_detach_veteran`

```json
{"run_id": 77, "veteran_id": 5003, "base_revision": 2}
```

`base_revision` facultatif (contrôlé s'il est fourni). Réponse : `{"removed": {"run_id": 77, "veteran_id": 5003},
"preparation_id", "preparation_updated_at"}`.

### Validation

- Un identifiant de carte d'uma, de carte support, de skill, de scénario, de facteur ou de CM inconnu est refusé
  quand le référentiel est chargé (au moins un import) ; sans référentiel, il est accepté tel quel.
- Un vétéran (rattachement, parent possédé) doit appartenir au compte, toujours.
- Une carte du deck en source `owned` doit figurer dans le roster du compte (sinon : la déclarer `borrowed`).
- Prêteurs : identifiants en chiffres seulement (de 1 à 2^63 - 1), `chosen_lender_id` parmi le principal et
  les remplaçants. Visibles du seul compte qui les a saisis.

### Règle de conservation

Liste de conditions, chacune vérifiable mécaniquement sur un vétéran, avec un `label` libre (facultatif) :

- `aptitude_min` : `aptitude` (surface, catégorie de distance ou style), `min` (lettre) ; remplie si la lettre du
  vétéran est au moins `min` ;
- `stat_min` : `stat`, `min` (entier) ; remplie si la stat est au moins `min` ;
- `skills_all` : `skill_ids` (1 à 50) ; remplie si le vétéran a tous ces skills ;
- `skills_count` : `skill_ids` (1 à 50), `min` (1 à la taille de la liste) ; remplie s'il en a au moins `min` ;
- `factor_min` : `factor_group_id` (groupe de facteur du référentiel), `min_stars` (1 à 3) ; remplie si le vétéran
  porte en propre (hors ancêtres) un facteur de ce groupe d'au moins `min_stars` étoiles.

Les skills sont comparés par identifiant exact : une version dorée, une version héritée d'un unique ou un skill
blanc ont des identifiants différents.

Vétérane saisie par capture : ses étincelles ne sont pas connues, une condition `factor_min` y vaut toujours
`unknown` (jamais `not_met`) ; les autres conditions s'évaluent sur la saisie, y compris la couverture d'un skill
par un niveau supérieur. `rule_satisfied` vaut donc `null` si tout le reste est rempli.

## 5. `run_compare` (write = false)

Entrée : `{"run_id": 77, "offset": 0, "limit": 25}` (limite 50 au plus).

```json
{
  "run": {"id": 77, "kind": "build", "label": "run principale", "card_id": 900101,
          "uma": {"name": "…", "title": "…"}, "candidate_id": 40, "preparation_id": 12},
  "stat_targets": {"speed": 1200, "stamina": 800},
  "opponents": "<bloc « face au peloton », releves-course.md, ou null>",
  "keep_rule": ["<conditions, comme dans la run>"],
  "expected_skills": [{"skill_id": 290001, "name": "Front Push", "from": ["purchases", "keep_rule"]}],
  "veterans": {
    "items": [
      {
        "veteran_id": 5003, "label": "reserve", "label_text": "réserve", "note": "", "attached_at": "…",
        "found": true,
        "veteran": "<résumé de vétéran>",
        "stats": {"speed": {"value": 1100, "target": 1200, "gap": -100},
                  "stamina": {"value": 800, "target": 800, "gap": 0},
                  "power": {"value": 900, "target": null, "gap": null}, "guts": {"…": "…"}, "wiz": {"…": "…"}},
        "rule": [
          {"index": 0, "type": "aptitude_min", "label": "Medium S", "result": "not_met",
           "expected": "S", "observed": "A"},
          {"index": 2, "type": "skills_all", "label": "skill clé", "result": "met",
           "expected": [290001], "observed": {"present": [290001], "absent": []}},
          {"index": 3, "type": "skills_count", "label": "", "result": "met",
           "expected": {"min": 1, "skill_ids": [290002, 290003]}, "observed": {"count": 1, "present": [290002]}},
          {"index": 4, "type": "factor_min", "label": "", "result": "unknown",
           "expected": {"factor_group_id": 1, "min_stars": 3}, "observed": null}
        ],
        "rule_satisfied": false,
        "skills": {"present": [{"skill_id": 290001, "name": "Front Push"}],
                   "absent": [{"skill_id": 290003, "name": "Mile Corner Test"}]}
      }
    ],
    "total": 1, "offset": 0, "limit": 25
  },
  "freshness": {"reference": {"…": "…"}, "veterans": {"…": "…"}}
}
```

- `gap` = valeur - cible (négatif : en dessous de la cible).
- `result` : `met`, `not_met`, ou `unknown` quand la donnée manque (facteur hors référentiel, vétéran disparu).
- `rule_satisfied` : `true` si toutes les conditions sont `met`, `false` si l'une est `not_met`, sinon `null`. C'est
  l'application de la règle saisie, pas une note ; règle vide : `null`.
- `expected_skills` : skills des achats et des conditions `skills_all` et `skills_count`, dans l'ordre d'apparition.
- `unique_chain` : le bloc de la run (section 2, « Bloc unique_chain »), `null` si l'unique ne demande rien ; il porte
  sur les skills prévus, pas sur ceux des vétérans rattachés.
- Ordre des vétérans : date de rattachement, puis ordre d'insertion. Aucun tri par valeur.
- Niveaux d'un skill : un skill attendu compte comme présent quand le vétéran en tient un niveau strictement
  supérieur (simple et double, blanc et doré). Les niveaux d'un skill partagent un `group_id` dans `master.mdb` et
  `grade_value` croît avec le niveau (statut : relevé sur les données du jeu) ; la version à malus (`grade_value`
  négatif) ne couvre rien. La sortie le dit : `held_as` dans `skills.present` (`{skill_id, name}` du skill tenu) et
  dans `observed` des conditions `skills_all` et `skills_count` (`{"<attendu>": <tenu>}`).
- Un vétéran rattaché mais absent de la base : `found` `false`, `veteran` `null`, résultats `unknown`.

## 6. `cm_brief` (write = false)

Le dossier d'une cible en un appel (cadrage, section 6 ; étapes 1 à 3 de la méthode, section 2).

### Entrée

```json
{"cm_id": 22, "style": "pace"}
{"target": {"surface": "turf", "distance": 2000, "distance_category": "medium"}, "style": "pace"}
```

| Argument | Sens |
|---|---|
| `cm_id` | CM du référentiel ; ou bien `target` |
| `target` | `surface` et `distance` (mètres, 1000 à 4000) obligatoires, `distance_category` facultative |
| `style` | style visé, facultatif (`front`, `pace`, `late`, `end` ; `Pace Chaser` et autres noms anglais acceptés) |
| `min_aptitude` | lettre minimale des vétérans retenus (`A` par défaut) |
| `sections` | `target`, `umas`, `supports`, `veterans`, `knowledge`, `affinities`, `unique_chains` (défaut : toutes) |
| `page` | `{"<rubrique>": {"offset": 0, "limit": n}}` pour chaque rubrique paginée (plafonds ci-dessous) |

`freshness` et `missing` sont toujours renvoyés.

Plafonds par page (défaut / maximum) : `umas` 10 / 30, `supports` 20 / 60, `veterans` 6 / 15, `knowledge` 10 / 30,
`affinities` 10 / 30, `unique_chains` 10 / 30.
Chaque rubrique se lit seule (`sections`) et page par page. La réponse entière tient dans 60 000 octets (le
connecteur refuse au-delà de 80 000 caractères) : sinon les rubriques les plus lourdes sont raccourcies
(`size_trimmed: true`, `limit` = éléments rendus, `next_offset` au premier élément retiré). Mesures sur un roster
réel (43 umas, 218 cartes, 66 vétérans), défauts : environ 37 300 octets pour un CM comme pour une cible libre.
Sur un roster réel (43 umas, 218 cartes, 109 vétérans), la réponse complète par défaut pèse environ 80 Ko.

### Sortie

```json
{
  "request": {"cm_id": 22, "target": null, "style": "pace", "min_aptitude": "A",
              "sections": ["target", "umas", "supports", "veterans", "knowledge"]},
  "target": {
    "source": "cm",
    "cm": {"id": 22, "name": "Test Cup", "start_at": "…", "end_at": "…", "date_status": "confirmed",
           "date_source": "master.mdb", "found": true,
           "rounds": [{"id": 1, "round": 1, "start_at": "…", "end_at": "…"}]},
    "races": [{"round_id": 0, "race_instance_id": 600026, "race_name": "Test Cup Race", "season": 4,
               "weather": 4, "ground_condition": 3}],
    "course": {"course_id": 10611, "track_id": 10006, "track_name": "Test Racecourse", "distance": 1600,
               "surface": "dirt", "turn": 2, "turn_label": "left", "inout": 1},
    "surface": "dirt", "distance": 1600, "distance_category": "mile",
    "distance_category_source": "déduite de la distance (statut : document ; Umamusume Global Reference Document, …)",
    "style": "pace",
    "codes": {"ground_type": 2, "distance_type": 2, "running_style": 2},
    "notice": "season, weather, ground_condition : codes bruts de race_condition (voir docs/fr/referentiel.md)"
  },
  "umas": {
    "items": [{
      "card_id": 900101, "name": "Alpha Runner", "title": "[Dawn Test]", "rarity": 3, "talent_level": 2,
      "in_reference": true,
      "aptitudes": {"surface": {"dirt": "G"}, "distance": {"mile": "C"},
                    "styles": {"front": "G", "pace": "A", "late": "A", "end": "C"}},
      "unique_skill": {"id": 190011, "name": "Fake Miracle",
                       "conditions": [{"precondition": null, "condition": "activate_count_heal>=3&distance_rate>=50"}],
                       "flags": {"variables": ["activate_count_heal", "distance_rate"], "depends_on_position": [],
                                 "depends_on_other_runner": [], "random_point": [], "track_or_course": [],
                                 "race_environment": [], "style_required": null, "distance_required": null,
                                 "surface_required": null}},
      "skills": [{"skill_id": 290001, "name": "Front Push", "need_rank": 0}]
    }],
    "total": 3, "offset": 0, "limit": 10, "next_offset": null
  },
  "supports": {
    "items": [{
      "support_card_id": 30901, "name": "Beta Comet", "title": "[Test Card]", "type_label": "Speed", "rarity": 3,
      "level": 50, "limit_break_count": 4,
      "hints": {"total": 5, "compatible": 2,
                "incompatible": [{"skill_id": 290002, "name": "Pressure Wave", "conflicts": ["distance_type==3"]}]},
      "event_skills": {"total": 2, "compatible": 1}
    }],
    "event_skills": {"state": "fetched", "state_label": "relevé", "source": "GameTora", "status": "guide",
                     "read_at": "…", "checked_at": "…"},
    "constraints": {"ground_type": 2, "distance_type": 2, "running_style": 2},
    "rule": "compatible : une branche de la condition n'est contredite ni par le style, ni par la distance, …",
    "total": 2, "offset": 0, "limit": 20, "next_offset": null
  },
  "veterans": {
    "filter": {"surface": "dirt", "distance": "mile", "style": "pace", "min": "A", "applied": true},
    "items": [{
      "id": 5001, "card_id": 900101, "name": "Alpha Runner", "title": "[Dawn Test]", "rank_score": 12000,
      "created_at": "…", "scenario_id": 1,
      "stats": {"speed": 1100, "stamina": 800, "power": 900, "guts": 400, "wiz": 600},
      "aptitudes": {"dirt": "A", "mile": "A", "pace": "A"},
      "tags": ["keep_parent"],
      "sparks": {"blue": [{"factor_id": 103, "name": "Speed", "stars": 3}],
                 "pink": [{"factor_id": 3301, "name": "Medium", "stars": 1}], "unclassified": []},
      "lineage": [{"position_id": 10, "role": "parent 1", "card_id": 900201, "name": "[Iron Test] Beta Comet",
                   "sparks": {"blue": [], "pink": [], "unclassified": []}}]
    }],
    "total": 1, "offset": 0, "limit": 6, "next_offset": null
  },
  "knowledge": {
    "objects": [{"type": "cm", "key": "22"}, {"type": "track", "key": "10006"}, {"type": "uma", "key": "900101"}],
    "objects_total": 3, "objects_truncated": false,
    "items": [{"id": 3, "level": "fact", "title": "…", "text": "…", "truncated": false,
               "status": "document", "status_label": "document", "state": "validated", "state_label": "validée",
               "age_days": 12, "due": false, "due_reasons": [],
               "links": [{"type": "cm", "key": "22"}], "source": {"label": "…", "url": null, "date": null}}],
    "total": 1, "offset": 0, "limit": 10, "next_offset": null
  },
  "freshness": {"reference": {"imported_at": "…"}, "umas": {"last_import_at": "…"},
                "supports": {"last_import_at": "…"}, "veterans": {"last_import_at": "…"}},
  "missing": [{"code": "roster_veterans_empty", "message": "Aucun vétéran dans le roster du compte"}],
  "notice": "Des faits seulement : aucune note, aucun classement. Les listes sont triées par identifiant."
}
```

Détails :

- `target.distance_category_source` : `fournie` si la catégorie est donnée en entrée, sinon la règle de déduction et
  son statut. master.mdb ne relie aucune distance à sa catégorie. Le document de référence (chapitre
  « New Player Info », sections « Sprint », « Mile », « Medium » et « Long ») range chaque distance courue : 1000, 1200,
  1400 m Sprint ; 1500, 1600, 1800 m Mile ; 2000 à 2400 m Medium ; 2500 à 3600 m Long (statut « document »). Une
  distance absente de cette liste (1150, 1300, 1700, 1900, 2100 m) est rangée par les bornes 1400, 1800 et 2400 m
  (statut « heuristique »).
- `target.source` : `cm` ou `free`. Pour une cible libre, `cm`, `races` et `course` valent `null`. Pour un CM dont
  les manches ont des courses différentes, `course` vaut `null` et `missing` contient `track_unknown`.
- `umas` : toutes les umas possédées, par `card_id`. Aptitudes de base de la carte (rareté de base du référentiel)
  pour la surface et la catégorie de distance de la cible, et pour les quatre styles. `unique_skill` : condition
  brute et drapeaux factuels (`condition_profile` du référentiel, sans le texte de règle). Effets : outil `get`,
  kind `skill`.
- `supports` : cartes possédées par identifiant ; `hints` : indices de skills de la carte, nombre compatible avec la
  cible (surface, distance, style si donné), liste des incompatibles avec les termes contredits. Aucune
  interpolation, aucun classement. `event_skills` : nombre de skills que les événements de la carte peuvent donner en
  indice, total et compatibles (même règle), `null` si non renseigné ; provenance une fois pour la rubrique.
- `veterans` : vétérans en jeu (pas les sortis) dont les aptitudes de surface, de catégorie de distance et de style
  (si donné) sont au moins `min_aptitude`, par identifiant. `sparks` : facteurs propres (bleus : `factor_type` 1,
  stats ; roses : `factor_type` 2, aptitudes ; codes vérifiés par les noms des facteurs dans master.mdb ;
  `unclassified` : identifiants des facteurs absents du référentiel). `lineage` : les six ancêtres (positions 10, 11,
  12, 20, 21, 22) avec leurs étincelles bleues et roses. Si la cible n'a ni surface ni distance connues,
  `filter.applied` vaut `false` et la liste n'est pas filtrée.
  `aptitudes` : lettres de la surface, de la catégorie de distance et du style demandé (les quatre styles si aucun
  style n'est donné ; les dix aptitudes si le filtre n'est pas appliqué). `tags` : étiquettes de l'annotation du
  roster (`keep_parent`, `candidate`, `reserve`). `provenance` (`import` ou `capture`) et `capture` (date de la
  capture, état ; `null` pour un vétéran importé) : une vétérane saisie depuis une capture y figure avec `sparks` et
  `lineage` à `null` (inconnus, pas vides) et `scenario_id` à `null` s'il n'a pas été saisi.
- `affinities` : runs des préparations rattachées à ce CM (`cm_id`) qui ont au moins un parent renseigné, dans
  l'ordre préparation, candidate, run : `preparation_id`, `preparation_title`, `candidate_id`, `run_id`, `kind`,
  `label`, `card_id` (uma de la run), `owned_veteran_id`, `borrowed` (`lender_id`, `card_id`,
  `chosen_lender_id`) et `affinity` (forme
  de `parents.affinity`). Aucun appel réseau. Cible libre : rubrique vide avec une note.
- `unique_chains` : runs `build` des préparations rattachées à ce CM dont l'unique compte des déclenchements de skills,
  même ordre : `preparation_id`, `run_id`, `label`, `card_id`, `unique_chain` (section 2 ; `rule` et `status` sont
  donnés une fois pour la rubrique). Cible libre : rubrique vide avec une note.
- `knowledge` : notes visibles du compte (communes et propres) rattachées au CM, à la piste, aux umas possédées
  (clé : identifiant de carte et identifiant de personnage), plus les notes de type `general` et toutes les règles
  (niveau `rule`). Tri de l'hygiène (état, statut, échéance, âge), texte coupé à 400 caractères (`truncated`).
  Texte complet : kind `note`.
- `missing` (codes) : `reference_empty`, `cm_unknown`, `track_unknown`, `roster_umas_empty`,
  `roster_supports_empty`, `roster_veterans_empty`.
- `next_offset` : prochain `offset` à demander dans `page`, `null` à la fin.
