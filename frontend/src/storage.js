// Mémoire locale de l'interface (localStorage), par compte : filtres, épingles, recherches récentes.
// Jamais de donnée sensible (ni jeton, ni mot de passe, ni identifiant de joueur). Toute lecture ou écriture est
// protégée : navigation privée, quota plein ou stockage désactivé ne cassent pas l'écran.

const PREFIX = 'paddock';
let account = 'anon';

// Appelé par App dès que le compte de la session est connu ; les clés de deux comptes ne se mélangent pas.
export function setStorageAccount(id) {
  account = id === undefined || id === null ? 'anon' : String(id);
}

function fullKey(key) {
  return `${PREFIX}:${account}:${key}`;
}

// Valeurs que le navigateur a refusé d'écrire : gardées pour la page, elles priment sur ce qui est stocké.
const unsaved = new Map();

export function readStore(key, fallback = null) {
  if (unsaved.has(fullKey(key))) return unsaved.get(fullKey(key)) ?? fallback;
  try {
    const raw = window.localStorage.getItem(fullKey(key));
    return raw === null ? fallback : JSON.parse(raw);
  } catch {
    return fallback;
  }
}

export function writeStore(key, value) {
  try {
    if (value === undefined || value === null) window.localStorage.removeItem(fullKey(key));
    else window.localStorage.setItem(fullKey(key), JSON.stringify(value));
    unsaved.delete(fullKey(key));
  } catch { unsaved.set(fullKey(key), value); }
}
