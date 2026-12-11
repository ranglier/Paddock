import { useCallback, useEffect, useState } from 'react';
import { api, onUnauthorized } from './api.js';
import Login from './screens/Login.jsx';
import Home from './screens/Home.jsx';
import Connector from './screens/Connector.jsx';
import Admin from './screens/Admin.jsx';

// Navigation par l'ancre de l'adresse (#/claude, #/admin) : le serveur renvoie l'interface pour toute adresse.
function useRoute() {
  const read = () => window.location.hash.replace(/^#\/?/, '').split('/')[0];
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const onChange = () => setRoute(read());
    window.addEventListener('hashchange', onChange);
    return () => window.removeEventListener('hashchange', onChange);
  }, []);
  return route;
}

export default function App() {
  const [state, setState] = useState({ loading: true, user: null });
  const route = useRoute();

  const refresh = useCallback(async () => {
    try {
      const status = await api.status();
      setState({ loading: false, user: status.authenticated ? status.user : null, version: status.version });
    } catch {
      setState({ loading: false, user: null, offline: true });
    }
  }, []);

  useEffect(() => {
    onUnauthorized(() => setState((s) => ({ ...s, user: null })));
    refresh();
  }, [refresh]);

  if (state.loading) return <main className="center"><p className="muted">Chargement…</p></main>;
  if (!state.user) {
    return <Login offline={state.offline} onLoggedIn={(user) => setState({ loading: false, user })} />;
  }

  const user = state.user;
  const tabs = [['', 'Accueil'], ['claude', 'Claude']];
  if (user.role === 'admin') tabs.push(['admin', 'Administration']);
  const current = tabs.some(([key]) => key === route) ? route : '';

  const logout = async () => {
    try { await api.logout(); } finally { setState({ loading: false, user: null }); }
  };

  return (
    <div className="shell">
      <header className="topbar">
        <span className="brand">Paddock</span>
        <span className="muted small">{user.display_name || user.username}</span>
        <button type="button" className="ghost small" onClick={logout}>Déconnexion</button>
      </header>
      <main className="content">
        {current === '' && <Home user={user} />}
        {current === 'claude' && <Connector />}
        {current === 'admin' && <Admin me={user} />}
      </main>
      <nav className="tabbar" aria-label="Navigation">
        {tabs.map(([key, label]) => (
          <a key={key} href={`#/${key}`} className={key === current ? 'active' : ''}
            aria-current={key === current ? 'page' : undefined}>{label}</a>
        ))}
      </nav>
    </div>
  );
}
