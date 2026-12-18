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

## Affinité avec un parent emprunté (`affinity`, argument `borrowed`)

Le parent emprunté à un autre joueur n'est pas un vétéran du compte. L'outil accepte, à la place de `parent2_id` :

```
calc {"name": "affinity", "args": {"trainee_card_id": 100101, "parent1_id": 1234,
      "borrowed": {"lender_id": "123456789012", "card_id": 100201}}}
```

`borrowed` : `lender_id` (identifiant du prêteur), `card_id` (carte du parent, obligatoire si le prêteur en a prêté
plusieurs), `declared` (parent décrit), `refresh` (nouveau relevé uma.moe, sur demande seulement), `fetch: false`
(aucun appel). Code : `backend/paddock/calc/borrowed.py`.

### Résolution, dans cet ordre

1. **Roster** (`source: roster`) : un vétéran du compte entraîné avec ce parent porte dans sa lignée l'ancêtre en
   position 10 ou 20 avec `lender_viewer_id` = prêteur, ses deux parents en 11-12 ou 21-22, et les victoires des
   trois (`roster_veteran_saddles`). Aucun appel réseau. Si le prêteur a changé de parent entre deux runs (versions
   différentes pour la même carte), la plus récente (date de la run du vétéran) est retenue et signalée. Statut des
   données : export du jeu. Date : celle de la run qui a utilisé le parent.
2. **uma.moe** (`source: umamoe`, statut `guide`) : parent partagé actuel du prêteur, relevé sur son profil public
   et gardé (`umamoe_lender_parents`) ; voir `docs/fr/veille.md`. Seul l'outil `calc` peut faire l'appel, une fois
   par prêteur. Carte inconnue du référentiel, autre carte que `card_id`, réponse inexploitable : source écartée,
   raison donnée dans `tried`.
3. **Déclaration** (`source: declared`, « déclaré, non vérifié ») : `declared {card_id, wins, grandparents: [{card_id,
   wins}, {card_id, wins}]}`, victoires en identifiants `win_saddle`. Champ omis : inconnu ; liste vide : aucune
   victoire.

La réponse porte `borrowed` (source, libellé, statut, date, cartes, notes, `tried` : sources essayées et raison de
leur échec) et `missing` (éléments inconnus). Sans aucune source : erreur qui liste les essais.

### Fourchette (`affinity_range`)

Même formule, chaque élément inconnu étant borné :

- lien de victoires G1 dont un côté est connu : de 0 au nombre de groupes G1 de ce côté (× 3) ;
- lien entre deux côtés inconnus : de 0 au nombre de groupes G1 du référentiel (× 3), borne théorique ;
- grand-parent au personnage inconnu : triplet de 0 au meilleur triplet possible avec un personnage du référentiel ;
- paires : toujours exactes (personnages de l'uma et des deux parents obligatoires).

`value` vaut le total seulement si tout est connu (identique à `affinity`). Sinon `value` est nulle et `detail` donne
`total_min`, `total_max`, `rank_certain` (palier atteint à coup sûr, celui du minimum), `rank_possible_max`,
`rank_uncertain` et `unknown`. Ne jamais présenter le minimum comme le total. Statut : celui de la formule (vérifié
en jeu) ; les bornes sont arithmétiques.

Contrôle sur les vrais fichiers (test `RealBorrowedTest`, local) : pour chaque vétéran entraîné avec un parent
emprunté dont le parent possédé est retrouvé dans le roster, la voie du roster redonne exactement le calcul fait sur
la lignée complète du vétéran.

Mêmes calculs, sans appel réseau, dans `cm_brief` (rubrique `affinities`), la fiche de run (`parents.affinity`) et
`parent_search` (`affinity_with`).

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
