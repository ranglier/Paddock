# Calculs

Code : `backend/paddock/calc/`. Chaque calcul est une fonction pure : elle reçoit ses données en arguments et ne
lit pas la base. Elle renvoie :

```
{"value", "detail", "formula", "source", "status", "status_label", "limits", "warnings"}
```

Statuts : `verified_in_game` (vérifié en jeu), `document`, `guide`, `heuristic` (même vocabulaire que la base de
connaissance).

Outil du connecteur `calc` (lecture seule) : `{"name": "...", "args": {...}}` ; `name: "list"` renvoie le
catalogue.

## Affinité (`affinity`) : vérifié en jeu

```
total = paire(uma, parent 1) + paire(uma, parent 2) + paire(parent 1, parent 2)
      + triplet(uma, parent 1, grand-parent 1.1) + triplet(uma, parent 1, grand-parent 1.2)
      + triplet(uma, parent 2, grand-parent 2.1) + triplet(uma, parent 2, grand-parent 2.2)
      + 3 × victoires G1 communes sur cinq liens :
        parent 1 - parent 2, parent 1 - ses deux grands-parents, parent 2 - ses deux grands-parents
```

- paire et triplet : somme des points des groupes de relation dont tous les personnages sont membres ; zéro si
  un personnage est répété ;
- victoires : G1 simples seulement, appariées par groupe de course (deux variantes d'une même course comptent
  comme communes) ; les titres composés ne comptent pas ;
- palier : celui dont l'intervalle contient le total ; cercle jusqu'à 150, double cercle à partir de 151.

Source : quatorze relevés en jeu du 5 décembre 2026, tous conformes (suivi des décisions, section « Affinité »).
Tables de master.mdb : `succession_relation`, `succession_relation_member`, `succession_relation_rank`,
`single_mode_wins_saddle`.

Limites : palier bas (0 à 50) non testé ; lien entre affinité et probabilité de transmission des facteurs non
vérifié. Un grand-parent absent est sauté et signalé dans `warnings`.

Chargeur (point d'extension, `calc.loaders.set_affinity_loader(fn)`) : `fn(conn, account_id, args)` reçoit les
arguments de l'outil (`trainee_chara_id`, `parent1_id`, `parent2_id`) et renvoie :

- `trainee` : chara_id de l'uma (chara_id = card_id // 100) ;
- `parent1`, `parent2` : `{"chara_id", "wins": [identifiants de victoires], "grandparents": [{"chara_id",
  "wins"}, …]}`, lus dans les vétérans du compte (lignée : positions 10 et 20) ;
- `relation_points` : relation_type -> relation_point ;
- `relation_members` : chara_id -> ensemble des relation_type ;
- `g1_groups` : identifiant de victoire -> group_id, limité aux G1 simples (`win_saddle_type = 3`) ;
- `ranks` : `[{"rank", "min", "max"}]` ;
- `freshness` (facultatif) : dates d'import, recopiées dans la réponse.

Il lève `LookupError` ou `ValueError` avec un message en français si une donnée manque.

Chargeur branché par défaut : `calc.loaders.load_affinity`. Arguments de l'outil : `trainee_card_id` (carte d'uma ;
personnage lu dans `ref_uma_cards.chara_id`, à défaut card_id // 100) ou `trainee_chara_id`, et `parent1_id`,
`parent2_id` : `trained_chara_id` de deux vétérans différents du compte (un vétéran sorti du jeu reste utilisable).
Victoires du parent : celles du vétéran (position 0) ; grands-parents : ses parents (positions 10 et 20) et leurs
victoires. Référentiel lu dans `ref_succession_relations`, `ref_succession_relation_members`, `ref_win_saddles`
(`win_saddle_type = 3`) et `ref_succession_relation_ranks`. `freshness` : dernier import du référentiel et des
vétérans. Sans référentiel importé : erreur explicite. Vérifié sur les vrais fichiers : l'outil redonne exactement
le calcul direct depuis master.mdb et l'export (test `tests/test_calc_loaders.py`, ignoré sans les fichiers).

## Gain d'un skill de vitesse (`speed_skill_gain`) : document

```
gain (m) = vitesse (m/s) × durée de base (s) × (longueur de la piste (m) / 1000)
```

Source : Umamusume Global Reference Document (14 novembre 2025), onglet Mechanics, section « Calculating
Effectiveness of Skills », « Speed Skills ». Exemples du document repris en tests : 0,35 m/s pendant 1,8 s sur
2400 m = 1,512 m ; 0,25 m/s pendant 3 s sur 2400 m = 1,8 m.

Limites : suppose le skill actif toute sa durée ; ignore le report de vitesse au début de la dernière
accélération ; ne vaut pas pour les skills d'accélération (non codés) ; ne dit rien de l'activation.

## Effet d'une aptitude (`aptitude_effect`) : document

Pourcentage appliqué selon la lettre, d'après le tableau de la section « Aptitudes » (onglet Mechanics) :

| Aptitude | Grandeur | S | A | B | C | D | E | F | G |
|---|---|---|---|---|---|---|---|---|---|
| surface | accélération | +5 | 0 | -10 | -20 | -30 | -50 | -70 | -90 |
| distance | vitesse | +5 | 0 | -10 | -20 | -40 | -60 | -80 | -90 |
| style | Wit | +10 | 0 | -15 | -25 | -40 | -60 | -80 | -90 |

Limites :

- distance : la section Stats applique ce coefficient au seul terme sqrt(500 × Speed) × 0,002 des vitesses de fin
  de course ; la section Aptitudes dit « vitesse » sans préciser. Non tranché. Une aptitude E ou moins réduit aussi
  l'accélération, sans chiffre : non codé. Le « +10 % Speed » de l'onglet Strategy est l'équivalent en stat
  (+5 % de vitesse ≈ +10,25 % de stat Speed, d'après la section Aptitudes) ;
- style : ne change pas la probabilité d'activation des skills.

## Non codé : probabilité que n récupérations partent toutes

Le Reference Document ne donne pas de formule d'activation en fonction du Wit. La section « Recovery
Consistency » (onglets Strategy et Mechanics) donne seulement un tableau de probabilités pour 1 à 4 récupérations
dorées et un Wit de 300 à 800. Le calcul n'est donc pas codé ; le tableau peut être cité tel quel par
`doc_search`.
