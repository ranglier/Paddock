// Fiche de run : ce que montrent « Lancer la run », « Acheter les skills » et l'accueil. Données inventées.
import assert from 'node:assert/strict';
import { beforeEach, test } from 'node:test';
import {
  buyList, conditionMarks, conditionText, eventHint, eventNote, homePreps, lendersOf, readBought, runTitles,
  settledPreps, splitCardName, uniqueChain, writeBought,
} from '../src/screens/runModel.js';
import { setStorageAccount } from '../src/storage.js';

const flags = (position = [], other = []) => ({ depends_on_position: position, depends_on_other_runner: other,
  random_point: [], position_in_all_cases: position.length > 0, other_runner_in_all_cases: other.length > 0 });

beforeEach(() => {
  const data = new Map();
  globalThis.window = { localStorage: { getItem: (k) => data.get(k) ?? null,
    setItem: (k, v) => data.set(k, String(v)), removeItem: (k) => data.delete(k) } };
  setStorageAccount(1);
});

test('prêteurs : le principal puis les remplaçants, un par ligne, le prêteur utilisé marqué', () => {
  const rows = lendersOf({ parents: {
    borrowed: { lender_id: '11', lender_name: 'Alpha', card_id: 5, uma: { name: 'Uma A' }, score: 18000,
      description: 'texte', chosen_lender_id: '22',
      alternates: [{ lender_id: '22', lender_name: 'Beta', score: 17000, affinity: 151, note: 'si plein' }] },
    affinity: { available: true, exact: true, value: 160 } } });
  assert.deepEqual(rows.map((r) => [r.id, r.name, r.score, r.affinity, r.main, r.chosen]),
    [['11', 'Alpha', 18000, '160', true, false], ['22', 'Beta', 17000, '151', false, true]]);
  assert.equal(rows[0].uma, 'Uma A');
  assert.equal(rows[1].uma, null);
  assert.equal(rows[1].note, 'si plein');
});

test('prêteurs : l\'affinité calculée va au prêteur utilisé, jamais au principal', () => {
  const borrowed = { lender_id: '11', chosen_lender_id: '22', alternates: [{ lender_id: '22', affinity: 151 }] };
  const lender = { lender_id: '22', role: 'alternate' };
  const shown = (affinity) => lendersOf({ parents: { borrowed, affinity } }).map((r) => r.affinity);
  assert.deepEqual(shown({ available: true, exact: true, value: 149, lender }), [null, '149']);
  assert.deepEqual(shown({ available: false, missing: ['x'], lender }), [null, '151']);
});

test('prêteurs : une run enregistrée avant les champs structurés se complète par le relevé gardé', () => {
  const [row, ...rest] = lendersOf({ parents: {
    borrowed: { lender_id: '11', description: 'texte', lender: { name: 'Relevé', parent_rank: 18294,
      date: '2026-12-19T05:00:00Z' } },
    affinity: { available: true, exact: false, min: 140, max: 160 } } });
  assert.deepEqual([row.name, row.score, row.affinity, row.fromReading, rest.length],
    ['Relevé', 18294, '140 à 160', true, 0]);
});

test('prêteurs : score saisi gardé, relevé différent signalé ; rien sans parent emprunté', () => {
  const [row] = lendersOf({ parents: { borrowed: { lender_id: '11', score: 18000,
    lender: { name: 'Relevé', parent_rank: 18294 } } } });
  assert.deepEqual([row.score, row.readScore, row.affinity], [18000, 18294, null]);
  assert.deepEqual(lendersOf({ parents: { owned: null, borrowed: null } }), []);
  assert.deepEqual(lendersOf({}), []);
});

test('repères de condition : le fait seulement, rien si inconnu', () => {
  assert.deepEqual(conditionMarks({ flags: flags(['order_rate']) }), ['dépend de la position']);
  assert.deepEqual(conditionMarks({ flags: flags([], ['near_count']) }), ['dépend d\'une autre coureuse']);
  assert.deepEqual(conditionMarks({ flags: flags(['bashin_diff_behind'], ['bashin_diff_behind']) }),
    ['dépend de la position', 'dépend d\'une autre coureuse']);
  assert.deepEqual(conditionMarks({ flags: { ...flags(['order_rate'], ['near_count']), position_in_all_cases: false,
    other_runner_in_all_cases: false } }),
  ['dépend de la position dans un des cas', 'dépend d\'une autre coureuse dans un des cas']);
  assert.deepEqual(conditionMarks({ flags: flags() }), []);
  assert.deepEqual(conditionMarks({ flags: null }), []);
  assert.deepEqual(conditionMarks({}), []);
});

const chain = (changes = {}) => ({ unique: 'Unique A', counter: 'activate_count_heal', needs: 3, planned: 3,
  planned_max: 3, spare: 0, counted_skills: [{ skill_id: 1, name: 'Un', position_dependent: true },
    { skill_id: 2, name: 'Deux', position_dependent: false },
    { skill_id: 3, name: 'Trois', position_dependent: false }],
  position_dependent: ['Un'], counts: { position: 1 }, wit_only_chance: 0.774, wit_used: 1100, ignores: 'position',
  conditions: ['activate_count_heal>=3'], ...changes });
const line = (changes) => uniqueChain(chain(changes)).line;

test('chaîne de l\'unique : une ligne de faits', () => {
  assert.equal(line(), 'Unique : 3 récupérations demandées, 3 prévues, dont 1 dépend de la position');
  assert.equal(line({ needs: 1, planned: 0, planned_max: 0, counts: {} }),
    'Unique : 1 récupération demandée, 0 prévue');
  assert.equal(uniqueChain(null), null);
  assert.equal(uniqueChain(undefined), null);
});

test('chaîne de l\'unique : une liste au choix ne passe pas pour prévue', () => {
  assert.equal(line({ planned: 1, spare: -2, counts: {} }),
    'Unique : 3 récupérations demandées, 1 prévue d\'office, jusqu\'à 3 selon une liste au choix');
  assert.equal(line({ planned: 1, spare: -2 }), 'Unique : 3 récupérations demandées, 1 prévue d\'office, '
    + 'jusqu\'à 3 selon une liste au choix ; sur ces 3, 1 dépend de la position');
});

test('chaîne de l\'unique : position et comptes servis, rien de déduit de la liste tronquée', () => {
  assert.equal(line({ planned: 14, planned_max: 14, counts: { position: 2 }, counted_skills: [] }),
    'Unique : 3 récupérations demandées, 14 prévues, dont 2 dépendent de la position');
  assert.equal(line({ counts: { position: 1, position_some_cases: 1, position_unknown: 1, unverified: 1 } }),
    'Unique : 3 récupérations demandées, 3 prévues, dont 1 dépend de la position, 1 en dépend dans un des cas, '
      + '1 à la condition inconnue, 1 au compte non établi');
  assert.equal(line({ counts: { position_some_cases: 1 } }),
    'Unique : 3 récupérations demandées, 3 prévues, dont 1 dépend de la position dans un des cas');
  assert.equal(line({ counts: { position_unknown: 1 } }),
    'Unique : 3 récupérations demandées, 3 prévues, dont 1 à la condition inconnue');
});

test('chaîne de l\'unique : branches alternatives et autres compteurs', () => {
  assert.equal(line({ needs: null, needs_by_case: [3, 1], spare: null, counts: {} }),
    'Unique : récupérations demandées selon le cas : 3 ou 1 ; 3 prévues');
  assert.equal(line({ needs: null, needs_by_case: [3, 1], in_all_cases: false, spare: null, counts: {} }),
    'Unique : récupérations demandées selon le cas : 3 ou 1, pas dans tous les cas ; 3 prévues');
  assert.equal(line({ in_all_cases: false, spare: null, counts: {} }),
    'Unique : 3 récupérations demandées dans un des cas, 3 prévues');
  const other = { other_counters: [{ counter: 'activate_count_start', needs: 1 }], counts: {} };
  assert.equal(line(other), 'Unique : 3 récupérations demandées, 3 prévues ; d\'autres déclenchements sont demandés');
  const none = { planned: null, planned_max: null, spare: null, counted_skills: [], counts: {} };
  assert.equal(line({ counter: 'activate_count_middle', needs: 1, ...none }),
    'Unique : 1 déclenchement de skill demandé, nombre prévu non établi');
});

test('chaîne de l\'unique : termes non lus', () => {
  const raw = { unparsed: ['x==1'], counts: {} };
  assert.equal(line(raw), 'Unique : 3 récupérations demandées, 3 prévues ; condition non lue en entier');
  assert.equal(line({ ...raw, needs: null, spare: null }),
    'Unique : nombre de récupérations demandé non lu, 3 prévues');
});

test('chaîne de l\'unique : détail des skills et de la chance', () => {
  const out = uniqueChain(chain({ counted_skills: [
    { skill_id: 1, name: 'Un', position_dependent: true, position_in_all_cases: false, unverified: true },
    { skill_id: 2, name: 'Deux', position_dependent: null, choice: true }], planned_max: 14,
  other_counters: [{ counter: 'activate_count_start', needs: 1 },
    { counter: 'activate_count_end', needs: null, needs_by_case: [2, 1] }],
  unparsed: ['x==1'], unverified: 'effet mixte : Un' }));
  assert.deepEqual(out.skills, [{ id: 1, name: 'Un', marks: ['dépend de la position dans un des cas',
    'compte non établi'] }, { id: 2, name: 'Deux', marks: ['condition inconnue', 'liste au choix'] }]);
  assert.equal(out.more, 12);
  assert.deepEqual(out.conditions, ['activate_count_heal>=3']);
  assert.deepEqual(out.notes, [
    '3 skills donnés partent tous dans 77 % des cas, au seul test de Wit (cible 1100) : estimation, la position '
      + 'n\'est pas prise en compte.',
    'Aussi demandé : activate_count_start (1), activate_count_end (2 ou 1 selon le cas).', 'Non lu : x==1.',
    'Non établi : effet mixte : Un.']);
  assert.deepEqual(uniqueChain(chain({ wit_only_chance: null })).notes, []);
});

test('condition lisible : précondition et blocs, tels que servis', () => {
  assert.deepEqual(conditionText({ conditions: [{ precondition: null, condition: 'order==1' },
    { precondition: 'phase==1', condition: 'order>2' }] }), ['order==1', 'phase==1 puis order>2']);
  assert.deepEqual(conditionText({ conditions: null }), []);
});

test('achats : ordre des rangs, coût, skills de la règle marqués, raisons à part', () => {
  const list = buyList({
    keep_rule: [{ type: 'skills_all', skill_ids: [2] }, { type: 'stat_min', stat: 'speed', min: 1 }],
    purchases: [
      { category: 'b', label: 'Second', rank: 2, reason: '', skills: [{ skill_id: 3, name: 'Trois', note: '' }] },
      { category: 'a', label: '', rank: 1, reason: 'parce que', skills: [
        { skill_id: 2, name: 'Deux', note: 'dès que possible', need_skill_point: 160 }] }] });
  assert.deepEqual(list.map((c) => c.title), ['a', 'Second']);
  assert.deepEqual(list[0].skills.map((s) => [s.id, s.name, s.cost, s.inRule]), [[2, 'Deux', 160, true]]);
  assert.deepEqual(list[0].why, ['parce que', 'Deux : dès que possible']);
  assert.deepEqual([list[1].why, list[1].skills[0].cost, list[1].skills[0].inRule], [[], null, false]);
  assert.deepEqual(buyList({}), []);
});

test('coches : gardées par compte et par run', () => {
  writeBought(77, { 2: true, 3: false });
  assert.deepEqual(readBought(77), { 2: true });
  assert.deepEqual(readBought(78), {});
  setStorageAccount(2);
  assert.deepEqual(readBought(77), {});
  setStorageAccount(1);
  writeBought(77, {});
  assert.deepEqual(readBought(77), {});
  globalThis.window.localStorage.setItem('paddock:1:bought.77', '"abîmé"');
  assert.deepEqual(readBought(77), {});
});

test('coches : gardées en mémoire quand le stockage est refusé', () => {
  const refuse = () => { throw new Error('stockage refusé'); };
  globalThis.window = { localStorage: { getItem: refuse, setItem: refuse, removeItem: refuse } };
  writeBought(90, { 2: true });
  assert.deepEqual(readBought(90), { 2: true });
  setStorageAccount(2);
  assert.deepEqual(readBought(90), {});
  setStorageAccount(1);
  writeBought(90, {});
  assert.deepEqual(readBought(90), {});
});

test('accueil : préparations montrées, celles qui ne le sont pas comptées', () => {
  const list = (total, ...ids) => ({ total, items: ids.map((id) => ({ id })) });
  assert.deepEqual(homePreps(list(7, 1, 2), list(3, 9)), { shown: [{ id: 1 }, { id: 2 }], hidden: 8 });
  assert.deepEqual(homePreps(list(0), list(3, 9)), { shown: [{ id: 9 }], hidden: 2 });
  assert.deepEqual(homePreps(list(0), list(0)), { shown: [], hidden: 0 });
});

test('accueil : une préparation illisible n\'empêche pas de montrer les autres', () => {
  const error = new Error('panne');
  assert.deepEqual(settledPreps([{ id: 1 }, { id: 2 }], [{ status: 'rejected', reason: error },
    { status: 'fulfilled', value: { id: 2, title: 'B' } }]),
  [{ prep: { id: 1 }, error }, { prep: { id: 2 }, tree: { id: 2, title: 'B' } }]);
});

test('titres : deux runs de même nom se distinguent, une run sans nom a son numéro', () => {
  assert.deepEqual(runTitles([{ id: 1, label: 'Run A' }, { id: 2, label: 'Run B' }]), ['Run A', 'Run B']);
  assert.deepEqual(runTitles([{ id: 1, label: 'Run A' }, { id: 2, label: 'Run A ' }, { id: 3, label: '' }]),
    ['Run A (n° 1)', 'Run A (n° 2)', 'Run 3']);
});

test('nom de carte : tenue et personnage séparés', () => {
  assert.deepEqual(splitCardName('[Tenue] Nom Long'), { title: '[Tenue]', name: 'Nom Long' });
  assert.deepEqual(splitCardName('Nom seul'), { title: null, name: 'Nom seul' });
});

test('indice possible par événement : cartes du deck nommées, jamais une promesse, rien sans donnée', () => {
  const run = { deck: [{ support_card_id: 1, name: '[Tenue] Alpha' }, { support_card_id: 2, name: '[Robe] Beta' }],
    event_hints: { state: 'fetched', source: 'GameTora', status: 'guide', read_at: '2026-12-24T10:00:00Z',
      skills: [{ skill_id: 7, cards: [1] }, { skill_id: 8, cards: [1, 2] }] } };
  const one = eventHint(run, 7);
  assert.equal(one.label, 'indice possible par événement');
  assert.deepEqual(one.cards, [{ id: 1, name: '[Tenue] Alpha' }]);
  assert.equal(eventHint(run, 8).cards.length, 2);
  assert.match(one.note, /GameTora/);
  assert.match(one.note, /guide/);
  assert.doesNotMatch(one.label + one.note, /donne /);
  assert.equal(eventHint(run, 9), null);
  assert.equal(eventHint({ deck: [], event_hints: { state: 'not_fetched', skills: null } }, 7), null);
  assert.equal(eventHint({}, 7), null);
});

test('événements de carte : jamais relevés ou liste raccourcie, une ligne le dit', () => {
  assert.equal(eventNote({ event_hints: { state: 'not_fetched', skills: null } }),
    'Événements de carte non renseignés.');
  assert.equal(eventNote({ event_hints: { state: 'fetched', skills: [{ skill_id: 1, cards: [2] }], skills_total: 9,
    trimmed: 'texte du serveur' } }),
  'Indices possibles par événement montrés pour 1 skill sur 9 ; les autres sont sur leur fiche.');
  assert.equal(eventNote({ event_hints: { state: 'fetched', skills: [], skills_total: 0, trimmed: null } }), null);
  assert.equal(eventNote({}), null);
});
