// Team Trials : mise en forme de l'équipe et de la file, sans calcul ni ordre propre à l'écran. Données inventées.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  aptitudeFilter, aptitudeFilterText, coverageText, duplicateText, findSlot, firstTodo, moved, placeLabel, placesOf,
  runHref, skillsText, veteranDate,
} from '../src/screens/trialsModel.js';

const slot = (category, position, id = null) => ({ category, position, veteran: id === null ? null : { id } });
const TEAM = { categories: [
  { category: 'mile', label: 'Mile', slots: [slot('mile', 1, 5), slot('mile', 2), slot('mile', 3, -2)] },
  { category: 'dirt', label: 'Dirt', slots: [slot('dirt', 1, 5), slot('dirt', 2), slot('dirt', 3)] }] };

test('place : catégorie et position, position facultative', () => {
  assert.equal(placeLabel('medium', 2), 'Medium 2');
  assert.equal(placeLabel('dirt', null), 'Dirt');
  assert.equal(placeLabel('inconnue', 1), 'inconnue 1');
});

test('place : retrouvée par son adresse, null si l\'adresse est fausse', () => {
  assert.equal(findSlot(TEAM, 'mile', '3').veteran.id, -2);
  assert.equal(findSlot(TEAM, 'mile', '4'), null);
  assert.equal(findSlot(TEAM, 'galop', '1'), null);
});

test('filtre d\'aptitude : clés du roster, surface et distance de la catégorie', () => {
  assert.deepEqual(aptitudeFilter('sprint'), { ground: 'turf', ground_min: 'A', distance: 'short', distance_min: 'A' });
  assert.deepEqual(aptitudeFilter('medium').distance, 'middle');
  assert.deepEqual(aptitudeFilter('dirt'), { ground: 'dirt', ground_min: 'A', distance: 'mile', distance_min: 'A' });
  assert.equal(aptitudeFilterText('dirt'), 'Terre et Mile à A ou mieux');
  assert.equal(aptitudeFilterText('long'), 'Gazon et Long à A ou mieux');
});

test('places déjà tenues par une vétérane', () => {
  assert.deepEqual(placesOf(TEAM), { 5: ['Mile 1', 'Dirt 1'], '-2': ['Mile 3'] });
  assert.deepEqual(placesOf(null), {});
});

test('file : monter et descendre rendent toute la file dans le nouvel ordre, avec les révisions lues', () => {
  const items = [{ id: 7, revision: 1 }, { id: 3, revision: 4 }, { id: 9, revision: 2 }];
  assert.deepEqual(moved(items, 3, -1), [{ id: 3, base_revision: 4 }, { id: 7, base_revision: 1 },
    { id: 9, base_revision: 2 }]);
  assert.deepEqual(moved(items, 3, 1).map((l) => l.id), [7, 9, 3]);
  assert.equal(moved(items, 7, -1), null);
  assert.equal(moved(items, 9, 1), null);
  assert.equal(moved(items, 1, 1), null);
  assert.deepEqual(items.map((i) => i.id), [7, 3, 9]);
});

test('accueil : la première ligne de la file telle que servie, sans la choisir', () => {
  assert.deepEqual(firstTodo({ queue: { items: [{ id: 2 }, { id: 1 }] } }), { id: 2 });
  assert.equal(firstTodo({ queue: { items: [] } }), null);
  assert.equal(firstTodo(null), null);
});

test('run liée : adresse de sa fiche', () => {
  assert.equal(runHref({ id: 77, preparation_id: 1 }), '#/preps/1/run/77');
  assert.equal(runHref(null), null);
});

test('doublon : un fait, avec les places', () => {
  assert.equal(duplicateText({ chara_id: 1, name: 'Alpha', places: [{ category: 'mile', position: 1 },
    { category: 'dirt', position: 3 }] }), 'Alpha est sur 2 places : Mile 1, Dirt 3.');
  assert.match(duplicateText({ chara_id: 12, name: null, places: [] }), /^Personnage 12 /);
});

test('couverture et skills : des nombres, « inconnu » sans référentiel', () => {
  assert.equal(coverageText({ veteran_characters: 1, owned_characters: 12 }),
    '1 personnage avec une vétérane à A ou mieux, 12 parmi les umas possédées (aptitudes de base)');
  assert.equal(coverageText({ veteran_characters: 0, owned_characters: 0 }).startsWith('0 personnage avec'), true);
  assert.equal(coverageText({ veteran_characters: null, owned_characters: null }), null);
  assert.equal(skillsText({ white: 8, gold: 1, unique: 1, other: 0 }), '8 blancs, 1 doré, 1 unique');
  assert.equal(skillsText({ white: 1, gold: 2, unique: 0, other: 3 }), '1 blanc, 2 dorés, 3 de rareté inconnue');
  assert.equal(skillsText({ white: 0, gold: 0, unique: 0, other: 0 }), 'aucun');
  assert.equal(skillsText(null), 'inconnu');
});

test('date d\'une vétérane : celle de la capture pour une saisie, sinon celle de la run', () => {
  assert.equal(veteranDate({ created_at: '2026-02-01', capture: null }), '2026-02-01');
  assert.equal(veteranDate({ created_at: '2026-02-01', capture: { captured_at: '2026-12-18' } }), '2026-12-18');
});
