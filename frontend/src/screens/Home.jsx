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

export default function Home({ user }) {
  return (
    <>
      <section className="card">
        <h2>Bonjour {user.display_name || user.username}</h2>
        <p className="muted">Compte {user.username} ({user.role === 'admin' ? 'administrateur' : 'joueur'}).</p>
      </section>
      <section className="card">
        <h2>Fraîcheur des données</h2>
        {/* Rempli quand le référentiel et le roster seront importés (jalons J2 et J3). */}
        <p className="muted">Aucune donnée importée pour l'instant.</p>
      </section>
      <section className="card">
        <h2>Mon compte</h2>
        <PasswordForm />
      </section>
    </>
  );
}
