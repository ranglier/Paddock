// Relevés de course et « face au peloton » : mise en phrases, sans jugement. Données inventées.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  biasText, entryCounts, fieldLines, fieldOrigin, opponentFacts, raceFacts, skillFacts, teamText,
} from '../src/screens/raceModel.js';

const block = { from: 'Coupe inventée, 2000 m', same_preparation: true, count: 12,
  guts: { min: 573, median: 775, max: 999, count: 12 }, speed: { min: 1100, median: 1150.5, max: 1200, count: 1 },
  power: null, bias: 'fiches ouvertes par le joueur ; débuffeuses exclues', by_role_excluded: { debuffer: 2 } };
const run = { kind: 'build', stat_targets: { guts: 400, speed: 1200, power: 900 }, veterans: [] };

test('une ligne par stat qui a une cible, dans l\'ordre des stats', () => {
  assert.deepEqual(fieldLines(run, block), [
    { stat: 'speed', text: 'cible 1200 · adverses 1100 à 1200, milieu 1150,5 · 1 fiche · Coupe inventée, 2000 m' },
    { stat: 'power', text: 'cible 900 · adverses : non relevé' },
    { stat: 'guts', text: 'cible 400 · adverses 573 à 999, milieu 775 · 12 fiches · Coupe inventée, 2000 m' }]);
});

test('valeur unique : pas de fausse fourchette', () => {
  const one = { ...block, guts: { min: 640, median: 640, max: 640, count: 1 } };
  assert.equal(fieldLines({ ...run, stat_targets: { guts: 400 } }, one)[0].text,
    'cible 400 · adverses 640 · 1 fiche · Coupe inventée, 2000 m');
});

test('la valeur de la candidate précède quand une seule vétérane est retenue', () => {
  const vet = (label, guts) => ({ label, veteran: { stats: { guts } } });
  const only = { ...run, stat_targets: { guts: 400 }, veterans: [vet('reserve', 1), vet('candidate', 389)] };
  assert.match(fieldLines(only, block)[0].text, /^candidate 389 · cible 400 · adverses/);
  const two = { ...only, veterans: [vet('candidate', 389), vet('candidate', 404)] };
  assert.match(fieldLines(two, block)[0].text, /^cible 400/);
});

test('rien sans fiche, sans cible, ou pour une run parent', () => {
  assert.deepEqual(fieldLines(run, null), []);
  assert.deepEqual(fieldLines(run, undefined), []);
  assert.deepEqual(fieldLines(run, { ...block, count: 0 }), []);
  assert.deepEqual(fieldLines({ ...run, stat_targets: {} }, block), []);
  assert.deepEqual(fieldLines({ ...run, kind: 'parent' }, block), []);
});

test('biais et provenance toujours écrits', () => {
  assert.equal(biasText(block), 'fiches ouvertes par le joueur ; débuffeuses exclues (2)');
  assert.equal(biasText({ ...block, by_role_excluded: { debuffer: 0 } }),
    'fiches ouvertes par le joueur ; débuffeuses exclues');
  assert.equal(fieldOrigin(block), null);
  assert.equal(fieldOrigin({ ...block, same_preparation: false, note: 'autre préparation, même distance' }),
    'D\'après Coupe inventée, 2000 m : autre préparation, même distance');
});

test('compte d\'une entrée : victoires relevées sur courses relevées', () => {
  const e = { races_total: 5, races_known: 3, wins: 1, opponents_total: 8 };
  assert.equal(entryCounts(e), '1 victoire sur 3 courses relevées · 8 fiches');
  assert.equal(entryCounts({ ...e, wins: 0, races_known: 1, opponents_total: 1 }),
    '0 victoire sur 1 course relevée · 1 fiche');
  assert.equal(entryCounts({ ...e, races_known: 0, wins: 0 }), 'résultats non relevés · 8 fiches');
  assert.equal(entryCounts({ races_total: 0, races_known: 0, wins: 0, opponents_total: 0 }),
    'résultats non relevés · aucune fiche');
});

test('course : résultat, gagnante, temps, équipe ; ce qui manque est dit « non relevé »', () => {
  const race = { number: 1, won: true, time: '2:01.3', winner_card_id: 5, winner_uma: { name: 'Uma A' },
    winner_style: 'pace', team: [{ card_id: 5, uma: { name: 'Uma A' }, place: 1 }, { card_id: 6, uma: null, place: 7 },
      { card_id: 7, uma: { name: 'Uma C' }, place: null }] };
  assert.equal(raceFacts(race), 'victoire · gagnante Uma A, Pace · 2:01.3');
  assert.equal(teamText(race), 'Uma A 1re, uma 6 7e, Uma C place non relevée');
  assert.equal(raceFacts({ number: 2, won: false, team: [] }), 'défaite');
  assert.equal(raceFacts({ number: 3, won: null, team: [] }), 'résultat non relevé');
  assert.equal(teamText({ team: [] }), '');
});

test('fiche adverse : seuls les faits relevés', () => {
  assert.equal(opponentFacts({ role: 'debuffer', style: 'late', race: 2, place: 3, rank: 'SS+', rank_score: 14000,
    scenario_id: 1, scenario: { name: 'Scénario inventé' } }),
  'débuffeuse · Late · course 2 · 3e · SS+ · score 14 000 · Scénario inventé');
  assert.equal(opponentFacts({ role: 'unknown', style: null, race: null, place: null }), 'rôle inconnu');
});

test('skills : vu, non vu et non relevé restent distincts, l\'unique en tête', () => {
  assert.deepEqual(skillFacts({ unique: { skill_id: 1, name: 'U', activation: 'seen' },
    skills: [{ skill_id: 2, name: null, activation: 'not_seen' }, { skill_id: 3, name: 'C', activation: null }] }),
  [{ id: 1, name: 'U', state: 'unique, vu se déclencher' }, { id: 2, name: 'skill 2', state: 'non vu' },
    { id: 3, name: 'C', state: 'non relevé' }]);
});
