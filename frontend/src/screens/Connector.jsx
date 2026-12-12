import { useEffect, useState } from 'react';
import { api, formatDate } from '../api.js';
import { Back, Copy, PageHead } from '../ui.jsx';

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

  const head = (action) => (
    <PageHead back={<Back href="#/plus" history>Plus</Back>} title="Connecteur Claude"
      subtitle="Claude lit vos données Paddock, et seulement les vôtres." action={action} />
  );
  if (!state) {
    return <>{head()}{error ? <p className="error">{error}</p> : <p className="muted">Chargement…</p>}</>;
  }

  return (
    <>
      {head(
        <button type="button" className="primary" onClick={generate}>
          {state.client_id ? 'Nouveaux identifiants' : 'Générer mes identifiants'}
        </button>,
      )}
      {!state.enabled && (
        <div className="notice warn"><p>Connecteur coupé sur cette instance : un administrateur doit l'activer.</p>
        </div>
      )}
      <section className="card">
        <h2>Mise en place</h2>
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
        {state.tokens.length > 0 && (
          <button type="button" className="danger small" onClick={revoke}>Tout révoquer</button>
        )}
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
