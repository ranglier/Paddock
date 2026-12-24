import { useCallback, useEffect, useState } from 'react';
import { api, onUnauthorized } from './api.js';
import GlobalSearch, { useSearchShortcut } from './GlobalSearch.jsx';
import { Icon } from './icons.jsx';
import { resetPinsCache } from './links.jsx';
import { initScrollMemory, readPath } from './nav.js';
import { setStorageAccount } from './storage.js';
import Login from './screens/Login.jsx';
import Home from './screens/Home.jsx';
import Connector from './screens/Connector.jsx';
import Admin from './screens/Admin.jsx';
import Settings from './screens/Settings.jsx';
import More from './screens/More.jsx';
import Roster from './screens/Roster.jsx';
import Import from './screens/Import.jsx';
import Preps from './screens/Preps.jsx';
import Trials from './screens/Trials.jsx';
import Knowledge from './screens/Knowledge.jsx';
import Reference from './screens/Reference.jsx';
import Docs from './screens/Docs.jsx';
import Palette from './screens/Palette.jsx';

// Navigation par l'ancre (#/roster/veterans/12?filtre=…) : le serveur renvoie l'interface pour toute adresse.
// Au retour arrière, la position de défilement de l'écran quitté est restaurée (nav.js).
const onRouteChange = initScrollMemory();

function useRoute() {
  const [path, setPath] = useState(readPath);
  useEffect(() => {
    const onChange = () => {
      setPath(readPath());
      onRouteChange();
    };
    window.addEventListener('hashchange', onChange);
    return () => window.removeEventListener('hashchange', onChange);
  }, []);
  return path;
}

// Onglets de la barre du bas (téléphone, à portée du pouce) ; les écrans moins fréquents passent par « Plus ».
const TABS = [['', 'Accueil', 'home'], ['preps', 'Prépas', 'flag'], ['roster', 'Roster', 'list'],
  ['ref', 'Réf.', 'book'], ['notes', 'Notes', 'note'], ['plus', 'Plus', 'more']];
const UNDER_MORE = ['plus', 'trials', 'import', 'claude', 'admin', 'docs', 'palette'];
// Barre latérale (PC) : navigation principale, puis les écrans de « Plus » ; le compte en bas.
const SIDE_MAIN = [['', 'Accueil', 'home'], ['preps', 'Préparations', 'flag'],
  ['trials', 'Team Trials', 'grid'], ['roster', 'Roster', 'list'],
  ['ref', 'Référentiel', 'book'], ['notes', 'Notes', 'note']];
const SIDE_MORE = [['import', 'Import', 'upload'], ['claude', 'Connecteur Claude', 'plug'],
  ['docs', 'Documents de référence', 'docs', 'admin'], ['admin', 'Administration', 'shield', 'admin'],
  ['palette', 'Codes couleur', 'palette']];
const SHORTCUT = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform || '')
  ? '⌘K' : 'Ctrl K';

function NavLink({ to, label, icon, current }) {
  return (
    <a href={`#/${to}`} className={to === current ? 'active' : ''} aria-current={to === current ? 'page' : undefined}>
      <Icon name={icon} />{label}
    </a>
  );
}

function Sidebar({ user, current, onSearch, searching }) {
  const name = user.display_name || user.username;
  return (
    <aside className="sidebar" aria-label="Navigation">
      <a className="brand" href="#/"><span className="brand-mark" aria-hidden="true" />Paddock</a>
      <button type="button" className="side-search" onClick={onSearch} aria-haspopup="dialog" aria-expanded={searching}
        aria-label={`Rechercher (${SHORTCUT} ou /)`}>
        <Icon name="search" /><span>Rechercher</span><kbd>{SHORTCUT}</kbd>
      </button>
      <nav className="side-nav" aria-label="Navigation principale">
        {SIDE_MAIN.map(([to, label, icon]) => <NavLink key={to} to={to} label={label} icon={icon} current={current} />)}
      </nav>
      <p className="side-label">Outils</p>
      <nav className="side-nav" aria-label="Outils">
        {SIDE_MORE.filter(([, , , role]) => !role || user.role === role).map(([to, label, icon]) => (
          <NavLink key={to} to={to} label={label} icon={icon} current={current} />))}
      </nav>
      <a className={`side-account${current === 'plus' ? ' active' : ''}`} href="#/plus" title="Mon compte">
        <span className="avatar" aria-hidden="true">{name.slice(0, 1).toUpperCase()}</span>
        <span className="who">{name}
          <span>{user.role === 'admin' ? 'administrateur' : 'joueur'} · mon compte</span></span>
      </a>
    </aside>
  );
}

export default function App() {
  const [state, setState] = useState({ loading: true, user: null });
  const [searching, setSearching] = useState(false);
  const path = useRoute();
  const openSearch = useCallback(() => setSearching(true), []);
  useSearchShortcut(openSearch);
  useEffect(() => { setSearching(false); }, [path.join('/')]);
  // Mémoire locale par compte (filtres, épingles, recherches récentes) : relue au changement de compte.
  useEffect(() => {
    setStorageAccount(state.user?.id);
    resetPinsCache();
  }, [state.user?.id]);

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
  setStorageAccount(user.id);
  const [route = '', ...rest] = path;
  const known = ['', 'preps', 'trials', 'roster', 'ref', 'notes', 'plus', 'import', 'claude', 'palette'];
  if (user.role === 'admin') known.push('admin', 'docs');
  const current = known.includes(route) ? route : '';
  const tab = UNDER_MORE.includes(current) ? 'plus' : current;

  const logout = async () => {
    try { await api.logout(); } finally { setState({ loading: false, user: null }); }
  };

  return (
    <div className="shell">
      <a className="skip" href="#contenu">Aller au contenu</a>
      <Sidebar user={user} current={current} onSearch={openSearch} searching={searching} />
      <div className="main-col">
        <header className="topbar">
          <a className="brand" href="#/"><span className="brand-mark" aria-hidden="true" />Paddock</a>
          <button type="button" className="icon-button" onClick={openSearch} aria-label="Rechercher (/ ou Ctrl+K)"
            aria-haspopup="dialog" aria-expanded={searching}>
            <Icon name="search" />
          </button>
        </header>
        <main className="content" id="contenu">
          {current === '' && <Home user={user} />}
          {current === 'preps' && <Preps path={rest} />}
          {current === 'trials' && <Trials path={rest} />}
          {current === 'roster' && <Roster path={rest} />}
          {current === 'ref' && <Reference path={rest} />}
          {current === 'notes' && <Knowledge path={rest} />}
          {current === 'import' && <Import user={user} />}
          {current === 'plus' && <More user={user} onLogout={logout} />}
          {current === 'claude' && <Connector />}
          {current === 'admin' && rest[0] === 'reglages' && <Settings />}
          {current === 'admin' && rest[0] !== 'reglages' && <Admin me={user} />}
          {current === 'docs' && <Docs />}
          {current === 'palette' && <Palette />}
        </main>
      </div>
      <nav className="tabbar" aria-label="Navigation principale">
        {TABS.map(([key, label, icon]) => (
          <a key={key} href={`#/${key}`} className={key === tab ? 'active' : ''}
            aria-current={key === tab ? 'page' : undefined}><Icon name={icon} />{label}</a>
        ))}
      </nav>
      {searching && <GlobalSearch key={user.id} onClose={() => setSearching(false)} />}
    </div>
  );
}
