// Catalogue des codes couleur et des composants du socle (#/palette) : sert à valider les teintes et de référence
// aux écrans. Valeurs d'exemple génériques, aucune donnée du jeu ni du compte.
import {
  AptitudeList, CardTypeBadge, EffectBadge, Grade, KindBadge, LimitBreak, RarityBadge, SkillRarityBadge, StatLine,
  StatPill, UmaStars,
} from '../badges.jsx';
import { FilterBar, useFilters } from '../filters.jsx';
import { RowActions } from '../links.jsx';
import { Back } from '../ui.jsx';

const DEMO_DEFAULTS = { q: '', family: '', grade: [], sort: 'recent' };

function DemoFilters() {
  const state = useFilters('palette.demo', DEMO_DEFAULTS);
  return (
    <FilterBar id="demo" state={state} total={42} unit="éléments"
      search={{ key: 'q', label: 'Nom', placeholder: 'nom' }}
      fields={[
        { key: 'family', label: 'Famille', options: [['', 'Toutes'], ['a', 'Famille A'], ['b', 'Famille B']] },
        { key: 'grade', label: 'Lettre', options: ['S', 'A', 'B', 'C'].map((g) => [g, g]) },
      ]}
      sort={{ key: 'sort', options: [['recent', 'Plus récents'], ['name', 'Nom']] }} />
  );
}

export default function Palette() {
  return (
    <>
      <Back href="#/plus">Plus</Back>
      <h1>Codes couleur</h1>
      <p className="muted small">Teintes choisies pour la lisibilité sur fond sombre, à valider : elles se règlent
        toutes dans le bloc « Codes couleur du jeu » de styles.css. Chaque code porte aussi un texte ou une
        lettre.</p>

      <section className="card tone-brand">
        <h2>Stats</h2>
        <p><StatLine stats={{ speed: 1200, stamina: 800, power: 950, guts: 400, wiz: 600 }} /></p>
        <p className="badges">{['speed', 'stamina', 'power', 'guts', 'wiz'].map((k) => (
          <StatPill key={k} stat={k} short={false} />))}</p>
      </section>

      <section className="card tone-accent">
        <h2>Aptitudes</h2>
        <p className="badges">{['S', 'A', 'B', 'C', 'D', 'E', 'F', 'G', null].map((g) => (
          <Grade key={g || 'none'} value={g} />))}</p>
        <AptitudeList aptitudes={{ turf: 'A', dirt: 'G', mile: 'B', middle: 'S', pace: 'A', late: 'C' }} />
      </section>

      <section className="card tone-link">
        <h2>Cartes support</h2>
        <h3>Type</h3>
        <p className="badges">
          {['Speed', 'Stamina', 'Power', 'Guts', 'Wit'].map((t) => <CardTypeBadge key={t} typeLabel={t} />)}
          <CardTypeBadge supportCardType={2} /><CardTypeBadge supportCardType={3} />
        </p>
        <p className="muted small">Types 2 et 3 : non libellés par le référentiel (probablement amie et groupe, non
          vérifié).</p>
        <h3>Rareté et limit breaks</h3>
        <p className="badges"><RarityBadge rarity={1} /><RarityBadge rarity={2} /><RarityBadge rarity={3} />
          <LimitBreak count={0} /><LimitBreak count={2} /><LimitBreak count={4} /></p>
      </section>

      <section className="card tone-amber">
        <h2>Skills</h2>
        <h3>Rareté</h3>
        <p className="badges">{[1, 2, 3, 6].map((r) => <SkillRarityBadge key={r} rarity={r} />)}</p>
        <h3>Famille d'effet (ability_type)</h3>
        <p className="badges">
          {[[1, 'Stat : Vitesse (Speed)'], [9, 'Récupération d\'endurance'], [27, 'Vitesse cible'],
            [31, 'Accélération'], [21, 'Vitesse courante (baisse)'], [8, 'Champ de vision']].map(([t, label]) => (
            <EffectBadge key={t} effect={{ ability_type: t, label }} />))}
        </p>
        <p className="muted small">Libellé affiché : celui que le serveur donne à chaque effet.</p>
      </section>

      <section className="card">
        <h2>Umas et familles</h2>
        <p className="badges"><UmaStars count={3} /><UmaStars count={5} /></p>
        <p className="badges">{['skill', 'uma', 'support_card', 'veteran', 'preparation', 'note'].map((k) => (
          <KindBadge key={k} kind={k} />))}</p>
      </section>

      <section className="card">
        <h2>Barre de filtres</h2>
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
