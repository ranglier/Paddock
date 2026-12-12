import { useState } from 'react';
import { api } from '../api.js';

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
  return (
    <>
      <h1>Plus</h1>
      <nav className="card menu" aria-label="Autres écrans">
        <a href="#/import">Import du roster<span className="muted small">fichiers d'export, jeton d'envoi</span></a>
        <a href="#/claude">Connecteur Claude<span className="muted small">identifiants, autorisations</span></a>
        {user.role === 'admin' && (
          <a href="#/docs">Documents de référence<span className="muted small">adresses vérifiées, envoi d'un
            fichier texte</span></a>
        )}
        {user.role === 'admin' && (
          <a href="#/admin">Administration<span className="muted small">comptes, connecteur de l'instance</span></a>
        )}
      </nav>
      <section className="card">
        <h2>Mon compte</h2>
        <p className="muted small">Compte {user.username} ({user.role === 'admin' ? 'administrateur' : 'joueur'}).</p>
        <PasswordForm />
      </section>
      <button type="button" className="danger wide" onClick={onLogout}>Déconnexion</button>
    </>
  );
}
