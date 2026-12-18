// Navigation par l'ancre (#/roster/veterans?status=left) : chemin, paramètres de filtre, position de défilement.
//
// - Le chemin (avant « ? ») choisit l'écran ; les paramètres (après « ? ») portent l'état des filtres.
// - Un changement de filtre remplace l'entrée d'historique (replaceState) : le retour arrière quitte l'écran au lieu
//   de défaire un filtre, et l'adresse partagée ou rechargée redonne la même liste.
// - La position de défilement est retenue par adresse complète ; un retour arrière (popstate) la restaure dès que
//   la page est assez haute (données rechargées), une navigation nouvelle repart en haut.

export function readPath() {
  return window.location.hash.replace(/^#\/?/, '').split('?')[0].split('/').filter(Boolean)
    .map((part) => decodeURIComponent(part));
}

export function readHashQuery() {
  const hash = window.location.hash;
  const at = hash.indexOf('?');
  return new URLSearchParams(at >= 0 ? hash.slice(at + 1) : '');
}

// Remplace les paramètres de l'ancre sans nouvelle entrée d'historique ni événement hashchange.
export function replaceHashQuery(params) {
  const hash = window.location.hash || '#/';
  const base = hash.split('?')[0];
  const text = params.toString();
  const next = text ? `${base}?${text}` : base;
  if (next !== hash) window.history.replaceState(window.history.state, '', next);
}

const SCROLL_KEY = 'paddock:scroll';
const RESTORE_MS = 3000;
let positions = {};
let popped = false;
let restoring = 0;

function loadPositions() {
  try { positions = JSON.parse(window.sessionStorage.getItem(SCROLL_KEY) || '{}'); } catch { positions = {}; }
}

function savePositions() {
  try {
    const keys = Object.keys(positions);
    if (keys.length > 60) for (const k of keys.slice(0, keys.length - 60)) delete positions[k];
    window.sessionStorage.setItem(SCROLL_KEY, JSON.stringify(positions));
  } catch { /* stockage indisponible : pas de restauration */ }
}

function cancelRestore() { restoring += 1; }

// Restaure y dès que la page le permet (données arrivées), au plus RESTORE_MS ; un geste de l'utilisateur annule.
function restore(y) {
  const ticket = ++restoring;
  const start = performance.now();
  const step = () => {
    if (ticket !== restoring) return;
    const max = document.documentElement.scrollHeight - window.innerHeight;
    window.scrollTo(0, Math.min(y, Math.max(0, max)));
    if (max >= y || performance.now() - start > RESTORE_MS) return;
    window.requestAnimationFrame(step);
  };
  window.requestAnimationFrame(step);
}

// À appeler une fois au démarrage ; renvoie la fonction à appeler à chaque hashchange.
export function initScrollMemory() {
  if ('scrollRestoration' in window.history) window.history.scrollRestoration = 'manual';
  loadPositions();
  let timer = null;
  window.addEventListener('scroll', () => {
    if (timer) return;
    timer = setTimeout(() => {
      timer = null;
      positions[window.location.hash || '#/'] = Math.round(window.scrollY);
      savePositions();
    }, 150);
  }, { passive: true });
  window.addEventListener('popstate', () => { popped = true; });
  for (const name of ['wheel', 'touchstart', 'keydown']) {
    window.addEventListener(name, cancelRestore, { passive: true });
  }
  return function onRouteChange() {
    const back = popped;
    popped = false;
    const y = positions[window.location.hash || '#/'];
    if (back && y) restore(y);
    else { cancelRestore(); window.scrollTo(0, 0); }
  };
}
