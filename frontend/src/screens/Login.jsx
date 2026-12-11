import { useState } from 'react';
import { api } from '../api.js';

export default function Login({ offline, expired, onLoggedIn }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState(offline ? 'Connexion au serveur impossible'
    : expired ? 'Session expirée : reconnectez-vous.' : '');
  const [busy, setBusy] = useState(false);

  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      const out = await api.login(username.trim(), password);
      onLoggedIn(out.user);
    } catch (err) {
      setError(err.message);
      setPassword('');
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="center">
      <form className="card narrow" onSubmit={submit}>
        <h1>Paddock</h1>
        <p className="muted">Roster et préparation des Champions Meetings.</p>
        <label htmlFor="login-user">Identifiant</label>
        <input id="login-user" autoComplete="username" autoCapitalize="none" required
          value={username} onChange={(e) => setUsername(e.target.value)} />
        <label htmlFor="login-pass">Mot de passe</label>
        <input id="login-pass" type="password" autoComplete="current-password" required
          value={password} onChange={(e) => setPassword(e.target.value)} />
        {error && <p className="error" role="alert">{error}</p>}
        <button type="submit" className="primary" disabled={busy}>{busy ? 'Connexion…' : 'Se connecter'}</button>
        <p className="muted small">Pas de compte ? Demandez-le à l'administrateur de cette instance.</p>
      </form>
    </main>
  );
}
