// Vocabulaire du contrat des préparations (docs/fr/preparations.md) : kind « preparation », outils prep_*,
// run_compare, cm_brief. Les libellés français viennent du serveur quand il les donne.
export const PREP_KIND = 'preparation';
export const PREP_STATES = { draft: 'brouillon', in_progress: 'en cours', done: 'terminée' };
export const PREP_OPEN_STATES = ['draft', 'in_progress'];
export const ATTACH_LABELS = { candidate: 'candidate', reserve: 'réserve', discarded: 'écarté' };
export const RESULT_LABELS = { met: 'remplie', not_met: 'non remplie', unknown: 'inconnue' };

export function prepTitle(prep) {
  return prep?.title || `Préparation ${prep?.id ?? ''}`;
}

export function prepStateLabel(prep) {
  return prep?.state_label || PREP_STATES[prep?.state] || prep?.state || '';
}

// Nom d'une uma ou d'une carte d'après {name, title} ; identifiant si le référentiel ne l'a pas traduit.
export function cardName(named, id, prefix = 'carte') {
  if (named?.name) return named.title ? `${named.title} ${named.name}` : named.name;
  return `${prefix} ${id ?? '?'}`;
}
