// Textes qui dépendent de l'état de l'écran (testés par tests/messages.test.mjs).

// Recherche sans résultat ; family : libellé de la famille qui filtre, vide si toutes sont cherchées.
export function noResultText(family) {
  return family ? `Aucun résultat dans la famille « ${family} », la seule cherchée.` : 'Aucun résultat.';
}

// Aide des saisies par capture : ne cite un bouton que si une saisie au moins le montre (capture.jsx, CaptureItem).
export function captureHelp(items) {
  const list = items || [];
  const base = 'Remplacées automatiquement au prochain import par la vétérane de même signature (carte, score, stats, '
    + 'aptitudes, skills).';
  if (list.some((i) => i.candidates?.length)) {
    return `${base} Sinon, « C'est elle » désigne la bonne vétérane parmi celles proposées.`;
  }
  if (list.some((i) => i.state !== 'pending')) {
    return `${base} Aucune vétérane importée à proposer pour l'instant : rien à choisir ; « Supprimer la saisie » `
      + 'retire une saisie devenue inutile.';
  }
  return `${base} Rien à faire d'ici là.`;
}
