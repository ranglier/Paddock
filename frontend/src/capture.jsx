// Vétéranes saisies depuis une capture d'écran (par Claude, via le connecteur) : marque sobre dans le roster,
// champs inconnus, récapitulatif des rapprochements à l'import et traitement manuel des non retrouvées.
// Pas de formulaire de saisie : la saisie passe par Claude (docs/fr/roster.md).
import { useState } from 'react';
import { bridge, formatDay } from './api.js';
import { ErrorBox, Loaded, nameOf, useLoad } from './ui.jsx';

export const UNKNOWN_TEXT = 'inconnu (capture)';

export function isCapture(v) {
  return v?.provenance === 'capture';
}

// Marque de provenance, sur la ligne des étiquettes (même style que « sorti du jeu »).
export function CaptureMark({ v }) {
  if (!isCapture(v)) return null;
  return <span className="tags">saisie par capture du {formatDay(v.capture?.captured_at)}</span>;
}

export function Unknown() {
  return <p className="muted small">{UNKNOWN_TEXT}</p>;
}

// Bandeau de la fiche : provenance, date, état du rapprochement.
export function CaptureNotice({ v }) {
  if (!isCapture(v)) return null;
  return (
    <section className="card minor" aria-label="Provenance">
      <p className="small">Saisie depuis une capture du {formatDay(v.capture?.captured_at)}, provisoire : remplacée
        par la vraie vétérane au prochain import de l'export du PC. État : {v.capture?.state_text}.</p>
      <p className="muted small">Lignée, étincelles, deck, victoires et rang : {UNKNOWN_TEXT}.
        {v.capture?.state !== 'pending' && <> À traiter dans <a href="#/import">Import</a>.</>}</p>
    </section>
  );
}

const LIST_MAX = 12;

function short(list) {
  return list.slice(0, LIST_MAX).map((i) => (i.id ?? i)).join(', ') + (list.length > LIST_MAX ? '…' : '');
}

// Bloc « captures » du résumé d'un import (aperçu ou résultat).
export function CaptureResult({ block }) {
  if (!block) return null;
  const kept = (block.replaced || []).flatMap((r) => r.kept_existing || []);
  return (
    <div className="family">
      <h3>Vétéranes saisies par capture <span className="muted small">({block.total})</span></h3>
      <p className="small">{block.message}.</p>
      <ul className="plain small">
        {(block.replaced || []).length > 0 && (
          <li>Remplacées : {block.replaced.slice(0, LIST_MAX).map((r) => `${r.id} > ${r.veteran_id}`).join(', ')}
          </li>)}
        {(block.unmatched || []).length > 0 && <li>Non retrouvées : {short(block.unmatched)}</li>}
        {(block.ambiguous || []).length > 0 && <li>Plusieurs correspondances : {short(block.ambiguous)}</li>}
        {kept.map((w) => <li key={w} className="muted">{w}</li>)}
      </ul>
    </div>
  );
}

const DIFF_LABELS = { speed: 'Vitesse', stamina: 'Endurance', power: 'Puissance', guts: 'Courage', wiz: 'Sagesse' };

function diffText(d) {
  const parts = [];
  if (d.rank_score) parts.push(`score ${d.rank_score.capture} / ${d.rank_score.veteran}`);
  Object.entries(d.stats || {}).forEach(([k, v]) => parts.push(`${DIFF_LABELS[k] || k} ${v.capture} / ${v.veteran}`));
  Object.entries(d.aptitudes || {}).forEach(([k, v]) => parts.push(`${k} ${v.capture} / ${v.veteran}`));
  if (d.skills) {
    const a = d.skills.only_in_capture.length;
    const b = d.skills.only_in_veteran.length;
    if (a) parts.push(`${a} skill(s) seulement dans la saisie`);
    if (b) parts.push(`${b} skill(s) seulement dans l'import`);
  }
  return parts.length ? `saisie / import : ${parts.join(', ')}` : 'identiques';
}

function CaptureItem({ item, onDone }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const act = async (name, args, question) => {
    if (!window.confirm(question)) return;
    setBusy(true);
    setError(null);
    try {
      await bridge.tool(name, { id: item.id, base_revision: item.revision, ...args });
      onDone();
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  };
  return (
    <li>
      <p className="row-head">
        <a href={`#/roster/veterans/${item.id}`}><strong>{nameOf(item, 'card_id', 'Carte')}</strong></a>
        <span className="row-side">score {item.rank_score}</span>
      </p>
      <p className="muted small">Capture du {formatDay(item.captured_at)} : {item.state_text}.</p>
      {item.candidates?.length > 0 ? (
        <ul className="plain small indent">
          {item.candidates.map((c) => (
            <li key={c.veteran_id}>
              <a href={`#/roster/veterans/${c.veteran_id}`}>vétérane {c.veteran_id}</a>
              {' '}({c.differing_fields} écart(s)) : {diffText(c.differences)}
              {' '}<button type="button" disabled={busy} onClick={() => act('capture_confirm',
                { veteran_id: c.veteran_id }, `Remplacer la saisie par la vétérane ${c.veteran_id} ? Elle reprend `
                + 'son annotation et ses rattachements.')}>C'est elle</button>
            </li>
          ))}
        </ul>
      ) : item.state !== 'pending' && <p className="muted small">Aucune vétérane importée de la même carte.</p>}
      {item.state !== 'pending' && (
        <button type="button" className="danger" disabled={busy} onClick={() => act('capture_delete', {},
          'Supprimer cette saisie, avec son annotation et ses rattachements ?')}>Supprimer la saisie</button>
      )}
      {error && <ErrorBox error={error} />}
    </li>
  );
}

// Saisies par capture du compte, avec le traitement manuel de celles que l'import n'a pas pu rapprocher.
export function CaptureQueue({ version = 0 }) {
  const load = useLoad(() => bridge.tool('capture_list', { limit: 50 }), [version]);
  if (!load.data?.total && !load.error) return null;
  return (
    <section className="card">
      <h2>Vétéranes saisies par capture</h2>
      <p className="muted small">Saisies par Claude depuis des captures d'écran. Remplacées automatiquement au
        prochain import seulement si une vétérane a exactement la même signature (carte, score, stats, aptitudes,
        skills) ; sinon, choisir ici.</p>
      <Loaded load={load}>{(data) => (
        <ul className="rows">
          {data.items.map((item) => <CaptureItem key={item.id} item={item} onDone={load.reload} />)}
        </ul>
      )}</Loaded>
    </section>
  );
}
