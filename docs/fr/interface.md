# Interface : socle visuel et composants

Mode d'emploi de l'interface (`frontend/src`) pour qui ajoute ou refond un écran. React 19, esbuild, aucune autre
dépendance. Construction : `cd frontend && node build.mjs` (voir `installation.md`).

## Principes

- Téléphone d'abord : conçu à 390 px de large, vérifié aussi à 1280 px. Cibles tactiles de 44 px au moins, texte de
  saisie de 16 px (pas de zoom automatique sur iOS). Rien ne déborde horizontalement, sauf un tableau dans
  `TableWrap` (défilement propre).
- Thème sombre unique. Toute couleur passe par une variable CSS de `styles.css` ; aucune teinte en dur dans les
  règles ni dans le JSX (pas d'attribut `style` de couleur).
- Une information n'est jamais portée par la seule couleur : chaque code a un libellé, une lettre, un nombre ou une
  forme (point, losange, coin coupé). Contraste AA (4,5:1) au moins pour tout texte ; teintes vérifiées sur
  `--surface` et `--surface-2`, et l'encre `--ink` sur chaque teinte pleine (6:1 au moins).
- Des faits : l'interface n'ajoute ni note, ni classement, ni recommandation. Un tri proposé est un tri sur une
  valeur servie (score du jeu, date, nom), présenté comme tel.
- Aucune image, icône ou texte tiré du jeu. Les pictogrammes de `icons.jsx` sont des traits dessinés pour Paddock.
- Les catégories affichées (rareté, type, famille d'effet) viennent des champs servis par l'API ; une valeur
  inconnue s'affiche telle quelle, en neutre, jamais devinée.

## Variables (`styles.css`, bloc `:root`)

| Groupe | Variables | Usage |
|---|---|---|
| Fonds | `--bg`, `--surface`, `--surface-2`, `--surface-3`, `--line`, `--line-strong` | page, cartes, champs et lignes |
| Texte | `--text`, `--muted`, `--ink` | texte, texte secondaire, texte sur fond vif |
| Interface | `--accent` (action, en cours), `--brand` (marque, onglet actif, filtres actifs), `--link`, `--amber` (à revoir), `--coral` (erreur), `--focus` | états |
| En-tête | `--header-from`, `--header-to` | dégradé de l'en-tête et de la recherche |
| Formes | `--radius`, `--radius-sm`, `--tap`, `--shadow` | arrondis, cible tactile, ombre |

### Codes couleur du jeu (à valider par le propriétaire)

Les teintes exactes du jeu ne sont pas établies : celles-ci sont un choix de lisibilité sur fond sombre, regroupé
dans le bloc « Codes couleur du jeu » de `:root`. Les changer là suffit.

| Code | Variables | Source de la valeur |
|---|---|---|
| Stats | `--stat-speed`, `--stat-stamina`, `--stat-power`, `--stat-guts`, `--stat-wit` | clés `speed`, `stamina`, `power`, `guts`, `wiz` des stats servies |
| Type de carte support | les cinq teintes de stat, `--card-type-2`, `--card-type-3` | `type_label` ; à défaut `support_card_type` (2 et 3 non libellés par le référentiel, sens non vérifié) |
| Lettre d'aptitude | `--grade-s` à `--grade-g` | lettres S à G servies (`aptitudes`) |
| Rareté de carte | `--rarity-r`, `--rarity-sr`, `--rarity-ssr` (dégradé) | `rarity` 1, 2, 3 |
| Rareté de skill | `--skill-normal`, `--skill-gold`, `--skill-unique` (dégradé), `--skill-other` | `rarity` du skill : 1 normal, 2 doré, 3 à 5 unique, autre (6) : sens non établi |
| Famille d'effet | `--effect-stat`, `--effect-recovery`, `--effect-speed`, `--effect-accel`, `--effect-slow`, `--effect-other` | `ability_type` de l'effet (1 à 5, 9, 22 et 27, 31, 21, autres) ; libellé : celui du serveur |
| Étincelles | `--spark-blue`, `--spark-pink` | `color` du facteur |

L'écran « Codes couleur » (`#/palette`, depuis Plus) montre toute la légende et les composants : c'est la page à
ouvrir pour valider ou ajuster les teintes.

## Classes de mise en page

- `card`, avec un liseré de tête facultatif : `tone-accent`, `tone-brand`, `tone-amber`, `tone-coral`, `tone-link`.
- `card-head` (titre à gauche, lien ou compteur à droite), `page-head` et `eyebrow` (surtitre en capitales).
- `rows` (liste à séparateurs), `rows links` (lignes entièrement cliquables avec chevron), `item-row` et
  `item-main` (ligne avec actions rapides), `chips` et `chip` (étiquettes ; tons `accent`, `amber`, `coral`,
  `brand`, `blue`, `pink`), `kv` (paires clé-valeur), `notice` (`error`, `warn`), `segments` (onglets d'écran).
- Boutons : `primary` (pleine largeur, `auto` pour la largeur du texte), `danger`, `ghost`, `small`,
  `icon-button` (rond, en-tête), `quick` (action d'une ligne, 44 px).
- `hide-phone` : masqué sous 720 px.

## Composants

### Codes du jeu (`badges.jsx`)

| Composant | Usage |
|---|---|
| `<StatPill stat value short>` | pastille d'une stat (point, abréviation « Spd », valeur) ; `short={false}` : « Speed » |
| `<StatLine stats>` | les cinq stats d'un objet `{ speed, stamina, power, guts, wiz }` |
| `<StatTh stat>` | en-tête de colonne de tableau pour une stat (liseré de sa couleur) |
| `<Grade value label>` | lettre d'aptitude S à G dans un carré de sa couleur ; autre valeur : « - » en pointillé |
| `<AptitudeList aptitudes keys>` | « Medium A · Long G… » à partir de `{ clé: lettre }` |
| `<CardTypeBadge typeLabel supportCardType>` | type de carte support (coin coupé) |
| `<RarityBadge rarity>` | R, SR, SSR (losange devant) |
| `<SkillRarityBadge rarity>` | Normal, Doré, Unique, « Rareté n » (pilule) |
| `<EffectBadge effect>` | famille d'un effet de skill (`{ ability_type, label }`) |
| `<UmaStars count max>`, `<LimitBreak count>` | étoiles d'une uma ; limit breaks en quatre losanges et « LB n » |
| `<KindBadge kind>`, `<EntityBadges kind item>` | famille d'un objet ; badges d'un objet d'après les champs servis |

Constantes reprises : `STAT_KEYS`, `STAT_LABELS`, `APTITUDE_LABELS`, `SUPPORT_RARITY`, `KIND_LABELS` (aussi
exportées par `ui.jsx` pour les trois premières).

### Liens croisés et actions rapides (`links.jsx`)

| Composant | Usage |
|---|---|
| `entityHref(kind, id, ctx)` | adresse de la fiche : `skill`, `uma`, `owned_uma`, `support_card`, `owned_support`, `veteran`, `preparation`, `run` (`ctx.prepId`), `note`, `doc_section` ; `null` sinon |
| `<EntityLink kind id ctx className>` | lien vers la fiche, ou texte seul si le kind n'a pas de fiche |
| `<ItemRow kind id pin actions>` | ligne de liste : lien principal + actions ; `pin` = libellé à épingler |
| `<RowActions actions label>` | boutons de 44 px ; `{ label, icon, onClick, pressed, menu, danger }`, `menu: true` range l'action dans le menu « … » |
| `usePins()`, `<PinButton kind id label>` | épingles (étoile) gardées sur l'appareil, par compte, montrées à l'Accueil (30 au plus) |

Règle : tout nom de skill, d'uma, de carte ou de vétéran affiché devient un `EntityLink`. Une fiche se quitte par
le retour arrière du navigateur ou par `<Back history>` : la liste retrouve ses filtres et sa position.

### Filtres et tris (`filters.jsx`)

```jsx
const DEFAULTS = { name: '', status: 'in_game', tag: [], sort: 'recent' };
const state = useFilters('roster.veterans', DEFAULTS);
const load = useLoad(() => bridge.list('veteran', toBridge(state.filters), offset, PAGE),
  [JSON.stringify(state.filters), offset]);
<FilterBar id="vf" state={state} total={load.data?.total} unit="vétéran(s)"
  search={{ key: 'name', label: 'Nom', placeholder: 'carte ou personnage' }}
  fields={[{ key: 'status', label: 'Présence', options: [['in_game', 'En jeu'], ['left', 'Sortis'], ['all', 'Tous']],
             clearTo: 'in_game' },
           { key: 'tag', label: 'Étiquette', options: [['keep_parent', 'Parent à garder'], …] }]}
  sort={{ key: 'sort', options: [['recent', 'Plus récents'], ['score', 'Score du jeu']] }} />
```

- `useFilters(screen, defaults)` → `{ filters, defaults, set, setAll, reset, active }`. Valeur `''` ou `[]` : pas de
  filtre ; une liste (`[]`) donne un choix multiple.
- État reflété dans l'ancre (`#/roster/veterans?status=left&tag=candidate`) par `replaceState` : pas d'entrée
  d'historique par filtre, adresse partageable et rechargeable ; seules les valeurs différentes du défaut y
  figurent.
- Mémorisé par écran et par compte dans `localStorage` (`storage.js`, clé `filters.<screen>`) : au retour sur
  l'écran par un lien sans paramètres, les derniers filtres reviennent. Priorité au montage : ancre, mémoire,
  défauts.
- Champs : boutons à bascule jusqu'à 8 options, liste déroulante au-delà (ou `select: true`) ; `when(filters)`
  affiche un champ selon un autre (aptitude minimale après le choix d'une distance) ; `chip(valeur)` personnalise
  le texte de la puce ; `clearTo` : valeur rendue quand on retire la puce d'un choix unique.
- Puces des filtres actifs (toucher pour retirer), « Tout effacer », compteur de résultats (`total`), tri.
- Un filtre n'est proposé que s'il existe côté serveur (`GET /api/registry` donne les filtres de chaque kind) ou
  s'il s'applique à des données entièrement chargées. Les kinds ne trient pas aujourd'hui : un tri sur une liste
  paginée demande une évolution du kind (test d'abord), sinon il ne trie que la page affichée et doit le dire.

### Recherche globale (`GlobalSearch.jsx`)

Bouton loupe de l'en-tête sur tous les écrans, touche « / » (hors champ de saisie) et Ctrl+K ou Cmd+K. Fenêtre
plein écran sur téléphone, centrée sur PC ; Échap ferme, flèches haut et bas parcourent les résultats. Appelle
`GET /api/search` sur `skill`, `uma`, `support_card`, `veteran`, `preparation`, `note` (`SEARCH_GROUPS`), 50
résultats au plus, groupés par famille avec leurs badges et l'étoile d'épingle ; une puce restreint à une famille.
Recherches récentes gardées par compte. Un écran qui veut ouvrir la recherche reçoit `onSearch` d'`App`
(exemple : raccourci de l'Accueil).

### Navigation (`nav.js`, `App.jsx`)

- `readPath()` : morceaux du chemin de l'ancre, sans les paramètres. `readHashQuery()`, `replaceHashQuery(params)`.
- Position de défilement retenue par adresse complète (`sessionStorage`) ; restaurée au retour arrière dès que la
  page est assez haute (données rechargées, 3 s au plus, annulée si l'utilisateur fait défiler) ; une navigation
  nouvelle repart en haut.
- Barre d'onglets en bas sur téléphone (pictogramme + libellé, onglet actif marqué d'un trait et en gras), sous
  l'en-tête sur PC. Le contenu garde une marge basse pour ne jamais passer sous la barre.

### Mémoire locale (`storage.js`)

`readStore(clé, défaut)`, `writeStore(clé, valeur)`, toujours dans un `try` ; préfixe `paddock:<compte>:`. Seules
des préférences d'affichage et des identifiants d'objets du jeu y vont : jamais de jeton, de mot de passe ni
d'identifiant de joueur.

### Briques existantes (`ui.jsx`)

`useLoad`, `Loaded`, `Loading`, `ErrorBox`, `Empty`, `Fresh`, `freshnessAt`, `nameOf`, `Stars`, `Segments`, `Back`,
`TableWrap`, `Pager`, `Copy` : inchangées.

## Conventions

- Identifiants en anglais, textes de l'interface et commentaires en français, lignes de 120 caractères au plus.
- Un écran de liste : `FilterBar` en tête, compteur, lignes `ItemRow` ou `rows links`, `Pager` en pied.
- Chaque bloc de données affiche sa fraîcheur (`Fresh`).
- Vérifier chaque écran en capture à 390 x 844 puis 1280 x 800 (Playwright), avec de vraies données en local
  seulement : ni capture ni donnée réelle dans le dépôt.
