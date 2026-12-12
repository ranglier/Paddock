import { useCallback, useEffect, useState } from 'react';
import { api, onUnauthorized } from './api.js';
import Login from './screens/Login.jsx';
import Home from './screens/Home.jsx';
import Connector from './screens/Connector.jsx';
import Admin from './screens/Admin.jsx';
import More from './screens/More.jsx';
import Roster from './screens/Roster.jsx';
import Import from './screens/Import.jsx';
import Preps from './screens/Preps.jsx';
import Knowledge from './screens/Knowledge.jsx';
import Reference from './screens/Reference.jsx';
import Docs from './screens/Docs.jsx';

// Navigation par l'ancre de l'adresse (#/roster/veterans/12) : le serveur renvoie l'interface pour toute adresse.
function readPath() {
  return window.location.hash.replace(/^#\/?/, '').split('?')[0].split('/').filter(Boolean)
    .map((part) => decodeURIComponent(part));
}

function useRoute() {
  const [path, setPath] = useState(readPath);
  useEffect(() => {
    const onChange = () => {
      setPath(readPath());
      window.scrollTo(0, 0);
    };
    window.addEventListener('hashchange', onChange);
    return () => window.removeEventListener('hashchange', onChange);
  }, []);
  return path;
}

// Onglets de la barre du bas (à portée du pouce) ; les écrans moins fréquents passent par « Plus ».
const TABS = [['', 'Accueil'], ['preps', 'Prépas'], ['roster', 'Roster'], ['ref', 'Réf.'], ['notes', 'Notes'],
  ['plus', 'Plus']];
const UNDER_MORE = ['plus', 'import', 'claude', 'admin', 'docs'];

export default function App() {
  const [state, setState] = useState({ loading: true, user: null });
  const path = useRoute();

  const refresh = useCallback(async () => {
    try {
      const status = await api.status();
      setState({ loading: false, user: status.authenticated ? status.user : null, version: status.version });
    } catch {
      setState({ loading: false, user: null, offline: true });
    }
  }, []);

  useEffect(() => {
    onUnauthorized(() => setState((s) => ({ ...s, user: null, expired: Boolean(s.user) })));
    refresh();
  }, [refresh]);

  if (state.loading) return <main className="center"><p className="muted">Chargement…</p></main>;
  if (!state.user) {
    return <Login offline={state.offline} expired={state.expired}
      onLoggedIn={(user) => setState({ loading: false, user })} />;
  }

  const user = state.user;
  const [route = '', ...rest] = path;
  const known = ['', 'preps', 'roster', 'ref', 'notes', 'plus', 'import', 'claude'];
  if (user.role === 'admin') known.push('admin', 'docs');
  const current = known.includes(route) ? route : '';
  const tab = UNDER_MORE.includes(current) ? 'plus' : current;

  const logout = async () => {
    try { await api.logout(); } finally { setState({ loading: false, user: null }); }
  };

  return (
    <div className="shell">
      <a className="skip" href="#contenu">Aller au contenu</a>
      <header className="topbar">
        <a className="brand" href="#/">Paddock</a>
        <span className="muted small ellipsis">{user.display_name || user.username}</span>
      </header>
      <main className="content" id="contenu">
        {current === '' && <Home user={user} />}
        {current === 'preps' && <Preps path={rest} />}
        {current === 'roster' && <Roster path={rest} />}
        {current === 'ref' && <Reference path={rest} />}
        {current === 'notes' && <Knowledge path={rest} />}
        {current === 'import' && <Import user={user} />}
        {current === 'plus' && <More user={user} onLogout={logout} />}
        {current === 'claude' && <Connector />}
        {current === 'admin' && <Admin me={user} />}
        {current === 'docs' && <Docs />}
      </main>
      <nav className="tabbar" aria-label="Navigation principale">
        {TABS.map(([key, label]) => (
          <a key={key} href={`#/${key}`} className={key === tab ? 'active' : ''}
            aria-current={key === tab ? 'page' : undefined}>{label}</a>
        ))}
      </nav>
    </div>
  );
}
