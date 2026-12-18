// Base de connaissance : file de revue, recherche dans les notes et dans les textes de référence.
// Chaque note montre sa source, son statut, son état et son âge.
import { useState } from 'react';
import { bridge, formatAge, formatDay } from '../api.js';
import { Back, Empty, ErrorBox, Loaded, Loading, PageHead, Pager, Segments, useLoad } from '../ui.jsx';
import { FilterBar, SORT_DEFAULTS, sortArgs, useFilters, useSorts } from '../filters.jsx';

const PAGE = 20;
const LINK_LABELS = { skill: 'skill', uma: 'uma', support_card: 'carte', track: 'piste', cm: 'CM',
  general: 'général' };
const VERDICTS = [['still_true', 'Toujours vrai', 'ok'], ['to_fix', 'À corriger', 'fix'], ['stale', 'Périmée', '']];

function linkHref(l) {
  if (['skill', 'uma', 'support_card'].includes(l.type)) return `#/ref/${l.type}/${encodeURIComponent(l.key)}`;
  return null;
}

function age(note) {
  if (note.age_days === null || note.age_days === undefined) return '';
  if (!note.reviewed_at) return `jamais revue · âge ${note.age_days} j`;
  return note.age_days === 0 ? "revue aujourd'hui" : `${note.age_days} j depuis la dernière revue`;
}

function NoteCard({ note, onReviewed, full }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const review = async (verdict) => {
    setBusy(true);
    setError(null);
    try {
      const out = await bridge.tool('note_review', { id: note.id, verdict });
      onReviewed?.(out.note || { ...note, state: verdict });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  const proposed = note.state === 'to_validate' && note.author === 'claude';
  // Une note commune à l'instance (scope « shared ») ne se revoit pas depuis un compte.
  const reviewable = note.scope !== 'shared' && onReviewed;
  return (
    <article className="note">
      <p className="note-meta">{[note.level_label || note.level, note.status_label || note.status,
        note.state_label || note.state].filter(Boolean).join(' · ')}</p>
      <h2>{note.title || note.level_label || 'Note'}</h2>
      <p className="pre">{note.text}</p>
      {note.truncated && !full && <p><a href={`#/notes/note/${note.id}`}>Lire la note entière</a></p>}
      <p className="small muted">Source : {note.source?.url ? (
        <a href={note.source.url} target="_blank" rel="noreferrer noopener">{note.source.label}</a>
      ) : (note.source?.label || 'non indiquée')}{note.source?.date ? `, ${formatDay(note.source.date)}` : ''}
        {(note.source_section_id ?? note.source_note_id) != null && (
          <> · <a href={`#/notes/section/${note.source_section_id ?? note.source_note_id}`}>lire la section</a></>
        )}</p>
      <p className="muted small">{age(note)}{note.updated_at ? ` · modifiée le ${formatDay(note.updated_at)}` : ''}
        {note.author ? ` · auteur ${note.author === 'claude' ? 'Claude' : note.author === 'player' ? 'joueur'
          : note.author}` : ''}</p>
      {note.due_reasons?.length > 0 && (
        <p className="small warning">À revoir : {note.due_reasons.join(' ; ')}</p>
      )}
      {note.links?.length > 0 && (
        <ul className="chips" aria-label="Objets rattachés">
          {note.links.map((l) => {
            const href = linkHref(l);
            const prefix = ['cm', 'track'].includes(l.type) || !l.name ? `${LINK_LABELS[l.type] || l.type} ` : '';
            const text = `${prefix}${l.name || l.key}`;
            return <li key={`${l.type}-${l.key}`} className="chip">{href ? <a href={href}>{text}</a> : text}</li>;
          })}
        </ul>
      )}
      {error && <ErrorBox error={error} />}
      {reviewable && (
        <div className="verdicts" role="group" aria-label="Revue de la note">
          {VERDICTS.map(([verdict, label, tone]) => (
            <button key={verdict} type="button" className={tone} disabled={busy} onClick={() => review(verdict)}>
              {verdict === 'still_true' && proposed ? 'Valider' : label}</button>
          ))}
        </div>
      )}
    </article>
  );
}

function ReviewQueue() {
  const [mode, setMode] = useState('one');
  const [offset, setOffset] = useState(0);
  const [done, setDone] = useState([]);
  const load = useLoad(() => bridge.tool('notes_to_review', { offset, limit: PAGE }), [offset]);
  const onReviewed = (note) => setDone((d) => [...d, note]);
  return (
    <>
      <Loaded load={load}>{(data) => {
        const doneIds = new Set(done.map((n) => n.id));
        const pending = data.items.filter((n) => !doneIds.has(n.id));
        const remaining = Math.max(0, data.total - done.length);
        if (data.total === 0) return <Empty>Aucune note à revoir.</Empty>;
        return (
          <>
            <div className="fb-meta">
              <span className="fb-total grow">
                {remaining} note(s) à revoir{done.length ? `, ${done.length} revue(s) à l'instant` : ''}
              </span>
              <span className="toggle" role="group" aria-label="Affichage">
                <button type="button" aria-pressed={mode === 'one'} onClick={() => setMode('one')}>
                  Une à la fois</button>
                <button type="button" aria-pressed={mode === 'list'} onClick={() => setMode('list')}>En liste</button>
              </span>
            </div>
            {pending.length === 0 ? (
              <>
                <p className="success">Page terminée.</p>
                <button type="button" onClick={() => { setDone([]); load.reload(); }}>Recharger la file</button>
              </>
            ) : (mode === 'one' ? <NoteCard key={pending[0].id} note={pending[0]} onReviewed={onReviewed} />
              : pending.map((n) => <NoteCard key={n.id} note={n} onReviewed={onReviewed} />))}
            {mode === 'list' && (
              <Pager offset={offset} limit={PAGE} total={data.total}
                onChange={(o) => { setDone([]); setOffset(o); }} />
            )}
          </>
        );
      }}</Loaded>
    </>
  );
}

function Search() {
  const state = useFilters('notes.search', { q: '', ...SORT_DEFAULTS });
  const query = state.filters.q;
  const sorts = useSorts('note');
  const sorting = sortArgs(state.filters, sorts);
  const waiting = sorts === null && Boolean(state.filters.sort);
  const notes = useLoad(() => (query && !waiting ? bridge.list('note', { query, ...sorting }, state.offset, PAGE)
    : Promise.resolve(null)), [query, JSON.stringify(sorting), state.offset, waiting]);
  const docs = useLoad(() => (query ? bridge.tool('doc_search', { query, limit: 10 }) : Promise.resolve(null)),
    [query]);
  return (
    <>
      <FilterBar id="kn" state={state} sorts={query ? sorts : null} applied={notes.data?.sort}
        total={query ? notes.data?.total : undefined} unit="note(s)"
        search={{ key: 'q', label: 'Chercher dans les notes et les textes de référence',
          placeholder: 'Mots à chercher' }} />
      {query && (
        <>
          <h2 className="section-title">Notes</h2>
          {notes.error && <ErrorBox error={notes.error} onRetry={notes.reload} />}
          {notes.loading && <Loading />}
          {notes.data && (notes.data.items.length === 0 ? <Empty>Aucune note.</Empty>
            : notes.data.items.map((n) => <NoteCard key={n.id} note={n} onReviewed={() => notes.reload()} />))}
          {notes.data && <Pager offset={state.offset} limit={PAGE} total={notes.data.total}
            onChange={state.setOffset} />}
          <h2 className="section-title">Textes de référence</h2>
          {docs.error && <ErrorBox error={docs.error} onRetry={docs.reload} />}
          {docs.loading && <Loading />}
          {docs.data && (
            <>
              {docs.data.documents?.length === 0 && (
                <p className="muted small">Aucun texte de référence importé.</p>
              )}
              {docs.data.results?.length === 0 && docs.data.documents?.length > 0 && <Empty>Aucune section.</Empty>}
              <ul className="rows links">
                {(docs.data.results || []).map((r) => (
                  <li key={r.id}>
                    <a href={`#/notes/section/${r.id}`}>
                      <strong>{(r.section_path || []).join(' > ') || r.title}</strong>
                      <span className="small clamp">{r.excerpt}</span>
                      <span className="row-meta">
                        {r.doc_title}, version {r.doc_version}{r.stale ? ' · périmée' : ''}
                      </span>
                    </a>
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </>
  );
}

function NotePage({ id }) {
  const load = useLoad(() => bridge.get('note', id), [id]);
  return (
    <>
      <Back href="#/notes" history>Notes</Back>
      <Loaded load={load}>{(note) => (
        <NoteCard note={note} full onReviewed={(n) => load.setData({ ...note, ...n })} />
      )}</Loaded>
    </>
  );
}

function SectionPage({ id }) {
  const load = useLoad(() => bridge.get('doc_section', id), [id]);
  return (
    <Loaded load={load}>{(s) => (
        <article>
          <PageHead back={<Back href="#/notes/recherche" history>Recherche</Back>}
            title={(s.section_path || []).join(' > ') || s.title}
            subtitle={`${s.doc_title}, version ${s.doc_version}${s.source_date ? ` (${formatDay(s.source_date)})` : ''}`
              + `${s.stale ? ' · absente de la dernière version' : ''}`
              + `${s.source_checked_at ? ` · vérifié ${formatAge(s.source_checked_at)}` : ''}`} />
          <p className="pre">{s.text}</p>
          {/^https:\/\//.test(s.source_url || '') && <p className="small">
            <a href={s.source_url} target="_blank" rel="noreferrer noopener">
            Source</a></p>}
        </article>
      )}</Loaded>
  );
}

export default function Knowledge({ path }) {
  const [tab = '', id] = path;
  if (tab === 'note' && id) return <NotePage id={id} />;
  if (tab === 'section' && id) return <SectionPage id={id} />;
  const current = tab === 'recherche' ? 'recherche' : '';
  return (
    <>
      <PageHead title="Notes" subtitle="Notes de connaissance, sourcées et datées." />
      <Segments base="notes" current={current} label="Connaissance"
        items={[['', 'À revoir'], ['recherche', 'Recherche']]} />
      {current === '' ? <ReviewQueue /> : <Search />}
    </>
  );
}
