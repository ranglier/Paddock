// Roster du compte : vétérans (liste filtrée et fiche), umas et cartes support possédées.
import { useEffect, useState } from 'react';
import { bridge, formatDate, formatDay } from '../api.js';
import {
  APTITUDE_LABELS, Back, Empty, ErrorBox, Fresh, Grade, Loaded, PageHead, Pager, Segments, Stars, TAG_LABELS,
  freshnessAt, nameOf, useLoad,
} from '../ui.jsx';
import { AptitudeList, CardTypeBadge, LimitBreak, RarityBadge, StatLine, UmaStars } from '../badges.jsx';
import { FilterBar, SORT_DEFAULTS, useFilters, useSortedList } from '../filters.jsx';
import { CaptureMark, CaptureNotice, Unknown, UNKNOWN_TEXT, isCapture } from '../capture.jsx';
import { DeckTile, SupportArt, UmaArt } from '../art.jsx';

const PAGE = 50;
const GROUPS = [['Surface', ['turf', 'dirt']], ['Distance', ['short', 'mile', 'middle', 'long']],
  ['Style', ['front', 'pace', 'late', 'end']]];
const GRADE_MIN = ['S', 'A', 'B', 'C', 'D', 'E'].map((g) => [g, `${g} ou mieux`]);
const DISTANCES = ['short', 'mile', 'middle', 'long'].map((k) => [k, APTITUDE_LABELS[k]]);
const STYLES = ['front', 'pace', 'late', 'end'].map((k) => [k, APTITUDE_LABELS[k]]);

// --- Vétérans --------------------------------------------------------------------------------------------------

const VETERAN_DEFAULTS = { name: '', status: 'in_game', tag: '', distance: '', distance_min: 'A', style: '',
  style_min: 'A', ...SORT_DEFAULTS };
const VETERAN_FIELDS = [
  { key: 'status', label: 'Présence', options: [['in_game', 'En jeu'], ['left', 'Sortis du jeu'], ['all', 'Tous']],
    clearTo: 'in_game' },
  { key: 'tag', label: 'Étiquette', options: Object.entries(TAG_LABELS) },
  { key: 'distance', label: 'Distance', options: DISTANCES,
    chip: (v, f) => `${APTITUDE_LABELS[v]} ${f.distance_min} ou mieux` },
  { key: 'distance_min', label: 'Aptitude de distance', options: GRADE_MIN, clearTo: 'A', noChip: true,
    when: (f) => Boolean(f.distance) },
  { key: 'style', label: 'Style', options: STYLES, chip: (v, f) => `${APTITUDE_LABELS[v]} ${f.style_min} ou mieux` },
  { key: 'style_min', label: 'Aptitude de style', options: GRADE_MIN, clearTo: 'A', noChip: true,
    when: (f) => Boolean(f.style) },
];

function bridgeFilters(f) {
  const out = { name: f.name, status: f.status, tag: f.tag };
  if (f.distance) Object.assign(out, { distance: f.distance, distance_min: f.distance_min });
  if (f.style) Object.assign(out, { style: f.style, style_min: f.style_min });
  return out;
}

function tagText(tags) {
  return (tags || []).map((t) => TAG_LABELS[t] || t).join(', ');
}

function VeteranList() {
  const state = useFilters('roster.veterans', VETERAN_DEFAULTS);
  const { sorts, load } = useSortedList('veteran', state, bridgeFilters(state.filters), PAGE);
  return (
    <>
      <FilterBar id="vf" state={state} total={load.data?.total} unit="vétéran(s)" fields={VETERAN_FIELDS}
        sorts={sorts} applied={load.data?.sort}
        search={{ key: 'name', label: 'Nom', placeholder: 'Carte ou personnage' }} />
      <Loaded load={load}>{(data) => (
        <>
          {data.items.length === 0 ? (
            <Empty>{freshnessAt(data.freshness) ? 'Aucun vétéran ne répond à ces filtres.'
              : <>Aucun vétéran : importez vos fichiers depuis <a href="#/import">Import</a>.</>}</Empty>
          ) : (
            <ul className="rows links">
              {data.items.map((v) => (
                <li key={v.id}>
                  <a href={`#/roster/veterans/${v.id}`} className="art-row">
                    <UmaArt cardId={v.card_id} name={nameOf(v, 'card_id')} /><span className="art-text">
                    <span className="row-head">
                      <strong>{nameOf(v, 'card_id', 'Carte')}</strong>
                      <span className="row-side">score {v.rank_score}</span>
                    </span>
                    <StatLine stats={v.stats} />
                    <span className="apts">
                      <AptitudeList aptitudes={v.aptitudes} keys={['middle', 'long', 'pace', 'late']} />
                      {v.status === 'left' && <span className="tags">sorti du jeu</span>}
                      <CaptureMark v={v} />
                      {v.annotation?.tags?.length > 0 && <span className="tags">{tagText(v.annotation.tags)}</span>}
                    </span>
                    </span>
                  </a>
                </li>
              ))}
            </ul>
          )}
          <Pager offset={state.offset} limit={PAGE} total={data.total} onChange={state.setOffset} />
          <Fresh label="Vétérans" at={freshnessAt(data.freshness)} />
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
      <p className="art-row"><UmaArt cardId={a.card_id} name={nameOf(a, 'card_id')} />
        <span className="art-text"><strong>{nameOf(a, 'card_id', 'Carte')}</strong>
          {' '}<span className="muted small">{a.role}</span></span></p>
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
        <ul className="checks inline">
          {Object.entries(TAG_LABELS).map(([key, text]) => (
            <li key={key}><label><input type="checkbox" checked={tags.includes(key)} onChange={() => toggle(key)} />
              <span>{text}</span></label></li>
          ))}
        </ul>
      </fieldset>
      <label htmlFor="ann-note">Note</label>
      <textarea id="ann-note" maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
      {message && <p className={message.ok ? 'success' : 'error'} role="status">{message.text}</p>}
      <button type="submit" className="primary" disabled={busy}>{busy ? 'Enregistrement…' : 'Enregistrer'}</button>
      {a.updated_at && <p className="muted small">Annotation modifiée le {formatDate(a.updated_at)}.</p>}
    </form>
  );
}

function VeteranSheet({ id }) {
  const load = useLoad(() => bridge.get('veteran', id), [id]);
  return (
    <Loaded load={load}>{(v) => {
      const byPos = Object.fromEntries((v.ancestors || []).map((a) => [a.position_id, a]));
      const presence = isCapture(v) ? `saisie par capture du ${formatDay(v.capture?.captured_at)}`
        : v.status === 'left' ? `sorti du jeu le ${formatDay(v.left_at)}` : 'en jeu';
      return (
        <>
          <PageHead back={<Back href="#/roster/veterans" history>Vétérans</Back>}
            title={nameOf(v, 'card_id', 'Carte')}
            art={<UmaArt cardId={v.card_id} name={nameOf(v, 'card_id')} size="lg" />}
            subtitle={`Score ${v.rank_score}${v.rank ? ` · rang ${v.rank_name || v.rank}` : ''} · ${presence}`
              + `${v.locked ? ' · verrouillé' : ''}`} />
          <CaptureNotice v={v} />
          <section className="card" aria-label="Stats et aptitudes">
            <StatLine stats={v.stats} large />
            <dl className="apt-table">
              {GROUPS.map(([group, keys]) => (
                <div key={group}>
                  <dt>{group}</dt>
                  <dd className="apts">{keys.map((k) => (
                    <span key={k} className="apt">{APTITUDE_LABELS[k]} <Grade value={v.aptitudes?.[k]} /></span>
                  ))}</dd>
                </div>
              ))}
            </dl>
          </section>

          <section className="card">
            <h2>Annotation</h2>
            <Annotation veteran={v} onSaved={(annotation) => load.setData({ ...v, annotation })} />
          </section>

          <section className="card">
            <h2>Skills <span className="muted">{v.skills?.length || 0}</span></h2>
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
            {isCapture(v) ? <Unknown /> : <><Factors factors={v.factors} /><Wins item={v} /></>}
          </section>

          <section className="card">
            <h2>Deck de la run</h2>
            {isCapture(v) ? <Unknown /> : v.deck?.length ? (
              <ol className="deck-grid">
                {v.deck.map((d) => (
                  <DeckTile key={d.slot} id={d.support_card_id} name={nameOf(d, 'support_card_id', 'carte')}>
                    <span className="row-meta">LB {d.limit_break_count}</span>
                  </DeckTile>
                ))}
              </ol>
            ) : <Empty>Deck non enregistré.</Empty>}
          </section>

          <section className="card">
            <h2>Lignée</h2>
            {isCapture(v) ? <Unknown /> : v.ancestors?.length ? [10, 20].map((p) => (
              <div key={p} className="lineage">
                <Ancestor a={byPos[p]} />
                <div className="grand">
                  <Ancestor a={byPos[p + 1]} />
                  <Ancestor a={byPos[p + 2]} />
                </div>
              </div>
            )) : <Empty>Lignée non enregistrée.</Empty>}
          </section>

          <section className="card minor">
            <dl className="kv">
              <dt>Scénario</dt><dd>{v.scenario_name || (v.scenario_id == null && isCapture(v) ? UNKNOWN_TEXT
                : `scénario ${v.scenario_id ?? '-'}`)}</dd>
              <dt>{isCapture(v) ? 'Capture du' : 'Run du'}</dt><dd>{formatDay(v.created_at)}</dd>
              {v.fans !== undefined && <><dt>Fans</dt><dd>{v.fans === null ? UNKNOWN_TEXT
                : v.fans?.toLocaleString('fr-FR')}</dd></>}
              <dt>Identifiant</dt><dd>{v.id}</dd>
            </dl>
            <Fresh label="Données" at={freshnessAt(v.freshness)} />
          </section>
        </>
      );
    }}</Loaded>
  );
}

// --- Umas et cartes possédées ----------------------------------------------------------------------------------

const UMA_DEFAULTS = { name: '', min_rarity: '', min_talent_level: '', ...SORT_DEFAULTS };
const UMA_FIELDS = [
  { key: 'min_rarity', label: 'Étoiles', options: [3, 4, 5].map((n) => [String(n), `${n} ou plus`]),
    chip: (v) => `${v} étoiles ou plus` },
  { key: 'min_talent_level', label: 'Niveau d\'éveil', options: [2, 3, 4, 5].map((n) => [String(n), `${n} ou plus`]),
    chip: (v) => `Éveil ${v} ou plus` },
];

function OwnedUmas() {
  const state = useFilters('roster.umas', UMA_DEFAULTS);
  const { name, min_rarity: minRarity, min_talent_level: minTalent } = state.filters;
  const { sorts, load } = useSortedList('owned_uma', state,
    { name, min_rarity: minRarity, min_talent_level: minTalent }, PAGE);
  return (
    <>
      <FilterBar id="uf" state={state} total={load.data?.total} unit="uma(s)" fields={UMA_FIELDS}
        sorts={sorts} applied={load.data?.sort}
        search={{ key: 'name', label: 'Nom', placeholder: 'Carte ou personnage' }} />
      <Loaded load={load}>{(data) => (
        <>
          {data.items.length === 0 ? <Empty>Aucune uma importée.</Empty> : (
            <ul className="rows links">
              {data.items.map((u) => (
                <li key={u.id}>
                  <a href={`#/ref/uma/${u.card_id}`} className="art-row">
                    <UmaArt cardId={u.card_id} name={nameOf(u, 'card_id')} /><span className="art-text">
                    <span className="row-head"><strong>{nameOf(u, 'card_id', 'carte')}</strong>
                      <span className="row-side"><UmaStars count={u.rarity} /></span></span>
                    <span className="row-meta">éveil {u.talent_level} · obtenue le {formatDay(u.obtained_at)}</span>
                    </span>
                  </a>
                </li>
              ))}
            </ul>
          )}
          <Pager offset={state.offset} limit={PAGE} total={data.total} onChange={state.setOffset} />
          <Fresh label="Umas possédées" at={freshnessAt(data.freshness)} />
        </>
      )}</Loaded>
    </>
  );
}

const SUPPORT_DEFAULTS = { name: '', min_limit_break: '', rarity: '', type: '', min_level: '', max_level: '',
  at_max_level: '', ...SORT_DEFAULTS };
const LEVELS = [10, 20, 25, 30, 35, 40, 45, 50].map((n) => [String(n), String(n)]);
const SUPPORT_FIELDS = [
  { key: 'rarity', label: 'Rareté', options: [['3', 'SSR'], ['2', 'SR'], ['1', 'R']] },
  { key: 'type', label: 'Type', options: [['speed', 'Speed'], ['stamina', 'Stamina'], ['power', 'Power'],
    ['guts', 'Guts'], ['wit', 'Wit'], ['pal', 'Pal'], ['group', 'Group']] },
  { key: 'min_limit_break', label: 'Limit breaks', options: [1, 2, 3, 4].map((n) => [String(n), `${n} ou plus`]),
    chip: (v) => `LB ${v} ou plus` },
  { key: 'at_max_level', label: 'Niveau maximal', options: [['yes', 'Atteint'], ['no', 'Pas encore']],
    chip: (v) => (v === 'yes' ? 'Niveau max atteint' : 'Niveau max pas atteint') },
  { key: 'min_level', label: 'Niveau minimal', options: [['', 'Aucun'], ...LEVELS], select: true,
    chip: (v) => `Niveau ${v} ou plus` },
  { key: 'max_level', label: 'Niveau maximal (borne)', options: [['', 'Aucun'], ...LEVELS], select: true,
    chip: (v) => `Niveau ${v} ou moins` },
];

function supportFilters(f) {
  const { sort: _sort, direction: _direction, ...rest } = f;
  return rest;
}

function OwnedSupports() {
  const state = useFilters('roster.supports', SUPPORT_DEFAULTS);
  const { sorts, load } = useSortedList('owned_support', state, supportFilters(state.filters), PAGE);
  return (
    <>
      <FilterBar id="sf" state={state} total={load.data?.total} unit="carte(s)" fields={SUPPORT_FIELDS}
        sorts={sorts} applied={load.data?.sort}
        search={{ key: 'name', label: 'Nom', placeholder: 'Carte ou personnage' }} />
      <Loaded load={load}>{(data) => (
        <>
          {data.items.length === 0 ? <Empty>Aucune carte support.</Empty> : (
            <ul className="rows links">
              {data.items.map((c) => (
                <li key={c.id}>
                  <a href={`#/ref/support_card/${c.support_card_id}`} className="art-row">
                    <SupportArt id={c.support_card_id} name={nameOf(c, 'support_card_id')} /><span className="art-text">
                    <span className="row-head"><strong>{nameOf(c, 'support_card_id', 'carte')}</strong></span>
                    <span className="badges">
                      <RarityBadge rarity={c.card_rarity} /><CardTypeBadge typeLabel={c.type_label} />
                      <span className="row-meta">niv. {c.level}/{c.max_level}</span>
                      <LimitBreak count={c.limit_break_count} />
                      {c.favorite ? <span className="row-meta">favori</span> : null}
                    </span>
                    </span>
                  </a>
                </li>
              ))}
            </ul>
          )}
          <Pager offset={state.offset} limit={PAGE} total={data.total} onChange={state.setOffset} />
          <Fresh label="Cartes support" at={freshnessAt(data.freshness)} />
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
      <PageHead title="Roster" subtitle="Vétérans, umas et cartes du dernier import." />
      <Segments base="roster" current={tab} label="Familles du roster"
        items={[['veterans', 'Vétérans'], ['umas', 'Umas'], ['supports', 'Cartes']]} />
      {tab === 'veterans' && <VeteranList />}
      {tab === 'umas' && <OwnedUmas />}
      {tab === 'supports' && <OwnedSupports />}
      {!['veterans', 'umas', 'supports'].includes(tab) && <ErrorBox error={{ message: 'Onglet inconnu' }} />}
    </>
  );
}
