// Team Trials (contrat : docs/fr/team-trials.md) : les 15 places de l'équipe et la file des runs à faire. L'écran
// montre des faits par place et garde l'ordre posé par le joueur ou par Claude : il ne trie rien et ne compare rien.
import { useState } from 'react';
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
  CATEGORY_LABELS, LINE_STATES, aptitudeFilter, aptitudeFilterText, coverageText, duplicateText, findSlot, moved,
  placeLabel, placesOf, rosterKeys, runHref, skillsText, veteranDate,
} from './trialsModel.js';

const PAGE = 25;
const PLACES = [1, 2, 3];
const STYLES = ['front', 'pace', 'late', 'end'];

// Une écriture à la fois ; l'équipe est relue ensuite, avec les nouvelles révisions. Révision périmée (409) : relire.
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
      setError(err);
      return false;
    } finally {
      setBusy(false);
    }
  };
  const retry = error?.status === 409 ? () => { setError(null); load.reload(); } : undefined;
  return { busy, run, errorBox: <ErrorBox error={error} onRetry={retry} /> };
}

function Duplicates({ items }) {
  return items.map((d) => (
    <p key={d.chara_id} className="notice warn small">{duplicateText(d)} Un personnage ne court qu'une fois sur les 15
      places.</p>
  ));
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
      <Duplicates items={team.duplicates} />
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
  const [form, setForm] = useState({ title: '', place: 'sprint', reason: '' });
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
      <select id="tq-place" value={form.place} onChange={set('place')}>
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
  const [run, setRun] = useState(null);
  const save = async () => {
    const ok = await actions.run('trials_queue_update', { id: line.id, base_revision: line.revision,
      changes: { run_id: run.id } });
    if (ok) onDone();
  };
  return (
    <div className="panel" role="group" aria-label={`Lier une run à « ${line.title} »`}>
      <RunPicker id={`tl-${line.id}`} value={run?.id} onPick={setRun} />
      <div className="actions">
        <button type="button" className="primary" disabled={!run || actions.busy} onClick={save}>Lier la run</button>
        <button type="button" className="ghost" onClick={onDone}>Annuler</button>
      </div>
    </div>
  );
}

function LineText({ line }) {
  return (
    <>
      <strong>{line.title}</strong>
      <span className="row-meta">{[placeLabel(line.category, line.slot), LINE_STATES[line.state] || line.state,
        line.run ? 'fiche de run' : null].filter(Boolean).join(' · ')}</span>
      {line.reason && <span className="row-meta clamp">{line.reason}{line.reason_cut ? '…' : ''}</span>}
    </>
  );
}

function QueueLine({ line, items, actions, onLink }) {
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
    <li className="item-row">
      <Main className="item-main" href={href || undefined}><LineText line={line} /></Main>
      <RowActions label={`Actions : ${line.title}`} actions={[
        { label: `Monter ${line.title}`, icon: 'up', disabled: actions.busy || at === 0, onClick: () => move(-1) },
        { label: `Descendre ${line.title}`, icon: 'down', disabled: actions.busy || at === items.length - 1,
          onClick: () => move(1) },
        { label: 'Marquer faite', menu: true, onClick: () => update({ state: 'done' }) },
        line.run ? { label: 'Retirer la fiche de run liée', menu: true, onClick: () => update({ run_id: null }) }
          : { label: 'Lier une fiche de run', menu: true, onClick: onLink },
        { label: 'Abandonner', menu: true, onClick: () => update({ state: 'dropped' }) },
      ]} />
    </li>
  );
}

function Queue({ team, actions }) {
  const [adding, setAdding] = useState(false);
  const [linking, setLinking] = useState(null);
  const { items, limit } = team.queue;
  const linked = items.find((i) => i.id === linking);
  const { closed } = team;
  return (
    <section className="card" aria-labelledby="tt-queue">
      <div className="card-head"><h2 id="tt-queue">Runs à faire</h2></div>
      {actions.errorBox}
      {items.length ? (
        <ol className="rows trials-queue">
          {items.map((line) => (
            <QueueLine key={line.id} line={line} items={items} actions={actions}
              onLink={() => { setAdding(false); setLinking(line.id); }} />
          ))}
        </ol>
      ) : <Empty>Aucune run dans la file.</Empty>}
      {linked && <LinkRun key={linked.id} line={linked} actions={actions} onDone={() => setLinking(null)} />}
      {adding ? <AddLine actions={actions} onDone={() => setAdding(false)} /> : (
        <button type="button" disabled={items.length >= limit}
          onClick={() => { setLinking(null); setAdding(true); }}>Ajouter une run</button>
      )}
      {closed.total > 0 && (
        <MoreInfo label={`Runs closes (${closed.total})`}>
          <ul className="rows">
            {closed.items.map((line) => (
              <li key={line.id} className="item-row">
                <div className="item-main"><strong>{line.title}</strong>
                  <span className="row-meta">{placeLabel(line.category, line.slot)} · {LINE_STATES[line.state]} le
                    {' '}{formatDay(line.closed_at)}</span></div>
                <button type="button" className="small" disabled={actions.busy} aria-label={`Rouvrir ${line.title}`}
                  onClick={() => actions.run('trials_queue_update', { id: line.id, base_revision: line.revision,
                    changes: { state: 'todo' } })}>Rouvrir</button>
              </li>
            ))}
          </ul>
          {closed.total > closed.items.length && (
            <p>Les {closed.items.length} dernières sur {closed.total}.</p>)}
        </MoreInfo>
      )}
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
      {slot.note && <p className="pre small muted">{slot.note}</p>}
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
        if (ok && 'veteran_id' in fields) window.scrollTo(0, 0);
      };
      const here = team.duplicates.filter((d) => d.places.some((p) => p.category === slot.category
        && p.position === slot.position));
      return (
        <>
          <PageHead back={back} title={placeLabel(slot.category, slot.position)}
            subtitle={slot.updated_at ? `Modifiée le ${formatDay(slot.updated_at)}` : undefined} />
          {actions.errorBox}
          <Duplicates items={here} />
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
