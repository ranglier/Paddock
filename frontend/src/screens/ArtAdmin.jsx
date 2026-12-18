// Bloc « Illustrations » de l'administration : interrupteur de l'instance, état du cache et de la source, relance.
// Les erreurs de la source sont affichées telles que le serveur les donne (premier essai réel diagnostiqué ici).
import { useEffect, useState } from 'react';
import { artAdmin, formatDate } from '../api.js';
import { MoreInfo } from '../ui.jsx';

function sizeOf(bytes) {
  if (!bytes) return '0 Ko';
  if (bytes < 1024 * 1024) return `${Math.ceil(bytes / 1024)} Ko`;
  return `${(bytes / (1024 * 1024)).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} Mo`;
}

const VARIANTS = { thumb: 'vignette', full: 'grande' };
const KINDS = { uma: 'uma', support_card: 'carte' };

export default function ArtAdmin() {
  const [state, setState] = useState(null);
  const [error, setError] = useState('');
  const run = async (action) => {
    setError('');
    try {
      setState(await action());
    } catch (err) {
      setError(err.message);
    }
  };
  useEffect(() => { run(artAdmin.state); }, []);

  return (
    <section className="card">
      <h2>Illustrations</h2>
      {error && <p className="error" role="alert">{error}</p>}
      {state && (
        <>
          <label className="switch">
            <input type="checkbox" checked={state.enabled} disabled={!state.env_enabled}
              onChange={(e) => run(() => artAdmin.setEnabled(e.target.checked))} />
            {!state.env_enabled ? 'Coupée par PADDOCK_ART_ENABLED'
              : state.enabled ? 'Récupération activée' : 'Récupération coupée (images en cache servies)'}
          </label>
          <p className="muted small">
            {state.cached} en cache · {state.missing} absente(s) de la source · {state.failed} en échec
            {' · '}{sizeOf(state.disk_bytes)}
          </p>
          {state.paused_until && (
            <div className="notice warn"><p>Source en pause jusqu'au {formatDate(state.paused_until)}
              {state.pause_reason === 'failures' ? ' (échecs répétés)' : ' (demandé par la source)'}.</p></div>
          )}
          {state.last_error && (state.degraded || state.failed > 0) && (
            <div className="notice error"><p>Dernière erreur ({formatDate(state.last_error_at)}) : {state.last_error}
            </p></div>
          )}
          {state.failed > 0 && (
            <button type="button" className="small" onClick={() => run(() => artAdmin.reset(false))}>
              Relancer les échecs</button>
          )}
          <MoreInfo>
            <p className="muted small">Source : {state.source} ({state.allowed_hosts.join(', ')}). Plafonds :
              {' '}{state.per_minute} par minute, {state.per_day} par jour ({state.downloads_last_day} sur 24 h),
              {' '}{Math.round(state.max_bytes / 1048576)} Mio par image. Préchargement :
              {' '}{state.preload ? `une image toutes les ${state.preload_interval} s au plus` : 'désactivé'}.
              {' '}Dernier succès : {formatDate(state.last_success_at)}.</p>
            {state.failures.length > 0 && (
              <ul className="rows compact">
                {state.failures.map((f) => (
                  <li key={`${f.kind}-${f.ref_id}-${f.variant}`} className="muted small">
                    {KINDS[f.kind] || f.kind} {f.ref_id} ({VARIANTS[f.variant] || f.variant}) : {f.error}
                  </li>
                ))}
              </ul>
            )}
            {state.missing > 0 && (
              <button type="button" className="small" onClick={() => run(() => artAdmin.reset(true))}>
                Oublier aussi les absences</button>
            )}
          </MoreInfo>
        </>
      )}
    </section>
  );
}
