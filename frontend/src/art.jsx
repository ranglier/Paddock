// Illustrations des umas et des cartes support (docs/fr/images.md), servies par Paddock seul, derrière la session :
// GET /api/art/{kind}/{id}/{variant}. Le navigateur ne charge jamais d'image depuis un autre site.
// Mode d'emploi : docs/fr/interface.md, section « Illustrations ».
import { useEffect, useState } from 'react';

// Taille affichée -> variante demandée. sm et md : vignette (liste), lg : grande image (en tête de fiche).
const SIZES = { sm: 'thumb', md: 'thumb', lg: 'full' };

export function artUrl(kind, id, variant = 'thumb') {
  const n = Number(id);
  if (!Number.isInteger(n) || n <= 0 || !['uma', 'support_card'].includes(kind)) return null;
  return `/api/art/${kind}/${n}/${variant === 'full' ? 'full' : 'thumb'}`;
}

// Initiale du nom, sans le titre entre crochets qui le précède (« [Titre] Nom » -> « N »).
function initialOf(name) {
  const text = String(name || '').replace(/^\s*\[[^\]]*\]\s*/, '');
  const letter = text.match(/[\p{L}\p{N}]/u);
  return letter ? letter[0].toUpperCase() : '?';
}

// Image en chargement différé, dimensions réservées par la classe (aucun saut de mise en page). Repli neutre si elle
// manque ou échoue : forme grise avec l'initiale (ou `mark`) en petit format ; rien du tout en grand format.
export function Art({ kind, id, name, size = 'sm', mark }) {
  const variant = SIZES[size] || 'thumb';
  const url = artUrl(kind, id, variant);
  const [failed, setFailed] = useState(false);
  useEffect(() => { setFailed(false); }, [url]);
  if (!url || failed) {
    if (size === 'lg') return null;
    return (
      <span className={`art art-${size} art-empty`} role="img" aria-label={name || 'Illustration absente'}>
        <span aria-hidden="true">{mark || initialOf(name)}</span>
      </span>
    );
  }
  return (
    <img className={`art art-${size}`} src={url} alt={name || ''} loading="lazy" decoding="async"
      onError={() => setFailed(true)} />
  );
}

// Uma : cardId = identifiant de la carte d'uma (champ `id` du kind uma, `card_id` d'une uma possédée ou d'un vétéran).
export function UmaArt({ cardId, name, size = 'sm' }) {
  return <Art kind="uma" id={cardId} name={name} size={size} />;
}

// Carte support : id = identifiant de la carte (champ `id` du kind support_card, `support_card_id` d'une carte
// possédée). mark : repli facultatif à la place de l'initiale (par exemple l'abréviation du type).
export function SupportArt({ id, name, size = 'sm', mark }) {
  return <Art kind="support_card" id={id} name={name} size={size} mark={mark} />;
}
