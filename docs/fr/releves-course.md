# Relevés de course et « face au peloton »

Ce qui a été vu en Champions Meeting se retrouve, en chiffres, à côté des cibles de la run suivante. Le joueur ne
saisit rien : il filme une course et ouvre quelques fiches adverses ; Claude lit les images, lui montre un
récapitulatif, puis écrit le relevé par le connecteur. L'interface ne fait que lire.

Code : `backend/paddock/races/` (`model.py` : validation, écriture, lecture ; `field.py` : agrégat ; `tools.py` :
outils), migration `021_race_entries.sql`, `frontend/src/screens/RaceViews.jsx` et `raceModel.js`.

## Modèle

```
préparation
  entrée (date, étiquette, note, source, révision)      race_entries, 40 au plus par préparation
    course (numéro, gagnante, temps, résultat)          race_results, 5 au plus par entrée
      coureuse alignée par le joueur (place)            race_runners, 3 au plus par course
    fiche adverse (uma, style, rôle, stats, place…)     race_opponents, 12 au plus par entrée
      skill lu (unique ou non, activation)              race_opponent_skills, l'unique et 3 au plus
```

- Chaque table porte `account_id` ; toute requête filtre dessus. Supprimer la préparation ou le compte supprime tout.
- Une seule révision, celle de l'entrée : elle couvre ses courses et ses fiches.
- « Non relevé » vaut `null` partout, distinct de « non vu » (`not_seen`) et de zéro (une stat à 0 est refusée).
- Aucun nom ni identifiant de joueur : un champ qui en désigne un est refusé, comme une longue suite de chiffres dans
  `label` ou `note` : 9 d'affilée ou plus, quatre groupes de trois, ou trois groupes collés par un point, une virgule
  ou un tiret (des stats s'y écrivent séparées par « / »). Un nom écrit en toutes lettres dans un texte libre n'est
  pas détectable : la consigne est dans le guide du connecteur.
- `race_runners.trained_chara_id` n'a pas de clé étrangère : quand un import remplace une vétérane saisie par capture,
  la vraie reprend ses places ; si la saisie change d'uma, la carte suit (gagnante comprise) ; si elle est supprimée,
  la carte d'uma reste. La révision de l'entrée avance.
- Identifiants (uma, skill, scénario) contrôlés contre le référentiel quand il est chargé ; ceux déjà enregistrés dans
  l'entrée se renvoient tels quels.

## Outils

| Outil | Écriture | Arguments |
|---|---|---|
| `entry_create` | oui | `preparation_id`, `date`, `source` obligatoires ; `label`, `note`, `races`, `opponents` |
| `entry_update` | oui | `id`, `base_revision`, `changes` (mêmes champs ; `races` et `opponents` remplacés en entier) |
| `entry_remove` | oui | `id`, `base_revision` |
| `entry_list` | non | `preparation_id`, `offset`, `limit` (10 par défaut, 40 au plus), `detail` (vrai par défaut) |
| `opponent_stats` | non | `preparation_id`, ou `target` (`surface`, `distance_category`) ; `include_debuffers` |

Les écritures renvoient `preparation_id` et `preparation_updated_at`, avec `entry` (l'entrée relue) ou `removed`.
`entry_create` renvoie aussi `warning` : la préparation avait déjà une entrée de même date et même étiquette (écrite
quand même), sinon `null`. En correction, `[]` vide `races` ou `opponents`, `null` est refusé.
Révision périmée : refus, relire. Une entrée seule : `get`, kind `preparation`, id `entry:<id>`.

### Écrire une entrée complète

```json
{
  "preparation_id": 12, "date": "2026-12-01", "label": "finale groupe B", "note": "", "source": "video",
  "races": [
    {"number": 1, "winner_card_id": 900101, "winner_style": "pace", "time": "2:01.3",
     "team": [{"veteran_id": 5001, "place": 1}, {"veteran_id": -3, "place": 7}, {"card_id": 900201}]}
  ],
  "opponents": [
    {"card_id": 900201, "race": 1, "style": "late", "role": "ace", "place": 2,
     "stats": {"speed": 1200, "stamina": 700, "power": 900, "guts": 640, "wiz": null},
     "rank": "SS+", "rank_score": 14000, "scenario_id": 1,
     "unique": {"skill_id": 190011, "activation": "seen"},
     "skills": [{"skill_id": 290001, "activation": "not_seen"}, {"skill_id": 290002}]}
  ]
}
```

| Champ | Valeurs |
|---|---|
| `source` | `capture`, `video`, `story` (récit du joueur) |
| `role` | `ace` (as), `debuffer` (débuffeuse), `unknown` (inconnu, par défaut) |
| `activation` | `seen` (vu se déclencher), `not_seen` (regardé, non vu), `null` (non relevé) |
| `race` d'une fiche | numéro d'une course de l'entrée, `null` si inconnue |
| `time` | `minutes:secondes.dixièmes` |
| `place` | 1 à 18 |

`won` (course) : `true`, `false` ou `null`. En lecture, il vient des places relevées quand elles suffisent (une coureuse
de l'équipe première ; une adverse première ; ou les trois places de l'équipe connues, aucune première), sinon de la
valeur déclarée. La carte de la gagnante ne suffit pas : la même uma peut courir des deux côtés. Une entrée qui se
contredit est refusée en entier (place prise deux fois, `won` contraire aux places, gagnante différente de la
première, fiche d'une course absente).

En lecture s'ajoutent `uma`, `winner_uma`, `scenario` et `name` (noms du référentiel), tolérés au retour et jamais
stockés, ainsi que `races_total`, `races_known` (résultat relevé), `wins` et `opponents_total`. `entry_list` avec
`detail` faux ne rend que ces comptes, sans la note.

Taille : `entry_list` s'arrête avant 50 000 caractères d'entrées, le dit dans `trimmed` et donne `next_offset`.

## Bloc `opponents` (« face au peloton »)

```json
{
  "from": "Coupe inventée, 2000 m", "preparation_id": 12, "same_preparation": true, "count": 10,
  "speed": {"min": 1000, "median": 1225, "max": 1450, "count": 10}, "stamina": {"…": "…"}, "power": {"…": "…"},
  "guts": {"min": 500, "median": 725, "max": 950, "count": 10}, "wiz": null,
  "last_entry_date": "2026-12-01",
  "bias": "fiches ouvertes par le joueur ; débuffeuses exclues", "by_role_excluded": {"debuffer": 2}
}
```

- Minimum, médiane, maximum et effectif, rien d'autre. `count` d'une stat : fiches où elle a été lue ; `count` général :
  fiches avec au moins une stat ; `without_stats` (si besoin) : fiches retenues sans aucune stat. Stat jamais lue :
  `null`.
- Les débuffeuses sont exclues (leurs stats ne se comparent pas) et comptées dans `by_role_excluded`.
  `include_debuffers` les garde, et `bias` le dit. Une fiche au rôle inconnu est gardée.
- `bias` est toujours écrit : le joueur choisit les fiches qu'il ouvre, ce n'est pas un tirage des adversaires.
- Une adversaire relevée deux fois compte deux fois : une fiche par adversaire vue.
- `opponent_stats` avec `target` : toutes les préparations du compte de cette surface et de cette catégorie de distance
  (règle du bloc `team`) ; `preparations` (20 au plus, `preparations_total`) donne l'effectif de chacune.

Servi une fois par réponse dans `run_compare` et dans `get` de `run:<id>` (environ 600 caractères). Si la préparation
de la run n'a aucune fiche utilisable, le bloc vient d'une autre préparation du compte de même surface et même
catégorie de distance : celle de même distance d'abord, puis celle dont l'entrée est la plus récente.
`same_preparation` vaut alors faux, et `note` le dit (« autre préparation, autre distance : ordre de grandeur
seulement »). `own_unusable` (`debuffer`, `without_stats`) compte les fiches écartées de la préparation de la run, si
elle en a. Sans autre préparation : le bloc propre avec `count` à 0 si elle a des fiches, `null` sinon.

## Pas encore fait

L'équipe réellement alignée à la place du bloc `team` déduit (`race_runners` la porte déjà), le compte « skill vu dans
N courses sur M » (`race_opponent_skills.activation`), et toute lecture de vidéo par le serveur.
