// Réglages de l'instance (administrateurs) : veille de la version du jeu, notification, uma.moe,
// skills d'événements.
// Sections repliables, une par domaine : en ajouter une = une entrée de SECTIONS (titre, état replié, contenu).
// Les secrets se saisissent en écriture seule : le serveur n'en renvoie jamais la valeur, seulement « définie le … ».
// Un réglage fixé par la configuration du serveur (variable d'environnement, secret Docker) est affiché désactivé.
import { useState } from 'react';
import { formatDate, settingsAdmin } from '../api.js';
import { Back, ErrorBox, Loading, PageHead, useLoad } from '../ui.jsx';

const OUTCOME_CLASS = { ok: 'success', cap: 'warning', busy: 'warning', limited: 'warning', missing: 'warning',
  no_url: 'warning' };

function Locked({ field }) {
  if (!field?.locked) return null;
  return (
    <p className="field-note">Fixé par la configuration du serveur ({field.env || 'variable d\'environnement'}).</p>
  );
}

function Toggle({ field, label, onChange, busy }) {
  return (
    <>
      <label className="switch">
        <input type="checkbox" checked={Boolean(field.value)} disabled={field.locked || busy}
          onChange={(e) => onChange(e.target.checked)} />
        {label}
      </label>
      <Locked field={field} />
    </>
  );
}

// Champ numérique ou texte enregistré par son propre bouton (pas d'enregistrement à chaque frappe).
function ValueField({ id, field, label, type = 'number', unit, placeholder, onSave, busy }) {
  const [draft, setDraft] = useState(null);
  const shown = draft ?? (field.value === '' ? '' : String(field.value));
  const changed = draft !== null && draft !== String(field.value);
  const save = async (event) => {
    event.preventDefault();
    const value = type === 'number' ? Number(draft) : draft;
    if (await onSave(value)) setDraft(null);
  };
  return (
    <form onSubmit={save}>
      <label htmlFor={id}>
        {label}{unit && field.min !== undefined ? ` (${field.min} à ${field.max} ${unit})` : ''}
      </label>
      <div className="field-row">
        <input id={id} type={type === 'number' ? 'number' : 'url'} inputMode={type === 'number' ? 'numeric' : 'url'}
          min={field.min} max={field.max} step="any" autoCapitalize="none" autoCorrect="off" placeholder={placeholder}
          value={shown} disabled={field.locked || busy} onChange={(e) => setDraft(e.target.value)} />
        <button type="submit" className="small" disabled={!changed || field.locked || busy}>Enregistrer</button>
      </div>
      <Locked field={field} />
    </form>
  );
}

// Secret en écriture seule : jamais affiché, seulement son état ; remplacer ou effacer.
function SecretField({ id, name, secret, onDone, setError }) {
  const [value, setValue] = useState('');
  const [busy, setBusy] = useState(false);
  const run = async (action) => {
    setBusy(true);
    setError('');
    try {
      onDone(await action());
      setValue('');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };
  const save = (event) => {
    event.preventDefault();
    if (value.trim()) run(() => settingsAdmin.setSecret(name, value));
  };
  const erase = () => {
    if (window.confirm(`Effacer ${secret.label.toLowerCase()} ? Le fichier est supprimé du serveur.`)) {
      run(() => settingsAdmin.eraseSecret(name));
    }
  };
  const status = secret.locked
    ? (secret.defined ? `Fixé par la configuration du serveur (${secret.env}).`
      : `Fixé par la configuration du serveur (${secret.env}), mais illisible ou mal formé.`)
    : (secret.defined ? `Valeur enregistrée le ${formatDate(secret.set_at)}.` : 'Aucune valeur enregistrée.');
  return (
    <form onSubmit={save} autoComplete="off">
      <label htmlFor={id}>{secret.label}</label>
      <p className={`field-note${!secret.defined ? ' warning' : ''}`}>{status}</p>
      {!secret.locked && (
        <>
          <div className="field-row">
            <input id={id} type="password" autoComplete="new-password" autoCapitalize="none" autoCorrect="off"
              spellCheck={false} placeholder={secret.defined ? 'Nouvelle valeur' : 'Coller la valeur'}
              value={value} disabled={busy} onChange={(e) => setValue(e.target.value)} />
            <button type="submit" className="small" disabled={busy || !value.trim()}>
              {secret.defined ? 'Remplacer' : 'Enregistrer'}</button>
          </div>
          {secret.defined && (
            <button type="button" className="small danger" disabled={busy} onClick={erase}>Effacer</button>
          )}
        </>
      )}
    </form>
  );
}

// Code d'erreur du serveur (last_error) en clair.
function errorLabel(code) {
  if (!code) return '';
  if (code === 'network') return 'service injoignable (réseau, nom ou délai dépassé)';
  if (code === 'invalid_response') return 'réponse illisible';
  if (code === 'transport') return 'erreur du transport';
  const http = /^http_(\d+)$/.exec(code);
  if (!http) return code;
  if (http[1] === '401' || http[1] === '403') return `clé refusée (${http[1]})`;
  if (http[1] === '429' || http[1] === '503') return `le service demande d'attendre (${http[1]})`;
  return `statut ${http[1]}`;
}

function Result({ result }) {
  if (!result) return null;
  return <p className={`small ${OUTCOME_CLASS[result.outcome] || 'error'}`} role="status">{result.message}</p>;
}

function WatchSection({ s, save, busy, setState, setError }) {
  const w = s.watch;
  const st = w.status;
  const [check, setCheck] = useState(null);
  const [checking, setChecking] = useState(false);
  const checkNow = async () => {
    setChecking(true);
    setError('');
    try {
      const out = await settingsAdmin.checkWatch();
      setState(out);
      const c = out.check;
      const ok = c.status === 'ok';
      setCheck({ outcome: ok ? 'ok' : (c.status === 'deferred' ? 'cap' : 'error'),
        message: ok ? `Version relevée${c.alert_id ? ' : changement détecté, alerte créée' : ''}.` : c.message });
    } catch (err) {
      setError(err.message);
    } finally {
      setChecking(false);
    }
  };
  return (
    <>
      <Toggle field={w.enabled} label="Relever la version du jeu (serveur Global)" busy={busy}
        onChange={(v) => save({ watch_enabled: v })} />
      <ValueField id="st-interval" field={w.interval_hours} label="Intervalle entre deux relevés" unit="h"
        busy={busy} onSave={(v) => save({ watch_interval_hours: v })} />
      <dl className="facts settings-facts">
        <dt>Version connue</dt>
        <dd>{st.version ? `${st.version.app_version} (ressources ${st.version.resource_version})` : 'aucune'}</dd>
        <dt>Dernier succès</dt><dd>{formatDate(st.last_success_at)}</dd>
        {st.last_error && <><dt>Dernière erreur</dt><dd className="error">{errorLabel(st.last_error)}</dd></>}
        {w.enabled.value && st.next_due_at && <><dt>Prochain relevé</dt><dd>vers {formatDate(st.next_due_at)}</dd></>}
        {st.retry_after_until && <><dt>Attente demandée</dt><dd>jusqu'au {formatDate(st.retry_after_until)}</dd></>}
      </dl>
      <button type="button" className="small" disabled={checking} onClick={checkNow}>
        {checking ? 'Relevé…' : 'Vérifier maintenant'}</button>
      <p className="field-note">Un relevé manuel toutes les {w.manual_spacing_minutes} minutes au plus.</p>
      <Result result={check} />
    </>
  );
}

function NotifySection({ s, save, busy, setState, setError }) {
  const n = s.notify;
  const [test, setTest] = useState(null);
  const [testing, setTesting] = useState(false);
  const sendTest = async () => {
    setTesting(true);
    setError('');
    try {
      setTest((await settingsAdmin.testNotify()).test);
    } catch (err) {
      setTest({ outcome: 'error', message: err.message });
    } finally {
      setTesting(false);
    }
  };
  return (
    <>
      <ValueField id="st-notify-url" field={n.url} label="Adresse du service (type ntfy)" type="url"
        placeholder="https://…" busy={busy} onSave={(v) => save({ notify_url: v })} />
      <SecretField id="st-notify-token" name="notify_token" secret={n.token} onDone={setState} setError={setError} />
      <p className="field-note">Jeton facultatif, envoyé en Authorization: Bearer.</p>
      <button type="button" className="small" disabled={testing || !n.url.value} onClick={sendTest}>
        {testing ? 'Envoi…' : 'Envoyer un essai'}</button>
      <Result result={test} />
    </>
  );
}

function UmamoeSection({ s, save, busy, setState, setError }) {
  const u = s.umamoe;
  const [test, setTest] = useState(null);
  const [testing, setTesting] = useState(false);
  const runTest = async () => {
    setTesting(true);
    setError('');
    try {
      const out = await settingsAdmin.testUmamoe();
      setTest(out.test);
      setState(out);
    } catch (err) {
      setTest({ outcome: 'error', message: err.message });
    } finally {
      setTesting(false);
    }
  };
  const usage = u.usage;
  return (
    <>
      <SecretField id="st-umamoe-key" name="umamoe_api_key" secret={u.api_key} onDone={setState}
        setError={setError} />
      <button type="button" className="small" disabled={testing || !u.api_key.defined} onClick={runTest}>
        {testing ? 'Essai…' : 'Tester la clé'}</button>
      <Result result={test} />
      <Toggle field={u.search_enabled} label="Appels avec la clé (parent_search, cm_data, prêteurs)" busy={busy}
        onChange={(v) => save({ umamoe_search_enabled: v })} />
      <ValueField id="st-day" field={u.max_per_day} label="Plafond par 24 h" unit="appels" busy={busy}
        onSave={(v) => save({ umamoe_max_per_day: v })} />
      <ValueField id="st-minute" field={u.max_per_minute} label="Plafond par minute" unit="appels" busy={busy}
        onSave={(v) => save({ umamoe_max_per_minute: v })} />
      <dl className="facts settings-facts">
        <dt>Appels avec la clé</dt>
        <dd>{usage.last_24h} sur 24 h (reste {usage.remaining_today}), {usage.last_7d} sur 7 jours</dd>
        <dt>Relevés de version</dt><dd>{usage.version_7d} sur 7 jours</dd>
        <dt>Dernier appel réussi</dt><dd>{formatDate(u.status.last_success_at)}</dd>
        {u.cm_data && (
          <><dt>CM Data en cache</dt>
            <dd>{u.cm_data.datasets} jeu(x), dont {u.cm_data.snapshots} snapshot(s) ; dernier appel{' '}
              {formatDate(u.cm_data.last_call_at)}</dd></>
        )}
        {u.status.last_error && <><dt>Dernière erreur</dt><dd className="error">{errorLabel(u.status.last_error)}</dd></>}
        {u.status.retry_after_until && (
          <><dt>Attente demandée</dt><dd className="warning">jusqu'au {formatDate(u.status.retry_after_until)}</dd></>
        )}
      </dl>
      <details className="more-info">
        <summary>En savoir plus</summary>
        <p>Un appel à la fois, aucune relance, arrêt sur 429 ou 503 jusqu'à la date demandée, {u.max_per_hour} appels
          par heure au plus. Une clé jugée abusive par uma.moe reçoit des données leurres sans erreur : l'essai ne
          peut pas le voir. Les résultats de uma.moe ont le statut « guide ».</p>
      </details>
    </>
  );
}

function EventSkillsSection({ s, save, busy, setState, setError }) {
  const e = s.event_skills;
  const st = e.status;
  const [check, setCheck] = useState(null);
  const [checking, setChecking] = useState(false);
  const refresh = async () => {
    setChecking(true);
    setError('');
    try {
      const out = await settingsAdmin.checkEventSkills();
      setState(out);
      const c = out.check;
      const text = { ok: `Relevé fait : ${c.kept} indice(s) possible(s) gardé(s), ${c.discarded} écarté(s).`,
        unchanged: 'Données inchangées depuis le dernier relevé.' }[c.status];
      setCheck({ outcome: text ? 'ok' : (c.status === 'deferred' ? 'cap' : 'error'), message: text || c.message });
    } catch (err) {
      setError(err.message);
    } finally {
      setChecking(false);
    }
  };
  return (
    <>
      <p className="small">Skills que les événements des cartes support peuvent donner en indice, lus sur GameTora.</p>
      <Toggle field={e.enabled} label="Relever chaque semaine" busy={busy}
        onChange={(v) => save({ event_skills_enabled: v })} />
      <dl className="facts settings-facts">
        <dt>Données du</dt><dd>{st.read_at ? formatDate(st.read_at) : 'jamais relevées'}</dd>
        {st.read_at && (
          <><dt>Vérifiées le</dt><dd>{formatDate(st.checked_at)}</dd>
            <dt>Indices possibles</dt>
            <dd>{st.kept} gardé(s), {st.discarded} écarté(s) (carte ou skill absent du référentiel, ou carte
              illisible)</dd></>
        )}
        {st.last_error && <><dt>Dernière erreur</dt><dd className="error">{st.last_error}</dd></>}
        {e.enabled.value && st.next_due_at && (
          <><dt>Prochain relevé</dt><dd>vers {formatDate(st.next_due_at)}</dd></>
        )}
        {st.retry_after_until && (
          <><dt>Attente demandée</dt><dd>jusqu'au {formatDate(st.retry_after_until)}</dd></>
        )}
      </dl>
      <button type="button" className="small" disabled={checking} onClick={refresh}>
        {checking ? 'Relevé…' : 'Actualiser'}</button>
      <p className="field-note">Un relevé toutes les {e.manual_spacing_hours} heures au plus, même après un
        échec ; une heure d'attente seulement si GameTora n'a pas répondu.</p>
      <Result result={check} />
    </>
  );
}

function watchState(s) {
  const w = s.watch;
  if (!w.enabled.value) return 'désactivée';
  return `activée, toutes les ${w.interval_hours.value} h`;
}

// Sections de l'écran, dans l'ordre ; id sert d'ancre (#/admin/reglages?section=watch).
const SECTIONS = [
  { id: 'watch', title: 'Veille du jeu', state: watchState, Body: WatchSection },
  { id: 'notify', title: 'Notification',
    state: (s) => (s.notify.url.value ? 'adresse réglée' : 'aucune adresse'), Body: NotifySection },
  { id: 'umamoe', title: 'uma.moe',
    state: (s) => (!s.umamoe.api_key.defined ? 'clé absente'
      : (s.umamoe.search_enabled.value ? 'recherche active' : 'recherche coupée')), Body: UmamoeSection },
  { id: 'event_skills', title: 'Skills d\'événements',
    state: (s) => (s.event_skills.enabled.value ? 'chaque semaine'
      : (s.event_skills.status.read_at ? 'à la demande' : 'jamais relevés')), Body: EventSkillsSection },
];

function openSection() {
  const at = window.location.hash.indexOf('?');
  return at >= 0 ? new URLSearchParams(window.location.hash.slice(at + 1)).get('section') : null;
}

export default function Settings() {
  const load = useLoad(() => settingsAdmin.state(), []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const wanted = openSection();
  const s = load.data;

  const save = async (changes) => {
    setBusy(true);
    setError('');
    try {
      load.setData(await settingsAdmin.update(changes));
      return true;
    } catch (err) {
      setError(err.message);
      return false;
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHead back={<Back href="#/admin">Administration</Back>} title="Réglages"
        subtitle="Veille, notification, uma.moe et skills d'événements, sans redémarrage." />
      {error && <p className="error" role="alert">{error}</p>}
      {load.error && <ErrorBox error={load.error} onRetry={load.reload} />}
      {load.loading && !s && <Loading />}
      {s && SECTIONS.filter((x) => s[x.id]).map(({ id, title, state, Body }) => (
        <section key={id} className="card fold-card" id={`reglages-${id}`}>
          <details className="fold" open={wanted ? wanted === id : undefined}>
            <summary><h2>{title}</h2><span className="fold-state">{state(s)}</span></summary>
            <Body s={s} save={save} busy={busy} setState={load.setData} setError={setError} />
          </details>
        </section>
      ))}
    </>
  );
}
