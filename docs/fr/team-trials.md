# Team Trials : équipe et file de runs

Code : `backend/paddock/trials/` (`model.py` : validation, écriture, lecture ; `tools.py` : outils et section du guide),
écran `frontend/src/screens/Trials.jsx` (mise en forme : `trialsModel.js`). Migration `022_trials.sql`.

## Ligne du produit

- L'ordre de la file est posé par le joueur, ou par Claude à sa demande ; Paddock ne le calcule pas et ne le change pas
  de lui-même. Aucune note, aucun score maison, aucune place désignée.
- L'export du jeu ne contient pas l'équipe en place : tout est posé à la main ou par le connecteur.
- Le barème des Team Trials n'est pas vérifié sur le serveur Global : rien n'en est déduit.

## Règles du jeu utilisées

Source : Umamusume Global Reference Document, « New Player Info > PvP - Team Trials > Format » et sections « Sprint »,
« Mile », « Medium », « Long », « Dirt » (statut : document). Cinq catégories, trois places chacune ; un personnage une
seule fois sur les 15, toutes tenues confondues ; Dirt se court toujours sur des distances Mile.

| `category` | surface | distance |
|---|---|---|
| `sprint`, `mile`, `medium`, `long` | `turf` | la catégorie |
| `dirt` | `dirt` | `mile` |

## Tables

- `trials_slots` : clé (`account_id`, `category`, `position` de 1 à 3) ; `trained_chara_id` facultatif, `style`, `note`,
  `revision`, dates. Une place sans ligne est vide, en révision 0.
- `trials_queue` : `id`, `account_id`, `category`, `slot` facultatif, `run_id` facultatif (vidé si la run est
  supprimée ; la révision avance alors), `title`, `reason`, `state` (`todo`, `done`, `dropped`), `position` (`NULL`
  pour une ligne close), `closed_at`, `revision`, dates.

Toute lecture et toute écriture filtre sur le compte. Une vétérane sortie du jeu reste posée, avec `status` `left`. Une
saisie par capture remplacée par la vraie vétérane lui cède sa place ; supprimée, elle libère la place (style et note
restent). Dans les deux cas la révision de la place augmente.

## Outils

| Outil | Arguments | Réponse |
|---|---|---|
| `trials_team` | `closed_offset`, `closed_limit` (20 au plus) | équipe et file |
| `trials_team` | `line_id` | `line` : une ligne en entier, close ou non |
| `trials_team` | `category`, `position` | `slot` : une place en entier |
| `trials_slot_set` | `category`, `position`, `base_revision` ; `veteran_id`, `style`, `note` | `slot`, `duplicates` |
| `trials_queue_add` | `title`, `category` ; `slot`, `reason`, `run_id`, `position` | `item`, `order` |
| `trials_queue_update` | `id`, `base_revision`, `changes` | `item`, `order` |
| `trials_queue_reorder` | `lines` : `[{id, base_revision}]` | `order` |

- Seuls les champs fournis changent. `null` retire la vétérane, le style, la place visée ou la run liée.
- `base_revision` obligatoire pour modifier (0 pour une place jamais remplie) ; périmée : refus (409 par le pont).
- `trials_queue_add` : `position` est un rang (1 = première) ; absent, la ligne va en fin de file.
- `trials_queue_update` : `state` `done` ou `dropped` clôt la ligne, `todo` la rouvre en fin de file. `position` y est
  refusé : l'ordre ne change que par `trials_queue_reorder`, avec toute la file.
- Une run liée doit appartenir au compte ; celle d'un autre est introuvable.
- Limites : note 300 caractères, intitulé 120, raison 1 000, 30 lignes à faire.

Poser une vétérane, puis ajouter une ligne en tête de file :

```json
{"category": "mile", "position": 2, "base_revision": 0, "veteran_id": 5001, "style": "pace", "note": ""}
{"title": "Refaire le Mile 2", "category": "mile", "slot": 2, "run_id": 77, "reason": "texte libre", "position": 1}
```

## Réponse de `trials_team`

```json
{
  "categories": [{
    "category": "mile", "label": "Mile", "surface": "turf", "distance": "mile",
    "slots": [{
      "category": "mile", "position": 2, "revision": 1, "style": "pace", "note": "", "note_cut": false,
      "updated_at": "…",
      "veteran": {
        "id": 5001, "card_id": 900101, "chara_id": 9001, "name": "[Dawn Test] Alpha Runner", "title": "[Dawn Test]",
        "rank_score": 12000, "stats": {"speed": 1100, "stamina": 800, "power": 900, "guts": 400, "wiz": 600},
        "aptitudes": {"turf": "A", "mile": "C", "pace": "C"}, "below_a": ["mile", "pace"],
        "skills": {"white": 2, "gold": 1, "unique": 1, "other": 0},
        "scenario": {"id": 1, "name": "Test Scenario"}, "created_at": "…",
        "status": "in_game", "left_at": null, "provenance": "import", "capture": null}}],
    "coverage": {"veteran_characters": 2, "owned_characters": 0}}],
  "filled": 1, "empty": 14, "duplicates": [], "chara_unknown": [],
  "queue": {"items": [{
    "id": 3, "position": 1, "category": "mile", "slot": 2, "title": "Refaire le Mile 2", "title_cut": false,
    "reason": "…", "reason_cut": false, "state": "todo", "state_label": "à faire",
    "run": {"id": 77, "label": "principale", "kind": "build", "preparation_id": 12, "preparation_title": "…",
            "card_id": 900101, "uma": "[Dawn Test] Alpha Runner", "cut": false},
    "revision": 1, "created_at": "…", "updated_at": "…", "closed_at": null}], "total": 1, "limit": 30},
  "closed": {"items": [], "total": 0, "offset": 0, "limit": 10, "next_offset": null},
  "trimmed": null,
  "rule": "…", "scoring": "…", "freshness": {"family": "veterans", "last_import_at": "…"}
}
```

- `aptitudes` : surface et distance de la catégorie, plus le style joué s'il est renseigné. `below_a` : celles qui sont
  sous A, sans autre commentaire.
- `skills` : nombre par rareté du référentiel (1 blanc, 2 doré, 3 à 5 unique) ; `other` : rareté au sens non établi ou
  skill absent du référentiel. Un unique hérité est un skill blanc dans les données du jeu. `null` sans référentiel.
- Saisie par capture : `provenance` `capture`, bloc `capture` avec sa date ; un scénario non relevé reste `null`.
- `duplicates` : `[{chara_id, name, places: [{category, position, veteran_id}]}]`, par personnage, toutes tenues
  confondues. Un fait : poser reste possible. `chara_unknown` : vétéranes dont la carte manque au référentiel, non
  contrôlées.
- `coverage` : personnages distincts ayant au moins A en surface et en distance ; `veteran_characters` parmi les
  vétéranes en jeu (saisies par capture comprises), `owned_characters` parmi les umas possédées, avec les aptitudes de
  base de la carte. `null` sans référentiel.
- `queue.items` : ordre posé ; `position` est le rang parmi les lignes à faire. `closed` : lignes closes, la plus
  récente d'abord, sans leur raison (`has_reason` dit s'il y en a une) ; `next_offset` : `closed_offset` de la suite,
  `null` à la fin.
- Taille : moins de 60 000 caractères. Au-delà de 58 000, raccourcis successifs, jusqu'à ce que la réponse tienne :
  raisons (400, 150, puis 0 caractères), lignes closes (5, puis 3), notes (60), intitulé de la préparation et de la run
  (40), notes (0), puis intitulés des lignes et noms (40). Le nombre de places et de lignes étant limité, la dernière
  étape borne la réponse. `trimmed` liste les étapes appliquées (`reasons`, `closed`, `notes`, `runs`, `titles`), `null`
  d'ordinaire ; un texte coupé porte `reason_cut`, `note_cut`, `title_cut` ou `run.cut`. Relire la ligne ou la place
  entière avant de réécrire un texte coupé.

## Non couvert

Saisie des scores de match, lecture automatique de l'équipe en jeu, mode « run automatique ou manuelle ».
