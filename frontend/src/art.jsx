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

// Nouveaux essais après un échec. Le serveur plafonne ses téléchargements (docs/fr/images.md) : une liste longue
// dépasse le plafond par minute, la réponse est alors un refus provisoire et non une absence. Le navigateur ne dit
// pas lequel des deux : on réessaie donc quelques fois, d'abord après un peu plus d'une minute, puis on s'arrête.
// Une image réellement absente ne coûte rien au serveur (sa réponse reste en cache du navigateur une heure).
export const RETRY_DELAYS = [65, 130, 300, 600];

export function retryDelay(attempt, jitter = Math.random()) {
  const base = RETRY_DELAYS[attempt];
  return base === undefined ? null : Math.round((base + jitter * 15) * 1000);
}

// Image en chargement différé, dimensions réservées par la classe (aucun saut de mise en page). Repli neutre si elle
// manque ou échoue : forme grise avec l'initiale (ou `mark`) en petit format ; rien du tout en grand format. Le
// repli est remplacé par l'image dès qu'un nouvel essai aboutit.
export function Art({ kind, id, name, size = 'sm', mark }) {
  const variant = SIZES[size] || 'thumb';
  const url = artUrl(kind, id, variant);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => { setFailed(false); setAttempt(0); }, [url]);
  useEffect(() => {
    if (!url || !failed) return undefined;
    const delay = retryDelay(attempt);
    if (delay === null) return undefined;
    const timer = setTimeout(() => { setAttempt((n) => n + 1); setFailed(false); }, delay);
    return () => clearTimeout(timer);
  }, [url, failed, attempt]);
  if (!url || failed) {
    if (size === 'lg') return null;
    return (
      <span className={`art art-${size} art-empty`} role="img" aria-label={name || 'Illustration absente'}>
        <span aria-hidden="true">{mark || initialOf(name)}</span>
      </span>
    );
  }
  return (
    <img key={attempt} className={`art art-${size}`} src={url} alt={name || ''} loading="lazy" decoding="async"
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

// Résultat de recherche ou épingle : { kind, id, label } seulement. uma, support_card et leurs versions possédées ont
// pour id celui de la carte ; un vétéran n'a que son libellé de recherche (« Vétéran n (carte m) : nom »), d'où la
// carte est lue (repli par l'initiale si le libellé change). Les autres familles n'ont pas d'illustration : null.
const VETERAN_CARD = /\(carte (\d+)\)/;

export function hasArt(kind) {
  return ['uma', 'owned_uma', 'support_card', 'owned_support', 'veteran'].includes(kind);
}

export function EntityArt({ kind, id, label, size = 'sm' }) {
  const text = String(label || '');
  const name = text.includes(' : ') ? text.slice(text.indexOf(' : ') + 3) : text;
  if (kind === 'uma' || kind === 'owned_uma') return <UmaArt cardId={id} name={name} size={size} />;
  if (kind === 'support_card' || kind === 'owned_support') return <SupportArt id={id} name={name} size={size} />;
  if (kind === 'veteran') return <UmaArt cardId={text.match(VETERAN_CARD)?.[1]} name={name} size={size} />;
  return null;
}

// Case d'un deck (grille .deck-grid) : vignette md, nom du personnage sur deux lignes, tenue en gris sur une ligne
// (« [Tenue] Nom » est coupé pour que le nom reste lisible), puis children (niveau, limit breaks, type).
// borrowed : carte à emprunter, vignette cernée de rose comme dans le jeu.
export function DeckTile({ id, name, borrowed, children }) {
  const full = String(name || '');
  const parts = full.match(/^\s*(\[[^\]]*\])\s*(.+)$/);
  return (
    <li className={borrowed ? 'deck-borrowed' : undefined}>
      <a href={`#/ref/support_card/${id}`} title={full}>
        <SupportArt id={id} name={full} size="md" />
        <span className="deck-name">{parts ? parts[2] : full}</span>
      </a>
      {parts && <span className="deck-title">{parts[1]}</span>}
      {children}
    </li>
  );
}
