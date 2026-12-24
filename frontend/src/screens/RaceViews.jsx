// Relevés de course, en lecture seule (Claude les écrit par le connecteur) : lignes « face au peloton » sous les
// cibles d'une run, et liste des entrées d'une préparation. Mise en phrases : raceModel.js.
import { useState } from 'react';
import { bridge, formatDay } from '../api.js';
import { UmaArt } from '../art.jsx';
import { StatLine, StatPill } from '../badges.jsx';
import { EntityLink } from '../links.jsx';
import { Loaded, useLoad } from '../ui.jsx';
import { PREP_KIND, cardName } from './prepModel.js';
import {
  biasText, entryCounts, fieldLines, fieldOrigin, opponentFacts, raceFacts, skillFacts, teamText,
} from './raceModel.js';

// Une ligne par stat qui a une cible. Aucune couleur d'alerte : l'écart se lit, il ne se commente pas.
export function FieldLines({ run, opponents }) {
  const lines = fieldLines(run, opponents);
  if (!lines.length) return null;
  const origin = fieldOrigin(opponents);
  return (
    <>
      {origin && <p className="muted small">{origin}.</p>}
      <ul className="plain field-lines">
        {lines.map((line) => (
          <li key={line.stat}><StatPill stat={line.stat} short={false} /> <span>{line.text}</span></li>
        ))}
      </ul>
      <p className="muted small">Adverses : {biasText(opponents)}.</p>
    </>
  );
}

function Race({ race }) {
  const team = teamText(race);
  return (
    <li>
      <span className="row-head"><strong>Course {race.number}</strong></span>
      <p className="row-meta">{raceFacts(race)}</p>
      {team && <p className="row-meta">Équipe : {team}</p>}
    </li>
  );
}

function Opponent({ sheet }) {
  const name = cardName(sheet.uma, sheet.card_id, 'uma');
  const skills = skillFacts(sheet);
  return (
    <li>
      <div className="art-row">
        <UmaArt cardId={sheet.card_id} name={name} />
        <div className="art-text">
          <EntityLink kind="uma" id={sheet.card_id}>{name}</EntityLink>
          <p className="row-meta">{opponentFacts(sheet)}</p>
        </div>
      </div>
      <StatLine stats={sheet.stats} label={`Stats de ${name}`} />
      {skills.length > 0 && (
        <ul className="plain small">
          {skills.map((s) => (
            <li key={s.id}><EntityLink kind="skill" id={s.id}>{s.name}</EntityLink>
              <span className="muted"> · {s.state}</span></li>
          ))}
        </ul>
      )}
    </li>
  );
}

function EntryDetail({ id }) {
  const load = useLoad(() => bridge.get(PREP_KIND, `entry:${id}`), [id]);
  return (
    <Loaded load={load}>{({ item }) => (
      <>
        {item.note && <p className="pre small">{item.note}</p>}
        {item.races.length > 0 && <ul className="rows">{item.races.map((r) => <Race key={r.number} race={r} />)}</ul>}
        {item.opponents.length > 0 && (
          <>
            <h3>Fiches adverses</h3>
            <ul className="rows">{item.opponents.map((o, i) => <Opponent key={i} sheet={o} />)}</ul>
          </>
        )}
        <p className="muted small">Source : {item.source_label} · relevé modifié le {formatDay(item.updated_at)}</p>
      </>
    )}</Loaded>
  );
}

// Entrée repliée ; ses courses et ses fiches ne sont lues qu'à l'ouverture.
function Entry({ entry }) {
  const [open, setOpen] = useState(false);
  return (
    <li>
      <details className="fold entry" onToggle={(e) => { if (e.target === e.currentTarget) setOpen(e.target.open); }}>
        <summary>
          <span className="entry-head">
            <strong>{[formatDay(entry.date), entry.label].filter(Boolean).join(' · ')}</strong>
            <span className="row-meta">{entryCounts(entry)}</span>
          </span>
        </summary>
        {open && <EntryDetail id={entry.id} />}
      </details>
    </li>
  );
}

// Entrées d'une préparation, la plus récente d'abord (40 au plus) ; rien s'il n'y en a pas.
function EntryList({ prepId }) {
  const load = useLoad(() => bridge.tool('entry_list', { preparation_id: prepId, detail: false, limit: 40 }),
    [prepId]);
  return (
    <section className="card">
      <h2>Relevés de course</h2>
      <Loaded load={load}>{(data) => (
        <ul className="rows entries">{data.items.map((e) => <Entry key={e.id} entry={e} />)}</ul>
      )}</Loaded>
    </section>
  );
}

export function RaceEntries({ prep }) {
  return prep.entries?.total ? <EntryList prepId={prep.id} /> : null;
}
