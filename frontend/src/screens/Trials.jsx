// Team Trials (contrat : docs/fr/team-trials.md) : les 15 places de l'équipe et la file des runs à faire. L'écran
// montre des faits par place et garde l'ordre posé par le joueur ou par Claude : il ne trie rien et ne compare rien.
import { useEffect, useRef, useState } from 'react';
import { bridge, formatDay } from '../api.js';
import { UmaArt } from '../art.jsx';
import { APTITUDE_LABELS, AptitudeList, StatLine } from '../badges.jsx';
import { CaptureMark, isCapture } from '../capture.jsx';
import { FilterBar, SORT_DEFAULTS, useFilters, useSortedList } from '../filters.jsx';
import { EntityLink, RowActions } from '../links.jsx';
import {
  Back, Empty, ErrorBox, Fresh, Loaded, Loading, MoreInfo, PageHead, Pager, freshnessAt, nameOf, useLoad,
} from '../ui.jsx';
import { PREP_KIND, cardName, prepStateLabel, prepTitle } from './prepModel.js';
import { runTitles } from './runModel.js';
import {
  CATEGORY_LABELS, LINE_STATES, aptitudeFilter, aptitudeFilterText, changedFields, coverageText, duplicateText,
  errorForPlayer, findSlot, moved, needsFullLine, placeLabel, placesOf, reasonLabel, rosterKeys, runHref, skillsText,
  uncheckedText, veteranDate,
} from './trialsModel.js';

const PAGE = 25;
const PLACES = [1, 2, 3];
const STYLES = ['front', 'pace', 'late', 'end'];

// Amène un bloc qui vient de s'ouvrir, ou une erreur, sous les yeux : l'action touchée peut être loin dans la page.
function useReveal(trigger) {
  const ref = useRef(null);
  useEffect(() => {
    if (!trigger || !ref.current) return;
    ref.current.scrollIntoView({ block: 'center' });
    ref.current.focus({ preventScroll: true });
  }, [trigger]);
  return ref;
}

function ActionError({ error }) {
  const ref = useReveal(error);
  return <div ref={ref} tabIndex={-1}><ErrorBox error={error} /></div>;
}

// Une écriture à la fois ; l'équipe est relue ensuite, avec les nouvelles révisions. Révision périmée (409) : l'équipe
// est relue aussi, et le joueur recommence.
function useActions(load) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const run = async (tool, args) => {
    if (busy) return false;
    setBusy(true);
    setError(null);
    try {
      await bridge.tool(tool, args);
      await load.reload();
      return true;
    } catch (err) {
      if (err.status === 409) await load.reload();
      setError(errorForPlayer(err));
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { busy, run, errorBox: <ActionError error={error} /> };
}

function Duplicates({ items, unchecked }) {
  return (
    <>
      {items.map((d) => (
        <p key={d.chara_id} className="notice warn small">{duplicateText(d)} Un personnage ne court qu'une fois
          sur les 15 places.</p>
      ))}
      {unchecked && <p className="muted small">{unchecked}</p>}
    </>
  );
}

// --- Équipe ----------------------------------------------------------------------------------------------------

function SlotRow({ slot }) {
  const v = slot.veteran;
  const href = `#/trials/${slot.category}/${slot.position}`;
  const style = slot.style && APTITUDE_LABELS[slot.style];
  if (!v) {
    return (
      <li><a href={href} className="art-row">
        <span className="art art-sm art-empty" aria-hidden="true">{slot.position}</span>
        <span className="art-text muted">Place {slot.position} libre{style ? ` · ${style}` : ''}</span></a></li>
    );
  }
  return (
    <li><a href={href} className="art-row">
      <UmaArt cardId={v.card_id} name={cardName(v, v.card_id)} />
      <span className="art-text">
        <span className="row-head trials-head"><strong>{cardName(v, v.card_id, 'Carte')}</strong>
          <span className="row-side">{v.rank_score ?? '-'}</span></span>
        <span className="apts"><AptitudeList aptitudes={v.aptitudes} /></span>
        <span className="row-meta">{[style ? `joue ${style}` : 'style non renseigné',
          isCapture(v) ? `capture du ${formatDay(veteranDate(v))}` : formatDay(veteranDate(v)),
          v.status === 'left' && 'sortie du jeu'].filter(Boolean).join(' · ')}</span>
      </span></a></li>
  );
}

function Board({ team }) {
  const covered = team.categories.filter((c) => coverageText(c.coverage));
  return (
    <>
      <Duplicates items={team.duplicates} unchecked={uncheckedText(team)} />
      {team.categories.map((c) => (
        <section key={c.category} className="card trials-block" aria-labelledby={`tt-${c.category}`}>
          <h2 id={`tt-${c.category}`}>{c.label}</h2>
          <ul className="rows links">
            {c.slots.map((s) => <SlotRow key={s.position} slot={s} />)}
          </ul>
        </section>
      ))}
      {covered.length > 0 && (
        <div className="card"><MoreInfo label="Personnages du roster par catégorie">
          <dl className="kv">
            {covered.map((c) => [<dt key={`${c.category}-t`}>{c.label}</dt>,
              <dd key={c.category}>{coverageText(c.coverage)}</dd>])}
          </dl>
        </MoreInfo></div>
      )}
    </>
  );
}

// --- File des runs -----------------------------------------------------------------------------------------------

// Run existante d'une préparation : la préparation, puis la run. La fiche elle-même se crée avec Claude.
function RunPicker({ id, value, onPick }) {
  const preps = useLoad(() => bridge.listAll(PREP_KIND, { sort: 'updated_at' }), []);
  const [prepId, setPrepId] = useState('');
  const tree = useLoad(() => (prepId ? bridge.get(PREP_KIND, prepId) : Promise.resolve(null)), [prepId]);
  if (preps.error) return <ErrorBox error={preps.error} onRetry={preps.reload} />;
  if (!preps.data) return <Loading />;
  if (!preps.data.items.length) {
    return <p className="muted small">Aucune préparation : les runs se créent avec Claude.</p>;
  }
  const runs = (tree.data?.candidates || []).flatMap((c) => c.runs || []);
  const titles = runTitles(runs);
  return (
    <>
      <label htmlFor={`${id}-prep`}>Préparation</label>
      <select id={`${id}-prep`} value={prepId} onChange={(e) => { setPrepId(e.target.value); onPick(null); }}>
        <option value="">Aucune</option>
        {preps.data.items.map((p) => (
          <option key={p.id} value={p.id}>{prepTitle(p)} ({prepStateLabel(p)})</option>))}
      </select>
      <ErrorBox error={tree.error} onRetry={tree.reload} />
      {prepId && tree.loading && <Loading />}
      {prepId && !tree.loading && tree.data && (runs.length ? (
        <>
          <label htmlFor={`${id}-run`}>Run</label>
          <select id={`${id}-run`} value={value ?? ''}
            onChange={(e) => {
              const i = runs.findIndex((r) => String(r.id) === e.target.value);
              onPick(i < 0 ? null : { id: runs[i].id, title: titles[i] });
            }}>
            <option value="">Choisir une run</option>
            {runs.map((r, i) => <option key={r.id} value={r.id}>{titles[i]}</option>)}
          </select>
        </>
      ) : <p className="muted small">Aucune run dans cette préparation.</p>)}
    </>
  );
}

function AddLine({ actions, onDone }) {
  const [form, setForm] = useState({ title: '', place: '', reason: '' });
  const [run, setRun] = useState(null);
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });
  const pick = (picked) => {
    setRun(picked);
    if (picked && !form.title.trim()) setForm({ ...form, title: picked.title.slice(0, 120) });
  };
  const submit = async (event) => {
    event.preventDefault();
    const [category, slot] = form.place.split(':');
    const ok = await actions.run('trials_queue_add', { title: form.title, category, slot: slot ? Number(slot) : null,
      reason: form.reason, run_id: run?.id ?? null });
    if (ok) onDone();
  };
  return (
    <form className="panel" onSubmit={submit} aria-label="Ajouter une run à la file">
      <label htmlFor="tq-title">Intitulé</label>
      <input id="tq-title" required maxLength={120} value={form.title} onChange={set('title')} />
      <label htmlFor="tq-place">Place visée</label>
      <select id="tq-place" required value={form.place} onChange={set('place')}>
        <option value="">Choisir une place</option>
        {Object.entries(CATEGORY_LABELS).map(([key, label]) => (
          <optgroup key={key} label={label}>
            <option value={key}>{label}, sans place précise</option>
            {PLACES.map((n) => <option key={n} value={`${key}:${n}`}>{label} {n}</option>)}
          </optgroup>
        ))}
      </select>
      <label htmlFor="tq-reason">Raison (facultatif)</label>
      <textarea id="tq-reason" maxLength={1000} value={form.reason} onChange={set('reason')} />
      <MoreInfo label="Lier une fiche de run existante">
        <RunPicker id="tq" value={run?.id} onPick={pick} />
      </MoreInfo>
      <div className="actions">
        <button type="submit" className="primary" disabled={actions.busy}>Ajouter à la file</button>
        <button type="button" className="ghost" onClick={onDone}>Annuler</button>
      </div>
    </form>
  );
}

function LinkRun({ line, actions, onDone }) {
  const ref = useReveal(true);
  const [run, setRun] = useState(null);
  const save = async () => {
    const ok = await actions.run('trials_queue_update', { id: line.id, base_revision: line.revision,
      changes: { run_id: run.id } });
    if (ok) onDone();
  };
  return (
    <div className="panel" ref={ref} tabIndex={-1} role="group" aria-label={`Lier une run à « ${line.title} »`}>
      <RunPicker id={`tl-${line.id}`} value={run?.id} onPick={setRun} />
      <div className="actions">
        <button type="button" disabled={!run || actions.busy} onClick={save}>Lier la run</button>
        <button type="button" className="ghost" onClick={onDone}>Annuler</button>
      </div>
    </div>
  );
}

function LineText({ line }) {
  return (
    <>
      <strong>{line.title}{line.title_cut ? '…' : ''}</strong>
      <span className="row-meta">{[placeLabel(line.category, line.slot), LINE_STATES[line.state] || line.state,
        line.run ? 'fiche de run' : null].filter(Boolean).join(' · ')}</span>
    </>
  );
}

// Correction de l'intitulé et de la raison. Seuls les champs modifiés partent : une ligne changée entre-temps garde le
// reste.
function LineForm({ line, actions, onDone }) {
  const [start] = useState({ title: line.title, reason: line.reason });
  const [form, setForm] = useState(start);
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });
  const submit = async (event) => {
    event.preventDefault();
    const changes = changedFields(start, form);
    if (!Object.keys(changes).length || await actions.run('trials_queue_update', { id: line.id,
      base_revision: line.revision, changes })) onDone();
  };
  return (
    <form onSubmit={submit} aria-label={`Modifier ${line.title}`}>
      <label htmlFor={`le-t-${line.id}`}>Intitulé</label>
      <input id={`le-t-${line.id}`} required maxLength={120} value={form.title} onChange={set('title')} />
      <label htmlFor={`le-r-${line.id}`}>Raison (facultatif)</label>
      <textarea id={`le-r-${line.id}`} maxLength={1000} value={form.reason} onChange={set('reason')} />
      <div className="actions">
        <button type="submit" disabled={actions.busy}>Enregistrer</button>
        <button type="button" className="ghost" onClick={onDone}>Annuler</button>
      </div>
    </form>
  );
}

function LineDetail({ line, actions }) {
  const [editing, setEditing] = useState(false);
  const full = useLoad(() => (needsFullLine(line)
    ? bridge.tool('trials_team', { line_id: line.id }).then((out) => out.line)
    : Promise.resolve({ reason: '', ...line })), [line]);
  return (
    <Loaded load={full}>{(entire) => (editing
      ? <LineForm line={entire} actions={actions} onDone={() => setEditing(false)} /> : (
        <>
          {entire.reason.trim() && <p className="pre">{entire.reason}</p>}
          <button type="button" className="small" onClick={() => setEditing(true)}>Modifier l'intitulé ou la
            raison</button>
        </>
      ))}</Loaded>
  );
}

// Raison entière et correction, repliées sous la ligne ; lues à l'ouverture seulement.
function LineMore({ line, actions }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="more-info line-more" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary aria-label={`${reasonLabel(line)} : ${line.title}`}>{reasonLabel(line)}</summary>
      {open && <LineDetail line={line} actions={actions} />}
    </details>
  );
}

function QueueLine({ line, items, actions, linking, onLink }) {
  const update = (changes) => actions.run('trials_queue_update', { id: line.id, base_revision: line.revision,
    changes });
  const move = (step) => {
    const lines = moved(items, line.id, step);
    if (lines) actions.run('trials_queue_reorder', { lines });
  };
  const at = items.indexOf(line);
  const href = runHref(line.run);
  const Main = href ? 'a' : 'div';
  return (
    <li>
      <div className="item-row">
      <Main className="item-main" href={href || undefined}><LineText line={line} /></Main>
      <RowActions label={`Actions : ${line.title}`} actions={[
        { label: `Monter ${line.title}`, icon: 'up', disabled: actions.busy || at === 0, onClick: () => move(-1) },
        { label: `Descendre ${line.title}`, icon: 'down', disabled: actions.busy || at === items.length - 1,
          onClick: () => move(1) },
        { label: 'Marquer faite', menu: true, onClick: () => update({ state: 'done' }) },
        line.run ? { label: 'Retirer la fiche de run liée', menu: true, onClick: () => update({ run_id: null }) }
          : { label: 'Lier une fiche de run', menu: true, onClick: () => onLink(line.id) },
        { label: 'Abandonner', menu: true, onClick: () => update({ state: 'dropped' }) },
      ]} />
      </div>
      <LineMore line={line} actions={actions} />
      {linking && <LinkRun line={line} actions={actions} onDone={() => onLink(null)} />}
    </li>
  );
}

// Lignes closes : les dernières servies avec l'équipe, puis les suivantes à la demande. Repart des dernières quand
// l'équipe est relue.
function ClosedLines({ first, actions }) {
  const [more, setMore] = useState({ items: [], next: first.next_offset });
  const [error, setError] = useState(null);
  useEffect(() => setMore({ items: [], next: first.next_offset }), [first]);
  const items = [...first.items, ...more.items];
  const readMore = async () => {
    setError(null);
    try {
      const { closed } = await bridge.tool('trials_team', { closed_offset: more.next, closed_limit: 20 });
      setMore({ items: [...more.items, ...closed.items], next: closed.next_offset });
    } catch (err) {
      setError(err);
    }
  };
  return (
    <MoreInfo label={`Runs closes (${first.total})`}>
      <ul className="rows trials-lines">
        {items.map((line) => (
          <li key={line.id}>
            <div className="item-row">
              <div className="item-main"><strong>{line.title}{line.title_cut ? '…' : ''}</strong>
                <span className="row-meta">{placeLabel(line.category, line.slot)} · {LINE_STATES[line.state]} le
                  {' '}{formatDay(line.closed_at)}</span></div>
              <button type="button" className="small" disabled={actions.busy} aria-label={`Rouvrir ${line.title}`}
                onClick={() => actions.run('trials_queue_update', { id: line.id, base_revision: line.revision,
                  changes: { state: 'todo' } })}>Rouvrir</button>
            </div>
            <LineMore line={line} actions={actions} />
          </li>
        ))}
      </ul>
      <ErrorBox error={error} onRetry={readMore} />
      {more.next !== null && !error && (
        <button type="button" className="small" onClick={readMore}>Voir plus ({items.length} sur {first.total})</button>
      )}
    </MoreInfo>
  );
}

function Queue({ team, actions }) {
  const [adding, setAdding] = useState(false);
  const [linking, setLinking] = useState(null);
  const { items, limit } = team.queue;
  const { closed } = team;
  return (
    <section className="card" aria-labelledby="tt-queue">
      <div className="card-head"><h2 id="tt-queue">Runs à faire</h2></div>
      {actions.errorBox}
      {items.length ? (
        <ol className="rows trials-queue trials-lines">
          {items.map((line) => (
            <QueueLine key={line.id} line={line} items={items} actions={actions} linking={linking === line.id}
              onLink={(id) => { setAdding(false); setLinking(id); }} />
          ))}
        </ol>
      ) : <Empty>Aucune run dans la file.</Empty>}
      {adding ? <AddLine actions={actions} onDone={() => setAdding(false)} /> : (
        <button type="button" className="primary" disabled={items.length >= limit}
          onClick={() => { setLinking(null); setAdding(true); }}>Ajouter une run</button>
      )}
      {closed.total > 0 && <ClosedLines first={closed} actions={actions} />}
    </section>
  );
}

function Overview() {
  const load = useLoad(() => bridge.tool('trials_team'), []);
  const actions = useActions(load);
  return (
    <>
      <PageHead title="Team Trials" subtitle="Équipe et ordre des runs posés par vous ou par Claude." />
      <Loaded load={load}>{(team) => (
        <>
          <Board team={team} />
          <Queue team={team} actions={actions} />
          <div className="minor"><Fresh label="Vétérans" at={freshnessAt(team.freshness)} /></div>
        </>
      )}</Loaded>
    </>
  );
}

// --- Une place : la vétérane posée, son style, et la liste où en choisir une autre --------------------------------

// Note d'une place, avec sa correction. Une note coupée par le serveur se relit entière avant d'être modifiée.
function SlotNote({ slot, actions, onSet }) {
  const [form, setForm] = useState(null);
  const [error, setError] = useState(null);
  const edit = async () => {
    setError(null);
    try {
      const entire = slot.note_cut ? (await bridge.tool('trials_team', { category: slot.category,
        position: slot.position })).slot : slot;
      setForm(entire.note);
    } catch (err) {
      setError(err);
    }
  };
  if (form === null) {
    return (
      <div className="trials-note">
        {slot.note && <p className="pre small muted">{slot.note}{slot.note_cut ? '…' : ''}</p>}
        <ErrorBox error={error} onRetry={edit} />
        <button type="button" className="link-button small muted" onClick={edit}>
          {slot.note || slot.note_cut ? 'Modifier la note' : 'Ajouter une note'}</button>
      </div>
    );
  }
  const submit = async (event) => {
    event.preventDefault();
    if (await onSet({ note: form })) setForm(null);
  };
  return (
    <form onSubmit={submit} aria-label="Note de la place">
      <label htmlFor="ts-note">Note</label>
      <textarea id="ts-note" maxLength={300} value={form} onChange={(e) => setForm(e.target.value)} />
      <div className="actions">
        <button type="submit" disabled={actions.busy}>Enregistrer la note</button>
        <button type="button" className="ghost" onClick={() => setForm(null)}>Annuler</button>
      </div>
    </form>
  );
}

function CurrentVeteran({ slot, actions, onSet }) {
  const v = slot.veteran;
  return (
    <section className="card" aria-label="Vétérane posée">
      {v ? (
        <>
          <div className="art-row"><UmaArt cardId={v.card_id} name={cardName(v, v.card_id)} size="md" />
            <div className="art-text"><EntityLink kind="veteran" id={v.id}>
              <strong>{cardName(v, v.card_id, 'Carte')}</strong></EntityLink>
              <p className="row-meta">score {v.rank_score ?? '-'}{v.status === 'left' ? ' · sortie du jeu' : ''}</p>
              <CaptureMark v={v} /></div></div>
          <StatLine stats={v.stats} />
          <p className="small"><AptitudeList aptitudes={v.aptitudes} /></p>
          <dl className="kv">
            <dt>Skills</dt><dd>{skillsText(v.skills)}</dd>
            <dt>Scénario</dt><dd>{v.scenario?.name || (v.scenario?.id ? `scénario ${v.scenario.id}` : 'inconnu')}</dd>
            <dt>{isCapture(v) ? 'Capture' : 'Run'}</dt><dd>{formatDay(veteranDate(v))}</dd>
          </dl>
        </>
      ) : <Empty>Place libre.</Empty>}
      <fieldset className="plain">
        <legend className="muted small">Style joué</legend>
        <div className="fb-options">
          {STYLES.map((s) => (
            <button key={s} type="button" aria-pressed={slot.style === s} disabled={actions.busy}
              onClick={() => onSet({ style: slot.style === s ? null : s })}>{APTITUDE_LABELS[s]}</button>
          ))}
        </div>
      </fieldset>
      <SlotNote slot={slot} actions={actions} onSet={onSet} />
      {v && <button type="button" className="danger" disabled={actions.busy}
        onClick={() => onSet({ veteran_id: null })}>Retirer de cette place</button>}
    </section>
  );
}

const PICK_DEFAULTS = { name: '', apt: 'yes', ...SORT_DEFAULTS };

function VeteranPicker({ slot, team, actions, onSet }) {
  const state = useFilters(`trials.${slot.category}`, PICK_DEFAULTS);
  const only = state.filters.apt === 'yes';
  const { sorts, load } = useSortedList('veteran', state, { name: state.filters.name, status: 'in_game',
    ...(only ? aptitudeFilter(slot.category) : {}) }, PAGE);
  const placed = placesOf(team);
  return (
    <section className="card" aria-labelledby="tt-pick">
      <h2 id="tt-pick">{slot.veteran ? 'Remplacer par' : 'Choisir une vétérane'}</h2>
      <FilterBar id="tv" state={state} total={load.data?.total} unit="vétéran(s)" sorts={sorts}
        applied={load.data?.sort} search={{ key: 'name', label: 'Nom', placeholder: 'Carte ou personnage' }} />
      <label className="switch"><input type="checkbox" checked={only}
        onChange={(e) => state.set('apt', e.target.checked ? 'yes' : 'no')} />
        <span>{aptitudeFilterText(slot.category)}</span></label>
      <Loaded load={load}>{(data) => (
        <>
          {data.items.length === 0 ? <Empty>Aucun vétéran ne répond à ces filtres.</Empty> : (
            <ul className="rows">
              {data.items.map((v) => {
                const name = nameOf(v, 'card_id', 'Carte');
                const here = slot.veteran?.id === v.id;
                return (
                  <li key={v.id} className="item-row">
                    <EntityLink kind="veteran" id={v.id} className="item-main art-row">
                      <UmaArt cardId={v.card_id} name={name} />
                      <span className="art-text">
                        <span className="row-head trials-head"><strong>{name}</strong>
                          <span className="row-side">{v.rank_score}</span></span>
                        <span className="apts"><AptitudeList aptitudes={v.aptitudes}
                          keys={[...rosterKeys(slot.category), ...(slot.style ? [slot.style] : [])]} /></span>
                        <span className="row-meta">{[isCapture(v) ? `capture du ${formatDay(veteranDate(v))}`
                          : formatDay(veteranDate(v)), placed[v.id] && `en place : ${placed[v.id].join(', ')}`]
                          .filter(Boolean).join(' · ')}</span>
                      </span>
                    </EntityLink>
                    <button type="button" className="small" disabled={here || actions.busy}
                      aria-label={`Poser ${name}, score ${v.rank_score}`}
                      onClick={() => onSet({ veteran_id: v.id })}>{here ? 'Posée' : 'Poser'}</button>
                  </li>
                );
              })}
            </ul>
          )}
          <Pager offset={state.offset} limit={PAGE} total={data.total} onChange={state.setOffset} />
          <Fresh label="Vétérans" at={freshnessAt(data.freshness)} />
        </>
      )}</Loaded>
    </section>
  );
}

function SlotSheet({ category, position }) {
  const load = useLoad(() => bridge.tool('trials_team'), []);
  const actions = useActions(load);
  const back = <Back href="#/trials">Team Trials</Back>;
  return (
    <Loaded load={load}>{(team) => {
      const slot = findSlot(team, category, position);
      if (!slot) return <><PageHead back={back} title="Place inconnue" /><Empty>Cette place n'existe pas.</Empty></>;
      const onSet = async (fields) => {
        const ok = await actions.run('trials_slot_set', { category: slot.category, position: slot.position,
          base_revision: slot.revision, ...fields });
        // En cas de refus, l'erreur se montre d'elle-même (ActionError).
        if (ok && 'veteran_id' in fields) window.scrollTo(0, 0);
        return ok;
      };
      const here = team.duplicates.filter((d) => d.places.some((p) => p.category === slot.category
        && p.position === slot.position));
      return (
        <>
          <PageHead back={back} title={placeLabel(slot.category, slot.position)}
            subtitle={slot.updated_at ? `Modifiée le ${formatDay(slot.updated_at)}` : undefined} />
          {actions.errorBox}
          <Duplicates items={here} unchecked={uncheckedText({ ...team,
            chara_unknown: team.chara_unknown.filter((id) => id === slot.veteran?.id) })} />
          <CurrentVeteran slot={slot} actions={actions} onSet={onSet} />
          <VeteranPicker key={slot.category} slot={slot} team={team} actions={actions} onSet={onSet} />
        </>
      );
    }}</Loaded>
  );
}

export default function Trials({ path }) {
  const [category, position] = path;
  if (category) return <SlotSheet key={`${category}-${position}`} category={category} position={position} />;
  return <Overview />;
}
