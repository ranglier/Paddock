// Filtres et tris d'une liste : état reflété dans l'ancre (#/ecran?cle=valeur) ET mémorisé par écran et par
// compte (storage.js). Ordre de lecture au montage : paramètres de l'adresse s'il y en a, sinon mémoire,
// sinon défauts.
import { useEffect, useRef, useState } from 'react';
import { readHashQuery, replaceHashQuery } from './nav.js';
import { readStore, writeStore } from './storage.js';
import { Icon } from './icons.jsx';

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

// screen : clé stable de l'écran (« roster.veterans ») ; defaults : { clé: '' | [] | valeur par défaut }.
// Valeurs : chaînes (choix unique, texte) ou listes de chaînes (choix multiple). '' ou [] = pas de filtre.
// Renvoie { filters, defaults, set(clé, valeur), setAll(objet), reset(), active } ;
// active : clés dont la valeur diffère du défaut.
export function useFilters(screen, defaults) {
  const defaultsRef = useRef(defaults);
  const [filters, setState] = useState(() => fromParams(readHashQuery(), defaults)
    || fromStore(readStore(`filters.${screen}`), defaults) || { ...defaults });
  useEffect(() => {
    replaceHashQuery(toParams(filters, defaultsRef.current));
    writeStore(`filters.${screen}`, filters);
  }, [screen, filters]);
  const setAll = (next) => setState({ ...defaultsRef.current, ...next });
  return {
    filters,
    defaults: defaultsRef.current,
    set: (key, value) => setState((f) => ({ ...f, [key]: value })),
    setAll,
    reset: () => setState({ ...defaultsRef.current }),
    active: Object.keys(defaults).filter((k) => !same(filters[k], defaults[k])),
  };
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
// sort : { key, label, options } ;
// total, unit : compteur de résultats (« 12 vétérans ») ; children : contenu libre ajouté au panneau.
export function FilterBar({ id, state, search, fields = [], sort, total, unit = 'résultat(s)', extra, children }) {
  const [open, setOpen] = useState(false);
  const { filters, set, reset, active } = state;
  const shown = fields.filter((f) => !f.when || f.when(filters));
  const chipKeys = active.filter((k) => k !== search?.key && k !== sort?.key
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
  return (
    <div className="filterbar">
      <div className="fb-top">
        {search && <SearchBox id={`${id}-q`} value={filters[search.key]} onChange={(v) => set(search.key, v)}
          label={search.label} placeholder={search.placeholder} />}
        {shown.length > 0 && (
          <button type="button" aria-expanded={open} aria-controls={panelId} onClick={() => setOpen(!open)}
            aria-label={`Filtres${chips.length ? ` (${chips.length} actif(s))` : ''}`}>
            <Icon name="filter" /><span className="fb-label">Filtres</span>
            {chips.length > 0 && <span className="fb-count" aria-hidden="true">{chips.length}</span>}
          </button>
        )}
        {sort && (
          <span className="fb-sort">
            <label htmlFor={`${id}-sort`} className="sr-only">{sort.label || 'Tri'}</label>
            <select id={`${id}-sort`} value={filters[sort.key]} onChange={(e) => set(sort.key, e.target.value)}>
              {sort.options.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
            </select>
          </span>
        )}
        {extra}
      </div>
      {open && (
        <div className="fb-panel" id={panelId}>
          {shown.map((f) => (
            <Field key={f.key} field={f} value={filters[f.key]} idBase={id} onChange={(v) => set(f.key, v)} />
          ))}
          {children}
          <button type="button" className="primary fb-done" onClick={() => setOpen(false)}>
            Voir {hasTotal ? `${total} ${unit}` : 'les résultats'}
          </button>
        </div>
      )}
      {(hasTotal || chips.length > 0) && (
        <div className="fb-meta">
          <span className="fb-total" role="status">{hasTotal ? `${total} ${unit}` : ''}</span>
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
