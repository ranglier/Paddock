import { useState } from 'react';
import { formatDate, roster } from '../api.js';
import { Back, Copy, ErrorBox, Loading, PageHead, useLoad } from '../ui.jsx';
import { CaptureQueue, CaptureResult } from '../capture.jsx';

const EXPORT_FILES = ['card_data.json', 'support_card_data.json', 'trained_chara_data.json'];
const MASTER = 'master.mdb';
const FAMILY_LABELS = { umas: 'Umas', supports: 'Cartes support', veterans: 'Vétérans' };
const FIELD_LABELS = { rarity: 'étoiles', talent_level: 'éveil', level: 'niveau', max_level: 'niveau max',
  limit_break_count: 'LB' };

function size(bytes) {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} Kio`;
  return `${(bytes / 1024 / 1024).toFixed(1)} Mio`;
}

function Change({ change, idKey, names }) {
  const fields = Object.keys(change.after || {}).filter((k) => change.before?.[k] !== change.after[k]);
  return (
    <li className="small">
      {names?.[String(change[idKey])] || `${idKey === 'card_id' ? 'uma' : 'carte'} ${change[idKey]}`} :
      {' '}{fields.map((f) => `${FIELD_LABELS[f] || f} ${change.before?.[f]} > ${change.after[f]}`).join(', ')}
    </li>
  );
}

// Objets cités, par leur nom du référentiel (names du résumé) quand il est connu.
function ids(list, names) {
  if (!list?.length) return null;
  const label = (i) => names?.[String(i)] || String(i);
  const shown = list.slice(0, 12).map(label).join(', ');
  return list.length > 12 ? `${shown}… (+${list.length - 12})` : shown;
}

const REFERENCE_STATUS = { will_import: 'sera importé dans le référentiel du jeu', imported: 'importé' };

function ReferenceResult({ reference }) {
  if (!reference) return null;
  if (reference.status === 'refused') {
    return <p className="warning small">master.mdb ignoré : {reference.reason}</p>;
  }
  const unchanged = reference.import && reference.import.changed === false;
  return (
    <div className="small">
      <p>master.mdb : {REFERENCE_STATUS[reference.status] || reference.status}
        {reference.status === 'imported' && (unchanged ? ' (référentiel inchangé)' : ' (référentiel mis à jour)')}.
      </p>
      {reference.comparison?.changed && (
        <p className="warning">Objets du jeu modifiés : {Object.entries(reference.comparison.objects_count || {})
          .map(([k, n]) => `${k} ${n}`).join(', ')}. Alerte de veille créée
          {reference.flagged_notes ? ` ; ${reference.flagged_notes} note(s) à revoir` : ''}.</p>
      )}
      {reference.warnings?.length > 0 && <ul className="plain warning">{reference.warnings.map((w) => (
        <li key={w}>{w}</li>))}</ul>}
    </div>
  );
}

function Summary({ summary }) {
  const families = summary.families || [];
  return (
    <>
      <p><strong>{summary.changes ?? 0}</strong> ligne(s) touchée(s).</p>
      {families.map((family) => {
        const part = summary[family] || {};
        const idKey = family === 'umas' ? 'card_id' : 'support_card_id';
        return (
          <div key={family} className="family">
            <h3>
              {FAMILY_LABELS[family] || family} <span className="muted small">({part.total ?? '?'} dans l'export)</span>
            </h3>
            <ul className="plain small">
              <li>Nouveaux : {part.new?.length || 0}
                {part.new?.length ? <span className="muted"> ({ids(part.new, part.names)})</span> : null}</li>
              {family === 'veterans' ? (
                <>
                  <li>Modifiés : {part.changed?.length || 0}</li>
                  <li>Sortis du jeu : {part.left?.length || 0}{part.left?.length
                    ? <span className="muted"> ({ids(part.left, part.names)})</span> : null}</li>
                  <li>Revenus : {part.restored?.length || 0}</li>
                </>
              ) : (
                <>
                  <li>Modifiés : {part.changed?.length || 0}</li>
                  {part.changed?.length > 0 && (
                    <li><ul className="plain indent">
                      {part.changed.slice(0, 30).map((c) => <Change key={c[idKey]} change={c} idKey={idKey}
                        names={part.names} />)}
                    </ul></li>
                  )}
                  <li>Retirés : {part.removed?.length || 0}{part.removed?.length
                    ? <span className="muted"> ({ids(part.removed, part.names)})</span> : null}</li>
                  {part.updated_quietly > 0 && (
                    <li className="muted">Mises à jour mineures : {part.updated_quietly}</li>
                  )}
                </>
              )}
            </ul>
          </div>
        );
      })}
      <CaptureResult block={summary.captures} />
      <ReferenceResult reference={summary.reference} />
      {summary.warnings?.length > 0 && <ul className="plain small warning">{summary.warnings.map((w) => (
        <li key={w}>{w}</li>))}</ul>}
    </>
  );
}

function Upload({ isAdmin, onImported }) {
  const [files, setFiles] = useState([]);
  const [refused, setRefused] = useState([]);
  const [step, setStep] = useState({ name: 'choose' });
  const allowed = isAdmin ? [...EXPORT_FILES, MASTER] : EXPORT_FILES;

  const choose = (event) => {
    const list = Array.from(event.target.files || []);
    setFiles(list.filter((f) => allowed.includes(f.name)));
    setRefused(list.filter((f) => !allowed.includes(f.name)).map((f) => f.name));
    setStep({ name: 'choose' });
  };
  const run = async (name, action) => {
    setStep({ name: `${name}-busy` });
    try {
      setStep({ name, result: await action(files) });
      if (name === 'upload') onImported?.();
    } catch (error) {
      setStep({ name: 'choose', error });
    }
  };
  // master.mdb seul (administrateur) : mise à jour du référentiel sans fichier d'export.
  const hasExport = files.some((f) => EXPORT_FILES.includes(f.name) || (isAdmin && f.name === MASTER));

  return (
    <section className="card">
      <h2>Fichiers d'export</h2>
      <p className="muted small">{EXPORT_FILES.join(', ')}{isAdmin ? ' ; master.mdb pour le référentiel.' : '.'}</p>
      <label className="dropzone" htmlFor="imp-files">
        Choisir les fichiers
        <input id="imp-files" type="file" multiple accept={isAdmin ? '.json,.mdb' : '.json'} onChange={choose} />
      </label>
      {files.length > 0 && (
        <ul className="plain small">
          {files.map((f) => <li key={f.name}>{f.name} <span className="muted">({size(f.size)})</span></li>)}
        </ul>
      )}
      {refused.length > 0 && (
        <p className="warning small">Ignoré(s) : {refused.join(', ')}. Noms attendus : {allowed.join(', ')}.</p>
      )}
      {step.error && <ErrorBox error={step.error} />}

      {(step.name === 'choose' || step.name === 'preview-busy') && (
        <button type="button" className="primary" disabled={!hasExport || step.name === 'preview-busy'}
          onClick={() => run('preview', roster.preview)}>
          {step.name === 'preview-busy' ? 'Lecture des fichiers…' : 'Voir les différences'}</button>
      )}
      {!hasExport && files.length > 0 && <p className="muted small">Il faut au moins un fichier d'export.</p>}

      {(step.name === 'preview' || step.name === 'upload-busy') && (
        <div className="panel">
          <h2>Aperçu : rien n'est encore écrit</h2>
          <Summary summary={step.result || {}} />
          <div className="actions">
            <button type="button" className="primary" disabled={step.name === 'upload-busy'}
              onClick={() => run('upload', roster.upload)}>
              {step.name === 'upload-busy' ? 'Import en cours…' : 'Confirmer l\'import'}</button>
            <button type="button" onClick={() => setStep({ name: 'choose' })}>Annuler</button>
          </div>
        </div>
      )}
      {step.name === 'upload' && (
        <div className="panel">
          <p className="success" role="status">Import enregistré le {formatDate(step.result.imported_at
            || step.result.reference?.import?.imported_at)}.</p>
          <Summary summary={step.result} />
          <button type="button" onClick={() => { setFiles([]); setStep({ name: 'choose' }); }}>Nouvel import</button>
        </div>
      )}
    </section>
  );
}

function UploadToken() {
  const load = useLoad(() => roster.token(), []);
  const [secret, setSecret] = useState(null);
  const [error, setError] = useState(null);
  const state = load.data;
  const act = async (action) => {
    setError(null);
    try {
      const out = await action();
      setSecret(out?.token || null);
      load.reload();
    } catch (err) {
      setError(err);
    }
  };
  const create = () => {
    if (state?.exists && !window.confirm('Un nouveau jeton remplace l\'actuel : le script d\'envoi devra être '
      + 'reconfiguré. Continuer ?')) return;
    act(roster.newToken);
  };
  const revoke = () => {
    if (window.confirm('Révoquer le jeton d\'envoi ? Le script ne pourra plus envoyer de fichiers.')) {
      act(roster.revokeToken);
    }
  };
  return (
    <section className="card">
      <h2>Jeton d'envoi du script</h2>
      <p className="muted small">Pour le script d'envoi du PC (deploy/sync) ; réservé à l'envoi des fichiers.</p>
      {load.error && <ErrorBox error={load.error} onRetry={load.reload} />}
      {load.loading && !state && <Loading />}
      {state && (state.exists ? (
        <p className="small">Jeton actif, créé le {formatDate(state.created_at)}
          {state.last_used_at ? `, dernier envoi le ${formatDate(state.last_used_at)}` : ', jamais utilisé'}.</p>
      ) : <p className="muted small">Aucun jeton.</p>)}
      {secret && (
        <div className="reveal">
          <p className="warning">Jeton affiché une seule fois : copiez-le maintenant dans le script d'envoi
            (option -SaveToken). Ne le collez nulle part ailleurs : ni conversation, ni courriel, ni fichier
            partagé.</p>
          <Copy value={secret} />
        </div>
      )}
      {error && <ErrorBox error={error} />}
      {state && (
        <div className="actions">
          <button type="button" onClick={create}>
            {state.exists ? 'Remplacer le jeton' : 'Créer un jeton'}</button>
          {state.exists && <button type="button" className="danger" onClick={revoke}>Révoquer</button>}
        </div>
      )}
    </section>
  );
}

export default function Import({ user }) {
  const [imports, setImports] = useState(0);
  return (
    <>
      <PageHead back={<Back href="#/plus" history>Plus</Back>} title="Import du roster"
        subtitle="Aperçu des différences, puis confirmation." />
      <Upload isAdmin={user.role === 'admin'} onImported={() => setImports((n) => n + 1)} />
      <CaptureQueue version={imports} />
      <UploadToken />
    </>
  );
}
