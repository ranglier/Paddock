# Base de connaissance

But : donner à Claude les mécaniques, la méta et les règles apprises, avec leur source et leur âge. Des faits
datés, jamais de recommandation. Code : `backend/paddock/knowledge/`, migrations `006_knowledge.sql`
et `013_knowledge_doc_sources.sql`.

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

Le document n'entre jamais dans le dépôt. Il est chargé à l'exécution, sans accès au serveur : depuis son adresse
déclarée par un administrateur (voie normale, section « Sources » ci-dessous), ou par l'envoi d'un fichier texte
dans l'interface. La commande `python -m paddock import-doc` reste comme voie de secours (voir
`docs/fr/installation.md`, section 5). Variante de développement, sur une base désignée directement :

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

## Sources (chargement et mise à jour automatiques)

Table `doc_sources` (migration 013), commune à l'instance : titre (celui des sections importées, unique), adresse
déclarée et adresse appelée, intervalle de vérification en jours (7 par défaut, plancher codé en dur à 1, plafond
365), activée ou non, dates de dernière vérification et de dernier changement, empreinte SHA-256 et taille du
dernier texte importé, dernier état (`ok` : texte changé et importé ; `unchanged` : identique, rien réimporté ;
`error` avec un message court), prochaine échéance, délai demandé par le service (`Retry-After`), version donnée au
dernier import et date du journal des modifications du document. Retirer une source ne retire pas ses sections.

Récupération (`knowledge/fetch.py`) :

- adresse : HTTPS seulement, port 443, sans identifiants, hôte d'une liste blanche codée (`docs.google.com`,
  étendue par `PADDOCK_DOC_HOSTS`, d'où sont écartés adresses IP et noms locaux) ; adresse IP littérale,
  `localhost`, `*.local`, `*.internal`… refusés. Contrôle à la déclaration et de nouveau à chaque récupération ;
- un lien Google Docs, sous toute forme (`/edit…`, `/view`, `/export…`, `/u/0/…`), devient
  `https://docs.google.com/document/d/<id>/export?format=txt`. Cette adresse répond 302 vers un hôte
  `*.googleusercontent.com` qui renvoie le texte brut de tous les onglets (forme observée sur le vrai document).
  Cette redirection est suivie par un chemin propre au module : au plus 3 redirections, en HTTPS port 443, vers
  `*.googleusercontent.com` depuis Google, ou vers le même hôte ; une redirection vers la page de connexion Google
  donne « le document n'est pas accessible publiquement » ; toute autre est une erreur, sans appel. Le transport
  commun de la veille (`watch/http.py`) continue de refuser toute redirection ;
- requêtes : `User-Agent` de Paddock et `Accept` seulement, jamais d'en-tête d'authentification ni de cookie ;
  transport réel : nom résolu vers des adresses publiques seulement (sauf derrière un mandataire `HTTPS_PROXY`, qui
  résout lui-même), délai de 30 s, lecture interrompue au-delà de 8 Mio ;
- réponse : 200 en `text/*`, UTF-8 (marque d'ordre d'octets retirée), sans octet nul, non vide ; une page HTML
  (connexion Google), 401 ou 403 : « le document n'est pas accessible publiquement » ; 404 : document introuvable ;
- empreinte identique à la dernière : état « inchangé », rien n'est réimporté. Sinon import par
  `import_document` avec pour version la date du jour de la récupération et pour date de source la date la plus
  récente du journal des modifications du document (ligne « Changelog » suivie de lignes « MM/JJ/AAAA », lue
  seulement sous cette forme ; sinon la date du jour). Les faits tirés des sections modifiées ou disparues sont
  signalés à revoir ; si le document avait déjà des sections, une alerte « document de référence modifié »
  (`reference_doc_changed` : sections ajoutées, modifiées, disparues) est créée puis notifiée
  (`watch.notify.notify_pending` ; un échec de notification ne fait rien échouer) ;
- aucune relance ; sur 429 ou 503, `Retry-After` repousse l'échéance (7 jours au plus) ; toute autre erreur attend
  l'échéance normale. L'échéance suivante est réservée avant l'appel ;
- chaque appel est noté dans `outbound_calls` (service `doc_source`, route réduite à l'hôte et au premier segment,
  sans identifiant de document ni paramètre).

Planification : `fetch.run_forever`, lancée par le cycle de vie de l'application comme la veille. Premier passage
1 à 5 minutes après le démarrage, puis réveil à l'échéance la plus proche, au plus tard tous les quarts d'heure,
plus un décalage aléatoire de 0 à 5 minutes. Sans source activée, elle ne fait qu'une lecture de la base : déclarer
une source suffit à la mettre en route. Une vérification à la fois dans le processus. La même boucle et le même verrou
servent au relevé hebdomadaire des skills d'événements (`docs/fr/referentiel.md`), coupé par défaut.

Vérification manuelle (interface, `doc_refresh`, `doc-source check`) : ignore l'échéance et l'état désactivé, mais
respecte `Retry-After` et un espacement d'une minute par source (état `deferred`).

Chargement, toujours réservé aux administrateurs :

| Voie | Effet |
|---|---|
| interface : Plus > Documents de référence | liste des sources et de leur état, ajout (vérifié aussitôt), « Vérifier maintenant », activer ou désactiver, supprimer ; envoi d'un fichier texte (titre, version, date) |
| `GET /api/admin/docs` | sources, documents importés, hôtes autorisés, limites |
| `POST /api/admin/docs/sources` | `{title, url, interval_days?, enabled?, check?}` : 201 `{source, check}` ; 400 adresse refusée, 409 titre pris |
| `PATCH /api/admin/docs/sources/{id}` | `{enabled?, interval_days?}` |
| `DELETE /api/admin/docs/sources/{id}` | retire la source, les sections restent |
| `POST /api/admin/docs/sources/{id}/check`, `POST /api/admin/docs/check` | vérification immédiate d'une source, ou de toutes les sources activées |
| `POST /api/admin/docs/upload` | multipart `title`, `version`, `date?`, `file` (UTF-8, 8 Mio au plus) : `{title, version, summary, alert_id}` |
| connecteur `doc_refresh` | `{source_id?}` : vérifie une source ou toutes les activées, renvoie les résultats et l'état des sources |
| `python -m paddock doc-source add\|list\|check` | mêmes opérations en ligne de commande |

Le texte importé est affiché par l'interface comme du texte, jamais interprété comme du HTML ; le lien vers la
source n'est affiché que s'il est en `https://`.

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
| `doc_search` | non | recherche dans les sources : document, version, chemin de section, extrait de 400 caractères au plus, date de dernière vérification de la source (`source_checked_at`) ; bloc `documents` |
| `doc_sources` | non | sources des textes de référence : version importée, dernière vérification (`days_since_check`), dernier changement, état, échéance ; visible de tous les comptes |
| `doc_refresh` | oui (administrateurs) | vérification immédiate d'une source ou de toutes ; ses écritures se font par transactions courtes, hors de la transaction du socle (`Tool.outbound`) |
| `note_create` | oui | propose un fait ou une règle ; état « à valider », auteur `claude` ; source et statut obligatoires |
| `note_update` | oui | modifie une note du compte (contrôle facultatif par `base_updated_at`) ; elle repasse « à valider » |
| `note_review` | oui | revue en un geste, sur instruction explicite du joueur |
| `notes_for` | non | notes rattachées à une liste d'objets, triées selon l'hygiène, avec âge, état et raisons d'échéance |
| `notes_to_review` | non | file de revue, contexte facultatif |

Réponses bornées : textes coupés à 800 caractères dans les listes, pagination par `offset` et `limit`.

Tris de `list` du kind `note` (`sort`, `direction`, voir `architecture.md`) : `updated_at` (décroissant par défaut),
`title` (titre affiché, ou début du texte d'une note sans titre, casse ignorée), `status` (ordre du vocabulaire :
vérifié en jeu, document, guide, heuristique), `reviewed` (date de la dernière revue, sinon de création ; croissant
par défaut : la plus ancienne d'abord). Sans tri, l'ordre d'hygiène reste. Il n'existe pas de date d'échéance de
revue (seulement l'indicateur `due` et ses raisons) : pas de tri par échéance. Avec le filtre `query`, le tri range
les notes trouvées ; sans tri, elles suivent l'ordre d'hygiène, pas la pertinence (la pertinence bm25 n'existe que
dans `search` et `doc_search`, qui ne trient pas). `doc_section` n'a pas de tri.

Fraîcheur : le bloc `documents` (doc_search, freshness des kinds `doc_section` et `note`, bloc
`reference_documents` d'overview, accueil de l'interface) donne pour chaque document importé son titre, sa version,
la date du dernier import, le nombre de sections et, s'il vient d'une adresse déclarée, la date de la dernière
vérification (`last_checked_at`), son état et la date du journal du document. Une section (`get`, kind
`doc_section`) porte `doc_version` et `source_checked_at`.

## Limites

- Le vrai appel à Google n'est pas couvert par les tests (transports factices) : la forme de la redirection est
  celle observée en décembre 2026 ; si Google la change, la vérification passe en erreur avec un message clair.
- Le contrôle des adresses résolues laisse une fenêtre entre la résolution et la connexion ; la liste blanche des
  noms reste la protection principale.

- Le découpage repose sur la structure de l'export texte ; quelques lignes courtes de tableaux ou de listes
  passent pour des intertitres (sections très courtes). Sur la version du 14 novembre 2025 : 343 sections.
- Les notes communes non issues d'un import (faits partagés entre comptes) ne se revoient pas depuis un compte.
- La validation d'une proposition de Claude passe par `note_review` : le connecteur ne peut pas vérifier que
  le joueur l'a vraiment demandée. L'écran de revue (J5) le fera.
