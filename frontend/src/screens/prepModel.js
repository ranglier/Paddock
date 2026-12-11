// Contrat des préparations (kind « preparation », outils prep_*, run_compare, cm_brief) : voir
// docs/fr/preparations.md. Ce module isole les noms de clés pour que les écrans suivent le contrat en un seul endroit.
export const PREP_KIND = 'preparation';
export const PREP_OPEN_STATES = ['draft', 'active', 'in_progress', 'open'];

export function prepTitle(prep) {
  return prep?.title || `Préparation ${prep?.id ?? ''}`;
}

export function prepStateLabel(prep) {
  return prep?.state_label || prep?.state || '';
}
