// Textes qui dépendent de l'état : recherche sans résultat, saisies par capture à traiter.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { captureHelp, noResultText } from '../src/messages.js';

test('recherche sans résultat : la famille qui filtre est rappelée', () => {
  assert.equal(noResultText(''), 'Aucun résultat.');
  assert.equal(noResultText('Umas'), 'Aucun résultat dans la famille « Umas », la seule cherchée.');
});

test('saisies par capture : ne renvoie qu\'à des boutons présents', () => {
  const pending = { state: 'pending', candidates: [] };
  const alone = { state: 'unmatched', candidates: [] };
  const paired = { state: 'ambiguous', candidates: [{ veteran_id: 1 }] };
  assert.doesNotMatch(captureHelp([pending]), /C'est elle|Supprimer/);
  assert.doesNotMatch(captureHelp([alone]), /C'est elle/);
  assert.match(captureHelp([alone]), /Supprimer la saisie/);
  assert.match(captureHelp([pending, paired]), /C'est elle/);
  for (const items of [[pending], [alone], [paired], []]) assert.doesNotMatch(captureHelp(items), /choisir ici/);
});
