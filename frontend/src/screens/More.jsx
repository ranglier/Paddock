import { useState } from 'react';
import { api } from '../api.js';
import { Icon } from '../icons.jsx';
import { PageHead } from '../ui.jsx';

function PasswordForm() {
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [message, setMessage] = useState(null);

  const submit = async (event) => {
    event.preventDefault();
    try {
      await api.changePassword(current, next);
      setMessage({ ok: true, text: 'Mot de passe changé. Vos autres sessions et les accès de Claude sont fermés.' });
      setCurrent('');
      setNext('');
    } catch (err) {
      setMessage({ ok: false, text: err.message });
    }
  };

  return (
    <form onSubmit={submit}>
      <label htmlFor="pw-current">Mot de passe actuel</label>
      <input id="pw-current" type="password" autoComplete="current-password" required
        value={current} onChange={(e) => setCurrent(e.target.value)} />
      <label htmlFor="pw-next">Nouveau mot de passe (8 caractères minimum)</label>
      <input id="pw-next" type="password" autoComplete="new-password" minLength={8} required
        value={next} onChange={(e) => setNext(e.target.value)} />
      {message && <p className={message.ok ? 'success' : 'error'} role="status">{message.text}</p>}
      <button type="submit">Changer le mot de passe</button>
    </form>
  );
}

export default function More({ user, onLogout }) {
  const role = user.role === 'admin' ? 'administrateur' : 'joueur';
  return (
    <>
      <PageHead title="Plus" subtitle={`Compte ${user.username} (${role}).`} />
      <nav className="card" aria-label="Autres écrans">
        <div className="menu">
          <a href="#/trials"><Icon name="grid" /><span className="menu-text">Team Trials
            <span className="muted small">équipe de 15 places, runs à faire</span></span></a>
          <a href="#/import"><Icon name="upload" /><span className="menu-text">Import du roster
            <span className="muted small">fichiers d'export, jeton d'envoi</span></span></a>
          <a href="#/claude"><Icon name="plug" /><span className="menu-text">Connecteur Claude
            <span className="muted small">identifiants, autorisations</span></span></a>
          {user.role === 'admin' && (
            <a href="#/docs"><Icon name="docs" /><span className="menu-text">Documents de référence
              <span className="muted small">sources vérifiées, envoi d'un fichier</span></span></a>
          )}
          {user.role === 'admin' && (
            <a href="#/admin"><Icon name="shield" /><span className="menu-text">Administration
              <span className="muted small">comptes, connecteur, mise à jour</span></span></a>
          )}
          <a href="#/palette"><Icon name="palette" /><span className="menu-text">Codes couleur
            <span className="muted small">légende des stats, aptitudes, raretés, types</span></span></a>
        </div>
      </nav>
      <section className="card">
        <h2>Mot de passe</h2>
        <PasswordForm />
      </section>
      <button type="button" className="danger" onClick={onLogout}>Déconnexion</button>
    </>
  );
}
