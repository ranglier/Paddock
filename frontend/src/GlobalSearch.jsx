// Recherche globale : ouverte depuis l'en-tête de tout écran, par « / » ou Ctrl+K (Cmd+K) sur PC.
// S'appuie sur GET /api/search (Kind.search de chaque famille, résultats pris tour à tour) ; les champs affichés
// sont ceux que la route renvoie : kind, id, label, snippet, et pour le référentiel rarity, type_label,
// support_card_type, default_rarity.
import { useEffect, useRef, useState } from 'react';
import { bridge } from './api.js';
import { EntityArt, hasArt } from './art.jsx';
import { EntityBadges } from './badges.jsx';
import { Icon } from './icons.jsx';
import { EntityLink, PinButton } from './links.jsx';
import { noResultText } from './messages.js';
import { readStore, writeStore } from './storage.js';
import { ErrorBox } from './ui.jsx';

// Familles cherchées, dans l'ordre d'affichage ; celles sans fiche dans l'interface ne sont pas proposées.
export const SEARCH_GROUPS = [
  ['skill', 'Skills'], ['uma', 'Umas'], ['support_card', 'Cartes support'], ['veteran', 'Vétérans'],
  ['preparation', 'Préparations'], ['note', 'Notes'],
];
const LIMIT = 50;
const RECENT_KEY = 'search.recent';

function useDebounced(value, ms) {
  const [out, setOut] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setOut(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return out;
}

function Results({ data, kinds, family, onAll, onPick }) {
  const items = data.items || [];
  if (!items.length) {
    return (
      <>
        <p className="muted">{noResultText(family)}</p>
        {family && <button type="button" className="small" onClick={onAll}>Chercher dans toutes les familles</button>}
      </>
    );
  }
  return kinds.map(([kind, title]) => {
    const list = items.filter((it) => it.kind === kind);
    if (!list.length) return null;
    const found = data.found?.[kind] ?? list.length;
    return (
      <section key={kind} className="gs-group" aria-label={title}>
        <div className="gs-group-head">
          <h2>{title}</h2>
          <span className="muted small">{found > list.length ? `${list.length} sur ${found}+` : list.length}</span>
        </div>
        <ul className="rows gs-hit">
          {list.map((it) => (
            <li key={`${kind}-${it.id}`} className="item-row">
              <EntityLink kind={kind} id={it.id} className={hasArt(kind) ? 'item-main art-row' : 'item-main'}
                onClick={onPick}>
                {hasArt(kind) && <EntityArt kind={kind} id={it.id} label={it.label} />}<span className="art-text">
                <span className="row-head">
                  <strong>{it.label}</strong>
                  <EntityBadges kind={kind} item={it} />
                </span>
                {it.snippet && !String(it.label).includes(it.snippet) && (
                  <span className="muted small clamp">{it.snippet}</span>
                )}
                </span>
              </EntityLink>
              <PinButton kind={kind} id={it.id} label={it.label} />
            </li>
          ))}
        </ul>
      </section>
    );
  });
}

// Montée à chaque ouverture (App.jsx) : texte et famille repartent de zéro, les recherches récentes restent.
export default function GlobalSearch({ onClose }) {
  const [text, setText] = useState('');
  const [only, setOnly] = useState('');
  const [state, setState] = useState({ loading: false, data: null, error: null });
  const [recent, setRecent] = useState(() => readStore(RECENT_KEY, []));
  const input = useRef(null);
  const dialog = useRef(null);
  const ticket = useRef(0);
  const q = useDebounced(text.trim(), 250);
  const kinds = only ? SEARCH_GROUPS.filter(([k]) => k === only) : SEARCH_GROUPS;

  useEffect(() => {
    const previous = document.activeElement;
    input.current?.focus();
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = '';
      if (previous && previous.focus) previous.focus();
    };
  }, []);

  useEffect(() => {
    if (q.length < 2) { setState({ loading: false, data: null, error: null }); return; }
    const mine = ++ticket.current;
    setState((s) => ({ ...s, loading: true, error: null }));
    bridge.search(q, kinds.map(([k]) => k), LIMIT)
      .then((data) => { if (mine === ticket.current) setState({ loading: false, data, error: null }); })
      .catch((error) => { if (mine === ticket.current) setState({ loading: false, data: null, error }); });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, only]);

  const remember = () => {
    if (q.length < 2) return;
    const next = [q, ...recent.filter((r) => r !== q)].slice(0, 6);
    setRecent(next);
    writeStore(RECENT_KEY, next);
  };
  const pick = () => { remember(); onClose(); };
  // Flèches haut et bas : passer d'un résultat à l'autre ; Échap : fermer ; Tab reste dans la fenêtre.
  const onKeyDown = (event) => {
    if (event.key === 'Escape') { event.preventDefault(); onClose(); return; }
    const links = [...dialog.current.querySelectorAll('.gs-body a.item-main')];
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      if (!links.length) return;
      event.preventDefault();
      const at = links.indexOf(document.activeElement);
      const next = event.key === 'ArrowDown' ? Math.min(links.length - 1, at + 1) : at - 1;
      if (next < 0) input.current.focus(); else links[next].focus();
    }
    if (event.key === 'Tab') {
      const focusables = [...dialog.current.querySelectorAll('input, button, a[href]')];
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    }
  };

  return (
    <div className="gs-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="gs-dialog" role="dialog" aria-modal="true" aria-label="Recherche globale" ref={dialog}
        onKeyDown={onKeyDown}>
        <form className="gs-head" role="search" onSubmit={(e) => { e.preventDefault(); remember(); }}>
          <label htmlFor="gs-q" className="sr-only">Chercher dans Paddock</label>
          <input id="gs-q" ref={input} type="search" value={text} autoComplete="off" autoCapitalize="none"
            enterKeyHint="search" placeholder="Skill, uma, carte, vétéran…"
            onChange={(e) => setText(e.target.value)} />
          <button type="button" className="icon-button" onClick={onClose} aria-label="Fermer la recherche">
            <Icon name="close" />
          </button>
        </form>
        <div className="gs-kinds" role="group" aria-label="Familles cherchées">
          <button type="button" aria-pressed={!only} onClick={() => setOnly('')}>Tout</button>
          {SEARCH_GROUPS.map(([k, title]) => (
            <button key={k} type="button" aria-pressed={only === k} onClick={() => setOnly(only === k ? '' : k)}>
              {title}</button>
          ))}
        </div>
        <div className="gs-body" aria-live="polite" aria-busy={state.loading}>
          {q.length < 2 && (
            <>
              <p className="muted small">Deux lettres au moins ; noms en anglais (serveur Global).</p>
              {recent.length > 0 && (
                <>
                  <h2 className="small muted">Recherches récentes</h2>
                  <ul className="chips">
                    {recent.map((r) => (
                      <li key={r}><button type="button" className="small" onClick={() => setText(r)}>{r}</button></li>
                    ))}
                  </ul>
                </>
              )}
            </>
          )}
          {state.error && <ErrorBox error={state.error} />}
          {state.loading && !state.data && <p className="muted" role="status">Recherche…</p>}
          {state.data && q.length >= 2 && (
            <Results data={state.data} kinds={kinds} family={only && kinds[0][1]} onAll={() => setOnly('')}
              onPick={pick} />
          )}
          {state.data?.truncated && (
            <p className="muted small">Liste tronquée : choisissez une famille ci-dessus pour voir plus de
              résultats.</p>
          )}
        </div>
      </div>
    </div>
  );
}

// Raccourcis clavier d'ouverture : « / » hors d'un champ de saisie, Ctrl+K ou Cmd+K partout.
export function useSearchShortcut(openSearch) {
  useEffect(() => {
    const onKey = (event) => {
      const typing = event.target.closest?.('input, textarea, select, [contenteditable="true"]');
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        openSearch();
      } else if (event.key === '/' && !typing && !event.ctrlKey && !event.metaKey && !event.altKey) {
        event.preventDefault();
        openSearch();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [openSearch]);
}
