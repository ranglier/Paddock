// Préparations de Champions Meeting (contrat : docs/fr/preparations.md). La rédaction passe surtout par Claude ;
// l'écran affiche et permet des corrections simples (titre, état, notes, étiquette d'un vétéran rattaché).
import { useEffect, useState } from 'react';
import { bridge, formatDate, formatDay } from '../api.js';
import {
  APTITUDE_LABELS, Back, Copy, Empty, ErrorBox, Fresh, Grade, Loaded, Loading, MoreInfo, PageHead, Pager,
  STAT_LABELS, Segments, TableWrap, freshnessAt, useLoad,
} from '../ui.jsx';
import {
  ATTACH_LABELS, PREP_KIND, PREP_STATES, RESULT_LABELS, cardName, prepStateLabel, prepTitle,
} from './prepModel.js';
import { AptitudeList, CardTypeBadge, StatLine, StatPill } from '../badges.jsx';
import { EntityLink } from '../links.jsx';
import { DeckTile, UmaArt } from '../art.jsx';
import { FilterBar, SORT_DEFAULTS, useFilters, useSortedList } from '../filters.jsx';

const STATS = ['speed', 'stamina', 'power', 'guts', 'wiz'];
const PAGE = 25;
const WEATHER = { sunny: 'ensoleillé', cloudy: 'nuageux', rainy: 'pluvieux', snowy: 'neigeux' };
const SEASON = { spring: 'printemps', summer: 'été', fall: 'automne', winter: 'hiver' };
const GROUND = { firm: 'Firm', good: 'Good', soft: 'Soft', heavy: 'Heavy' };
const DIRECTION = { right: 'droite', left: 'gauche' };

// Achats cochés pendant le jeu : gardés dans la mémoire de la page, jamais envoyés au serveur.
const checked = new Map();

function targetLine(t) {
  if (!t) return '';
  const parts = [];
  const name = t.cm_name || t.cm?.name;
  if (name) parts.push(name);
  if (t.racecourse) parts.push(t.racecourse);
  if (t.surface) parts.push(APTITUDE_LABELS[t.surface] || t.surface);
  if (t.distance) parts.push(`${t.distance} m`);
  return parts.join(' · ');
}

function datesLine(t) {
  if (!t?.start_at && !t?.end_at) return '';
  const status = t.date_status === 'confirmed' ? 'confirmées' : t.date_status === 'estimated' ? 'estimées' : '';
  return `du ${formatDay(t.start_at)} au ${formatDay(t.end_at)}${status ? ` (dates ${status})` : ''}`;
}

// --- Liste ---------------------------------------------------------------------------------------------------

function PrepList({ filter }) {
  const state = filter === 'all' ? '' : filter;
  const list = useFilters(`preps.${filter}`, SORT_DEFAULTS);
  const { sorts, load } = useSortedList(PREP_KIND, list, { state }, PAGE);
  return (
    <>
      <PageHead title="Préparations" subtitle="Plans de Champions Meeting rédigés avec Claude." />
      <Segments base="preps" current={filter === 'in_progress' ? '' : filter} label="État des préparations"
        items={[['', 'En cours'], ['draft', 'Brouillons'], ['done', 'Terminées'], ['all', 'Toutes']]} />
      <FilterBar id="pl" state={list} sorts={sorts} applied={load.data?.sort} total={load.data?.total}
        unit="préparation(s)" />
      <Loaded load={load}>{(data) => (
        <>
          {data.items.length === 0 ? (
            <Empty>Aucune préparation{state ? ` ${PREP_STATES[state]}` : ''}.</Empty>
          ) : (
            <ul className="rows links">
              {data.items.map((p) => (
                <li key={p.id}>
                  <a href={`#/preps/${p.id}`}>
                    <span className="row-head">
                      <strong>{prepTitle(p)}</strong>
                      <span className="row-side">{prepStateLabel(p)}</span>
                    </span>
                    <span className="row-meta">
                      {targetLine(p.target) && <>{targetLine(p.target)} · </>}
                      {p.candidates ?? 0} candidate(s) · {p.runs ?? 0} run(s) · modifiée le {formatDate(p.updated_at)}
                    </span>
                  </a>
                </li>
              ))}
            </ul>
          )}
          <Pager offset={list.offset} limit={PAGE} total={data.total} onChange={list.setOffset} />
        </>
      )}</Loaded>
    </>
  );
}

// --- Arbre d'une préparation ---------------------------------------------------------------------------------

function PrepEdit({ prep, onSaved }) {
  const [form, setForm] = useState({ title: prep.title || '', state: prep.state, notes: prep.notes || '' });
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => setForm({ title: prep.title || '', state: prep.state, notes: prep.notes || '' }),
    [prep.id, prep.revision]);
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });
  const save = async (event) => {
    event.preventDefault();
    const changes = Object.fromEntries(Object.entries(form).filter(([k, v]) => v !== (prep[k] ?? '')));
    if (!Object.keys(changes).length) return;
    setBusy(true);
    setError(null);
    try {
      await bridge.tool('prep_update', { node: 'preparation', id: prep.id, base_revision: prep.revision, changes });
      onSaved();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  return (
    <form onSubmit={save}>
      <label htmlFor="pe-title">Titre</label>
      <input id="pe-title" required maxLength={200} value={form.title} onChange={set('title')} />
      <label htmlFor="pe-state">État</label>
      <select id="pe-state" value={form.state} onChange={set('state')}>
        {Object.entries(PREP_STATES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
      </select>
      <label htmlFor="pe-notes">Notes</label>
      <textarea id="pe-notes" maxLength={10000} value={form.notes} onChange={set('notes')} />
      {error && <ErrorBox error={error} onRetry={error.status === 409 ? onSaved : undefined} />}
      <button type="submit" className="primary" disabled={busy}>{busy ? 'Enregistrement…' : 'Enregistrer'}</button>
    </form>
  );
}

function TargetCard({ prep }) {
  const t = prep.target || {};
  const d = t.description || {};
  const cm = t.cm;
  return (
    <section className="card">
      <h2>Cible</h2>
      {cm && (cm.found === false ? (
        <p className="warning small">CM {cm.id} absent du référentiel (référentiel vide ou CM inconnu).</p>
      ) : (
        <p><strong>{cm.name}</strong><br />
          {cm.track_name && (
            <>{[cm.track_name, cm.distance && `${cm.distance} m`, APTITUDE_LABELS[cm.surface] || cm.surface,
              cm.turn_label && `sens ${DIRECTION[cm.turn_label] || cm.turn_label}`].filter(Boolean).join(' · ')}
            <br /></>
          )}
          <span className="muted small">{datesLine(cm)}{cm.date_source ? ` · source ${cm.date_source}` : ''}</span></p>
      ))}
      <dl className="kv">
        {d.racecourse && <><dt>Hippodrome</dt><dd>{d.racecourse}</dd></>}
        {d.surface && <><dt>Surface</dt><dd>{APTITUDE_LABELS[d.surface] || d.surface}</dd></>}
        {d.distance && (
          <><dt>Distance</dt><dd>{d.distance} m{d.distance_category ? ` (${APTITUDE_LABELS[d.distance_category]
            || d.distance_category})` : ''}</dd></>
        )}
        {d.direction && <><dt>Sens</dt><dd>{DIRECTION[d.direction] || d.direction}</dd></>}
        {(d.season || d.weather || d.ground_condition) && (
          <><dt>Conditions</dt><dd>{[SEASON[d.season], WEATHER[d.weather], GROUND[d.ground_condition]]
            .filter(Boolean).join(', ')}</dd></>
        )}
        {(d.start_at || d.end_at) && <><dt>Dates</dt><dd>{datesLine(d)}</dd></>}
      </dl>
      {!cm && !Object.values(d).some((v) => v !== null && v !== undefined) && (
        <p className="muted small">Cible non renseignée.</p>
      )}
    </section>
  );
}

function PrepFreshness({ freshness }) {
  if (!freshness) return null;
  return (
    <div className="minor">
      <Fresh label="Référentiel" at={freshnessAt(freshness.reference)} />
      <Fresh label="Vétérans" at={freshnessAt(freshness.veterans)} />
    </div>
  );
}

// --- Équipe : bloc déduit par le serveur (team, docs/fr/preparations.md) ---------------------------------------

function scrollToCandidate(id) {
  document.getElementById(`cand-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function KeepSkills({ v }) {
  if (!v.keep_skills?.length) return null;
  const more = (v.keep_skills_total || 0) - v.keep_skills.length;
  return (
    <div className="team-skills">
      <p className="eyebrow">Skills de la règle de conservation</p>
      <ul>
        {v.keep_skills.map((s) => (
          <li key={s.skill_id} className={s.present ? null : 'absent'}>
            <EntityLink kind="skill" id={s.skill_id}>{s.name || `skill ${s.skill_id}`}</EntityLink>
            <span className="muted">{s.present ? (s.held_as ? ` présent (${s.held_as.name || s.held_as.skill_id})`
              : ' présent') : ' absent'}</span>
          </li>
        ))}
      </ul>
      {more > 0 && <p className="muted small">et {more} autre(s) : voir la run</p>}
    </div>
  );
}

function TeamSlot({ member, prepId, target }) {
  const c = member.candidate;
  const v = member.veteran;
  const keys = [target?.surface, target?.distance_category, c.style].filter(Boolean);
  return (
    <li className="team-slot">
      <div className="art-row">
        <UmaArt cardId={c.card_id} name={cardName(c, c.card_id)} size="md" />
        <div className="art-text">
          <strong className="team-name">{cardName(c, c.card_id, 'uma')}</strong>
          <p className="muted small">{[c.role, c.style && APTITUDE_LABELS[c.style]].filter(Boolean).join(' · ')
            || 'rôle non renseigné'}</p>
        </div>
      </div>
      {v ? (
        <>
          <p className="team-vet">
            <EntityLink kind="veteran" id={v.id}>Vétérane {v.id}</EntityLink>
            <span className="muted"> · score {v.rank_score ?? '-'}
              {v.provenance === 'capture' ? ' · saisie par capture' : ''}
              {v.status === 'left' ? ' · sortie du jeu' : ''}</span>
          </p>
          <StatLine stats={v.stats} />
          {keys.length > 0 && <p className="small"><AptitudeList aptitudes={v.aptitudes} keys={keys} /></p>}
          <KeepSkills v={v} />
          {v.note && <p className="pre small team-note">{v.note}</p>}
          <p className="muted small">
            run <EntityLink kind="run" id={v.run?.id} ctx={{ prepId }}>{v.run?.label || `Run ${v.run?.id}`}</EntityLink>
          </p>
          {member.ambiguous && (
            <p className="warning small">
              {member.others_total + 1} vétéranes retenues pour cette candidate : la plus récemment modifiée est
              affichée.
            </p>
          )}
        </>
      ) : (
        <>
          <p className="muted small team-vet">Aucune vétérane retenue</p>
          <button type="button" className="link-button small" onClick={() => scrollToCandidate(c.id)}>
            Voir la candidate
          </button>
        </>
      )}
    </li>
  );
}

function TeamBlock({ team, prepId }) {
  if (!team) return null;
  const slots = team.members || [];
  if (!slots.length) return null;
  const empty = Array.from({ length: team.empty_slots || 0 }, (_, i) => i);
  return (
    <section className="card team">
      <h2>Équipe</h2>
      {team.duplicates?.map((d) => (
        <p key={d.chara_id} className="notice warn small">
          {d.name || `Personnage ${d.chara_id}`} figure {d.veteran_ids.length} fois dans l'équipe : une uma ne peut y
          être qu'une fois.
        </p>
      ))}
      <ul className="team-grid">
        {slots.map((m) => <TeamSlot key={m.candidate.id} member={m} prepId={prepId} target={team.target} />)}
        {empty.map((i) => (
          <li key={`empty-${i}`} className="team-slot team-empty"><span className="muted small">Place libre</span></li>
        ))}
      </ul>
      {team.extra?.length > 0 && (
        <p className="muted small">
          Hors équipe (positions suivantes) : {team.extra.map((m) => cardName(m.candidate, m.candidate.card_id, 'uma'))
            .join(', ')}
        </p>
      )}
    </section>
  );
}

function PrepTree({ id }) {
  const load = useLoad(() => bridge.get(PREP_KIND, id), [id]);
  const [editing, setEditing] = useState(false);
  return (
    <Loaded load={load}>{(p) => (
        <>
          <PageHead back={<Back href="#/preps">Préparations</Back>} title={prepTitle(p)}
            subtitle={`${prepStateLabel(p)} · modifiée le ${formatDate(p.updated_at)}`}
            action={!editing && (
              <button type="button" onClick={() => setEditing(true)}>Corriger</button>
            )} />
          {editing && (
            <section className="panel">
              <PrepEdit prep={p} onSaved={() => { setEditing(false); load.reload(); }} />
              <button type="button" className="ghost" onClick={() => setEditing(false)}>Annuler</button>
            </section>
          )}
          <TeamBlock team={p.team} prepId={p.id} />
          <TargetCard prep={p} />

          <section className="card">
            <h2>Candidates et runs</h2>
            {!p.candidates?.length && <Empty>Aucune candidate pour l'instant.</Empty>}
            {p.candidates?.map((c) => (
              <div key={c.id} id={`cand-${c.id}`} className="candidate">
                <div className="art-row cand-head"><UmaArt cardId={c.card_id} name={cardName(c.uma, c.card_id)} />
                <div className="art-text">
                <h3>{cardName(c.uma, c.card_id, 'uma')}</h3>
                <p className="muted small">
                  {[c.role, c.style && APTITUDE_LABELS[c.style], c.owned === false ? 'non possédée' : null]
                    .filter(Boolean).join(' · ')}
                </p>
                </div></div>
                {c.runs?.length ? (
                  <ul className="rows links">
                    {c.runs.map((r) => (
                      <li key={r.id}>
                        <a href={`#/preps/${p.id}/run/${r.id}`}>
                          <strong>{r.label || `Run ${r.id}`}</strong>
                          <span className="row-meta">
                            {r.kind === 'parent' ? `parent : ${cardName(r.uma, r.card_id, 'uma')}` : 'build'}
                            {' · '}{r.veterans_total ?? r.veterans?.length ?? 0} vétéran(s) rattaché(s)
                          </span>
                        </a>
                      </li>
                    ))}
                  </ul>
                ) : <p className="muted small">Aucune run planifiée.</p>}
              </div>
            ))}
          </section>

          <section className="card">
            <h2>Notes</h2>
            {p.notes ? <p className="pre">{p.notes}</p> : <p className="muted">Aucune note.</p>}
          </section>
          <PrepFreshness freshness={p.freshness} />
        </>
      )}</Loaded>
  );
}

// --- Fiche d'une run -----------------------------------------------------------------------------------------

function findRun(prep, runId) {
  for (const c of prep.candidates || []) {
    for (const r of c.runs || []) if (String(r.id) === String(runId)) return { candidate: c, run: r };
  }
  return null;
}

const skillNames = (skills, ids) => (skills?.length ? skills.map((s) => s.name || `skill ${s.skill_id}`)
  : (ids || []).map((i) => `skill ${i}`)).join(', ');

// Description mécanique d'une condition de la règle de conservation.
export function describeCondition(c) {
  switch (c.type) {
    case 'aptitude_min': return `${APTITUDE_LABELS[c.aptitude] || c.aptitude} ${c.min} ou mieux`;
    case 'stat_min': return `${STAT_LABELS[c.stat] || c.stat} ${c.min} ou plus`;
    case 'skills_all': return `tous ces skills : ${skillNames(c.skills, c.skill_ids)}`;
    case 'skills_count': return `au moins ${c.min} parmi : ${skillNames(c.skills, c.skill_ids)}`;
    case 'factor_min': return `étincelle ${c.factor_name || `groupe ${c.factor_group_id}`} en propre, `
      + `${c.min_stars} étoile(s) ou plus`;
    default: return c.type;
  }
}

function KeepRule({ rule }) {
  return (
    <section className="card" aria-labelledby="keep-title">
      <h2 id="keep-title">Garder la run si elle a…</h2>
      {rule?.length ? (
        <ul className="plain">
          {rule.map((c, i) => (
            <li key={i}>
              <strong>{c.label || describeCondition(c)}</strong>
              {c.label && <span className="muted small"> : {describeCondition(c)}</span>}
            </li>
          ))}
        </ul>
      ) : <p className="muted">Aucune règle de conservation saisie.</p>}
    </section>
  );
}

function Purchases({ run }) {
  const key = String(run.id);
  const [marks, setMarks] = useState(() => checked.get(key) || {});
  const toggle = (k) => {
    const next = { ...marks, [k]: !marks[k] };
    checked.set(key, next);
    setMarks(next);
  };
  const clear = () => { checked.set(key, {}); setMarks({}); };
  const list = run.purchases || [];
  return (
    <section className="card" aria-labelledby="buy-title">
      <h2 id="buy-title">Achats de skills, dans l'ordre</h2>
      {list.length === 0 ? <p className="muted">Aucun achat planifié.</p> : (
        <ol className="order">
          {list.map((cat, ci) => (
            <li key={`${cat.category}-${ci}`}>
              <h3>{cat.label || cat.category}</h3>
              {cat.reason && <p className="muted small pre">{cat.reason}</p>}
              <ul className="checks buys">
                {(cat.skills || []).map((s, si) => {
                  const k = `${ci}:${s.skill_id}:${si}`;
                  return (
                    <li key={k}>
                      <label>
                        <input type="checkbox" checked={Boolean(marks[k])} onChange={() => toggle(k)} />
                        <span>{s.name || `skill ${s.skill_id}`}
                          {s.note && <span className="muted small"> · {s.note}</span>}</span>
                      </label>
                    </li>
                  );
                })}
              </ul>
            </li>
          ))}
        </ol>
      )}
      {Object.values(marks).some(Boolean) && (
        <button type="button" className="small" onClick={clear}>Effacer les coches</button>
      )}
      {list.length > 0 && (
        <p className="muted small">Coches gardées sur cet appareil le temps de la page, jamais envoyées.</p>
      )}
    </section>
  );
}

// Contrôles du deck (bloc deck_check, docs/fr/preparations.md) : constats du serveur, écarts d'abord, le reste replié.
function DeckCheck({ check }) {
  const facts = check?.facts || [];
  if (!facts.length) return null;
  const notices = facts.filter((f) => f.level === 'notice');
  const infos = facts.filter((f) => f.level !== 'notice');
  return (
    <div className="deck-check">
      <h3>Contrôles du deck</h3>
      {notices.length ? notices.map((f, i) => (
        <div key={`n-${f.code}-${i}`} className="notice warn small">
          <p>{f.text}</p>
          <p className="fact-source">{f.source}</p>
        </div>
      )) : <p className="muted small">Aucun écart relevé.</p>}
      {infos.length > 0 && (
        <MoreInfo label={`Autres constats (${infos.length})`}>
          <ul className="rows deck-facts">
            {infos.map((f, i) => (
              <li key={`i-${f.code}-${i}`}>
                <span>{f.text}</span>
                <span className="fact-source">{f.source}</span>
              </li>
            ))}
          </ul>
        </MoreInfo>
      )}
    </div>
  );
}

function DeckAndStats({ run }) {
  const targets = run.stat_targets || {};
  const shown = STATS.filter((k) => targets[k] !== undefined && targets[k] !== null);
  return (
    <>
      <section className="card">
        <h2>Cibles de stats</h2>
        {shown.length ? <StatLine stats={targets} label="Cibles de stats" large />
          : <p className="muted">Aucune cible de stats.</p>}
      </section>
      <section className="card">
        <h2>Deck</h2>
        {run.deck?.length ? (
          <ul className="deck-grid">
            {run.deck.map((d) => (
              <DeckTile key={d.support_card_id} id={d.support_card_id} name={cardName(d, d.support_card_id)}
                borrowed={d.source === 'borrowed'}>
                <div className="badges">
                  {d.type_label && <CardTypeBadge typeLabel={d.type_label} />}
                  <span className="row-meta">{d.source === 'borrowed' ? 'à emprunter'
                    : d.owned ? `niv. ${d.owned.level}, LB ${d.owned.limit_break_count}` : 'possédée'}</span>
                </div>
              </DeckTile>
            ))}
          </ul>
        ) : <p className="muted">Deck non renseigné.</p>}
        {run.scenario_id && <p className="row-meta">Scénario : {run.scenario?.name || `scénario ${run.scenario_id}`}
        </p>}
        <DeckCheck check={run.deck_check} />
      </section>
    </>
  );
}

function VeteranSummary({ v }) {
  if (!v) return <span className="muted">vétéran absent de la base</span>;
  return (
    <span className="small">
      {cardName(v, v.card_id, 'carte')} · score {v.rank_score}{v.status === 'left' ? ' · sorti du jeu' : ''}
      {v.provenance === 'capture' ? ` · saisie par capture du ${formatDay(v.capture?.captured_at)}` : ''}
    </span>
  );
}

function Attachment({ a, onChanged }) {
  const [label, setLabel] = useState(a.label);
  const [note, setNote] = useState(a.note || '');
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const dirty = label !== a.label || note !== (a.note || '');
  const call = async (tool, args) => {
    setBusy(true);
    setError(null);
    try {
      await bridge.tool(tool, args);
      onChanged();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  const save = () => call('prep_attach_veteran',
    { run_id: a.run_id, veteran_id: a.veteran_id, label, note, base_revision: a.revision });
  const detach = () => {
    if (window.confirm('Détacher ce vétéran de la run ? Le vétéran lui-même n\'est pas touché.')) {
      call('prep_detach_veteran', { run_id: a.run_id, veteran_id: a.veteran_id, base_revision: a.revision });
    }
  };
  const idBase = `att-${a.run_id}-${a.veteran_id}`;
  return (
    <li>
      <p className="art-row"><UmaArt cardId={a.veteran?.card_id} name={cardName(a.veteran, a.veteran?.card_id)} />
        <span className="art-text"><a href={`#/roster/veterans/${a.veteran_id}`}>Vétéran {a.veteran_id}</a>{' '}
        <span className="chip">
          {a.label_text || ATTACH_LABELS[a.label] || a.label}</span><br />
        <VeteranSummary v={a.veteran} /></span></p>
      <div className="pair">
        <div>
          <label htmlFor={`${idBase}-label`}>Étiquette</label>
          <select id={`${idBase}-label`} value={label} onChange={(e) => setLabel(e.target.value)}>
            {Object.entries(ATTACH_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor={`${idBase}-note`}>Note</label>
          <input id={`${idBase}-note`} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
        </div>
      </div>
      {error && <ErrorBox error={error} onRetry={error.status === 409 ? onChanged : undefined} />}
      <div className="actions">
        <button type="button" className="small" disabled={!dirty || busy} onClick={save}>Enregistrer</button>
        <button type="button" className="small danger" disabled={busy} onClick={detach}>Détacher</button>
      </div>
    </li>
  );
}

function AttachForm({ run, onChanged }) {
  const [sameUma, setSameUma] = useState(true);
  const veterans = useLoad(() => bridge.listAll('veteran', sameUma ? { status: 'in_game', card_id: run.card_id }
    : { status: 'in_game' }), [sameUma, run.card_id]);
  const [veteranId, setVeteranId] = useState('');
  const [label, setLabel] = useState('candidate');
  const [error, setError] = useState(null);
  const already = new Set((run.veterans || []).map((a) => String(a.veteran_id)));
  const submit = async (event) => {
    event.preventDefault();
    if (!veteranId) return;
    setError(null);
    try {
      await bridge.tool('prep_attach_veteran', { run_id: run.id, veteran_id: Number(veteranId), label });
      setVeteranId('');
      onChanged();
    } catch (err) {
      setError(err);
    }
  };
  // Plus récents d'abord : on rattache en général la run qu'on vient de finir.
  const items = (veterans.data?.items || []).filter((v) => !already.has(String(v.id)))
    .sort((x, y) => String(y.created_at || '').localeCompare(String(x.created_at || '')));
  return (
    <form onSubmit={submit}>
      <h3>Rattacher un vétéran</h3>
      <label className="switch">
        <input type="checkbox" checked={sameUma}
          onChange={(e) => { setSameUma(e.target.checked); setVeteranId(''); }} />
        {' '}Seulement {cardName(run.uma, run.card_id, 'uma')}
      </label>
      {veterans.error && <ErrorBox error={veterans.error} onRetry={veterans.reload} />}
      {veterans.loading && !veterans.data && <Loading />}
      {veterans.data && (items.length === 0 ? (
        <p className="muted small">Aucun autre vétéran en jeu{sameUma ? ' pour cette uma' : ''}.</p>
      ) : (
        <>
          <label htmlFor={`attach-${run.id}`}>Vétéran ({items.length}, les plus récents en tête)</label>
          <select id={`attach-${run.id}`} value={veteranId} onChange={(e) => setVeteranId(e.target.value)}>
            <option value="">Choisir…</option>
            {items.map((v) => (
              <option key={v.id} value={v.id}>
                {v.id} · {v.name || `carte ${v.card_id}`} · score {v.rank_score} · {formatDay(v.created_at)}
              </option>
            ))}
          </select>
          <label htmlFor={`attach-label-${run.id}`}>Étiquette</label>
          <select id={`attach-label-${run.id}`} value={label} onChange={(e) => setLabel(e.target.value)}>
            {Object.entries(ATTACH_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          {error && <ErrorBox error={error} />}
          <button type="submit" disabled={!veteranId}>Rattacher</button>
        </>
      ))}
    </form>
  );
}

function Parents({ run }) {
  const p = run.parents || {};
  return (
    <section className="card">
      <h2>Parents</h2>
      <h3>Parent possédé</h3>
      {p.owned ? (
        <p className="art-row">
          <UmaArt cardId={p.owned.veteran?.card_id} name={cardName(p.owned.veteran, p.owned.veteran?.card_id)} />
          <span className="art-text">
          <a href={`#/roster/veterans/${p.owned.veteran_id}`}>Vétéran {p.owned.veteran_id}</a><br />
          <VeteranSummary v={p.owned.veteran} />
          </span>
        </p>
      ) : <p className="muted small">Non renseigné.</p>}
      {p.owned?.veteran?.aptitudes && (
        <p className="small apts">{Object.entries(p.owned.veteran.aptitudes).map(([k, g]) => (
          <span key={k} className="apt">{APTITUDE_LABELS[k] || k} <Grade value={g} /></span>))}</p>
      )}
      <h3>Parent emprunté</h3>
      {p.borrowed ? (
        <>
          <div className="art-row">
            {p.borrowed.card_id && <UmaArt cardId={p.borrowed.card_id} name="Parent emprunté" size="md" />}
            <p className="art-text">
              <LenderLine lender={p.borrowed.lender} />
              {p.borrowed.description || <span className="muted">sans description</span>}
            </p>
          </div>
          {p.borrowed.lender_id && (
            <>
              <p className="muted small">Identifiant du prêteur, à saisir dans le jeu</p>
              <Copy value={p.borrowed.lender_id} />
            </>
          )}
        </>
      ) : <p className="muted small">Non renseigné.</p>}
      {p.affinity && <Affinity a={p.affinity} />}
    </section>
  );
}

// Nom du prêteur et score de son parent partagé (relevé gardé de uma.moe), pour le retrouver dans le jeu.
function LenderLine({ lender }) {
  if (!lender) return null;
  const parts = [lender.name && `Prêteur ${lender.name}`,
    lender.parent_rank && `score ${lender.parent_rank.toLocaleString('fr-FR')}`].filter(Boolean);
  return (
    <>
      <strong>{parts.join(' · ')}</strong><br />
      <span className="muted small">uma.moe · {formatDay(lender.date)} · {lender.status_label}</span><br />
    </>
  );
}

const BORROWED_SOURCES = { roster: 'lignée d\'un vétéran du roster', umamoe: 'uma.moe', declared: 'déclaré' };

// Affinité du trio de la run : valeur exacte, ou fourchette avec le palier sûr ; source du parent emprunté et
// ce qui manque (servis par l'API, rien n'est déduit ici).
function Affinity({ a }) {
  const src = a.borrowed_source;
  return (
    <>
      <h3>Affinité</h3>
      {a.available ? (
        <p>
          {a.exact
            ? <strong>{a.value} · {a.symbol_certain || 'palier inconnu'}</strong>
            : <strong>{a.min} à {a.max} · au moins {a.symbol_certain || 'palier inconnu'}
              {a.rank_possible_max !== a.rank_certain && a.symbol_possible_max
                ? `, peut-être ${a.symbol_possible_max}` : ''}</strong>}
          <br /><span className="muted small">{a.status_label}{a.exact ? '' : ' · fourchette : éléments manquants'}
          </span>
          {src && <><br /><span className="muted small">Parent emprunté : {BORROWED_SOURCES[src.source] || src.source}
            {src.date ? ` · ${String(src.date).slice(0, 10)}` : ''}{src.status_label ? ` · ${src.status_label}` : ''}
          </span></>}
        </p>
      ) : <p className="muted small">Non calculée.</p>}
      {a.missing?.length > 0 && (
        <ul className="small muted">{a.missing.map((m) => <li key={m}>{m}</li>)}</ul>
      )}
    </>
  );
}

function RunSheet({ prepId, runId }) {
  // La préparation ne montre que les premiers rattachements de chaque run : la run entière se lit par run:<id>.
  const load = useLoad(() => Promise.all([bridge.get(PREP_KIND, prepId), bridge.get(PREP_KIND, `run:${runId}`)])
    .then(([prep, node]) => ({ prep, run: node.item })), [prepId, runId]);
  return (
    <Loaded load={load}>{({ prep, run }) => {
        const found = findRun(prep, runId);
        if (!found || String(run.preparation_id) !== String(prep.id)) {
          return <ErrorBox error={{ message: 'Run introuvable dans cette préparation.' }} />;
        }
        const { candidate } = found;
        return (
          <>
            <PageHead back={<Back href={`#/preps/${prepId}`}>{prepTitle(prep)}</Back>}
              title={run.label || `Run ${run.id}`}
              subtitle={[cardName(run.uma, run.card_id, 'uma'), run.kind === 'parent' ? 'run parent' : null,
                candidate.style ? APTITUDE_LABELS[candidate.style] : null].filter(Boolean).join(' · ')} />
            <KeepRule rule={run.keep_rule} />
            <Purchases run={run} />
            <DeckAndStats run={run} />
            {run.reasons && (
              <section className="card">
                <h2>Raisons</h2>
                <p className="pre">{run.reasons}</p>
              </section>
            )}
            <section className="card">
              <div className="card-head">
                <h2>Vétérans obtenus</h2>
                {run.veterans?.length > 0 && <a href={`#/preps/${prepId}/run/${run.id}/compare`}>Comparer</a>}
              </div>
              {run.veterans?.length ? (
                <>
                  <ul className="rows">
                    {run.veterans.map((a) => (
                      <Attachment key={a.veteran_id} a={{ ...a, run_id: a.run_id ?? run.id }} onChanged={load.reload} />
                    ))}
                  </ul>
                </>
              ) : <p className="muted">Aucun vétéran rattaché.</p>}
              <AttachForm run={run} onChanged={load.reload} />
            </section>
            <Parents run={run} />
            <PrepFreshness freshness={prep.freshness} />
            <p className="muted small">Run modifiée le {formatDate(run.updated_at)}.</p>
          </>
        );
      }}</Loaded>
  );
}

// --- Comparaison des runs ------------------------------------------------------------------------------------

function ResultCell({ result }) {
  const cls = result === 'met' ? 'yes' : result === 'not_met' ? 'no' : 'unknown';
  return <td className={cls}>{RESULT_LABELS[result] || result || '-'}</td>;
}

function gapText(cell) {
  if (!cell || cell.value === null || cell.value === undefined) return '-';
  if (cell.gap === null || cell.gap === undefined) return String(cell.value);
  return `${cell.value} (${cell.gap > 0 ? '+' : ''}${cell.gap})`;
}

function Compare({ prepId, runId }) {
  const [offset, setOffset] = useState(0);
  const load = useLoad(() => bridge.tool('run_compare', { run_id: Number(runId), offset, limit: PAGE }),
    [runId, offset]);
  return (
    <Loaded load={load}>{(data) => {
        const items = data.veterans?.items || [];
        const rule = data.keep_rule || [];
        return (
          <>
            <PageHead back={<Back href={`#/preps/${prepId}/run/${runId}`}>{data.run?.label || `Run ${runId}`}</Back>}
              title="Comparaison"
              subtitle="Vétérans dans l'ordre de rattachement ; écart = valeur - cible." />
            {items.length === 0 ? <Empty>Aucun vétéran rattaché à cette run.</Empty> : (
              <TableWrap label="Comparaison des vétérans">
                <thead>
                  <tr>
                    <th scope="col" className="sticky">Critère</th>
                    {items.map((it) => (
                      <th key={it.veteran_id} scope="col">
                        <a href={`#/roster/veterans/${it.veteran_id}`}>{it.veteran_id}</a><br />
                        <span className="muted">{it.label_text || ATTACH_LABELS[it.label]}</span>
                        {it.veteran?.provenance === 'capture' && <><br /><span className="muted">capture</span></>}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  <tr><th scope="row" className="sticky">Uma</th>
                    {items.map((it) => <td key={it.veteran_id}>{it.found === false ? 'absent'
                      : cardName(it.veteran, it.veteran?.card_id)}</td>)}</tr>
                  <tr><th scope="row" className="sticky">Score du jeu</th>
                    {items.map((it) => (
                      <td key={it.veteran_id} className="num">{it.veteran?.rank_score ?? '-'}</td>
                    ))}</tr>
                  {STATS.map((k) => (
                    <tr key={k}>
                      <th scope="row" className="sticky"><StatPill stat={k} short={false} />
                        {data.stat_targets?.[k] ? <span className="muted"> / {data.stat_targets[k]}</span> : null}</th>
                      {items.map((it) => {
                        const cell = it.stats?.[k];
                        return (
                          <td key={it.veteran_id} className={`num ${cell?.gap < 0 ? 'no' : ''}`}>{gapText(cell)}</td>
                        );
                      })}
                    </tr>
                  ))}
                  {rule.map((c, i) => (
                    <tr key={`rule-${i}`}>
                      <th scope="row" className="sticky">{c.label || describeCondition(c)}</th>
                      {items.map((it) => {
                        const r = (it.rule || []).find((x) => x.index === i);
                        return <ResultCell key={it.veteran_id} result={r?.result} />;
                      })}
                    </tr>
                  ))}
                  <tr>
                    <th scope="row" className="sticky">Toutes les conditions</th>
                    {items.map((it) => (
                      <ResultCell key={it.veteran_id} result={it.rule_satisfied === true ? 'met'
                        : it.rule_satisfied === false ? 'not_met' : 'unknown'} />
                    ))}
                  </tr>
                  {(data.expected_skills || []).map((s) => (
                    <tr key={`skill-${s.skill_id}`}>
                      <th scope="row" className="sticky">{s.name || `skill ${s.skill_id}`}</th>
                      {items.map((it) => {
                        const has = it.skills?.present?.find((x) => x.skill_id === s.skill_id);
                        const lacks = it.skills?.absent?.some((x) => x.skill_id === s.skill_id);
                        // held_as : le vétéran tient le skill par un niveau supérieur (double, doré).
                        const above = has?.held_as;
                        return (
                          <td key={it.veteran_id} className={has ? 'yes' : lacks ? 'no' : 'unknown'}>
                            {has ? 'oui' : lacks ? 'non' : '-'}
                            {above && <><br /><span className="muted small">par {above.name
                              || `skill ${above.skill_id}`}</span></>}</td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            )}
            <Pager offset={offset} limit={PAGE} total={data.veterans?.total} onChange={setOffset} />
            {rule.length === 0 && <p className="muted small">Aucune règle de conservation saisie pour cette run.</p>}
            <PrepFreshness freshness={data.freshness} />
          </>
        );
      }}</Loaded>
  );
}

export default function Preps({ path }) {
  const [first, second, third, fourth] = path;
  if (!first || ['draft', 'done', 'all'].includes(first)) {
    const filter = first || 'in_progress';
    return <PrepList key={filter} filter={filter} />;
  }
  if (second === 'run' && third && fourth === 'compare') return <Compare prepId={first} runId={third} />;
  if (second === 'run' && third) return <RunSheet prepId={first} runId={third} />;
  return <PrepTree id={first} />;
}
