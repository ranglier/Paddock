// Codes couleur du jeu : composants qui traduisent une valeur servie par l'API en petit repère coloré (point,
// trait, lettre) ET libellé : jamais un pavé plein.
// Les teintes sont dans styles.css (bloc « Codes couleur du jeu ») ; ici, seulement la correspondance
// valeur -> clé de teinte et le texte affiché. Aucune image ni icône du jeu.

// Clés des stats telles que l'API les sert (veteran.stats, stat_targets : « wiz ») et libellés du jeu Global.
export const STAT_KEYS = ['speed', 'stamina', 'power', 'guts', 'wiz'];
export const STAT_LABELS = { speed: 'Speed', stamina: 'Stamina', power: 'Power', guts: 'Guts', wiz: 'Wit', wit: 'Wit' };
const STAT_SHORT = { speed: 'Spd', stamina: 'Sta', power: 'Pow', guts: 'Gut', wiz: 'Wit', wit: 'Wit' };
const statTone = (key) => (key === 'wiz' ? 'wit' : key);

// Stat seule : point de sa couleur, abréviation, valeur. short=false : libellé complet.
export function StatPill({ stat, value, short = true }) {
  const label = (short ? STAT_SHORT : STAT_LABELS)[stat] || stat;
  return (
    <span className="stat" data-stat={statTone(stat)} title={STAT_LABELS[stat] || stat}>
      <b>{label}</b>{value !== undefined && <span>{value ?? '-'}</span>}
    </span>
  );
}

// Les cinq stats d'un objet { speed, stamina, power, guts, wiz } : cinq colonnes, libellé court (trait de sa
// couleur) au-dessus, valeur en dessous. Tient sur une ligne à 390 px. large : valeurs plus grandes (fiche).
export function StatLine({ stats, label = 'Stats', large = false }) {
  if (!stats) return null;
  return (
    <span className={`stat-line${large ? ' large' : ''}`} role="group" aria-label={label}>
      {STAT_KEYS.map((k) => (
        <span key={k} className="stat-cell" data-stat={statTone(k)} title={STAT_LABELS[k]}>
          <span className="k">{STAT_SHORT[k]}</span>
          <span className="v">{stats[k] ?? '-'}</span>
        </span>
      ))}
    </span>
  );
}

// En-tête de colonne de tableau pour une stat : petit trait de sa couleur devant le libellé.
export function StatTh({ stat, children, className = 'num' }) {
  return <th scope="col" className={className} data-stat={statTone(stat)}>{children ?? STAT_LABELS[stat]}</th>;
}

// Lettre d'aptitude S à G, colorée (sans pavé) ; toute autre valeur s'affiche « - » (inconnue).
const GRADES = ['S', 'A', 'B', 'C', 'D', 'E', 'F', 'G'];
export function Grade({ value, label }) {
  const letter = GRADES.includes(value) ? value : '-';
  return (
    <span className="grade" data-grade={letter} aria-label={label ? `${label} ${letter}` : undefined}>
      {letter}
    </span>
  );
}

export const APTITUDE_LABELS = {
  turf: 'Gazon', dirt: 'Terre',
  short: 'Sprint', sprint: 'Sprint', mile: 'Mile', middle: 'Medium', medium: 'Medium', long: 'Long',
  front: 'Front', pace: 'Pace', late: 'Late', end: 'End',
};

// Liste d'aptitudes { clé: lettre } : « Turf A · Dirt G … », keys pour n'en montrer qu'une partie.
export function AptitudeList({ aptitudes, keys }) {
  if (!aptitudes) return null;
  const shown = keys || Object.keys(aptitudes);
  return (
    <span className="apts">
      {shown.map((k) => (
        <span key={k} className="apt">{APTITUDE_LABELS[k] || k} <Grade value={aptitudes[k]} /></span>
      ))}
    </span>
  );
}

// Type de carte support : libellé servi (type_label : Speed, Stamina, Power, Guts, Wit, Pal, Group), sinon
// support_card_type brut (valeur que le référentiel ne sait pas nommer).
export function CardTypeBadge({ typeLabel, supportCardType }) {
  const label = typeLabel || (supportCardType ? `Type ${supportCardType}` : null);
  if (!label) return null;
  const key = typeLabel ? typeLabel.toLowerCase() : `type-${supportCardType}`;
  return <span className="badge card-type" data-type={key}>{label}</span>;
}

// Rareté d'une carte support (1, 2, 3 servis par l'API) : R, SR, SSR.
export const SUPPORT_RARITY = { 1: 'R', 2: 'SR', 3: 'SSR' };
export function RarityBadge({ rarity }) {
  const label = SUPPORT_RARITY[rarity];
  if (!label) return rarity ? <span className="badge outline">rareté {rarity}</span> : null;
  return <span className="badge rarity" data-rarity={label}>{label}</span>;
}

// Rareté d'un skill (ref_skills.rarity) : 1 normal, 2 doré, 3 à 5 unique, autre valeur : sens non établi.
export function skillRarityTone(rarity) {
  if (rarity === 1) return ['normal', 'Normal'];
  if (rarity === 2) return ['gold', 'Doré'];
  if (rarity >= 3 && rarity <= 5) return ['unique', 'Unique'];
  return ['other', `Rareté ${rarity ?? '?'}`];
}
export function SkillRarityBadge({ rarity }) {
  if (rarity === undefined || rarity === null) return null;
  const [tone, label] = skillRarityTone(rarity);
  return <span className="badge skill-rarity" data-skill={tone}
    title={tone === 'other' ? 'Rareté dont le sens n\'est pas établi' : undefined}>{label}</span>;
}

// Famille d'un effet de skill, d'après ability_type servi par l'API ; le libellé affiché est celui du serveur.
const EFFECT_FAMILY = { 1: 'stat', 2: 'stat', 3: 'stat', 4: 'stat', 5: 'stat', 9: 'recovery', 22: 'speed', 27: 'speed',
  31: 'accel', 21: 'slow' };
export function effectFamily(abilityType) {
  return EFFECT_FAMILY[abilityType] || 'other';
}
export function EffectBadge({ effect }) {
  if (!effect) return null;
  return (
    <span className="badge" data-effect={effectFamily(effect.ability_type)}>
      {effect.label || `type ${effect.ability_type}`}
    </span>
  );
}

// Étoiles d'une uma (rareté de 1 à 5) : nombre en clair pour les lecteurs d'écran.
export function UmaStars({ count, max = 5 }) {
  if (count === null || count === undefined) return null;
  return (
    <span className="uma-stars" aria-label={`${count} étoile${count > 1 ? 's' : ''}`}>
      {'★'.repeat(Math.max(0, count))}<span className="dim">{'☆'.repeat(Math.max(0, max - count))}</span>
    </span>
  );
}

// Limit breaks d'une carte (0 à 4) : quatre losanges, pleins jusqu'au niveau atteint, et le nombre.
export function LimitBreak({ count }) {
  if (count === null || count === undefined) return null;
  return (
    <span className="lb" aria-label={`${count} limit break${count > 1 ? 's' : ''}`}>
      {[0, 1, 2, 3].map((i) => <i key={i} className={i < count ? 'on' : ''} />)} LB {count}
    </span>
  );
}

// Famille de données (kind du pont) : libellé court pour la recherche globale et les liens.
export const KIND_LABELS = {
  skill: 'Skill', uma: 'Uma', support_card: 'Carte', veteran: 'Vétéran', owned_uma: 'Uma possédée',
  owned_support: 'Carte possédée', preparation: 'Préparation', note: 'Note', doc_section: 'Section',
  character: 'Personnage', cm: 'CM', race: 'Course', factor: 'Facteur', scenario: 'Scénario',
};
export function KindBadge({ kind }) {
  return <span className="badge kind">{KIND_LABELS[kind] || kind}</span>;
}

// Badges d'un objet selon son kind, à partir des seuls champs servis (liste, fiche ou résultat de recherche).
export function EntityBadges({ kind, item }) {
  if (!item) return null;
  const parts = [];
  if (kind === 'skill') parts.push(<SkillRarityBadge key="r" rarity={item.rarity} />);
  if (kind === 'support_card' || kind === 'owned_support') {
    parts.push(<RarityBadge key="r" rarity={item.rarity ?? item.card_rarity} />);
    parts.push(<CardTypeBadge key="t" typeLabel={item.type_label} supportCardType={item.support_card_type} />);
  }
  if (kind === 'uma') parts.push(<UmaStars key="s" count={item.default_rarity} />);
  if (kind === 'owned_uma') parts.push(<UmaStars key="s" count={item.rarity} />);
  if (!parts.length) return null;
  return <span className="badges">{parts}</span>;
}
