// Filtres et tris d'une liste : état reflété dans l'ancre (#/ecran?cle=valeur) ET mémorisé par écran et par
// compte (storage.js). Ordre de lecture au montage : paramètres de l'adresse s'il y en a, sinon mémoire,
// sinon défauts.
import { useEffect, useRef, useState } from 'react';
import { bridge } from './api.js';
import { readHashQuery, replaceHashQuery } from './nav.js';
import { readStore, writeStore } from './storage.js';
import { Icon } from './icons.jsx';
import { useLoad } from './ui.jsx';

const isList = (v) => Array.isArray(v);
const same = (a, b) => (isList(a) || isList(b) ? JSON.stringify(a || []) === JSON.stringify(b || []) : a === b);

function fromParams(params, defaults) {
  const out = {};
  let found = false;
  for (const [key, fallback] of Object.entries(defaults)) {
    if (!params.has(key)) { out[key] = fallback; continue; }
    found = true;
    const raw = params.get(key);
    out[key] = isList(fallback) ? raw.split(',').filter(Boolean) : raw;
  }
  return found ? out : null;
}

function fromStore(stored, defaults) {
  if (!stored || typeof stored !== 'object') return null;
  const out = {};
  for (const [key, fallback] of Object.entries(defaults)) {
    const value = stored[key];
    out[key] = value === undefined || isList(value) !== isList(fallback) ? fallback : value;
  }
  return out;
}

function toParams(filters, defaults) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (same(value, defaults[key])) continue;
    params.set(key, isList(value) ? value.join(',') : String(value ?? ''));
  }
  return params;
}

// Clés réservées : tri (sort, direction : clé du serveur et sens, '' = ordre par défaut) et page (offset).
export const SORT_DEFAULTS = { sort: '', direction: '' };
const PAGE_KEY = 'offset';

// screen : clé stable de l'écran (« roster.veterans ») ; defaults : { clé: '' | [] | valeur par défaut }.
// Valeurs : chaînes (choix unique, texte) ou listes de chaînes (choix multiple). '' ou [] = pas de filtre.
// Renvoie { filters, defaults, set(clé, valeur), setAll(objet), reset(), active, offset, setOffset } ;
// active : clés dont la valeur diffère du défaut. La page courante (offset) est dans l'adresse (le retour arrière
// la retrouve) mais pas dans la mémoire ; tout changement de filtre ou de tri revient à la première page.
export function useFilters(screen, defaults) {
  const defaultsRef = useRef(defaults);
  const all = { ...defaults, [PAGE_KEY]: '' };
  const [filters, setState] = useState(() => {
    const fromHash = fromParams(readHashQuery(), all);
    if (fromHash) return fromHash;
    return { ...(fromStore(readStore(`filters.${screen}`), defaults) || defaults), [PAGE_KEY]: '' };
  });
  useEffect(() => {
    replaceHashQuery(toParams(filters, { ...defaultsRef.current, [PAGE_KEY]: '' }));
    const { [PAGE_KEY]: _page, ...kept } = filters;
    writeStore(`filters.${screen}`, kept);
  }, [screen, filters]);
  const setAll = (next) => setState({ ...defaultsRef.current, ...next, [PAGE_KEY]: '' });
  const { [PAGE_KEY]: page, ...values } = filters;
  return {
    filters: values,
    defaults: defaultsRef.current,
    set: (key, value) => setState((f) => ({ ...f, [key]: value, [PAGE_KEY]: '' })),
    setAll,
    reset: () => setState({ ...defaultsRef.current, [PAGE_KEY]: '' }),
    active: Object.keys(defaults).filter((k) => !same(values[k], defaults[k])),
    offset: Math.max(0, Number(page) || 0),
    setOffset: (o) => { setState((f) => ({ ...f, [PAGE_KEY]: o ? String(o) : '' })); window.scrollTo(0, 0); },
  };
}

// Tris offerts par le serveur pour un kind (GET /api/registry, lu une fois) ; null tant que non chargé.
let registryPromise = null;
export function useSorts(kind) {
  const [sorts, setSorts] = useState(null);
  useEffect(() => {
    let live = true;
    registryPromise = registryPromise || bridge.registry().catch((e) => { registryPromise = null; throw e; });
    registryPromise.then((r) => {
      if (live) setSorts(r.kinds?.find((k) => k.name === kind)?.sorts || []);
    }).catch(() => { if (live) setSorts([]); });
    return () => { live = false; };
  }, [kind]);
  return sorts;
}

// Paramètres de tri à envoyer au pont : seulement une clé offerte par le serveur (une clé mémorisée devenue
// inconnue est ignorée plutôt que de faire échouer la liste).
export function sortArgs(filters, sorts) {
  if (!filters.sort || !sorts?.some((s) => s.key === filters.sort)) return {};
  return filters.direction ? { sort: filters.sort, direction: filters.direction } : { sort: filters.sort };
}

// Texte du tri appliqué, tel que renvoyé par le serveur : « par score décroissant ».
export function sortText(applied) {
  if (!applied) return '';
  const label = applied.label.length > 1 && applied.label[1] === applied.label[1].toLowerCase()
    ? applied.label[0].toLowerCase() + applied.label.slice(1) : applied.label;
  return `par ${label} ${applied.direction === 'desc' ? 'décroissant' : 'croissant'}`;
}

// Liste paginée d'un kind avec filtres et tri du serveur : la requête attend la liste des tris quand un tri est
// mémorisé (sinon la première page arriverait dans l'ordre par défaut).
export function useSortedList(kind, state, filters, page) {
  const sorts = useSorts(kind);
  const args = { ...filters, ...sortArgs(state.filters, sorts) };
  const waiting = sorts === null && Boolean(state.filters.sort);
  const load = useLoad(() => (waiting ? new Promise(() => {}) : bridge.list(kind, args, state.offset, page)),
    [kind, JSON.stringify(args), state.offset, waiting]);
  return { sorts, load };
}

// Libellé court d'un tri : sans le nom du groupe (« Aptitude Medium » -> « Medium ») ; barLabel retire aussi la
// précision entre parenthèses, pour le bouton de la barre.
const short = (s) => (s.group && s.label.startsWith(`${s.group} `) ? s.label.slice(s.group.length + 1) : s.label);
const barLabel = (s) => short(s).replace(/\s*\(.*\)$/, '');

const DIRECTIONS = [['desc', 'Décroissant'], ['asc', 'Croissant']];

// Choix du tri, dans un panneau sous la barre (même gabarit que les filtres) : tris simples, puis tris groupés
// (Stat, Aptitude : on choisit l'aptitude), puis le sens.
function SortPanel({ id, sorts, filters, onChange, onDone, doneText }) {
  const current = sorts.find((s) => s.key === filters.sort);
  const direction = filters.direction || current?.direction || '';
  const groups = [];
  for (const sort of sorts) {
    const name = sort.group || '';
    let group = groups.find((g) => g.name === name);
    if (!group) { group = { name, items: [] }; groups.push(group); }
    group.items.push(sort);
  }
  return (
    <div className="fb-panel" id={id}>
      {groups.map((g) => (
        <fieldset key={g.name || 'main'}>
          <legend>{g.name || 'Trier par'}</legend>
          <div className="fb-options">
            {!g.name && (
              <button type="button" aria-pressed={!current} onClick={() => onChange({ sort: '', direction: '' })}>
                Ordre par défaut</button>
            )}
            {g.items.map((s) => (
              <button key={s.key} type="button" aria-pressed={current?.key === s.key}
                onClick={() => onChange({ sort: s.key, direction: '' })}>{short(s)}</button>
            ))}
          </div>
        </fieldset>
      ))}
      {current && (
        <fieldset>
          <legend>Sens</legend>
          <div className="fb-options">
            {DIRECTIONS.map(([v, text]) => (
              <button key={v} type="button" aria-pressed={direction === v}
                onClick={() => onChange({ sort: current.key, direction: v === current.direction ? '' : v })}>
                {text}</button>
            ))}
          </div>
        </fieldset>
      )}
      <button type="button" className="primary fb-done" onClick={onDone}>{doneText}</button>
    </div>
  );
}

// Texte appliqué après une courte pause de frappe (ou à la validation).
function SearchBox({ id, value, onChange, label, placeholder }) {
  const [text, setText] = useState(value || '');
  useEffect(() => { setText(value || ''); }, [value]);
  useEffect(() => {
    const timer = setTimeout(() => { if (text.trim() !== (value || '')) onChange(text.trim()); }, 350);
    return () => clearTimeout(timer);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text]);
  return (
    <div className="fb-search">
      <label htmlFor={id} className="sr-only">{label}</label>
      <Icon name="search" />
      <input id={id} type="search" value={text} placeholder={placeholder || label} autoCapitalize="none"
        enterKeyHint="search" onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter') onChange(text.trim()); }} />
    </div>
  );
}

function optionText(field, value) {
  return field.options.find(([v]) => v === value)?.[1] ?? value;
}

// Un champ du panneau : boutons à bascule (peu d'options) ou liste déroulante (select=true ou plus de 8 options).
function Field({ field, value, onChange, idBase }) {
  if (field.select || field.options.length > 8) {
    const id = `${idBase}-${field.key}`;
    return (
      <div>
        <label htmlFor={id}>{field.label}</label>
        <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
          {field.options.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
        </select>
      </div>
    );
  }
  const multi = isList(value);
  const toggle = (v) => {
    if (multi) onChange(value.includes(v) ? value.filter((x) => x !== v) : [...value, v]);
    else onChange(v === value ? (field.clearTo ?? '') : v);
  };
  return (
    <fieldset>
      <legend>{field.label}{multi ? ' (plusieurs choix)' : ''}</legend>
      <div className="fb-options">
        {field.options.filter(([v]) => !(multi && v === '')).map(([v, text]) => {
          const on = multi ? value.includes(v) : value === v;
          return <button key={v || 'all'} type="button" aria-pressed={on} onClick={() => toggle(v)}>{text}</button>;
        })}
      </div>
    </fieldset>
  );
}

// Barre d'outils d'une liste, sur UNE ligne : recherche, bouton Filtres (avec compteur), tri ; extra : élément
// libre à droite (bascule de vue). Panneau de filtres à la demande ; sous la barre, le compteur de résultats et
// les puces des filtres actifs.
// state : retour de useFilters ; search : { key, label, placeholder } ; fields : [{ key, label, options:
// [[valeur, texte]], select?, when?(filters), chip?(valeur, filtres), noChip?, clearTo? }] ;
// sorts : tris du serveur (useSorts) ; l'état porte alors sort et direction (SORT_DEFAULTS) ; applied : tri
// renvoyé par le serveur avec la liste (affiché en clair à côté du compteur) ;
// total, unit : compteur de résultats (« 12 vétérans ») ; children : contenu libre ajouté au panneau.
export function FilterBar({ id, state, search, fields = [], sorts, applied, total, unit = 'résultat(s)', extra,
  children }) {
  const [panel, setPanel] = useState('');
  const open = panel === 'filters';
  const { filters, set, setAll, reset, active } = state;
  const shown = fields.filter((f) => !f.when || f.when(filters));
  const chipKeys = active.filter((k) => k !== search?.key && k !== 'sort' && k !== 'direction'
    && shown.some((f) => f.key === k && !f.noChip));
  const chips = chipKeys.flatMap((key) => {
    const field = shown.find((f) => f.key === key);
    const value = filters[key];
    const values = isList(value) ? value : [value];
    return values.map((v) => ({
      key, value: v,
      text: field.chip ? field.chip(v, filters) : `${field.label} : ${optionText(field, v)}`,
      clear: () => set(key, isList(value) ? value.filter((x) => x !== v) : (state.defaults?.[key] ?? '')),
    }));
  });
  const panelId = `${id}-panel`;
  const hasTotal = total !== undefined && total !== null;
  const currentSort = sorts?.find((x) => x.key === filters.sort);
  const sortDirection = filters.direction || currentSort?.direction;
  const arrow = sortDirection === 'asc' ? '↑' : '↓';
  const doneText = `Voir ${hasTotal ? `${total} ${unit}` : 'les résultats'}`;
  const sorted = sortText(applied);
  return (
    <div className="filterbar">
      <div className="fb-top">
        {search && <SearchBox id={`${id}-q`} value={filters[search.key]} onChange={(v) => set(search.key, v)}
          label={search.label} placeholder={search.placeholder} />}
        {shown.length > 0 && (
          <button type="button" aria-expanded={open} aria-controls={panelId}
            onClick={() => setPanel(open ? '' : 'filters')}
            aria-label={`Filtres${chips.length ? ` (${chips.length} actif(s))` : ''}`}>
            <Icon name="filter" /><span className="fb-label">Filtres</span>
            {chips.length > 0 && <span className="fb-count" aria-hidden="true">{chips.length}</span>}
          </button>
        )}
        {sorts?.length > 0 && (
          <button type="button" className="fb-sort" aria-expanded={panel === 'sort'} aria-controls={`${id}-sorts`}
            onClick={() => setPanel(panel === 'sort' ? '' : 'sort')}
            aria-label={`Tri : ${currentSort ? `${currentSort.label}, ${sortDirection === 'asc' ? 'croissant'
              : 'décroissant'}` : 'ordre par défaut'}`}>
            <Icon name="sort" />
            <span className="fb-sort-text">{currentSort ? barLabel(currentSort) : 'Trier'}</span>
            {currentSort && <span aria-hidden="true">{arrow}</span>}
          </button>
        )}
        {extra}
      </div>
      {open && (
        <div className="fb-panel" id={panelId}>
          {shown.map((f) => (
            <Field key={f.key} field={f} value={filters[f.key]} idBase={id} onChange={(v) => set(f.key, v)} />
          ))}
          {children}
          <button type="button" className="primary fb-done" onClick={() => setPanel('')}>{doneText}</button>
        </div>
      )}
      {panel === 'sort' && sorts?.length > 0 && (
        <SortPanel id={`${id}-sorts`} sorts={sorts} filters={filters} doneText={doneText}
          onChange={(next) => setAll({ ...filters, ...next })} onDone={() => setPanel('')} />
      )}
      {(hasTotal || chips.length > 0) && (
        <div className="fb-meta">
          <span className="fb-total" role="status">{hasTotal ? `${total} ${unit}` : ''}
            {hasTotal && sorted ? ` · ${sorted}` : ''}</span>
          {chips.length > 0 && (
            <ul className="fb-chips" aria-label="Filtres actifs">
              {chips.map((c) => (
                <li key={`${c.key}-${c.value}`}>
                  <button type="button" className="fb-chip" onClick={c.clear}
                    aria-label={`Retirer le filtre ${c.text}`}>
                    {c.text}<span className="x" aria-hidden="true">×</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {chipKeys.length > 0 && <button type="button" className="fb-reset" onClick={reset}>Tout effacer</button>}
        </div>
      )}
    </div>
  );
}
