// Liens croisés et actions rapides : un objet (kind + identifiant) mène toujours à la même fiche, où qu'il soit
// affiché ; une ligne de liste porte ses actions (épingler, menu) en cibles de 44 px.
import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { readStore, writeStore } from './storage.js';
import { Icon } from './icons.jsx';

// Adresse de la fiche d'un objet, ou null si l'interface n'a pas de fiche pour ce kind.
// owned_uma et owned_support ont pour identifiant celui de la carte du référentiel : leur fiche est celle du
// référentiel, qui indique la possession.
const ROUTES = {
  skill: (id) => `#/ref/skill/${id}`,
  uma: (id) => `#/ref/uma/${id}`,
  owned_uma: (id) => `#/ref/uma/${id}`,
  support_card: (id) => `#/ref/support_card/${id}`,
  owned_support: (id) => `#/ref/support_card/${id}`,
  veteran: (id) => `#/roster/veterans/${id}`,
  preparation: (id) => `#/preps/${id}`,
  run: (id, ctx) => (ctx?.prepId ? `#/preps/${ctx.prepId}/run/${id}` : null),
  note: (id) => `#/notes/note/${id}`,
  doc_section: (id) => `#/notes/section/${id}`,
};

export function entityHref(kind, id, ctx) {
  if (id === undefined || id === null || id === '') return null;
  const route = ROUTES[kind];
  return route ? route(encodeURIComponent(id), ctx) : null;
}

// Lien vers la fiche d'un objet ; sans fiche connue, le texte seul. ctx : contexte d'adresse (prepId d'une run).
export function EntityLink({ kind, id, ctx, children, className, onClick }) {
  const href = entityHref(kind, id, ctx);
  if (!href) return <span className={className}>{children}</span>;
  return <a className={className} href={href} onClick={onClick}>{children}</a>;
}

// --- Épingles : objets marqués par le joueur, gardés sur cet appareil (par compte), montrés à l'Accueil ------
// Une épingle : { kind, id, label, at } ; label est le nom affiché au moment de l'épinglage.
const PINS_KEY = 'pins';
const PINS_MAX = 30;
const listeners = new Set();
let pinsCache = null;

function readPins() {
  if (pinsCache === null) {
    const raw = readStore(PINS_KEY, []);
    pinsCache = Array.isArray(raw) ? raw.filter((p) => p && p.kind && p.id !== undefined) : [];
  }
  return pinsCache;
}

function writePins(next) {
  pinsCache = next.slice(0, PINS_MAX);
  writeStore(PINS_KEY, pinsCache);
  for (const fn of listeners) fn();
}

// À appeler au changement de compte : relit les épingles du nouveau compte.
export function resetPinsCache() {
  pinsCache = null;
  for (const fn of listeners) fn();
}

function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function usePins() {
  const pins = useSyncExternalStore(subscribe, readPins);
  const isPinned = (kind, id) => pins.some((p) => p.kind === kind && String(p.id) === String(id));
  const toggle = (kind, id, label) => {
    if (isPinned(kind, id)) writePins(pins.filter((p) => !(p.kind === kind && String(p.id) === String(id))));
    else writePins([{ kind, id, label, at: new Date().toISOString() }, ...pins]);
  };
  return { pins, isPinned, toggle };
}

// Bouton d'épingle (étoile) ; aria-pressed et libellé disent l'état, pas seulement la couleur.
export function PinButton({ kind, id, label }) {
  const { isPinned, toggle } = usePins();
  const on = isPinned(kind, id);
  return (
    <button type="button" className="quick" aria-pressed={on} onClick={() => toggle(kind, id, label)}
      aria-label={on ? `Retirer ${label} des épingles` : `Épingler ${label}`}
      title={on ? 'Épinglé (toucher pour retirer)' : 'Épingler'}>
      <Icon name="star" />
    </button>
  );
}

// Actions rapides d'une ligne : boutons visibles (au plus deux sur téléphone) et menu « … » pour le reste.
// actions : [{ label, onClick, icon, pressed, danger, disabled, menu }] ; menu=true range l'action dans le menu.
export function RowActions({ actions = [], label = 'Actions', children }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  const visible = actions.filter((a) => !a.menu);
  const inMenu = actions.filter((a) => a.menu);
  useEffect(() => {
    if (!open) return undefined;
    const close = (event) => {
      if (event.type === 'keydown' && event.key !== 'Escape') return;
      if (event.type === 'pointerdown' && ref.current?.contains(event.target)) return;
      setOpen(false);
    };
    document.addEventListener('pointerdown', close);
    document.addEventListener('keydown', close);
    return () => {
      document.removeEventListener('pointerdown', close);
      document.removeEventListener('keydown', close);
    };
  }, [open]);
  return (
    <div className="row-actions" ref={ref} role="group" aria-label={label}>
      {children}
      {visible.map((a) => (
        <button key={a.label} type="button" onClick={a.onClick} aria-label={a.label} title={a.label}
          disabled={a.disabled} aria-pressed={a.pressed === undefined ? undefined : a.pressed}>
          <Icon name={a.icon || 'dots'} />
        </button>
      ))}
      {inMenu.length > 0 && (
        <>
          <button type="button" aria-haspopup="true" aria-expanded={open} aria-label={`${label} : plus d'actions`}
            onClick={() => setOpen(!open)}><Icon name="dots" /></button>
          {open && (
            <ul className="row-menu">
              {inMenu.map((a) => (
                <li key={a.label}>
                  <button type="button" className={a.danger ? 'danger' : ''}
                    onClick={() => { setOpen(false); a.onClick(); }}>{a.label}</button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

// Ligne de liste complète : lien principal (fiche de l'objet) et actions rapides à droite.
export function ItemRow({ kind, id, ctx, children, actions, pin, as: Tag = 'li' }) {
  return (
    <Tag className="item-row">
      <EntityLink kind={kind} id={id} ctx={ctx} className="item-main">{children}</EntityLink>
      {(pin || actions?.length) ? (
        <RowActions actions={actions}>
          {pin && <PinButton kind={kind} id={id} label={pin} />}
        </RowActions>
      ) : null}
    </Tag>
  );
}
