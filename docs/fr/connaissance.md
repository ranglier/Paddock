# Base de connaissance

But : donner à Claude les mécaniques, la méta et les règles apprises, avec leur source et leur âge. Des faits
datés, jamais de recommandation. Code : `backend/paddock/knowledge/`, migration `006_knowledge.sql`.

## Les notes

Une seule table, `knowledge_notes`, à trois niveaux :

| Niveau | Contenu | Portée | Auteur |
|---|---|---|---|
| `source` | section d'un texte de référence : titre du document, version, chemin de titres, texte | commune à l'instance | `import` |
| `fact` | affirmation rattachée à des objets du jeu | compte (ou commune si importée) | `player`, `claude`, `import` |
| `rule` | règle de travail validée par le joueur | compte | `player`, `claude` |

Chaque note porte un texte, une source (libellé, adresse, date), un statut, un état et ses dates (création,
modification, dernière revue). Valeurs internes en anglais, libellés français renvoyés à côté :

- statut : `verified_in_game` (vérifié en jeu), `document`, `guide`, `heuristic` (heuristique) ;
- état : `to_validate` (à valider), `validated` (validée), `to_fix` (à corriger), `stale` (périmée).

Rattachements (`knowledge_links`, plusieurs par note) : type `skill`, `uma`, `support_card`, `track`, `cm` ou
`general`, et identifiant du jeu ou clé libre (en texte). Chaque rattachement renvoyé porte `name`, le nom lu
dans le référentiel (`uma` : carte, ou à défaut personnage), `null` pour une clé libre ou un objet inconnu.
Un fait tiré d'une section de source (`note_create` avec `source_section_id`) garde le lien vers elle : réponse
`source_section_id` (et son ancien nom `source_note_id`) ; l'adresse et la date de la section deviennent celles de
la source si la note ne les donne pas.

Visibilité : un compte voit les notes communes et les siennes, jamais celles d'un autre compte. Chaque note renvoyée
porte `scope` (`shared` : commune à l'instance, `account` : du compte ; valeur interne stable) et `scope_label`
(« commune », « compte »). Il ne modifie et ne revoit que les siennes.

Recherche plein texte : index FTS5 (`knowledge_notes_fts`, présent dans le `sqlite3` de Python 3.13), tenu à jour
par déclencheurs, sans accents (`remove_diacritics`), chaque mot cherché en début de mot.

## Import d'un texte de référence

Le document n'entre jamais dans le dépôt. Il est importé à l'exécution, sur le serveur, par
`python -m paddock import-doc` (voir `docs/fr/installation.md`, section 5). Variante de développement, sur une
base désignée directement :

```
python -m paddock.knowledge.docs --db <base> --title "Umamusume Global Reference Document" \
    --version 2025-11-14 --date 2025-11-14 [--url <adresse>] <fichier.txt>
```

Découpage (export texte d'un Google Docs à onglets) :

- onglets annoncés par la ligne « Document Tabs: A | B | … » ; le texte d'avant forme l'onglet « Main Page » ;
- table des matières (après « Table Of Contents » ou la ligne des onglets) : ses entrées, cherchées dans l'ordre,
  ouvrent les sections. Un titre sans texte suivi d'un autre en devient le parent ;
- intertitres : ligne courte sans ponctuation finale, précédée d'une ligne vide et suivie d'un texte ;
- séparateurs « ________________ » : coupent la section ;
- tableaux aplatis (une cellule par ligne) : cellules regroupées sur une ligne, séparées par « | ».

Réimport d'une nouvelle version : une section se reconnaît à son chemin de titres. Inchangée, elle garde son
identité ; modifiée, son texte est remplacé sous le même identifiant et les faits tirés d'elle sont signalés à
revoir ; disparue, elle devient « périmée » (jamais supprimée) et ses faits sont signalés. Un titre renommé
compte comme une section retirée et une section ajoutée.

## Hygiène

Une note ancienne n'est ni supprimée ni cachée : elle descend dans les résultats et son âge (jours depuis la
dernière revue) est indiqué. Tri : état, puis statut (vérifié en jeu, document, guide, heuristique), puis
échéance, puis âge. Le statut prime sur l'âge.

Péremption (la note entre dans la file de revue) :

| Note | Échéance |
|---|---|
| règle du joueur | jamais |
| fait vérifié en jeu | changement des tables du référentiel pour un objet rattaché |
| fait document, guide ou heuristique | changement d'un objet rattaché ou de la section source, ou six mois sans revue |
| méta (fait rattaché à un `cm`) | fin du CM, ou deux mois sans revue |

S'y ajoutent les notes proposées par Claude (à valider) et celles à corriger.

Fonctions (`knowledge/hygiene.py`) :

- `flag_after_reference_change(conn, changed)` : `changed` = `{"skill": [ids], "uma": [ids], …}`, objets
  modifiés par un import du référentiel ; signale les faits rattachés. À appeler par l'import du référentiel ;
- `review_queue(conn, account_id, context=None)` : notes du compte à revoir, d'abord celles liées au contexte
  (`{"cm": clé, "objects": [{"type", "key"}]}`) ;
- `count_due(conn, account_id)` : compteur pour l'accueil et `overview` ;
- `review_note(conn, account_id, note_id, verdict)` : revue en un geste, `still_true` (date de revue mise à
  jour, signalement effacé, note validée), `to_fix`, `stale` ;
- `set_cm_end_loader(fn)` : `fn(conn, clés de CM) -> {clé: date de fin}` ; sans chargeur, seule la règle des
  deux mois s'applique.
  Chargeur branché par défaut : `ref.queries.cm_end_dates` (clé = identifiant du CM dans `ref_cms`, date de fin
  `end_at`) ; une clé non numérique ou inconnue n'a pas de date de fin.

## Connecteur

Kinds : `note` (portée compte : faits et règles) et `doc_section` (portée référentiel : sections de source,
`get` renvoie le texte entier).

| Outil | Écriture | Rôle |
|---|---|---|
| `doc_search` | non | recherche dans les sources : document, version, chemin de section, extrait de 400 caractères au plus |
| `note_create` | oui | propose un fait ou une règle ; état « à valider », auteur `claude` ; source et statut obligatoires |
| `note_update` | oui | modifie une note du compte (contrôle facultatif par `base_updated_at`) ; elle repasse « à valider » |
| `note_review` | oui | revue en un geste, sur instruction explicite du joueur |
| `notes_for` | non | notes rattachées à une liste d'objets, triées selon l'hygiène, avec âge, état et raisons d'échéance |
| `notes_to_review` | non | file de revue, contexte facultatif |

Réponses bornées : textes coupés à 800 caractères dans les listes, pagination par `offset` et `limit`.

## Limites

- Le découpage repose sur la structure de l'export texte ; quelques lignes courtes de tableaux ou de listes
  passent pour des intertitres (sections très courtes). Sur la version du 14 novembre 2025 : 343 sections.
- Les notes communes non issues d'un import (faits partagés entre comptes) ne se revoient pas depuis un compte.
- La validation d'une proposition de Claude passe par `note_review` : le connecteur ne peut pas vérifier que
  le joueur l'a vraiment demandée. L'écran de revue (J5) le fera.
