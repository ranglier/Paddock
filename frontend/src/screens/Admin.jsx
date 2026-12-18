import { useEffect, useState } from 'react';
import { api, formatDate } from '../api.js';
import { Icon } from '../icons.jsx';
import { PageHead } from '../ui.jsx';
import ArtAdmin from './ArtAdmin.jsx';
import Updates from './Updates.jsx';

const EMPTY = { username: '', display_name: '', password: '', role: 'user' };

function NewUser({ onCreated, onError }) {
  const [form, setForm] = useState(EMPTY);
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });
  const submit = async (event) => {
    event.preventDefault();
    try {
      await api.createUser(form);
      setForm(EMPTY);
      onCreated();
    } catch (err) {
      onError(err.message);
    }
  };
  return (
    <form onSubmit={submit}>
      <label htmlFor="nu-user">Identifiant</label>
      <input id="nu-user" autoCapitalize="none" required value={form.username} onChange={set('username')} />
      <label htmlFor="nu-name">Nom affiché</label>
      <input id="nu-name" value={form.display_name} onChange={set('display_name')} />
      <label htmlFor="nu-pass">Mot de passe (8 caractères minimum)</label>
      <input id="nu-pass" type="password" autoComplete="new-password" minLength={8} required
        value={form.password} onChange={set('password')} />
      <label htmlFor="nu-role">Rôle</label>
      <select id="nu-role" value={form.role} onChange={set('role')}>
        <option value="user">Joueur</option>
        <option value="admin">Administrateur</option>
      </select>
      <button type="submit">Créer le compte</button>
    </form>
  );
}

export default function Admin({ me }) {
  const [users, setUsers] = useState([]);
  const [connector, setConnector] = useState(null);
  const [error, setError] = useState('');

  const load = async () => {
    try {
      const [list, state] = await Promise.all([api.users(), api.adminConnector()]);
      setUsers(list);
      setConnector(state);
    } catch (err) {
      setError(err.message);
    }
  };
  useEffect(() => { load(); }, []);

  const act = async (action) => {
    setError('');
    try {
      await action();
      await load();
    } catch (err) {
      setError(err.message);
    }
  };

  const resetPassword = (user) => {
    const password = window.prompt(`Nouveau mot de passe pour ${user.username} (8 caractères minimum) :`);
    if (password) act(() => api.updateUser(user.id, { password }));
  };
  const remove = (user) => {
    if (window.confirm(`Supprimer le compte ${user.username} et toutes ses données ? Action définitive.`)) {
      act(() => api.deleteUser(user.id));
    }
  };
  const tokensOf = (id) => connector?.tokens.filter((t) => t.account_id === id).length || 0;

  return (
    <>
      <PageHead title="Administration" subtitle="Réglages, comptes, connecteur et mise à jour de l'instance." />
      {error && <p className="error" role="alert">{error}</p>}
      <nav className="card" aria-label="Réglages">
        <div className="menu">
          <a href="#/admin/reglages"><Icon name="shield" /><span className="menu-text">Réglages
            <span className="muted small">veille du jeu, notification, clé uma.moe</span></span></a>
        </div>
      </nav>
      <section className="card">
        <h2>Connecteur Claude de l'instance</h2>
        {connector && (
          <label className="switch">
            <input type="checkbox" checked={connector.enabled}
              onChange={(e) => act(() => api.setConnector(e.target.checked))} />
            {connector.enabled ? 'Activé pour tous les comptes actifs' : 'Coupé'}
          </label>
        )}
      </section>

      <ArtAdmin />

      <section className="card">
        <h2>Comptes</h2>
        <ul className="rows">
          {users.map((u) => (
            <li key={u.id} className={u.active ? '' : 'inactive'}>
              <div className="row-head">
                <strong>{u.display_name || u.username}</strong>
                <span className="muted small">{u.username} · {u.role === 'admin' ? 'administrateur' : 'joueur'}
                  {u.active ? '' : ' · désactivé'}</span>
              </div>
              <p className="muted small">Dernière connexion : {formatDate(u.last_login_at)}
                {' · '}autorisations Claude : {tokensOf(u.id)}</p>
              {u.id !== me.id && (
                <div className="actions">
                  <button type="button" className="small"
                    onClick={() => act(() => api.updateUser(u.id, { active: !u.active }))}>
                    {u.active ? 'Désactiver' : 'Réactiver'}</button>
                  <button type="button" className="small"
                    onClick={() => act(() => api.updateUser(u.id, { role: u.role === 'admin' ? 'user' : 'admin' }))}>
                    {u.role === 'admin' ? 'Retirer admin' : 'Rendre admin'}</button>
                  <button type="button" className="small" onClick={() => resetPassword(u)}>Mot de passe</button>
                  {tokensOf(u.id) > 0 && (
                    <button type="button" className="small"
                      onClick={() => act(() => api.revokeAccount(u.id))}>Révoquer Claude</button>
                  )}
                  <button type="button" className="small danger" onClick={() => remove(u)}>Supprimer</button>
                </div>
              )}
            </li>
          ))}
        </ul>
      </section>

      <section className="card">
        <details className="more-info">
          <summary>Créer un compte</summary>
          <NewUser onCreated={load} onError={setError} />
        </details>
      </section>

      <Updates />

      {connector && (
        <section className="card">
          <h2>Journal du connecteur</h2>
          {connector.log.length === 0 ? <p className="muted">Aucun appel.</p> : (
            <ul className="rows">
              {connector.log.map((e) => (
                <li key={e.id} className={e.ok ? '' : 'failed'}>
                  <strong>{e.tool}</strong> {e.target}
                  <span className="muted small"> · {e.username || '?'} · {formatDate(e.at)}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </>
  );
}
