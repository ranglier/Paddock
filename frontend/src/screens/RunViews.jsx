// Les deux vues de tête d'une fiche de run, faites pour le téléphone, le jeu ouvert à côté : « Lancer la run » (dans
// l'ordre des écrans du jeu) et « Acheter les skills » (liste courte à cocher). Des faits, aucune appréciation.
import { useState } from 'react';
import { formatDay } from '../api.js';
import { SupportArt, UmaArt } from '../art.jsx';
import { APTITUDE_LABELS, CardTypeBadge, STAT_LABELS } from '../badges.jsx';
import { EntityLink } from '../links.jsx';
import { CopyButton, MoreInfo } from '../ui.jsx';
import { cardName } from './prepModel.js';
import {
  buyList, conditionMarks, conditionText, eventHint, eventNote, lendersOf, readBought, splitCardName, uniqueChain,
  writeBought,
} from './runModel.js';

const points = (n) => Number(n).toLocaleString('fr-FR');

// --- Lancer la run ---------------------------------------------------------------------------------------------

function OwnedParent({ owned }) {
  if (!owned) return <p className="muted small">Non renseigné.</p>;
  const v = owned.veteran;
  if (!v) return <p className="muted small">Vétérane {owned.veteran_id} absente de la base.</p>;
  return (
    <a className="art-row launch-line" href={`#/roster/veterans/${owned.veteran_id}`}>
      <UmaArt cardId={v.card_id} name={cardName(v, v.card_id)} />
      <span className="art-text">
        <span className="launch-score">score {points(v.rank_score)}</span>
        <span className="muted small">{cardName(v, v.card_id)}
          {v.status === 'left' ? ' · sortie du jeu' : ''}
          {v.provenance === 'capture' ? ` · saisie par capture du ${formatDay(v.capture?.captured_at)}` : ''}</span>
      </span>
    </a>
  );
}

function Lender({ row }) {
  const name = row.name || (row.main ? 'Prêteur principal' : 'Remplaçant');
  const facts = [row.uma, row.affinity && `affinité ${row.affinity}`, row.chosen && 'utilisé pour cette run'];
  return (
    <li className="lender">
      {row.cardId && <UmaArt cardId={row.cardId} name={row.uma || 'Parent emprunté'} />}
      <div className="art-text">
        <strong>{name}</strong>
        {row.score && <span className="launch-score">score {points(row.score)}</span>}
        {facts.some(Boolean) && <span className="muted small">{facts.filter(Boolean).join(' · ')}</span>}
        {row.readScore && (
          <span className="muted small">uma.moe le {formatDay(row.readAt)} : score {points(row.readScore)}</span>
        )}
        {row.fromReading && <span className="muted small">d'après uma.moe le {formatDay(row.readAt)}</span>}
        {row.note && <span className="muted small">{row.note}</span>}
      </div>
      {row.id && (
        <div className="lender-id">
          <CopyButton value={row.id} label={`Copier l'identifiant de ${name}`} />
          <code>{row.id}</code>
        </div>
      )}
    </li>
  );
}

function BorrowedParent({ run }) {
  const rows = lendersOf(run);
  if (!rows.length) return <p className="muted small">Non renseigné.</p>;
  const { description } = run.parents.borrowed;
  return (
    <>
      <ul className="rows lenders">
        {rows.map((row, i) => <Lender key={row.id || `row-${i}`} row={row} />)}
      </ul>
      {/* Run d'avant les remplaçants structurés : la description est seule à les nommer, elle reste visible. */}
      {description && (rows.length > 1
        ? <MoreInfo label="Description du parent"><p className="pre">{description}</p></MoreInfo>
        : <p className="pre small">{description}</p>)}
    </>
  );
}

function DeckLine({ card }) {
  const full = cardName(card, card.support_card_id);
  const { title, name } = splitCardName(full);
  const borrowed = card.source === 'borrowed';
  return (
    <li className={borrowed ? 'deck-borrowed' : undefined}>
      <a className="art-row launch-line" href={`#/ref/support_card/${card.support_card_id}`}>
        <SupportArt id={card.support_card_id} name={full} />
        <span className="art-text">
          <span className="row-head"><strong>{name}</strong>
            <span className="row-side">{borrowed ? 'à emprunter'
              : card.owned ? `niv. ${card.owned.level} · LB ${card.owned.limit_break_count}` : 'possédée'}</span></span>
          <span className="deck-line-meta">
            {card.type_label && <CardTypeBadge typeLabel={card.type_label} />}
            {title && <span className="deck-title">{title}</span>}
          </span>
        </span>
      </a>
    </li>
  );
}

export function LaunchView({ run, candidate }) {
  const uma = cardName(run.uma, run.card_id, 'uma');
  return (
    <div className="launch">
      <dl className="kv">
        <dt>Scénario</dt>
        <dd>{run.scenario_id ? run.scenario?.name || `scénario ${run.scenario_id}`
          : <span className="muted">non renseigné</span>}</dd>
        <dt>Uma</dt>
        <dd><EntityLink kind="uma" id={run.card_id}>{uma}</EntityLink>
          {candidate.style && run.kind === 'build' && (
            <span className="muted"> · {APTITUDE_LABELS[candidate.style]}</span>)}</dd>
      </dl>
      <section aria-labelledby="own-parent">
        <h2 id="own-parent">Parent possédé</h2>
        <OwnedParent owned={run.parents?.owned} />
      </section>
      <section aria-labelledby="lent-parent">
        <h2 id="lent-parent">Parent à emprunter</h2>
        <BorrowedParent run={run} />
      </section>
      <section aria-labelledby="deck-title">
        <h2 id="deck-title">Deck</h2>
        {run.deck?.length ? (
          <ul className="deck-lines">
            {run.deck.map((card) => <DeckLine key={card.support_card_id} card={card} />)}
          </ul>
        ) : <p className="muted small">Deck non renseigné.</p>}
      </section>
    </div>
  );
}

// --- Acheter les skills ------------------------------------------------------------------------------------------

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

// Repère discret : ce dont dépend la condition d'un skill ; au toucher, la condition telle que le jeu l'écrit.
function ConditionMark({ skill, id }) {
  const marks = conditionMarks(skill);
  if (!marks.length) return null;
  return (
    <details className="cond-mark">
      <summary>{marks.join(' · ')}</summary>
      {conditionText(skill).map((line, i) => <code key={i} className="cond">{line}</code>)}
      <p className="small"><EntityLink kind="skill" id={id}>Fiche du skill</EntityLink></p>
    </details>
  );
}

// Repère discret : un événement d'une carte du deck peut donner ce skill en indice ; au toucher, les cartes.
function EventMark({ run, id }) {
  const hint = eventHint(run, id);
  if (!hint) return null;
  return (
    <details className="cond-mark">
      <summary>{hint.label}</summary>
      <ul className="plain small">
        {hint.cards.map((c) => (
          <li key={c.id}><EntityLink kind="support_card" id={c.id}>{c.name}</EntityLink></li>
        ))}
      </ul>
      <p className="muted small">{hint.note}</p>
    </details>
  );
}

// Ce que la condition de l'unique demande en skills déclenchés, et ce que la run prévoit : une ligne à déplier.
function UniqueChain({ chain }) {
  const facts = uniqueChain(chain);
  if (!facts) return null;
  return (
    <details className="cond-mark unique-chain">
      <summary>{facts.line}</summary>
      {facts.conditions.map((line, i) => <code key={i} className="cond">{line}</code>)}
      {facts.skills.length > 0 && (
        <ul className="plain">
          {facts.skills.map((s) => (
            <li key={s.id}><EntityLink kind="skill" id={s.id}>{s.name}</EntityLink>
              {s.marks.length > 0 && <span className="muted small"> · {s.marks.join(' · ')}</span>}</li>
          ))}
          {facts.more > 0 && <li className="muted small">et {facts.more} de plus</li>}
        </ul>
      )}
      {facts.notes.map((text, i) => <p key={i} className="muted small">{text}</p>)}
    </details>
  );
}

function KeepCondition({ c, run }) {
  if (!c.skills?.length) {
    return (
      <li><strong>{c.label || describeCondition(c)}</strong>
        {c.label && <span className="muted small"> : {describeCondition(c)}</span>}</li>
    );
  }
  const need = c.type === 'skills_count' ? `au moins ${c.min} parmi` : c.skills.length > 1 ? 'tous ces skills' : '';
  return (
    <li>
      {c.label && <strong>{c.label}</strong>}
      {need && <span className="muted small">{c.label ? ' : ' : ''}{need}</span>}
      <ul className="keep-skills">
        {c.skills.map((s) => (
          <li key={s.skill_id}>
            <EntityLink kind="skill" id={s.skill_id}>{s.name || `skill ${s.skill_id}`}</EntityLink>
            <ConditionMark skill={s} id={s.skill_id} />
            <EventMark run={run} id={s.skill_id} />
          </li>
        ))}
      </ul>
    </li>
  );
}

function KeepRule({ run }) {
  const rule = run.keep_rule;
  return (
    <section className="card" aria-labelledby="keep-title">
      <h2 id="keep-title">Garder la run si elle a…</h2>
      {rule?.length ? (
        <ul className="plain keep-rule">{rule.map((c, i) => <KeepCondition key={i} c={c} run={run} />)}</ul>
      ) : <p className="muted">Aucune règle de conservation saisie.</p>}
    </section>
  );
}

function Category({ cat, run, bought, onToggle }) {
  return (
    <li>
      {cat.why.length > 0 ? (
        <details className="why">
          <summary><h3>{cat.title}</h3><span className="muted small">pourquoi</span></summary>
          {cat.why.map((text, i) => <p key={i} className="muted small pre">{text}</p>)}
        </details>
      ) : <h3 className="why-none">{cat.title}</h3>}
      <ul className="checks buys">
        {cat.skills.map((s, i) => (
          <li key={`${s.id}-${i}`}>
            <label>
              <input type="checkbox" checked={Boolean(bought[s.id])} onChange={() => onToggle(s.id)} />
              <span className="buy-name">{s.name}{s.inRule && <span className="muted small"> · règle</span>}</span>
              {s.cost !== null && <span className="buy-cost">{s.cost} pts</span>}
            </label>
            <ConditionMark skill={s} id={s.id} />
            <EventMark run={run} id={s.id} />
          </li>
        ))}
      </ul>
    </li>
  );
}

export function BuyView({ run }) {
  const [bought, setBought] = useState(() => readBought(run.id));
  const save = (next) => { writeBought(run.id, next); setBought(next); };
  const list = buyList(run);
  const ids = new Set(list.flatMap((cat) => cat.skills.map((s) => s.id)));
  const done = [...ids].filter((id) => bought[id]).length;
  return (
    <>
      <UniqueChain chain={run.unique_chain} />
      <KeepRule run={run} />
      <section className="card" aria-labelledby="buy-title">
        <div className="card-head">
          <h2 id="buy-title">Achats, dans l'ordre</h2>
          {ids.size > 0 && <span className="muted small" role="status">{done} sur {ids.size}</span>}
        </div>
        {list.length === 0 ? <p className="muted">Aucun achat planifié.</p> : (
          <>
            {/* Bouton toujours en place : la liste ne bouge pas sous le doigt à la première coche. */}
            <div className="buy-tools">
              <span className="muted small">Coût de base en points, hors indices.</span>
              <button type="button" className="small" disabled={!done} onClick={() => save({})}>Effacer les
                coches</button>
            </div>
            <ol className="buy-order">
              {list.map((cat, i) => (
                <Category key={i} cat={cat} run={run} bought={bought}
                  onToggle={(id) => save({ ...bought, [id]: !bought[id] })} />
              ))}
            </ol>
          </>
        )}
        {eventNote(run) && <p className="muted small">{eventNote(run)}</p>}
        {run.skills_trimmed && <p className="muted small">{run.skills_trimmed}.</p>}
      </section>
    </>
  );
}
