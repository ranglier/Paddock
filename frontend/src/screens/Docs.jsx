// Documents de référence (administrateurs) : sources vérifiées périodiquement par le serveur, vérification
// immédiate, activation, retrait, et envoi d'un fichier texte pour un document sans adresse publique.
// Tout texte venu d'un document est rendu comme du texte (jamais comme du HTML).
import { useState } from 'react';
import { docsAdmin, formatAge, formatDate, formatDay } from '../api.js';
import { Back, Empty, ErrorBox, Loading, useLoad } from '../ui.jsx';

const STATUS_CLASS = { ok: 'success', unchanged: 'muted', error: 'error' };

function checkMessage(check) {
  if (!check) return null;
  if (check.status === 'ok') {
    const s = check.summary || {};
    return {
      ok: true,
      text: `${check.title} : document importé, ${s.sections ?? 0} section(s) (${s.added ?? 0} ajoutée(s), `
        + `${s.modified ?? 0} modifiée(s), ${s.removed ?? 0} disparue(s) ; ${s.flagged_facts ?? 0} fait(s) à revoir).`,
    };
  }
  if (check.status === 'unchanged') return { ok: true, text: `${check.title} : inchangé depuis le dernier import.` };
  return { ok: false, text: `${check.title} : ${check.message || 'vérification en échec'}` };
}

function hostOf(url) {
  try { return new URL(url).host; } catch { return url; }
}

function SourceCard({ source, onAction, busy }) {
  const s = source;
  return (
    <li className={s.enabled ? '' : 'inactive'}>
      <div className="row-head">
        <strong>{s.title}</strong>
        <span className={`small ${STATUS_CLASS[s.last_status] || 'muted'}`}>{s.last_status_label}</span>
      </div>
      <p className="muted small">
        {s.last_checked_at
          ? <>Vérifié {formatAge(s.last_checked_at)} ({formatDate(s.last_checked_at)})</>
          : 'Jamais vérifié'}
        {s.doc_version && <> · version du {formatDay(s.doc_version)}</>}
        {s.changelog_date && <> · journal du document : {formatDay(s.changelog_date)}</>}
      </p>
      {s.last_error && <p className="error small">{s.last_error}</p>}
      <p className="muted small">
        {s.enabled ? <>Tous les {s.interval_days} j · prochaine vérification {formatDate(s.next_due_at)}</>
          : 'Vérification automatique désactivée'}
        {' · '}{hostOf(s.url)}
      </p>
      <div className="actions">
        <button type="button" className="small primary" disabled={busy}
          onClick={() => onAction('check', s)}>{busy ? 'Vérification…' : 'Vérifier maintenant'}</button>
        <button type="button" className="small" disabled={busy}
          onClick={() => onAction('toggle', s)}>{s.enabled ? 'Désactiver' : 'Activer'}</button>
        <button type="button" className="small danger" disabled={busy}
          onClick={() => onAction('remove', s)}>Supprimer</button>
      </div>
    </li>
  );
}

function NewSource({ state, onDone }) {
  const [form, setForm] = useState({ title: 'Umamusume Global Reference Document', url: '', interval_days: '' });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });
  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      const out = await docsAdmin.create({
        title: form.title, url: form.url,
        interval_days: form.interval_days === '' ? null : Number(form.interval_days),
      });
      setForm({ title: '', url: '', interval_days: '' });
      onDone(out.check);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <form onSubmit={submit}>
      <label htmlFor="ds-title">Titre du document</label>
      <input id="ds-title" required maxLength={200} value={form.title} onChange={set('title')} />
      <label htmlFor="ds-url">Adresse (lien de partage)</label>
      <input id="ds-url" type="url" inputMode="url" autoCapitalize="none" autoCorrect="off" required
        placeholder="https://docs.google.com/document/d/…" value={form.url} onChange={set('url')} />
      <p className="muted small">Document partagé en lecture pour « tous les utilisateurs disposant du lien ».
        Hôtes acceptés : {(state?.allowed_hosts || []).join(', ')}.</p>
      <label htmlFor="ds-interval">Vérifier tous les … jours</label>
      <input id="ds-interval" type="number" inputMode="numeric" min={state?.min_interval_days || 1} max={365}
        placeholder={String(state?.default_interval_days || 7)} value={form.interval_days}
        onChange={set('interval_days')} />
      {error && <p className="error small" role="alert">{error}</p>}
      <button type="submit" className="primary" disabled={busy}>
        {busy ? 'Vérification…' : 'Ajouter et vérifier'}</button>
    </form>
  );
}

function UploadForm({ onDone }) {
  const [form, setForm] = useState({ title: '', version: '', date: '' });
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });
  const submit = async (event) => {
    event.preventDefault();
    if (!file) return;
    setBusy(true);
    setError('');
    try {
      const out = await docsAdmin.upload({ ...form, file });
      onDone({ status: 'ok', title: out.title, summary: out.summary });
      setForm({ title: '', version: '', date: '' });
      setFile(null);
      event.target.reset();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <form onSubmit={submit}>
      <label htmlFor="du-title">Titre du document</label>
      <input id="du-title" required maxLength={200} value={form.title} onChange={set('title')} />
      <label htmlFor="du-version">Version</label>
      <input id="du-version" required maxLength={64} placeholder="par exemple 2025-11-14" value={form.version}
        onChange={set('version')} />
      <label htmlFor="du-date">Date de la version (facultative)</label>
      <input id="du-date" type="date" value={form.date} onChange={set('date')} />
      <label htmlFor="du-file">Fichier texte (UTF-8, 8 Mio au plus)</label>
      <input id="du-file" type="file" accept=".txt,text/plain" required
        onChange={(e) => setFile(e.target.files?.[0] || null)} />
      {error && <p className="error small" role="alert">{error}</p>}
      <button type="submit" className="primary" disabled={busy || !file}>
        {busy ? 'Import…' : 'Importer le fichier'}</button>
    </form>
  );
}

export default function Docs() {
  const load = useLoad(() => docsAdmin.state(), []);
  const [busyId, setBusyId] = useState(null);
  const [message, setMessage] = useState(null);
  const [error, setError] = useState('');
  const state = load.data;

  // Résultat d'un ajout ou d'un envoi : affiché en haut, avec la liste à jour.
  const done = (check) => {
    setError('');
    setMessage(checkMessage(check));
    load.reload();
    window.scrollTo(0, 0);
  };

  const onAction = async (action, source) => {
    if (action === 'remove' && !window.confirm(`Retirer la source « ${source.title} » ? Les sections déjà `
      + 'importées restent consultables.')) return;
    setBusyId(source.id);
    setError('');
    setMessage(null);
    try {
      if (action === 'check') {
        const out = await docsAdmin.check(source.id);
        setMessage(out.check.status === 'deferred' ? { ok: false, text: out.check.message } : checkMessage(out.check));
      } else if (action === 'toggle') {
        await docsAdmin.update(source.id, { enabled: !source.enabled });
      } else {
        await docsAdmin.remove(source.id);
      }
      await load.reload();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusyId(null);
    }
  };

  return (
    <>
      <Back href="#/plus">Plus</Back>
      <h1>Documents de référence</h1>
      <p className="muted small">Paddock relit chaque document à son adresse, à l'intervalle choisi, et ne réimporte
        que ce qui a changé. Claude cite la version et la date de vérification.</p>
      {message && <p className={message.ok ? 'success' : 'error'} role="status">{message.text}</p>}
      {error && <p className="error" role="alert">{error}</p>}

      <section className="card">
        <h2>Sources</h2>
        {load.error && <ErrorBox error={load.error} onRetry={load.reload} />}
        {load.loading && !state && <Loading />}
        {state && state.sources.length === 0 && (
          <Empty>Aucune source : ajoutez l'adresse du document ci-dessous.</Empty>
        )}
        {state && state.sources.length > 0 && (
          <ul className="rows">
            {state.sources.map((s) => (
              <SourceCard key={s.id} source={s} onAction={onAction} busy={busyId === s.id} />
            ))}
          </ul>
        )}
      </section>

      <section className="card">
        <h2>Ajouter une source</h2>
        <NewSource state={state} onDone={done} />
      </section>

      <section className="card">
        <h2>Documents importés</h2>
        {state && state.documents.length === 0 && <Empty>Aucun document importé.</Empty>}
        {state && state.documents.length > 0 && (
          <ul className="rows">
            {state.documents.map((d) => (
              <li key={d.title}>
                <strong>{d.title}</strong>
                <p className="muted small">Version {d.version || '-'} · {d.sections} section(s) · importé le
                  {' '}{formatDate(d.imported_at)}</p>
                <p className="muted small">{d.last_checked_at
                  ? `Dernière vérification ${formatAge(d.last_checked_at)} (${formatDate(d.last_checked_at)})`
                  : 'Sans adresse déclarée (envoi manuel ou ligne de commande)'}</p>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="card">
        <h2>Envoyer un fichier texte</h2>
        <p className="muted small">Pour un document sans adresse publique. Un document qui a une adresse se met à jour
          tout seul : préférez « Ajouter une source ».</p>
        <UploadForm onDone={done} />
      </section>
    </>
  );
}
