import { useEffect, useState } from 'react';
import { bridge, formatDate, formatDay } from '../api.js';
import {
  APTITUDE_LABELS, Back, Empty, ErrorBox, Fresh, Grade, Loaded, Pager, Segments, Stars, TAG_LABELS,
  TableWrap, freshnessAt, nameOf, useLoad,
} from '../ui.jsx';
import { AptitudeList, CardTypeBadge, LimitBreak, RarityBadge, StatLine, StatTh, UmaStars } from '../badges.jsx';

const PAGE = 50;
const STATS = ['speed', 'stamina', 'power', 'guts', 'wiz'];
const GROUPS = [['Surface', ['turf', 'dirt']], ['Distance', ['short', 'mile', 'middle', 'long']],
  ['Style', ['front', 'pace', 'late', 'end']]];
const GRADES = ['S', 'A', 'B', 'C', 'D', 'E', 'F', 'G'];

// Filtres gardés le temps de la page : on retrouve sa liste en revenant d'une fiche.
let savedFilters = { name: '', status: 'in_game', tag: '', distance: '', distance_min: 'A', style: '', style_min: 'A' };

function Select({ id, label, value, onChange, options }) {
  return (
    <div>
      <label htmlFor={id}>{label}</label>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
      </select>
    </div>
  );
}

function VeteranFilters({ filters, setFilters }) {
  const set = (key) => (value) => setFilters({ ...filters, [key]: value });
  const grades = GRADES.slice(0, 6).map((g) => [g, `${g} ou mieux`]);
  return (
    <form className="filters" onSubmit={(e) => e.preventDefault()} aria-label="Filtres des vétérans">
      <NameFilter id="vf-name" value={filters.name} onChange={set('name')} />
      <Select id="vf-status" label="Présence" value={filters.status} onChange={set('status')}
        options={[['in_game', 'En jeu'], ['left', 'Sortis du jeu'], ['all', 'Tous']]} />
      <Select id="vf-tag" label="Étiquette" value={filters.tag} onChange={set('tag')}
        options={[['', 'Toutes'], ...Object.entries(TAG_LABELS)]} />
      <details className="span2 more" open={Boolean(filters.distance || filters.style)}>
        <summary>Aptitudes de distance et de style</summary>
        <div className="filters">
          <Select id="vf-dist" label="Distance" value={filters.distance} onChange={set('distance')}
            options={[['', 'Toutes'], ...['short', 'mile', 'middle', 'long'].map((k) => [k, APTITUDE_LABELS[k]])]} />
          <Select id="vf-dist-min" label="Aptitude distance" value={filters.distance_min}
            onChange={set('distance_min')} options={grades} />
          <Select id="vf-style" label="Style" value={filters.style} onChange={set('style')}
            options={[['', 'Tous'], ...['front', 'pace', 'late', 'end'].map((k) => [k, APTITUDE_LABELS[k]])]} />
          <Select id="vf-style-min" label="Aptitude style" value={filters.style_min} onChange={set('style_min')}
            options={grades} />
        </div>
      </details>
    </form>
  );
}

// Filtre par nom (carte, tenue ou personnage) : appliqué à la validation ou après une courte pause de frappe.
function NameFilter({ id, value, onChange }) {
  const [text, setText] = useState(value || '');
  useEffect(() => {
    const timer = setTimeout(() => { if (text !== (value || '')) onChange(text.trim()); }, 400);
    return () => clearTimeout(timer);
  }, [text]);
  return (
    <div className="span2">
      <label htmlFor={id}>Nom</label>
      <input id={id} type="search" value={text} placeholder="carte ou personnage" autoCapitalize="none"
        onChange={(e) => setText(e.target.value)} />
    </div>
  );
}

function bridgeFilters(f) {
  const out = { name: f.name, status: f.status, tag: f.tag };
  if (f.distance) Object.assign(out, { distance: f.distance, distance_min: f.distance_min });
  if (f.style) Object.assign(out, { style: f.style, style_min: f.style_min });
  return out;
}

function Tags({ tags }) {
  if (!tags?.length) return null;
  return (
    <ul className="chips" aria-label="Étiquettes">
      {tags.map((t) => (
        <li key={t} className={`chip ${t === 'keep_parent' ? 'amber' : 'accent'}`}>{TAG_LABELS[t] || t}</li>
      ))}
    </ul>
  );
}

function VeteranList() {
  const [filters, setFiltersState] = useState(savedFilters);
  const [offset, setOffset] = useState(0);
  const setFilters = (f) => { savedFilters = f; setFiltersState(f); setOffset(0); };
  const load = useLoad(() => bridge.list('veteran', bridgeFilters(filters), offset, PAGE),
    [JSON.stringify(filters), offset]);
  return (
    <>
      <VeteranFilters filters={filters} setFilters={setFilters} />
      <Loaded load={load}>{(data) => (
        <>
          <Fresh label="Vétérans" at={freshnessAt(data.freshness)} extra={`${data.total} résultat(s)`} />
          {data.items.length === 0 ? (
            <Empty>{freshnessAt(data.freshness) ? 'Aucun vétéran ne répond à ces filtres.'
              : <>Aucun vétéran : importez vos fichiers d'export depuis <a href="#/import">Import</a>.</>}</Empty>
          ) : (
            <ul className="rows links">
              {data.items.map((v) => (
                <li key={v.id}>
                  <a href={`#/roster/veterans/${v.id}`}>
                    <span className="row-head">
                      <strong>{nameOf(v, 'card_id', 'Carte')}</strong>
                      <span className="muted small">
                        score {v.rank_score}{v.status === 'left' ? ' · sorti du jeu' : ''}
                      </span>
                    </span>
                    <StatLine stats={v.stats} />
                    <span className="small"><AptitudeList aptitudes={v.aptitudes}
                      keys={['middle', 'long', 'pace', 'late']} /></span>
                    <Tags tags={v.annotation?.tags} />
                  </a>
                </li>
              ))}
            </ul>
          )}
          <Pager offset={offset} limit={PAGE} total={data.total} onChange={setOffset} />
        </>
      )}</Loaded>
    </>
  );
}

// Étincelles bleues (stats) et roses (aptitudes) d'abord, en couleur ; les autres ensuite, dans l'ordre reçu.
const COLOR_ORDER = { blue: 0, pink: 1 };
const COLOR_TEXT = { blue: 'bleue', pink: 'rose' };

function Factors({ factors }) {
  if (!factors?.length) return <p className="muted small">Aucun facteur.</p>;
  const sorted = factors.map((f, i) => [f, i])
    .sort(([a, i], [b, j]) => (COLOR_ORDER[a.color] ?? 2) - (COLOR_ORDER[b.color] ?? 2) || i - j);
  return (
    <ul className="chips">
      {sorted.map(([f, i]) => (
        <li key={`${f.factor_id}-${i}`} className={`chip ${f.color || ''}`}
          title={COLOR_TEXT[f.color] ? `étincelle ${COLOR_TEXT[f.color]}` : undefined}>
          {nameOf(f, 'factor_id', 'facteur')} <Stars count={f.stars ?? f.factor_stars ?? null} />
        </li>
      ))}
    </ul>
  );
}

// Victoires (selles) : noms fournis par le serveur dans win_saddles, sinon le nombre d'identifiants de saddles.
// wins est le nombre de victoires en course du vétéran, distinct des selles.
function Wins({ item, compact = false }) {
  const named = Array.isArray(item.win_saddles) ? item.win_saddles : null;
  const count = named ? named.length : item.saddles?.length || 0;
  if (!count) return null;
  if (compact || !named) return <p className="muted small">{count} victoire(s) enregistrée(s)</p>;
  return (
    <>
      <h3>Victoires ({count})</h3>
      <ul className="chips">
        {named.map((w, i) => (
          <li key={`${w.saddle_id}-${i}`} className="chip">{w.name || `victoire ${w.saddle_id}`}</li>
        ))}
      </ul>
    </>
  );
}

function Ancestor({ a }) {
  if (!a) return null;
  return (
    <div className="ancestor">
      <p><strong>{nameOf(a, 'card_id', 'Carte')}</strong> <span className="muted small">{a.role}</span></p>
      <Factors factors={a.factors} />
      <Wins item={a} compact />
      {a.lender_viewer_id && <p className="muted small">Emprunté (prêteur {a.lender_viewer_id})</p>}
    </div>
  );
}

function Annotation({ veteran, onSaved }) {
  const a = veteran.annotation || {};
  const [tags, setTags] = useState(a.tags || []);
  const [note, setNote] = useState(a.note || '');
  const [message, setMessage] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { setTags(a.tags || []); setNote(a.note || ''); },
    [veteran.id, a.updated_at]);

  const toggle = (t) => setTags(tags.includes(t) ? tags.filter((x) => x !== t) : [...tags, t]);
  const save = async (event) => {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    try {
      const out = await bridge.tool('annotate_veteran',
        { id: veteran.id, tags, note });
      onSaved(out.annotation);
      setMessage({ ok: true, text: 'Annotation enregistrée.' });
    } catch (err) {
      setMessage({ ok: false, text: err.message });
    } finally {
      setBusy(false);
    }
  };
  return (
    <form onSubmit={save}>
      <fieldset className="plain">
        <legend className="muted small">Étiquettes</legend>
        <ul className="checks">
          {Object.entries(TAG_LABELS).map(([key, text]) => (
            <li key={key}><label><input type="checkbox" checked={tags.includes(key)} onChange={() => toggle(key)} />
              <span>{text}</span></label></li>
          ))}
        </ul>
      </fieldset>
      <label htmlFor="ann-note">Note</label>
      <textarea id="ann-note" maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
      <p className="muted small">Le rattachement à une préparation se fait depuis l'écran Préparations (run).</p>
      {message && <p className={message.ok ? 'success' : 'error'} role="status">{message.text}</p>}
      <button type="submit" className="primary" disabled={busy}>{busy ? 'Enregistrement…' : 'Enregistrer'}</button>
      {a.updated_at && <p className="muted small">Annotation modifiée le {formatDate(a.updated_at)}.</p>}
    </form>
  );
}

function VeteranSheet({ id }) {
  const load = useLoad(() => bridge.get('veteran', id), [id]);
  return (
    <>
      <Back href="#/roster/veterans">Vétérans</Back>
      <Loaded load={load}>{(v) => {
        const byPos = Object.fromEntries((v.ancestors || []).map((a) => [a.position_id, a]));
        return (
          <>
            <h1>{nameOf(v, 'card_id', 'Carte')}</h1>
            <Fresh label="Données" at={freshnessAt(v.freshness)} />
            <section className="card">
              <dl className="kv">
                <dt>Score</dt><dd>{v.rank_score}{v.rank ? ` (rang ${v.rank_name || v.rank})` : ''}</dd>
                <dt>Scénario</dt><dd>{v.scenario_name || `scénario ${v.scenario_id ?? '-'}`}</dd>
                <dt>Run du</dt><dd>{formatDay(v.created_at)}</dd>
                <dt>Présence</dt><dd>{v.status === 'left' ? `sorti du jeu le ${formatDay(v.left_at)}` : 'en jeu'}
                  {v.locked ? ' · verrouillé' : ''}</dd>
                {v.fans !== undefined && <><dt>Fans</dt><dd>{v.fans?.toLocaleString('fr-FR')}</dd></>}
                <dt>Identifiant</dt><dd>{v.id}</dd>
              </dl>
              <TableWrap label="Stats">
                <thead>
                  <tr>{STATS.map((k) => <StatTh key={k} stat={k} />)}</tr>
                </thead>
                <tbody><tr>{STATS.map((k) => <td key={k} className="num">{v.stats?.[k] ?? '-'}</td>)}</tr></tbody>
              </TableWrap>
              <TableWrap label="Aptitudes">
                <tbody>
                  {GROUPS.map(([group, keys]) => (
                    <tr key={group}>
                      <th scope="row">{group}</th>
                      {keys.map((k) => <td key={k}>{APTITUDE_LABELS[k]} <Grade value={v.aptitudes?.[k]} /></td>)}
                      {keys.length < 4 && <td colSpan={4 - keys.length} />}
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            </section>

            <section className="card">
              <h2>Annotation</h2>
              <Annotation veteran={v} onSaved={(annotation) => load.setData({ ...v, annotation })} />
            </section>

            <section className="card">
              <h2>Skills ({v.skills?.length || 0})</h2>
              {v.skills?.length ? (
                <ul className="chips">
                  {v.skills.map((s, i) => (
                    <li key={`${s.skill_id}-${i}`} className="chip">
                      <a href={`#/ref/skill/${s.skill_id}`}>{nameOf(s, 'skill_id', 'skill')}</a>
                      {s.level > 1 ? ` niv. ${s.level}` : ''}
                    </li>
                  ))}
                </ul>
              ) : <Empty>Aucun skill.</Empty>}
              <h3>Facteurs propres</h3>
              <Factors factors={v.factors} />
              <Wins item={v} />
            </section>

            <section className="card">
              <h2>Deck de la run</h2>
              {v.deck?.length ? (
                <TableWrap label="Deck">
                  <thead>
                    <tr><th scope="col">#</th><th scope="col">Carte</th><th scope="col" className="num">LB</th></tr>
                  </thead>
                  <tbody>
                    {v.deck.map((d) => (
                      <tr key={d.slot}><td>{d.slot}</td>
                        <td>
                          <a href={`#/ref/support_card/${d.support_card_id}`}>
                            {nameOf(d, 'support_card_id', 'carte')}
                          </a>
                        </td>
                        <td className="num">{d.limit_break_count}</td></tr>
                    ))}
                  </tbody>
                </TableWrap>
              ) : <Empty>Deck non enregistré.</Empty>}
            </section>

            <section className="card">
              <h2>Lignée</h2>
              {v.ancestors?.length ? [10, 20].map((p) => (
                <div key={p} className="lineage">
                  <Ancestor a={byPos[p]} />
                  <div className="grand">
                    <Ancestor a={byPos[p + 1]} />
                    <Ancestor a={byPos[p + 2]} />
                  </div>
                </div>
              )) : <Empty>Lignée non enregistrée.</Empty>}
            </section>
          </>
        );
      }}</Loaded>
    </>
  );
}

function OwnedUmas() {
  const [offset, setOffset] = useState(0);
  const [name, setName] = useState('');
  const load = useLoad(() => bridge.list('owned_uma', { name }, offset, PAGE), [offset, name]);
  return (
    <>
      <div className="filters">
        <NameFilter id="uf-name" value={name} onChange={(v) => { setName(v); setOffset(0); }} />
      </div>
      <Loaded load={load}>{(data) => (
      <>
        <Fresh label="Umas possédées" at={freshnessAt(data.freshness)} extra={`${data.total} carte(s)`} />
        {data.items.length === 0 ? <Empty>Aucune uma importée.</Empty> : (
          <TableWrap label="Umas possédées">
            <thead><tr><th scope="col">Uma</th><th scope="col">Étoiles</th><th scope="col" className="num">Éveil</th>
              <th scope="col">Obtenue</th></tr></thead>
            <tbody>
              {data.items.map((u) => (
                <tr key={u.id}>
                  <td><a href={`#/ref/uma/${u.card_id}`}>{nameOf(u, 'card_id', 'carte')}</a></td>
                  <td><UmaStars count={u.rarity} /></td>
                  <td className="num">{u.talent_level}</td>
                  <td>{formatDay(u.obtained_at)}</td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        )}
        <Pager offset={offset} limit={PAGE} total={data.total} onChange={setOffset} />
      </>
      )}</Loaded>
    </>
  );
}

function OwnedSupports() {
  const [offset, setOffset] = useState(0);
  const [minLb, setMinLb] = useState('');
  const [name, setName] = useState('');
  const [rarity, setRarity] = useState('');
  const [type, setType] = useState('');
  const load = useLoad(() => bridge.list('owned_support', { name, min_limit_break: minLb, rarity, type }, offset,
    PAGE), [offset, minLb, name, rarity, type]);
  const reset = (set) => (v) => { set(v); setOffset(0); };
  return (
    <>
      <div className="filters">
        <NameFilter id="sf-name" value={name} onChange={reset(setName)} />
        <Select id="sf-lb" label="Limit breaks" value={minLb} onChange={reset(setMinLb)}
          options={[['', 'Tous'], ...[1, 2, 3, 4].map((n) => [String(n), `${n} ou plus`])]} />
        <Select id="sf-rarity" label="Rareté" value={rarity} onChange={reset(setRarity)}
          options={[['', 'Toutes'], ['3', 'SSR'], ['2', 'SR'], ['1', 'R']]} />
        <Select id="sf-type" label="Type" value={type} onChange={reset(setType)}
          options={[['', 'Tous'], ['speed', 'Speed'], ['stamina', 'Stamina'], ['power', 'Power'], ['guts', 'Guts'],
            ['wit', 'Wit']]} />
      </div>
      <Loaded load={load}>{(data) => (
        <>
          <Fresh label="Cartes support" at={freshnessAt(data.freshness)} extra={`${data.total} carte(s)`} />
          {data.items.length === 0 ? <Empty>Aucune carte support.</Empty> : (
            <TableWrap label="Cartes support possédées">
              <thead><tr><th scope="col">Carte</th><th scope="col" className="num">Niveau</th>
                <th scope="col" className="num">LB</th></tr></thead>
              <tbody>
                {data.items.map((c) => (
                  <tr key={c.id}>
                    <td>
                      <a href={`#/ref/support_card/${c.support_card_id}`}>{nameOf(c, 'support_card_id', 'carte')}</a>
                      {c.favorite ? <span className="muted small"> · favori</span> : null}
                      <span className="badges"><RarityBadge rarity={c.card_rarity} />
                        <CardTypeBadge typeLabel={c.type_label} /></span></td>
                    <td className="num">{c.level}/{c.max_level}</td>
                    <td className="num"><LimitBreak count={c.limit_break_count} /></td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
          )}
          <Pager offset={offset} limit={PAGE} total={data.total} onChange={setOffset} />
        </>
      )}</Loaded>
    </>
  );
}

export default function Roster({ path }) {
  const [tab = 'veterans', id] = path;
  if (tab === 'veterans' && id) return <VeteranSheet id={id} />;
  return (
    <>
      <h1>Roster</h1>
      <Segments base="roster" current={tab} label="Familles du roster"
        items={[['veterans', 'Vétérans'], ['umas', 'Umas'], ['supports', 'Cartes']]} />
      {tab === 'veterans' && <VeteranList />}
      {tab === 'umas' && <OwnedUmas />}
      {tab === 'supports' && <OwnedSupports />}
      {!['veterans', 'umas', 'supports'].includes(tab) && <ErrorBox error={{ message: 'Onglet inconnu' }} />}
    </>
  );
}
