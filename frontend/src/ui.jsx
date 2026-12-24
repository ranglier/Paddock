// Briques d'interface partagées par les écrans : chargement, erreurs, fraîcheur, noms, étoiles, tableaux.
import { useCallback, useEffect, useRef, useState } from 'react';
import { formatAge, formatDate } from './api.js';

// Charge une donnée au montage et quand deps change ; reload() relance. Une réponse périmée est ignorée.
export function useLoad(fn, deps) {
  const [state, setState] = useState({ loading: true, data: null, error: null });
  const counter = useRef(0);
  const reload = useCallback(async () => {
    const ticket = ++counter.current;
    setState((s) => ({ ...s, loading: true, error: null }));
    try {
      const data = await fn();
      if (ticket === counter.current) setState({ loading: false, data, error: null });
    } catch (error) {
      if (ticket === counter.current) setState({ loading: false, data: null, error });
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => { reload(); }, [reload]);
  return { ...state, reload, setData: (data) => setState((s) => ({ ...s, data })) };
}

export function Loading({ label = 'Chargement…' }) {
  return <p className="muted" role="status">{label}</p>;
}

// Message d'erreur adapté : réseau, fonction absente du serveur, refus, erreur métier.
export function ErrorBox({ error, onRetry }) {
  if (!error) return null;
  let text = error.message || String(error);
  if (error.status === 0) text = 'Serveur injoignable. Vérifiez la connexion du téléphone, puis réessayez.';
  else if (error.status === 404 && /inconnu|not found|^Erreur 404$/i.test(text)) {
    text = `Fonction indisponible sur ce serveur (${text}). Elle arrivera avec une mise à jour de Paddock.`;
  } else if (error.status === 403) text = `Accès refusé : ${text}`;
  return (
    <div className="notice error" role="alert">
      <p>{text}</p>
      {onRetry && <button type="button" className="small" onClick={onRetry}>Réessayer</button>}
    </div>
  );
}

export function Empty({ children }) {
  return <p className="muted empty">{children}</p>;
}

// État standard d'un bloc chargé : chargement, erreur, ou contenu.
export function Loaded({ load, children }) {
  if (load.error) return <ErrorBox error={load.error} onRetry={load.reload} />;
  if (load.loading && !load.data) return <Loading />;
  return children(load.data);
}

// Fraîcheur d'une donnée : date du dernier import, âge ; « jamais importé » en ambre.
export function Fresh({ label, at, extra }) {
  return (
    <p className="fresh small">
      {label && <span>{label} : </span>}
      {at ? (
        <span>import du {formatDate(at)} <span className="muted">({formatAge(at)})</span></span>
      ) : <span className="warning">jamais importé</span>}
      {extra && <span className="muted"> · {extra}</span>}
    </p>
  );
}

export function freshnessAt(freshness) {
  return freshness?.last_import_at ?? freshness?.imported_at ?? null;
}

// Nom traduit s'il est fourni par le serveur, sinon l'identifiant. idKey : clé de l'identifiant (card_id…).
export function nameOf(obj, idKey = 'id', fallback = '') {
  if (obj === null || obj === undefined) return fallback;
  if (typeof obj !== 'object') return `${fallback}${fallback ? ' ' : ''}${obj}`;
  const base = idKey.replace(/_id$/, '');
  for (const key of [`${base}_name`, `${base}_label`, 'name', 'label']) {
    if (obj[key]) return obj[key];
  }
  const id = obj[idKey] ?? obj.id;
  return `${fallback}${fallback ? ' ' : ''}${id ?? '?'}`;
}

export function Stars({ count, max }) {
  if (count === null || count === undefined) return null;
  const full = '★'.repeat(Math.max(0, count));
  const rest = max ? '☆'.repeat(Math.max(0, max - count)) : '';
  return (
    <span className="stars" aria-label={`${count} étoile${count > 1 ? 's' : ''}`}>
      {full}<span className="dim">{rest}</span>
    </span>
  );
}

// Lettres d'aptitude et libellés : définis avec les codes couleur du jeu (badges.jsx), repris ici pour les écrans.
export { APTITUDE_LABELS, Grade, STAT_LABELS } from './badges.jsx';
export const TAG_LABELS = { keep_parent: 'Parent à garder', candidate: 'Candidate', reserve: 'Réserve' };

// Onglets segmentés (liens d'ancre) : base = préfixe de l'adresse, items = [[clé, libellé], …].
export function Segments({ base, items, current, label }) {
  return (
    <nav className="segments" aria-label={label}>
      {items.map(([key, text]) => (
        <a key={key} href={`#/${base}${key ? `/${key}` : ''}`} className={key === current ? 'active' : ''}
          aria-current={key === current ? 'page' : undefined}>{text}</a>
      ))}
    </nav>
  );
}

// Gabarit d'écran commun : retour éventuel, titre (police à empattement), sous-titre d'une ligne, UNE action
// principale à droite (dessous sur téléphone). Le contenu suit.
// art : illustration d'une fiche (UmaArt ou SupportArt en lg), posée à droite du titre.
export function PageHead({ title, subtitle, action, back, art }) {
  return (
    <header className="page-head">
      {back}
      <div className={art ? 'ph-row with-art' : 'ph-row'}>
        <div className="ph-text">
          <h1>{title}</h1>
          {subtitle && <p className="ph-sub">{subtitle}</p>}
        </div>
        {action && <div className="ph-action">{action}</div>}
        {art && <div className="ph-art">{art}</div>}
      </div>
    </header>
  );
}

// Texte d'aide replié : une ligne visible au plus ailleurs, le détail derrière « En savoir plus ».
export function MoreInfo({ label = 'En savoir plus', children }) {
  return (
    <details className="more-info">
      <summary>{label}</summary>
      {children}
    </details>
  );
}

// Lien de retour ; avec history, revient à l'écran précédent s'il existe (fiche ouverte depuis une autre page).
export function Back({ href, children = 'Retour', history = false }) {
  const onClick = (event) => {
    if (history && window.history.length > 1) {
      event.preventDefault();
      window.history.back();
    }
  };
  return <a className="back" href={href} onClick={onClick}>{'< '}{children}</a>;
}

// Tableau défilable horizontalement sur un écran étroit.
export function TableWrap({ label, children }) {
  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <div className="table-wrap" role="region" aria-label={label} tabIndex={0}>
      <table>{children}</table>
    </div>
  );
}

// Pagination simple « Précédent / Suivant » sur une liste du pont (offset, limit, total).
export function Pager({ offset, limit, total, onChange }) {
  if (!total || total <= limit) return null;
  const end = Math.min(total, offset + limit);
  return (
    <div className="pager">
      <button type="button" className="small" disabled={offset === 0}
        onClick={() => onChange(Math.max(0, offset - limit))}>Précédent</button>
      <span className="muted small">{offset + 1} à {end} sur {total}</span>
      <button type="button" className="small" disabled={end >= total}
        onClick={() => onChange(offset + limit)}>Suivant</button>
    </div>
  );
}

// Valeur à copier (identifiant, jeton) : bouton Copier, la valeur reste sélectionnable.
export function Copy({ value }) {
  return (
    <div className="copy">
      <code>{value}</code>
      <CopyButton value={value} />
    </div>
  );
}

// Bouton Copier seul ; label : ce qui est copié, pour les lecteurs d'écran, quand l'écran en montre plusieurs.
export function CopyButton({ value, label }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setDone(true);
      setTimeout(() => setDone(false), 1500);
    } catch { /* presse-papiers indisponible : la valeur reste sélectionnable */ }
  };
  return (
    <button type="button" className="small" onClick={copy} aria-label={label && !done ? label : undefined}>
      {done ? 'Copié' : 'Copier'}</button>
  );
}
