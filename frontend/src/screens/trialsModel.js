// Team Trials : mise en forme de ce que sert trials_team (docs/fr/team-trials.md). L'écran garde l'ordre servi : il ne
// trie rien, ne compare pas les places. Testé par tests/trialsModel.test.mjs.
export const CATEGORY_LABELS = { sprint: 'Sprint', mile: 'Mile', medium: 'Medium', long: 'Long', dirt: 'Dirt' };
export const LINE_STATES = { todo: 'à faire', done: 'faite', dropped: 'abandonnée' };

// Surface et distance courues, sous les clés des filtres du kind veteran.
const ROSTER_KEYS = { sprint: ['turf', 'short'], mile: ['turf', 'mile'], medium: ['turf', 'middle'],
  long: ['turf', 'long'], dirt: ['dirt', 'mile'] };
const GROUND_LABELS = { turf: 'Gazon', dirt: 'Terre' };

export function placeLabel(category, position) {
  return [CATEGORY_LABELS[category] || category, position].filter(Boolean).join(' ');
}

export function findSlot(team, category, position) {
  const block = team?.categories?.find((c) => c.category === category);
  return block?.slots.find((s) => String(s.position) === String(position)) || null;
}

export function rosterKeys(category) {
  return ROSTER_KEYS[category] || [];
}

export function aptitudeFilter(category) {
  const [ground, distance] = rosterKeys(category);
  return ground ? { ground, ground_min: 'A', distance, distance_min: 'A' } : {};
}

export function aptitudeFilterText(category) {
  const [ground] = rosterKeys(category);
  const distance = category === 'dirt' ? 'Mile' : CATEGORY_LABELS[category];
  return `${GROUND_LABELS[ground]} et ${distance} à A ou mieux`;
}

// Places tenues par chaque vétérane : { id: ['Mile 1', …] }.
export function placesOf(team) {
  const out = {};
  for (const block of team?.categories || []) {
    for (const s of block.slots) {
      if (s.veteran) (out[s.veteran.id] ||= []).push(placeLabel(s.category, s.position));
    }
  }
  return out;
}

// Toute la file dans l'ordre voulu quand une ligne monte (-1) ou descend (+1) ; null s'il n'y a rien à déplacer.
export function moved(items, id, step) {
  const from = items.findIndex((i) => i.id === id);
  const to = from + step;
  if (from < 0 || to < 0 || to >= items.length) return null;
  const next = [...items];
  [next[from], next[to]] = [next[to], next[from]];
  return next.map((i) => ({ id: i.id, base_revision: i.revision }));
}

export function firstTodo(team) {
  return team?.queue?.items?.[0] || null;
}

export function runHref(run) {
  return run ? `#/preps/${run.preparation_id}/run/${run.id}` : null;
}

export function duplicateText(d) {
  const places = d.places.map((p) => placeLabel(p.category, p.position));
  return `${d.name || `Personnage ${d.chara_id}`} est sur ${places.length} places : ${places.join(', ')}.`;
}

const plural = (n, word) => `${n} ${word}${n > 1 ? 's' : ''}`;

export function coverageText(c) {
  if (!c || c.veteran_characters === null || c.veteran_characters === undefined) return null;
  return `${plural(c.veteran_characters, 'personnage')} avec une vétérane à A ou mieux, ${c.owned_characters} parmi `
    + 'les umas possédées (aptitudes de base)';
}

export function skillsText(skills) {
  if (!skills) return 'inconnu';
  const parts = [skills.white && plural(skills.white, 'blanc'), skills.gold && plural(skills.gold, 'doré'),
    skills.unique && plural(skills.unique, 'unique'), skills.other && `${skills.other} de rareté inconnue`];
  return parts.filter(Boolean).join(', ') || 'aucun';
}

export function veteranDate(v) {
  return v?.capture?.captured_at || v?.created_at || null;
}

// Vétéranes dont le personnage est inconnu (chara_unknown) : le contrôle des doublons ne les couvre pas.
export function uncheckedText(team) {
  const ids = new Set(team?.chara_unknown || []);
  if (!ids.size) return null;
  const places = team.categories.flatMap((c) => c.slots).filter((s) => s.veteran && ids.has(s.veteran.id))
    .map((s) => placeLabel(s.category, s.position));
  const noReference = team.categories.every((c) => c.coverage?.veteran_characters === null);
  return `Doublon non vérifié pour : ${places.join(', ')} (${noReference ? 'référentiel du jeu non importé'
    : 'carte absente du référentiel'}).`;
}

export const STALE_TEXT = 'L\'équipe a changé entre-temps : la page a été rechargée, recommencez.';

// Révision périmée (409) : phrase pour le joueur ; le message du serveur s'adresse au connecteur.
export function errorForPlayer(error) {
  return error?.status === 409 ? Object.assign(new Error(STALE_TEXT), { status: 409 }) : error;
}

// Une ligne coupée par le serveur, ou une ligne close (servie sans sa raison), se relit entière par line_id.
export function needsFullLine(line) {
  return Boolean(line.reason_cut || line.title_cut || (line.reason === undefined && line.has_reason));
}

export function reasonLabel(line) {
  return line.reason?.trim() || line.reason_cut || line.has_reason ? 'Voir la raison' : 'Modifier';
}

export function changedFields(before, after) {
  return Object.fromEntries(Object.entries(after).filter(([key, value]) => value !== before[key]));
}
