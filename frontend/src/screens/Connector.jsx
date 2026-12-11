import { useEffect, useState } from 'react';
import { api, formatDate } from '../api.js';

function Copy({ value }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setDone(true);
      setTimeout(() => setDone(false), 1500);
    } catch { /* presse-papiers indisponible : la valeur reste sélectionnable */ }
  };
  return (
    <div className="copy">
      <code>{value}</code>
      <button type="button" className="small" onClick={copy}>{done ? 'Copié' : 'Copier'}</button>
    </div>
  );
}

export default function Connector() {
  const [state, setState] = useState(null);
  const [secret, setSecret] = useState(null);
  const [error, setError] = useState('');

  const run = async (action) => {
    setError('');
    try {
      const out = await action();
      setState(out);
      return out;
    } catch (err) {
      setError(err.message);
      return null;
    }
  };

  useEffect(() => { run(api.connector); }, []);

  const generate = async () => {
    if (state?.client_id && !window.confirm(
      'De nouveaux identifiants remplacent les actuels : Claude sera déconnecté jusqu\'à ce que vous les '
      + 'saisissiez dans claude.ai. Continuer ?')) return;
    const out = await run(api.newCredentials);
    if (out) setSecret(out.client_secret);
  };

  const revoke = async () => {
    if (!window.confirm('Révoquer toutes les autorisations de Claude pour votre compte ?')) return;
    await run(api.revokeOwn);
  };

  if (!state) {
    return <section className="card">{error ? <p className="error">{error}</p> : <p>Chargement…</p>}</section>;
  }

  return (
    <>
      <section className="card">
        <h2>Connecteur Claude</h2>
        {!state.enabled && (
          <p className="warning">Le connecteur est coupé sur cette instance : un administrateur doit l'activer.</p>
        )}
        <p className="muted">
          Claude lit vos données Paddock, et seulement les vôtres, par ce connecteur. Chaque compte l'autorise
          pour lui-même.
        </p>
        <ol className="steps">
          <li>Générez vos identifiants ci-dessous.</li>
          <li>Dans claude.ai : Paramètres, Connecteurs, Ajouter un connecteur personnalisé. Adresse du serveur :
            <Copy value={state.mcp_url} />
          </li>
          <li>Dans les paramètres avancés, saisissez l'identifiant et le secret du client OAuth.</li>
          <li>Connectez-vous : une page de Paddock demande votre identifiant et votre mot de passe.</li>
        </ol>
      </section>

      <section className="card">
        <h2>Identifiants OAuth</h2>
        {state.client_id ? (
          <>
            <p className="muted small">Identifiant client (créé le {formatDate(state.client_created_at)}) :</p>
            <Copy value={state.client_id} />
          </>
        ) : <p className="muted">Aucun identifiant pour l'instant.</p>}
        {secret && (
          <div className="reveal">
            <p className="warning">Secret du client : affiché une seule fois, copiez-le maintenant.</p>
            <Copy value={secret} />
          </div>
        )}
        <button type="button" className="primary" onClick={generate}>
          {state.client_id ? 'Générer de nouveaux identifiants' : 'Générer mes identifiants'}
        </button>
      </section>

      <section className="card">
        <h2>Autorisations en cours</h2>
        {state.tokens.length === 0 ? <p className="muted">Aucune.</p> : (
          <ul className="rows">
            {state.tokens.map((t) => (
              <li key={t.id}>Autorisé le {formatDate(t.authorized_at)}
                <span className="muted small"> · dernier usage {formatDate(t.last_used_at)}</span></li>
            ))}
          </ul>
        )}
        {state.tokens.length > 0 && <button type="button" className="danger" onClick={revoke}>Tout révoquer</button>}
      </section>

      <section className="card">
        <h2>Derniers appels de Claude</h2>
        {state.log.length === 0 ? <p className="muted">Aucun.</p> : (
          <ul className="rows">
            {state.log.map((e) => (
              <li key={e.id} className={e.ok ? '' : 'failed'}>
                <strong>{e.tool}</strong> {e.target}
                <span className="muted small"> · {formatDate(e.at)}{e.ok ? '' : ` · ${e.detail}`}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
      {error && <p className="error" role="alert">{error}</p>}
    </>
  );
}
