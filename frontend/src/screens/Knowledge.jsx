// Base de connaissance : file de revue, recherche dans les notes et dans les textes de référence.
// Chaque note montre sa source, son statut, son état et son âge.
import { useState } from 'react';
import { bridge, formatAge, formatDay } from '../api.js';
import { Back, Empty, ErrorBox, Loaded, Loading, Pager, Segments, useLoad } from '../ui.jsx';

const PAGE = 20;
const STATE_TONES = { to_validate: 'amber', validated: 'accent', to_fix: 'coral', stale: '' };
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
    <article className="card note">
      {proposed && <p className="warning small">Proposée par Claude : à valider par vous.</p>}
      <h2>{note.title || note.level_label || 'Note'}</h2>
      <p className="pre">{note.text}</p>
      {note.truncated && !full && <a href={`#/notes/note/${note.id}`}>Lire la note entière</a>}
      <ul className="chips" aria-label="Statut et état">
        <li className="chip">{note.level_label || note.level}</li>
        <li className="chip">{note.status_label || note.status}</li>
        <li className={`chip ${STATE_TONES[note.state] || ''}`}>{note.state_label || note.state}</li>
      </ul>
      <p className="small">Source : {note.source?.url ? (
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
      <div className="segments" role="group" aria-label="Affichage">
        <button type="button" className={mode === 'one' ? 'active' : ''} aria-pressed={mode === 'one'}
          onClick={() => setMode('one')}>Une à la fois</button>
        <button type="button" className={mode === 'list' ? 'active' : ''} aria-pressed={mode === 'list'}
          onClick={() => setMode('list')}>En liste</button>
      </div>
      <Loaded load={load}>{(data) => {
        const doneIds = new Set(done.map((n) => n.id));
        const pending = data.items.filter((n) => !doneIds.has(n.id));
        const remaining = Math.max(0, data.total - done.length);
        if (data.total === 0) return <Empty>Aucune note à revoir.</Empty>;
        return (
          <>
            <p className="small">
              {remaining} note(s) à revoir{done.length ? `, ${done.length} revue(s) à l'instant` : ''}.
            </p>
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

function SearchBox({ initial, onSearch, label }) {
  const [text, setText] = useState(initial || '');
  return (
    <form className="search" role="search" onSubmit={(e) => { e.preventDefault(); onSearch(text.trim()); }}>
      <label htmlFor="kn-q" className="sr-only">{label}</label>
      <input id="kn-q" type="search" value={text} placeholder="mots à chercher"
        onChange={(e) => setText(e.target.value)} />
      <button type="submit" className="primary auto">Chercher</button>
    </form>
  );
}

let lastQuery = '';

function Search() {
  const [query, setQuery] = useState(lastQuery);
  const run = (q) => { lastQuery = q; setQuery(q); };
  const notes = useLoad(() => (query ? bridge.list('note', { query }, 0, PAGE) : Promise.resolve(null)), [query]);
  const docs = useLoad(() => (query ? bridge.tool('doc_search', { query, limit: 10 }) : Promise.resolve(null)),
    [query]);
  return (
    <>
      <SearchBox initial={query} onSearch={run} label="Chercher dans les notes et le document de référence" />
      {!query && <p className="muted small">Cherche dans vos notes et dans les textes de référence importés.</p>}
      {query && (
        <>
          <h2 className="section-title">Notes</h2>
          {notes.error && <ErrorBox error={notes.error} onRetry={notes.reload} />}
          {notes.loading && <Loading />}
          {notes.data && (notes.data.items.length === 0 ? <Empty>Aucune note.</Empty>
            : notes.data.items.map((n) => <NoteCard key={n.id} note={n} onReviewed={() => notes.reload()} />))}
          <h2 className="section-title">Textes de référence</h2>
          {docs.error && <ErrorBox error={docs.error} onRetry={docs.reload} />}
          {docs.loading && <Loading />}
          {docs.data && (
            <>
              {docs.data.documents?.length === 0 && (
                <p className="warning small">Aucun texte de référence importé : un administrateur déclare son
                  adresse dans Plus &gt; Documents de référence.</p>
              )}
              {docs.data.results?.length === 0 && docs.data.documents?.length > 0 && <Empty>Aucune section.</Empty>}
              <ul className="rows links">
                {(docs.data.results || []).map((r) => (
                  <li key={r.id}>
                    <a href={`#/notes/section/${r.id}`}>
                      <strong>{(r.section_path || []).join(' > ') || r.title}</strong>
                      <span className="small">{r.excerpt}</span>
                      <span className="muted small">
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
      <Back href="#/notes">Connaissance</Back>
      <Loaded load={load}>{(note) => (
        <NoteCard note={note} full onReviewed={(n) => load.setData({ ...note, ...n })} />
      )}</Loaded>
    </>
  );
}

function SectionPage({ id }) {
  const load = useLoad(() => bridge.get('doc_section', id), [id]);
  return (
    <>
      <Back href="#/notes/recherche">Recherche</Back>
      <Loaded load={load}>{(s) => (
        <article className="card">
          <p className="muted small">{s.doc_title}, version {s.doc_version}
            {s.source_date ? ` (${formatDay(s.source_date)})` : ''}
            {s.stale ? ' · absente de la dernière version' : ''}
            {s.source_checked_at ? ` · document vérifié ${formatAge(s.source_checked_at)}` : ''}</p>
          <h1>{(s.section_path || []).join(' > ') || s.title}</h1>
          <p className="pre">{s.text}</p>
          {/^https:\/\//.test(s.source_url || '') && <p className="small">
            <a href={s.source_url} target="_blank" rel="noreferrer noopener">
            Source</a></p>}
        </article>
      )}</Loaded>
    </>
  );
}

export default function Knowledge({ path }) {
  const [tab = '', id] = path;
  if (tab === 'note' && id) return <NotePage id={id} />;
  if (tab === 'section' && id) return <SectionPage id={id} />;
  const current = tab === 'recherche' ? 'recherche' : '';
  return (
    <>
      <h1>Connaissance</h1>
      <Segments base="notes" current={current} label="Connaissance"
        items={[['', 'À revoir'], ['recherche', 'Recherche']]} />
      {current === '' ? <ReviewQueue /> : <Search />}
    </>
  );
}
