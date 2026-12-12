import { useCallback, useEffect, useRef, useState } from 'react';
import { api, formatDate } from '../api.js';

// Mise à jour de Paddock depuis l'administration (reprise de Maze, AdminPage « Mise à jour ») : le serveur dépose
// la demande, le service paddock-updater de l'hôte l'exécute et publie son état.

const STATE_LABEL = {
  idle: 'En attente',
  checking: 'Vérification en cours…',
  updating: 'Mise à jour en cours…',
  success: 'Dernière mise à jour réussie',
  failed: 'Dernière mise à jour en échec',
  rolledback: 'Dernière mise à jour annulée : retour à la version précédente',
  interrupted: 'Opération interrompue',
};
const OUTCOME_CLASS = { success: 'success', failed: 'error', rolledback: 'warning', interrupted: 'warning' };

// Hash abrégés de longueurs différentes (PADDOCK_VERSION et git) : même commit si l'un commence par l'autre.
const sameCommit = (a, b) => Boolean(a && b) && (a.startsWith(b) || b.startsWith(a));

export default function Updates() {
  const [status, setStatus] = useState(null);
  const [offline, setOffline] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const startVersion = useRef(null);

  const load = useCallback(async () => {
    try {
      const s = await api.system();
      setStatus(s);
      setOffline(false);
      setError('');
      if (startVersion.current === null) startVersion.current = s.version;
    } catch (err) {
      // Pendant le redémarrage, le serveur ne répond plus quelques instants.
      if (err.status === 0 || err.status >= 500) setOffline(true);
      else setError(err.message);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const up = status?.updater;
  const busy = offline || up?.pending || up?.state === 'checking' || up?.state === 'updating';
  const newVersion = status && startVersion.current && status.version !== startVersion.current;

  // Rafraîchissement automatique tant qu'une opération est en cours.
  useEffect(() => {
    if (!busy) return undefined;
    const timer = setInterval(load, 3000);
    return () => clearInterval(timer);
  }, [busy, load]);

  const request = async (action) => {
    if (action === 'update' && !window.confirm('Mettre à jour Paddock ? Une sauvegarde est faite, puis le serveur '
      + "reconstruit et redémarre l'application : Paddock sera indisponible une à deux minutes.")) return;
    setError('');
    try {
      await (action === 'update' ? api.runUpdate() : api.checkUpdates());
      setNotice(action === 'update' ? 'Mise à jour demandée.' : 'Vérification demandée.');
      await load();
    } catch (err) {
      setError(err.message);
    }
  };

  if (!status) {
    return (
      <section className="card">
        <h2>Mise à jour</h2>
        {error ? <p className="error">{error}</p> : <p className="muted">Chargement…</p>}
      </section>
    );
  }

  const upToDate = up?.installed && up.current && up.available && up.current === up.available
    && up.commits.length === 0;
  const stateLabel = up?.pending ? 'Demande transmise au serveur…' : (STATE_LABEL[up?.state] || up?.state);

  return (
    <section className="card updates">
      <h2>Mise à jour</h2>
      <p className="muted small">Récupère la dernière version publiée, la reconstruit et redémarre Paddock sur le
        serveur, avec sauvegarde et retour automatique à la version précédente en cas d'échec.</p>
      {error && <p className="error" role="alert">{error}</p>}
      {notice && busy && !error && <p className="success" role="status">{notice}</p>}
      {newVersion && (
        <div className="notice">
          <p className="success">Nouvelle version installée ({status.version}). Rechargez la page pour utiliser la
            nouvelle interface.</p>
          <button type="button" onClick={() => window.location.reload()}>Recharger</button>
        </div>
      )}
      {offline && <p className="warning" role="status">Redémarrage du serveur en cours… la page se reconnectera
        automatiquement.</p>}

      <dl className="facts">
        <dt>Version en service</dt><dd><code>{status.version}</code></dd>
        {up?.installed && (
          <>
            <dt>Code sur le serveur</dt><dd><code>{up.current || 'inconnu'}</code></dd>
            <dt>Dernière version publiée</dt>
            <dd><code>{up.available || 'inconnue'}</code>{up.branch ? ` (branche ${up.branch})` : ''}</dd>
            <dt>Dernière vérification</dt><dd>{formatDate(up.checked_at)}</dd>
          </>
        )}
      </dl>

      {!up?.installed ? (
        <div className="notice warn"><p>{up?.help || "Le service de mise à jour n'est pas installé sur le serveur."}</p>
        </div>
      ) : (
        <>
          {!busy && up.current && status.version !== 'dev' && !sameCommit(up.current, status.version) && (
            <p className="warning">Le code sur le serveur ({up.current}) n'est pas la version en service
              ({status.version}) : la dernière mise à jour n'a pas abouti. « Mettre à jour » reconstruit la version
              en attente.</p>
          )}
          <h3>{upToDate ? 'Paddock est à jour' : 'Modifications disponibles'}</h3>
          {up.check_failed && <p className="error">{up.check_message}</p>}
          {upToDate
            ? <p className="muted small">Version {up.current} : aucune modification en attente.</p>
            : up.commits.length > 0 && <p className="muted small">{up.commits.length} modification(s)
              disponible(s).</p>}
          {up.commits.length > 0 && (
            <ul className="rows commits">
              {up.commits.map((c) => (
                <li key={c.hash}>
                  <span>{c.subject}</span>
                  <span className="muted small"> · <code>{c.hash}</code> · {formatDate(c.date)}</span>
                </li>
              ))}
            </ul>
          )}
          <div className="actions">
            <button type="button" onClick={() => request('check')} disabled={busy}>Vérifier</button>
            <button type="button" className="primary" onClick={() => request('update')} disabled={busy}>
              Mettre à jour</button>
          </div>

          <h3>{stateLabel}</h3>
          {up.message && <p className={OUTCOME_CLASS[up.state] || ''}>{up.message}</p>}
          {up.finished_at && <p className="muted small">Terminée le {formatDate(up.finished_at)}</p>}
          {up.log && (
            <details className="more" open={['failed', 'rolledback', 'updating', 'interrupted'].includes(up.state)}>
              <summary>Journal de la dernière mise à jour</summary>
              <pre className="log">{up.log}</pre>
            </details>
          )}
        </>
      )}
    </section>
  );
}
