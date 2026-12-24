// Relevés de course et « face au peloton » (docs/fr/releves-course.md) : mise en phrases de ce que sert le serveur.
// Des faits : l'écart se lit, il ne se commente pas ; ce qui n'a pas été lu est dit « non relevé ».
// Testé par tests/raceModel.test.mjs.
import { cardName } from './prepModel.js';

const STATS = ['speed', 'stamina', 'power', 'guts', 'wiz'];
const STYLES = { front: 'Front', pace: 'Pace', late: 'Late', end: 'End' };
const ROLES = { ace: 'as', debuffer: 'débuffeuse', unknown: 'rôle inconnu' };
const ACTIVATIONS = { seen: 'vu se déclencher', not_seen: 'non vu' };

const count = (n, word) => `${n} ${word}${n > 1 ? 's' : ''}`;
const place = (n) => (n === 1 ? '1re' : `${n}e`);
const number = (n) => String(n).replace('.', ',');
const range = (s) => (s.min === s.max ? String(s.min) : `${s.min} à ${s.max}, milieu ${number(s.median)}`);
const known = (v) => v !== null && v !== undefined;

// Vétérane retenue pour la run, si elle est seule : sinon aucune valeur, plutôt qu'un choix.
function onlyCandidate(run) {
  const kept = (run.veterans || []).filter((a) => a.label === 'candidate' && a.veteran);
  return kept.length === 1 ? kept[0].veteran : null;
}

// Une ligne par stat qui a une cible (nombre de fiches seulement s'il diffère du total) ; vide sans fiche
// adverse, et pour une run parent (elle ne court pas le CM).
export function fieldLines(run, opponents) {
  if (!opponents?.count || run.kind === 'parent') return [];
  const own = onlyCandidate(run)?.stats;
  return STATS.filter((stat) => known(run.stat_targets?.[stat])).map((stat) => {
    const seen = opponents[stat];
    return { stat, text: [
      known(own?.[stat]) && `candidate ${own[stat]}`,
      `cible ${run.stat_targets[stat]}`,
      seen ? `adverses ${range(seen)}` : 'adverses : non relevé',
      seen && seen.count !== opponents.count && count(seen.count, 'fiche'),
    ].filter(Boolean).join(' · ') };
  });
}

// Une seule fois, sous les lignes : provenance (et ce qui la distingue de la cible), nombre de fiches, biais.
export function fieldCaption(opponents) {
  const origin = opponents.same_preparation ? opponents.from : `${opponents.from} (${opponents.note})`;
  const excluded = opponents.by_role_excluded?.debuffer;
  return `Adverses : ${origin} · ${count(opponents.count, 'fiche')} · ${opponents.bias}${excluded ? ` (${excluded})`
    : ''}`;
}

// Toutes les entrées, page après page : fetchPage(offset) rend { items, next_offset }.
export async function allEntries(fetchPage) {
  const items = [];
  for (let offset = 0; offset !== null;) {
    const page = await fetchPage(offset);
    items.push(...page.items);
    offset = page.next_offset ?? null;
  }
  return items;
}

export function entryCounts(e) {
  const sheets = e.opponents_total ? count(e.opponents_total, 'fiche') : 'aucune fiche';
  if (!e.races_known) return `résultats non relevés · ${sheets}`;
  const races = `${count(e.races_known, 'course')} relevée${e.races_known > 1 ? 's' : ''}`;
  return `${count(e.wins, 'victoire')} sur ${races} · ${sheets}`;
}

export function raceFacts(race) {
  const winner = race.winner_card_id && `gagnante ${cardName(race.winner_uma, race.winner_card_id, 'uma')}`;
  const style = STYLES[race.winner_style];
  return [
    race.won === true ? 'victoire' : race.won === false ? 'défaite' : 'résultat non relevé',
    winner ? [winner, style].filter(Boolean).join(', ') : style && `gagnante ${style}`,
    race.time,
  ].filter(Boolean).join(' · ');
}

export function teamText(race) {
  return (race.team || []).map((r) => `${cardName(r.uma, r.card_id, 'uma')} ${known(r.place) ? place(r.place)
    : 'place non relevée'}`).join(', ');
}

export function opponentFacts(o) {
  return [
    ROLES[o.role] || o.role, STYLES[o.style], o.race && `course ${o.race}`, o.place && place(o.place), o.rank,
    o.rank_score && `score ${String(o.rank_score).replace(/\B(?=(\d{3})+$)/g, ' ')}`,
    o.scenario_id && (o.scenario?.name || `scénario ${o.scenario_id}`),
  ].filter(Boolean).join(' · ');
}

export function skillFacts(o) {
  const line = (s, unique) => ({ id: s.skill_id, name: s.name || `skill ${s.skill_id}`,
    state: `${unique ? 'unique, ' : ''}${ACTIVATIONS[s.activation] || 'non relevé'}` });
  return [...(o.unique ? [line(o.unique, true)] : []), ...(o.skills || []).map((s) => line(s, false))];
}
