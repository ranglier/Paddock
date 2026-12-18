// Catalogue des codes couleur et des composants du socle (#/palette) : sert à valider les teintes et de référence
// aux écrans. Valeurs d'exemple génériques, aucune donnée du jeu ni du compte.
import {
  AptitudeList, CardTypeBadge, EffectBadge, Grade, KindBadge, LimitBreak, RarityBadge, SkillRarityBadge, StatLine,
  StatPill, UmaStars,
} from '../badges.jsx';
import { bridge } from '../api.js';
import { SupportArt, UmaArt } from '../art.jsx';
import { FilterBar, useFilters } from '../filters.jsx';
import { RowActions } from '../links.jsx';
import { Back, PageHead, useLoad } from '../ui.jsx';

const DEMO_DEFAULTS = { q: '', family: '', grade: [], sort: '', direction: '' };
// Démonstration seulement : sur un écran réel, les tris viennent du serveur (useSorts).
const DEMO_SORTS = [{ key: 'recent', label: 'Date', direction: 'desc', group: null },
  { key: 'name', label: 'Nom', direction: 'asc', group: null },
  { key: 'apt_a', label: 'Aptitude A', direction: 'desc', group: 'Aptitude' },
  { key: 'apt_b', label: 'Aptitude B', direction: 'desc', group: 'Aptitude' }];

function DemoFilters() {
  const state = useFilters('palette.demo', DEMO_DEFAULTS);
  return (
    <FilterBar id="demo" state={state} total={42} unit="éléments"
      search={{ key: 'q', label: 'Nom', placeholder: 'nom' }}
      fields={[
        { key: 'family', label: 'Famille', options: [['', 'Toutes'], ['a', 'Famille A'], ['b', 'Famille B']] },
        { key: 'grade', label: 'Lettre', options: ['S', 'A', 'B', 'C'].map((g) => [g, g]) },
      ]}
      sorts={DEMO_SORTS} />
  );
}

// Illustrations : premières umas et cartes du référentiel, servies par Paddock ; repli neutre si l'image manque.
function DemoArt() {
  const load = useLoad(() => Promise.all([bridge.list('uma', {}, 0, 3), bridge.list('support_card', {}, 0, 3)]), []);
  const [umas, cards] = load.data ? load.data.map((page) => page.items || []) : [[], []];
  return (
    <>
      <ul className="rows">
        {umas.map((u) => (
          <li key={`u${u.id}`} className="art-row"><UmaArt cardId={u.id} name={u.name} />
            <span className="art-text"><strong>{u.name}</strong></span></li>
        ))}
        {cards.map((c) => (
          <li key={`c${c.id}`} className="art-row"><SupportArt id={c.id} name={c.name} />
            <span className="art-text"><strong>{c.name}</strong></span></li>
        ))}
        <li className="art-row"><UmaArt cardId={null} name="Exemple sans image" />
          <span className="art-text"><strong>Exemple sans image</strong>
            <span className="muted small"> repli neutre</span></span></li>
      </ul>
      <h3>En tête de fiche</h3>
      {umas.slice(0, 2).map((u) => <UmaArt key={`lg${u.id}`} cardId={u.id} name={u.name} size="lg" />)}
    </>
  );
}

export default function Palette() {
  return (
    <>
      <PageHead back={<Back href="#/plus" history>Plus</Back>} title="Codes couleur"
        subtitle="La couleur marque un petit repère ; un texte ou une lettre porte toujours l'information." />
      <p className="muted small">Teintes à valider : elles se règlent dans le bloc « Codes couleur du jeu » de
        styles.css.</p>

      <section className="card">
        <h2>Stats</h2>
        <StatLine stats={{ speed: 1200, stamina: 800, power: 950, guts: 400, wiz: 600 }} />
        <p className="swatches">{['speed', 'stamina', 'power', 'guts', 'wiz'].map((k) => (
          <StatPill key={k} stat={k} short={false} />))}</p>
      </section>

      <section className="card">
        <h2>Aptitudes</h2>
        <p className="swatches">{['S', 'A', 'B', 'C', 'D', 'E', 'F', 'G', null].map((g) => (
          <Grade key={g || 'none'} value={g} />))}</p>
        <AptitudeList aptitudes={{ turf: 'A', dirt: 'G', mile: 'B', middle: 'S', pace: 'A', late: 'C' }} />
        <p className="muted small">Lettre colorée ; « - » : valeur inconnue.</p>
      </section>

      <section className="card">
        <h2>Cartes support</h2>
        <h3>Type (repère carré)</h3>
        <p className="badges">
          {['Speed', 'Stamina', 'Power', 'Guts', 'Wit'].map((t) => <CardTypeBadge key={t} typeLabel={t} />)}
          <CardTypeBadge supportCardType={2} /><CardTypeBadge supportCardType={3} />
        </p>
        <p className="muted small">Types 2 et 3 : non libellés par le référentiel (probablement amie et groupe, non
          vérifié).</p>
        <h3>Rareté (repère en losange) et limit breaks</h3>
        <p className="badges"><RarityBadge rarity={1} /><RarityBadge rarity={2} /><RarityBadge rarity={3} />
          <LimitBreak count={0} /><LimitBreak count={2} /><LimitBreak count={4} /></p>
      </section>

      <section className="card">
        <h2>Skills</h2>
        <h3>Rareté (repère rond)</h3>
        <p className="badges">{[1, 2, 3, 6].map((r) => <SkillRarityBadge key={r} rarity={r} />)}</p>
        <h3>Famille d'effet, ability_type (repère en trait)</h3>
        <p className="badges">
          {[[1, 'Stat : Vitesse (Speed)'], [9, 'Récupération d\'endurance'], [27, 'Vitesse cible'],
            [31, 'Accélération'], [21, 'Vitesse courante (baisse)'], [8, 'Champ de vision']].map(([t, label]) => (
            <EffectBadge key={t} effect={{ ability_type: t, label }} />))}
        </p>
        <p className="muted small">Libellé affiché : celui que le serveur donne à chaque effet.</p>
      </section>

      <section className="card">
        <h2>Étincelles</h2>
        <ul className="chips">
          <li className="chip blue">Speed <span className="stars">★★★</span></li>
          <li className="chip pink">Mile <span className="stars">★★</span></li>
          <li className="chip">Autre facteur <span className="stars">★</span></li>
        </ul>
        <p className="muted small">Losange bleu : stat ; losange rose : aptitude ; sans repère : autre.</p>
      </section>

      <section className="card">
        <h2>Umas et familles</h2>
        <p className="badges"><UmaStars count={3} /><UmaStars count={5} /></p>
        <p className="badges">{['skill', 'uma', 'support_card', 'veteran', 'preparation', 'note'].map((k) => (
          <KindBadge key={k} kind={k} />))}</p>
      </section>

      <section className="card">
        <h2>Illustrations</h2>
        <DemoArt />
        <p className="muted small">Vignette de 40 px à gauche des lignes, grande image en tête de fiche.</p>
      </section>

      <section className="card">
        <h2>Barre d'outils de liste</h2>
        <DemoFilters />
      </section>

      <section className="card">
        <h2>Ligne avec actions rapides</h2>
        <ul className="rows">
          <li className="item-row">
            <span className="item-main"><strong>Objet d'exemple</strong>
              <span className="muted small">sous-titre</span></span>
            <RowActions label="Actions de l'exemple" actions={[
              { label: 'Épingler', icon: 'star', pressed: true, onClick: () => {} },
              { label: 'Rattacher à une run', menu: true, onClick: () => {} },
              { label: 'Annoter', menu: true, onClick: () => {} },
              { label: 'Retirer', menu: true, danger: true, onClick: () => {} },
            ]} />
          </li>
        </ul>
      </section>
    </>
  );
}
