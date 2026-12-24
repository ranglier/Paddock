# Interface : système visuel et composants

Mode d'emploi de l'interface (`frontend/src`) pour qui ajoute ou refond un écran. React 19, esbuild, aucune autre
dépendance. Construction : `cd frontend && node build.mjs` (voir `installation.md`). Tests des fonctions sans affichage
(`frontend/tests`, exécuteur de Node, aucune dépendance) : `cd frontend && npm test`.

## Principes

- Neutre, calme, aéré : fond presque noir, surfaces à peine plus claires, bordures fines, beaucoup d'air. Le
  contenu porte l'attention, pas le cadre.
- Téléphone d'abord : conçu à 390 x 844, vérifié aussi à 1280 x 800. Cibles tactiles de 44 px au moins, texte de
  saisie de 16 px (pas de zoom automatique sur iOS). Rien ne déborde horizontalement, sauf un tableau dans
  `TableWrap` (défilement propre).
- Thème sombre unique. Toute couleur passe par une variable CSS de `styles.css` ; aucune teinte en dur dans les
  règles ni dans le JSX (pas d'attribut `style` de couleur).
- Une information n'est jamais portée par la seule couleur : chaque code a un libellé, une lettre, un nombre ou une
  forme de repère. Contraste AA (4,5:1) au moins pour tout texte, vérifié sur `--surface-3` et plus sombre ; bord
  des champs et boutons (`--field-line`) à 3:1 sur le fond.
- Des faits : l'interface n'ajoute ni note, ni classement, ni recommandation. Un tri proposé est un tri sur une
  valeur servie (score du jeu, date, nom), présenté comme tel.
- Aucune image, icône ou texte tiré du jeu dans le dépôt. Les pictogrammes de `icons.jsx` sont des traits dessinés
  pour Paddock. Seule exception à l'écran : les illustrations des umas et des cartes, servies par Paddock derrière la
  session (`art.jsx`, `docs/fr/images.md`), jamais chargées depuis un autre site. Polices du système uniquement
  (aucune police téléchargée).
- Les catégories affichées (rareté, type, famille d'effet) viennent des champs servis par l'API ; une valeur
  inconnue s'affiche telle quelle, en neutre, jamais devinée.

## Règles « anti-fouillis » (à respecter par tout nouvel écran)

1. **Un seul accent** (`--accent`, vert) : action principale, élément actif (onglet, filtre choisi, épingle), focus.
   Rien d'autre n'est coloré dans le chrome de l'appli. `--warn` et `--danger` servent aux seuls messages d'état.
2. **Une action principale par écran au plus** (`button.primary`), de préférence dans `PageHead` (`action`) ou en
   bas du seul formulaire de l'écran. Les autres actions sont des boutons neutres ; une action destructrice est
   `danger` (texte rouge, sans fond).
3. **Gabarit commun** : `PageHead` (retour éventuel, titre, sous-titre d'une ligne, action), puis le contenu.
4. **Pas de cadre décoratif** : une section est un titre `h2` et son contenu (`section.card`, sans bord ni fond).
   Le cadre `panel` est réservé à un bloc qui doit se détacher (préparation en cours de l'Accueil, aperçu d'import,
   formulaire de correction). Jamais de cadre dans un cadre, jamais de liseré coloré, jamais d'ombre ni de dégradé.
5. **Textes d'aide d'une ligne au plus** ; le détail va derrière `MoreInfo` (« En savoir plus ») ou disparaît.
   Un bloc vide ne s'affiche pas (pas de « Aucune alerte » encadré, pas d'épinglés vides).
6. **Listes simples** : une ligne de titre (`strong`, valeur à droite en `row-side`), une ligne de métadonnées
   grise (`row-meta`), au plus une ligne de codes du jeu. Pas de pastille bordée pour une étiquette d'état : du
   texte gris.
7. **Barre d'outils de liste sur une ligne** (`FilterBar`) : jamais de formulaire de filtres étalé au-dessus d'une
   liste.
8. **Codes du jeu discrets** : la couleur colore un petit repère (point, trait, losange, lettre), jamais un pavé
   plein ni une pastille bordée.
9. **Ordre de lecture** : ce qui sert pendant le jeu d'abord ; fraîcheur, identifiants et métadonnées techniques à
   la fin, en petit (`.minor`).

## Variables (`styles.css`, bloc `:root`)

- Fonds : variables : `--bg`, `--surface`, `--surface-2`, `--surface-3`, `--line`, `--line-strong`, `--field-line` ;
  usage : page, panneaux, champs, séparateurs, bord des champs
- Texte : variables : `--text`, `--muted`, `--ink` ; usage : texte, texte secondaire, texte posé sur l'accent
- Accent : variables : `--accent`, `--accent-strong`, `--accent-soft`, `--focus` ; usage : action principale, élément
  actif, survol, fond d'un choix actif, focus
- États : variables : `--warn`, `--danger` ; usage : messages d'attention et d'erreur seulement
- Polices : variables : `--font-title` (pile à empattement du système), `--font-text`, `--font-mono` ; usage : titres
  d'écran ; reste ; code
- Formes : variables : `--radius`, `--radius-sm`, `--tap`, `--gap-section`, `--sidebar`, `--content-max` ; usage :
  arrondis, cible tactile, espace entre sections, barre latérale (248 px), largeur du contenu (800 px)

Typographie : `h1` de 30 px (36 px dès 720 px) en `--font-title` ; `h2` de 16 px demi-gras ; sous-titre et
métadonnées en `--muted`. Espacements : 36 px entre sections, 12 px entre lignes de liste.

### Codes couleur du jeu (à valider par le propriétaire)

Les teintes exactes du jeu ne sont pas établies : celles-ci sont un choix de lisibilité sur fond sombre, regroupé
dans le bloc « Codes couleur du jeu » de `:root`. Les changer là suffit. Elles ne colorent que de petits repères.

- Stats : variables : `--stat-speed`, `--stat-stamina`, `--stat-power`, `--stat-guts`, `--stat-wit` ; rendu : trait ou
  point devant l'abréviation ; source de la valeur : clés `speed`, `stamina`, `power`, `guts`, `wiz`
- Type de carte support : variables : les cinq teintes de stat, `--card-type-2`, `--card-type-3` ; rendu : petit carré +
  libellé ; source de la valeur : `type_label` ; à défaut `support_card_type` (valeur sans libellé) ; Pal et Group
  ont les teintes 2 et 3
- Lettre d'aptitude : variables : `--grade-s` à `--grade-g` ; rendu : lettre colorée en gras, sans fond ; source de la
  valeur : lettres S à G (`aptitudes`)
- Rareté de carte : variables : `--rarity-r`, `--rarity-sr`, `--rarity-ssr` ; rendu : losange + R, SR, SSR ; source de
  la valeur : `rarity` 1, 2, 3
- Rareté de skill : variables : `--skill-normal`, `--skill-gold`, `--skill-unique`, `--skill-other` ; rendu : rond +
  Normal, Doré, Unique ; source de la valeur : `rarity` du skill : 1, 2, 3 à 5 ; autre (6) : sens non établi
- Famille d'effet : variables : `--effect-stat`, `--effect-recovery`, `--effect-speed`, `--effect-accel`,
  `--effect-slow`, `--effect-other` ; rendu : trait + libellé du serveur ; source de la valeur : `ability_type` de
  l'effet
- Étincelles : variables : `--spark-blue`, `--spark-pink` ; rendu : losange dans l'étiquette du facteur ; source de la
  valeur : `color` du facteur
- Étoiles : variables : `--star` ; rendu : étoiles pleines et vides ; source de la valeur : étoiles d'un facteur, rareté
  d'une uma

L'écran « Codes couleur » (`#/palette`, depuis Plus ou la barre latérale) montre toute la légende et les
composants : c'est la page à ouvrir pour valider ou ajuster les teintes.

## Mise en page

- Téléphone (moins de 960 px) : en-tête fin (marque, loupe), contenu, barre d'onglets en bas (pictogramme et
  libellé, onglet actif en blanc avec pictogramme de l'accent). Le contenu garde une marge basse de 92 px : la
  barre ne masque rien.
- PC (960 px et plus) : barre latérale gauche (`Sidebar` dans `App.jsx`) avec la recherche en tête et son raccourci
  affiché, la navigation principale, les outils (Import, Connecteur, Documents, Administration, Codes couleur ; les
  deux écrans d'administration selon le rôle), et le compte en bas (lien vers Plus). Contenu centré, 800 px au
  plus. L'en-tête et la barre du bas sont masqués.
- `.banner` : bandeau d'information fin, à poser en tête de `main-col` quand il y a lieu (aucun aujourd'hui).

## Classes

- Sections : `card` (section sans cadre), `panel` (cadre, réservé), `card-head` (titre à gauche, lien gris à
  droite), `minor` (bloc secondaire en petit), `eyebrow` (surtitre gris), `section-title`.
- Listes : `rows` (séparateurs fins), `rows links` (lignes entièrement cliquables), `rows compact` (lignes d'un lien),
  `row-head`, `row-side` (valeur à droite), `row-meta` (métadonnées grises), `item-row` et `item-main` (ligne avec
  actions rapides), `menu` (liste de navigation), `fresh-list` (compteurs de l'Accueil).
- Données : `kv` et `apt-table` (paires clé-valeur), `chips` et `chip` (étiquettes neutres ; tons `accent`, `amber`,
  `coral`, `blue`, `pink` = point ou losange de couleur devant le texte), `notice` (`error`, `warn` : point de
  couleur), `segments` (onglets d'écran soulignés), `toggle` (bascule de vue à deux choix), `pair` (deux champs côte
  à côte).
- Boutons : neutre par défaut, `primary` (accent, une par écran), `danger`, `ghost`, `small`, `wide` (pleine
  largeur), `icon-button`, `quick` (action d'une ligne, 44 px) ; `a.button` pour un lien présenté en bouton.
- `hide-phone` : masqué sous 720 px.
- Illustrations : `art`, `art-sm`, `art-md`, `art-lg`, `art-empty` (repli), `art-row` et `art-text` (ligne avec
  vignette à gauche), `ph-art` (fiche), `deck-grid`, `deck-name`, `deck-title` (deck en grille).

## Composants

### Gabarit (`ui.jsx`)

- `<PageHead title subtitle action back art>` : en-tête de tout écran : `back` (`<Back …>`), titre, sous-titre d'une
  ligne, UNE action ; `art` : illustration d'une fiche, à droite du titre
- `<MoreInfo label>` : détail replié derrière « En savoir plus »

Autres briques : `useLoad`, `Loaded`, `Loading`, `ErrorBox`, `Empty`, `Fresh`, `freshnessAt`, `nameOf`, `Stars`,
`Segments`, `Back`, `TableWrap`, `Pager`, `Copy`, `CopyButton` (bouton seul, `label` pour les lecteurs d'écran).

### Codes du jeu (`badges.jsx`)

- `<StatLine stats large>` : les cinq stats en cinq colonnes : abréviation (trait de couleur) au-dessus, valeur alignée
  dessous ; tient sur une ligne à 390 px ; `large` pour une fiche
- `<StatPill stat value short>` : une stat en ligne (point, abréviation, valeur) ; `short={false}` : « Speed »
- `<StatTh stat>` : en-tête de colonne de tableau pour une stat (trait de couleur devant)
- `<Grade value label>` : lettre d'aptitude S à G colorée ; autre valeur : « - » gris
- `<AptitudeList aptitudes keys>` : « Medium A  Long G… » à partir de `{ clé: lettre }`
- `<CardTypeBadge typeLabel supportCardType>` : type de carte support (carré)
- `<RarityBadge rarity>` : R, SR, SSR (losange)
- `<SkillRarityBadge rarity>` : Normal, Doré, Unique, « Rareté n » (rond)
- `<EffectBadge effect>` : famille d'un effet de skill (trait)
- `<UmaStars count max>`, `<LimitBreak count>` : étoiles d'une uma ; limit breaks en quatre losanges et « LB n »
- `<KindBadge kind>`, `<EntityBadges kind item>` : famille d'un objet (texte gris) ; badges d'un objet d'après les
  champs servis

Constantes reprises : `STAT_KEYS`, `STAT_LABELS`, `APTITUDE_LABELS`, `SUPPORT_RARITY`, `KIND_LABELS`.

### Illustrations (`art.jsx`)

- `<UmaArt cardId name size>` : uma ; `cardId` = `id` du kind `uma`, `card_id` d'une uma possédée ou d'un vétéran
- `<SupportArt id name size mark>` : carte support ; `id` = `id` du kind `support_card`, `support_card_id` d'une carte
  possédée ; `mark` remplace l'initiale du repli (par exemple l'abréviation du type)
- `size` : `sm` (40 px, vignette, listes), `md` (56 px, vignette), `lg` (grande image, 280 x 240 px au plus, en tête
  de fiche) ; `artUrl(kind, id, variant)` donne l'adresse

Chargement différé (`loading="lazy"`), dimensions fixées par la classe (aucun saut de mise en page), texte
alternatif = nom. Image absente ou en échec : en `sm` et `md`, carré gris neutre avec l'initiale du nom (sans le
titre entre crochets) ; en `lg`, rien (pas de grand cadre vide). Le navigateur note une erreur de console pour une
image absente (404) : elle est attendue, pas une anomalie de l'écran.

Nouveaux essais : une liste longue dépasse le plafond de téléchargements par minute du serveur, qui refuse alors
provisoirement. Le repli retente seul après 65 s, 130 s, 5 min puis 10 min (`RETRY_DELAYS`), et laisse la place à
l'image dès qu'elle arrive ; au-delà, il faut recharger l'écran.

Pose dans les listes (Roster, Référentiel, recherche) : vignette `sm` à gauche de chaque ligne, le contenu habituel à
droite, sans autre changement de la ligne :

```jsx
<a href={href} className="art-row"><UmaArt cardId={u.card_id} name={u.name} />
  <span className="art-text"><span className="row-head">…</span><p className="row-meta">…</p></span></a>
```

Où elles sont posées : Roster (vétérans, umas, cartes), Référentiel (onglets Umas et Cartes, listes « Unique de »,
« Skill propre de », « Indice donné par » d'une fiche de skill), recherche globale et épinglés de l'Accueil (umas,
cartes, vétérans), runs de la préparation en cours (Accueil), candidates d'une préparation, vétérans rattachés et
parent possédé d'une run, lignée d'un vétéran. Jamais pour un skill, un facteur, une course, un scénario ou une
note : une liste mêlée (épinglés) garde ces lignes sans vignette ni place réservée.

- `<EntityArt kind id label>` : vignette d'un résultat de recherche ou d'une épingle (`{ kind, id, label }`) ;
  `hasArt(kind)` dit si la famille en a une. Un vétéran n'y a que son libellé : la carte est lue dans
  « (carte n) », repli par l'initiale sinon.
- Dans une ligne `rows links` ou `item-main`, la classe `art-row` sur le lien et `art-text` autour du contenu
  habituel suffisent (lignes empilées comme sans vignette). Dans `rows compact`, `li.art-row`.

Pose sur une fiche (uma, carte, vétéran) : `PageHead` reçoit l'illustration en `art`
(`art={<UmaArt cardId={card.id} name={card.name} size="lg" />}`) et la place à droite du titre : 112 x 136 px sur
téléphone, 168 x 184 px dès 720 px, image entière (`contain`). Les stats restent dans le premier écran du téléphone
(vérifié à 390 x 844). Image absente : rien, le titre reprend la largeur. Une seule illustration par fiche ; pas de
vignette dans les tableaux.

Deck d'une fiche de vétéran : grille `deck-grid` de `<DeckTile id name>` (liste ordonnée ou non) : trois
colonnes sur téléphone, six dès 720 px ; vignette `md`, nom du personnage sur deux lignes réservées, tenue en gris
sur une ligne (le nom « [Tenue] Nom » est coupé), puis ce que l'écran passe en enfants (LB, niveau, type). Chaque
case mène à la fiche de la carte.

Deck d'une fiche de run : six lignes compactes (`deck-lines`, voir « Fiche de run »).

Carte à emprunter (`borrowed` sur `<DeckTile>`, source `borrowed` d'une run) : vignette cernée de rose
(`--borrow`) et mention « à emprunter », repère repris du jeu. C'est la seule exception à l'accent unique.

### Fiche de run (`screens/Preps.jsx`, `RunSheet` ; `screens/RunViews.jsx`)

Lue sur téléphone, le jeu ouvert à côté, à deux moments. Deux onglets de même largeur (`run-tabs`, `Segments`) juste
sous le titre, chacun avec son adresse, donc atteignable en un geste depuis l'Accueil :

- « Lancer la run » (`#/preps/<id>/run/<id>`, `LaunchView`), dans l'ordre des écrans du jeu : scénario, uma ; parent
  possédé, son score du jeu en évidence ; prêteurs, un par ligne (nom, score, uma, affinité, « utilisé pour cette
  run »), bouton Copier et identifiant à droite, le principal puis les remplaçants ; deck en six lignes (type,
  personnage, tenue, niveau ou « à emprunter »). Un nom ou un score repris du relevé uma.moe le dit, avec sa date. La
  description du parent est repliée quand il y a des remplaçants structurés, visible sinon (anciennes runs).
- « Acheter les skills » (`…/skills`, `BuyView`) : règle de conservation, puis achats dans l'ordre des rangs, une ligne
  par skill : case, nom (« règle » s'il figure dans la règle de conservation), coût de base hors indices. Raison de la
  catégorie et notes des skills repliées derrière « pourquoi ».

Repère de condition (`cond-mark`) : « dépend de la position », « dépend d'une autre coureuse », suivi de « dans un des
cas » quand une branche de la condition s'en passe (même libellé sur la fiche du skill), en gris souligné de
points, sans couleur ni pictogramme ; au toucher, la condition brute et le lien vers la fiche du skill. C'est le fait
servi dans `flags` (docs/fr/preparations.md), jamais une appréciation ; rien si le serveur ne le donne pas.

Repère « indice possible par événement » (`EventMark`, bloc `event_hints`) : même habillage, à côté du skill dans la
règle et dans les achats, quand un événement d'une carte du deck peut le donner ; au toucher, les cartes, la source et
sa date. Jamais « donne ». Rien si aucune carte. Relevé jamais fait, ou liste raccourcie : une ligne grise le dit sous
les achats.
Fiche d'une carte support : section « Indices possibles par événement (n) » sous les indices, ou « Non renseigné ».
Fiche d'un skill : « Indice possible par événement » dans « Où l'obtenir ».

Unique qui dépend de skills déclenchés : une ligne en haut de « Acheter les skills » (`UniqueChain`, bloc
`unique_chain`) : « Unique : 3 récupérations demandées, 3 prévues, dont 1 dépend de la position », ou « 1 prévue
d'office, jusqu'à 3 selon une liste au choix ». Au toucher :
condition brute, skills comptés, chance au seul test de Wit et ce qui n'est pas établi. Même habillage que le repère de
condition, sans couleur ; rien si l'unique ne demande aucun déclenchement.

Coches : `bought.<run>` de `storage.js`, par compte et par run, rangées par identifiant de skill ; gardées après
rechargement (le temps de la page si le navigateur refuse d'écrire), jamais envoyées ; « Effacer les coches », en tête
de la liste avec le compte, les retire.

Dessous, commun aux deux onglets : « Raisons » et « Parents : aptitudes et affinité » repliées (`Fold`), contrôles du
deck, cibles de stats, vétérans obtenus et lien « Comparer ». Aucun bouton principal sur cet écran. Mise en forme des
données : `screens/runModel.js`, sans affichage, testé.

### Relevés de course (`screens/RaceViews.jsx`)

Lecture seule : Claude écrit les relevés par le connecteur, aucun écran de saisie. Phrases composées par
`screens/raceModel.js`, sans affichage, testé.

- `<FieldLines run opponents>`, sous les cibles de stats d'une run build : une ligne par stat qui a une cible (valeur
  de la candidate si une seule vétérane est retenue, cible, étendue et milieu des adverses), puis une seule fois, en
  gris : provenance (et, si c'est une autre préparation, ce qui la distingue), nombre de fiches, biais. Aucune couleur
  d'alerte, aucun commentaire de l'écart ; rien sans fiche.
- `<RaceEntries prep>`, sur la fiche d'une préparation : une ligne dépliable par entrée (date, étiquette, victoires
  sur courses au résultat relevé, nombre de fiches) ; courses et fiches lues à l'ouverture. Rien sans relevé. Une
  valeur non lue s'affiche « - » ou « non relevé », jamais zéro ni « non vu ».

### Accueil : préparations en cours (`screens/Home.jsx`)

Un cadre par préparation à l'état « en cours » (cinq au plus, la plus récemment modifiée d'abord ; à défaut, le dernier
brouillon). Chaque run : titre entier (retour à la ligne), uma, rôle et style, puis deux boutons neutres vers ses deux
vues. Deux runs de même titre portent leur numéro. Une préparation illisible montre son erreur sans cacher les autres ;
« Toutes les préparations » apparaît quand des préparations non terminées ne sont pas montrées.

### Contrôles du deck (`screens/Preps.jsx`, `DeckCheck`)

Sur la fiche de run, sous les deux vues, lus dans le bloc `deck_check` servi par `get`
(docs/fr/preparations.md) : titre « Contrôles du deck », puis chaque fait `notice` dans un `notice warn` compact (point
d'attention, texte du serveur, source en petit gris), ou « Aucun écart relevé. » en gris ; les faits `info` sont
repliés derrière `MoreInfo` (« Autres constats (n) »), une ligne par fait avec sa source. Aucune couleur par fait,
aucune pastille : le seul repère est le point de `notice warn`. Bloc absent si le serveur n'en sert pas.

### Équipe d'une préparation (`screens/Preps.jsx`, `TeamBlock`)

Premier bloc de la fiche d'une préparation, avant la cible : section `Équipe` (`section.card.team`), lue dans le bloc
`team` servi par `get` (docs/fr/preparations.md). Trois cases (`team-grid`, `team-slot`) empilées et séparées par un
filet sur téléphone, côte à côte dès 720 px (filet vertical, sans cadre). Chaque case : `UmaArt` `md`, nom, rôle et
style ; si une vétérane est retenue : lien vers sa fiche et score, `StatLine`, `AptitudeList` (surface, distance,
style), skills de la règle de conservation (« présent » ou « absent » en texte, lien du skill grisé si absent), note,
lien vers la run d'origine. Sans vétérane : « Aucune vétérane retenue » et « Voir la candidate » (fait défiler jusqu'à
la candidate dans l'arbre). Place libre : « Place libre » en gris. Doublon de personnage : `notice warn` en tête du
bloc ; choix ambigu : une ligne `warning` dans la case. Candidates au-delà de trois : une ligne grise « Hors équipe ».
Aucun accent, aucune action : le bloc est masqué si la préparation n'a pas de candidate.

### Team Trials (`screens/Trials.jsx`)

Atteint par la barre latérale (PC), « Plus » (téléphone, la barre du bas étant pleine) et l'Accueil. Données :
`trials_team` (docs/fr/team-trials.md) ; mise en forme sans affichage dans `trialsModel.js`, testée.

- `#/trials` : une section par catégorie, trois lignes compactes chacune (`trials-block`) : vignette, nom, score du jeu,
  lettres d'aptitude de la catégorie et du style, style joué, date ; « Place n libre » sinon. Doublon de personnage : un
  `notice warn` en tête. Nombre de personnages du roster par catégorie : replié. Une aptitude sous A n'a pas d'autre
  marque que sa lettre. « Doublon non vérifié pour : … » en gris si un personnage est inconnu du référentiel.
- Dessous, « Runs à faire », dans l'ordre servi : intitulé, place visée, état ; le toucher ouvre la fiche de run liée.
  « Voir la raison » déplie la raison entière et la correction de l'intitulé et de la raison (« Modifier » sans raison).
  Monter, Descendre ; menu : faite, abandonner, lier ou retirer une fiche de run existante. « Ajouter une run » est
  l'action principale ; la place visée se choisit, sans valeur d'office. L'écran ne crée pas de fiche de run.
  « Runs closes » : mêmes lignes, « Rouvrir », « Voir plus » pour les suivantes.
- Une erreur d'écriture vient sous les yeux (`ActionError`). Révision périmée : l'équipe est relue et une phrase le dit
  au joueur ; le message du serveur, écrit pour le connecteur, n'est pas montré.
- `#/trials/<catégorie>/<place>` : la vétérane posée (faits, style joué, note, retrait), puis la liste des
  vétérans en jeu (`FilterBar`, tri au choix) avec « Poser ». Case « Gazon et Medium à A ou
  mieux » cochée d'emblée, décochable.
- Accueil : lien vers l'écran et première ligne de la file, telle que servie.

### Liens croisés et actions rapides (`links.jsx`)

- `entityHref(kind, id, ctx)` : adresse de la fiche : `skill`, `uma`, `owned_uma`, `support_card`, `owned_support`,
  `veteran`, `preparation`, `run` (`ctx.prepId`), `note`, `doc_section` ; `null` sinon
- `<EntityLink kind id ctx className>` : lien vers la fiche, ou texte seul si le kind n'a pas de fiche
- `<ItemRow kind id pin actions>` : ligne de liste : lien principal + actions ; `pin` = libellé à épingler
- `<RowActions actions label>` : boutons de 44 px ; `{ label, icon, onClick, pressed, disabled, menu, danger }`,
  `menu: true` range l'action dans le menu « … »
- `usePins()`, `<PinButton kind id label>` : épingles (étoile) gardées sur l'appareil, par compte, montrées à l'Accueil
  (30 au plus)

Règle : tout nom de skill, d'uma, de carte ou de vétéran affiché devient un `EntityLink`. Une fiche se quitte par
le retour arrière du navigateur ou par `<Back history>` : la liste retrouve ses filtres et sa position.

### Barre d'outils de liste (`filters.jsx`)

```jsx
const DEFAULTS = { name: '', status: 'in_game', distance: '', distance_min: 'A', ...SORT_DEFAULTS };
const state = useFilters('roster.veterans', DEFAULTS);
const { sorts, load } = useSortedList('veteran', state, bridgeFilters(state.filters), PAGE);
<FilterBar id="vf" state={state} total={load.data?.total} unit="vétéran(s)" sorts={sorts} applied={load.data?.sort}
  search={{ key: 'name', label: 'Nom', placeholder: 'Carte ou personnage' }}
  fields={[{ key: 'status', label: 'Présence', options: [['in_game', 'En jeu'], ['left', 'Sortis'], ['all', 'Tous']],
             clearTo: 'in_game' },
           { key: 'distance', label: 'Distance', options: DISTANCES, chip: (v, f) => `${v} ${f.distance_min}+` },
           { key: 'distance_min', label: 'Aptitude', options: GRADES, clearTo: 'A', noChip: true,
             when: (f) => Boolean(f.distance) }]} />
<Pager offset={state.offset} limit={PAGE} total={load.data?.total} onChange={state.setOffset} />
```

- Une ligne : champ de recherche (loupe), bouton Filtres (pictogramme, libellé dès 720 px, compteur des filtres
  actifs en accent), bouton de tri, élément libre à droite (`extra`, par exemple une bascule de vue).
  Dessous : nombre de résultats et tri appliqué en clair (« 109 vétéran(s) · par score décroissant », d'après le
  champ `sort` de la réponse), puces des filtres actifs (toucher pour retirer), « Tout effacer ».
- Le panneau de filtres s'ouvre à la demande sous la barre ; choix en boutons à bascule (jusqu'à 8 options), liste
  déroulante au-delà (ou `select: true`) ; « Voir n résultats » le referme.
- `useFilters(screen, defaults)` → `{ filters, defaults, set, setAll, reset, active, offset, setOffset }`. Valeur
  `''` ou `[]` : pas de filtre ; une liste donne un choix multiple. Champ : `when(filters)` (affiché selon un autre),
  `chip(valeur, filtres)` (texte de la puce), `noChip` (pas de puce propre, par exemple une aptitude minimale reprise
  par la puce de la distance), `clearTo` (valeur rendue quand on retire la puce).
- État reflété dans l'ancre (`#/roster/veterans?status=left&sort=apt_middle`) par `replaceState`, et mémorisé par
  écran et par compte (`storage.js`, clé `filters.<screen>`). Priorité au montage : ancre, mémoire, défauts. La page
  courante (`offset`) est dans l'ancre seulement (le retour arrière retrouve la page et la position) ; tout
  changement de filtre ou de tri revient à la première page.

#### Tri

- Les tris sont ceux du serveur (`Kind.sorts`, servis par `GET /api/registry`, lus une fois par `useSorts(kind)`) :
  l'interface n'en recopie aucune liste. Les listes sont paginées : le tri est toujours fait par le serveur
  (`sort`, `direction` du pont), jamais dans le navigateur.
- Un seul contrôle dans la barre : bouton neutre de 44 px (pictogramme de tri, libellé court du tri courant, flèche
  du sens ; « Trier » sans tri choisi). Le libellé se coupe sur téléphone (132 px au plus). Pas de couleur en plus :
  bord accent quand le panneau est ouvert, comme le bouton Filtres.
- Le choix se fait dans un panneau sous la barre (même gabarit que les filtres, un seul des deux ouvert) : « Trier
  par » (dont « Ordre par défaut »), puis un groupe par `group` du serveur (« Stat », « Aptitude » : choisir
  l'aptitude, libellé sans le nom du groupe), puis « Sens » (Décroissant, Croissant) quand un tri est choisi.
- État : clés `sort` et `direction` (`SORT_DEFAULTS`) dans `useFilters` ; `direction` vide = sens par défaut de la
  clé. `sortArgs(filters, sorts)` n'envoie qu'une clé offerte par le serveur (une clé mémorisée devenue inconnue est
  ignorée). `useSortedList(kind, state, filtres, page)` attend la liste des tris quand un tri est mémorisé.
- Un tri est un fait (ordre sur une valeur servie) : l'en-tête le dit tel quel, sans « meilleurs » ni rang.
- Branchée sur : Roster (vétérans, umas, cartes), Référentiel (un onglet par famille), Notes (recherche),
  Préparations (tri seul). La file de revue des notes garde son ordre (file d'hygiène).

### Référentiel (`screens/Reference.jsx`)

Onglets Skills, Umas, Cartes, Courses, CM, Scénarios, Facteurs (`Segments`, défilement horizontal sur téléphone) :
chaque onglet affiche d'emblée la liste paginée du kind (`list`), avec sa recherche par nom, ses filtres et ses tris ;
état mémorisé par onglet (`ref.<kind>`). Skills, umas et cartes ouvrent leur fiche ; les autres n'en ont pas. Les umas
et cartes possédées par le compte portent une mention grise (« possédée · niv. 45/50 · LB 2 »), d'après `owned`.
Filtres non proposés : type d'effet d'un skill (libellés des codes servis seulement dans la fiche) et indice d'une
carte (identifiant de skill ; on y arrive par la fiche du skill). La recherche dans toutes les familles reste la
recherche globale.

### Recherche globale (`GlobalSearch.jsx`)

Loupe de l'en-tête (téléphone) ou champ « Rechercher » en tête de la barre latérale (PC, raccourci affiché),
touche « / » (hors champ de saisie) et Ctrl+K ou Cmd+K. Fenêtre
plein écran sur téléphone, centrée sur PC ; Échap ferme, flèches haut et bas parcourent les résultats. Appelle
`GET /api/search` sur `skill`, `uma`, `support_card`, `veteran`, `preparation`, `note` (`SEARCH_GROUPS`), 50
résultats au plus, groupés par famille avec leurs badges et l'étoile d'épingle ; une puce restreint à une famille.
Chaque ouverture repart de zéro (texte vide, toutes les familles) ; sans résultat, la famille qui filtre est rappelée,
avec « Chercher dans toutes les familles ».
Recherches récentes gardées par compte. Un écran qui veut ouvrir la recherche reçoit `onSearch` d'`App`
(App la passe à la barre latérale).

### Navigation (`nav.js`, `App.jsx`)

- `readPath()` : morceaux du chemin de l'ancre, sans les paramètres. `readHashQuery()`, `replaceHashQuery(params)`.
- Position de défilement retenue par adresse complète (`sessionStorage`) ; restaurée au retour arrière dès que la
  page est assez haute (données rechargées, 3 s au plus, annulée si l'utilisateur fait défiler) ; une navigation
  nouvelle repart en haut.
- Une fiche se quitte par le retour arrière du navigateur ou par `<Back history>` (dans `PageHead`) : la liste
  retrouve ses filtres et sa position.

### Mémoire locale (`storage.js`)

`readStore(clé, défaut)`, `writeStore(clé, valeur)`, toujours dans un `try` ; préfixe `paddock:<compte>:`. Seules
des préférences d'affichage et des identifiants d'objets du jeu y vont : jamais de jeton, de mot de passe ni
d'identifiant de joueur.

## Conventions

- Identifiants en anglais, textes de l'interface et commentaires en français, lignes de 120 caractères au plus.
- Un écran de liste : `PageHead`, onglets éventuels, `FilterBar`, lignes `rows links` ou `ItemRow`, `Pager`, puis la
  fraîcheur (`Fresh`) en petit.
- Une fiche : `PageHead` avec `back`, le contenu utile en jeu, puis identifiants et fraîcheur en `.minor`.
- Chaque bloc de données affiche sa fraîcheur (`Fresh`).
- Vérifier chaque écran en capture à 390 x 844 puis 1280 x 800 (Playwright), avec de vraies données en local
  seulement : ni capture ni donnée réelle dans le dépôt. Se demander : est-ce calme, lisible d'un coup d'œil ? Un
  seul accent ? Une seule action principale ? Aucun débordement, aucune erreur de console, rien sous la barre du
  bas ?
