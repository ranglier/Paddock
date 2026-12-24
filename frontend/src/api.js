// Client HTTP de l'API Paddock. Les requêtes partent de la même origine : le navigateur pose l'en-tête Origin,
// que le serveur contrôle sur toute requête modifiante.

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

const FIELD_LABELS = {
  username: 'Identifiant', password: 'Mot de passe', new_password: 'Nouveau mot de passe',
  display_name: 'Nom affiché', role: 'Rôle', title: 'Titre', url: 'Adresse', interval_days: 'Intervalle',
};

function errorMessage(status, data) {
  const first = data?.errors?.[0];
  if (first) {
    const key = first.loc?.[first.loc.length - 1];
    const label = FIELD_LABELS[key] || key;
    const reasons = {
      string_too_short: key?.includes('password') ? '8 caractères minimum' : 'champ obligatoire',
      string_too_long: 'texte trop long',
      string_pattern_mismatch: 'lettres, chiffres, point, tiret ou tiret bas (2 à 40 caractères)',
      missing: 'champ obligatoire',
    };
    const reason = reasons[first.type] || first.msg;
    return label ? `${label} : ${reason}` : reason;
  }
  return data?.detail || data?.error || `Erreur ${status}`;
}

let unauthorizedHandler = () => {};
export function onUnauthorized(fn) {
  unauthorizedHandler = fn;
}

async function send(url, options) {
  let response;
  try {
    response = await fetch(url, { credentials: 'same-origin', ...options });
  } catch {
    throw new ApiError(0, 'Connexion au serveur impossible');
  }
  if (response.status === 204) return null;
  let data = null;
  try { data = await response.json(); } catch { /* réponse sans JSON */ }
  if (!response.ok) {
    if (response.status === 401 && !url.startsWith('/api/auth/')) unauthorizedHandler();
    throw new ApiError(response.status, errorMessage(response.status, data));
  }
  return data;
}

export function request(method, url, body) {
  const options = { method, headers: { Accept: 'application/json' } };
  if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  return send(url, options);
}

// Envoi multipart : une partie « files » par fichier, nommée comme le fichier d'origine.
function upload(url, files) {
  const form = new FormData();
  for (const file of files) form.append('files', file, file.name);
  return send(url, { method: 'POST', headers: { Accept: 'application/json' }, body: form });
}

function query(params) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue;
    search.set(key, Array.isArray(value) ? value.join(',') : String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : '';
}

export const api = {
  status: () => request('GET', '/api/auth/status'),
  login: (username, password) => request('POST', '/api/auth/login', { username, password }),
  logout: () => request('POST', '/api/auth/logout', {}),
  changePassword: (current, next) => request('POST', '/api/auth/password',
    { current_password: current, new_password: next }),
  users: () => request('GET', '/api/admin/users'),
  createUser: (data) => request('POST', '/api/admin/users', data),
  updateUser: (id, data) => request('PATCH', `/api/admin/users/${id}`, data),
  deleteUser: (id) => request('DELETE', `/api/admin/users/${id}`),
  connector: () => request('GET', '/api/connector'),
  newCredentials: () => request('POST', '/api/connector/credentials', {}),
  revokeOwn: () => request('POST', '/api/connector/revoke', {}),
  adminConnector: () => request('GET', '/api/admin/connector'),
  setConnector: (enabled) => request('PUT', '/api/admin/connector', { enabled }),
  revokeAccount: (accountId) => request('POST', '/api/admin/connector/revoke', { account_id: accountId }),
  system: () => request('GET', '/api/admin/system'),
  checkUpdates: () => request('POST', '/api/admin/system/check', {}),
  runUpdate: () => request('POST', '/api/admin/system/update', {}),
};

// Pont générique vers les registres du connecteur (kinds et outils), pour le compte de la session.
export const bridge = {
  list: (kind, filters = {}, offset = 0, limit = 50) =>
    request('GET', `/api/k/${kind}${query({ ...filters, offset, limit })}`),
  get: (kind, id) => request('GET', `/api/k/${kind}/${encodeURIComponent(id)}`),
  search: (q, kinds, limit = 20) => request('GET', `/api/search${query({ q, kinds, limit })}`),
  tool: (name, args = {}) => request('POST', `/api/t/${name}`, args),
  registry: () => request('GET', '/api/registry'),
  // Toutes les pages d'une liste (100 par appel) : pour un choix dans une liste déroulante plus longue qu'une page.
  listAll: async (kind, filters = {}) => {
    const first = await bridge.list(kind, filters, 0, 100);
    const items = [...(first.items || [])];
    while (items.length < (first.total || 0)) {
      const page = await bridge.list(kind, filters, items.length, 100);
      if (!page.items?.length) break;
      items.push(...page.items);
    }
    return { ...first, items };
  },
};

export const roster = {
  preview: (files) => upload('/api/roster/preview', files),
  upload: (files) => upload('/api/roster/upload', files),
  token: () => request('GET', '/api/roster/token'),
  newToken: () => request('POST', '/api/roster/token', {}),
  revokeToken: () => request('DELETE', '/api/roster/token'),
};

// Textes de référence (administrateurs) : sources déclarées, vérification, envoi d'un fichier texte.
export const docsAdmin = {
  state: () => request('GET', '/api/admin/docs'),
  create: (data) => request('POST', '/api/admin/docs/sources', data),
  update: (id, data) => request('PATCH', `/api/admin/docs/sources/${id}`, data),
  remove: (id) => request('DELETE', `/api/admin/docs/sources/${id}`),
  check: (id) => request('POST', `/api/admin/docs/sources/${id}/check`, {}),
  upload: ({ title, version, date, file }) => {
    const form = new FormData();
    form.append('title', title);
    form.append('version', version);
    if (date) form.append('date', date);
    form.append('file', file, file.name);
    return send('/api/admin/docs/upload', { method: 'POST', headers: { Accept: 'application/json' }, body: form });
  },
};

// Illustrations (administrateurs) : état du cache et de la source, interrupteur, relance des échecs.
export const artAdmin = {
  state: () => request('GET', '/api/admin/art'),
  setEnabled: (enabled) => request('PUT', '/api/admin/art', { enabled }),
  reset: (missing = false) => request('POST', '/api/admin/art/reset', { missing }),
};

// Réglages de l'instance (administrateurs). Les secrets partent en écriture seule ; aucune réponse ne les contient.
export const settingsAdmin = {
  state: () => request('GET', '/api/admin/settings'),
  update: (changes) => request('PATCH', '/api/admin/settings', changes),
  setSecret: (name, value) => request('PUT', `/api/admin/settings/secrets/${name}`, { value }),
  eraseSecret: (name) => request('DELETE', `/api/admin/settings/secrets/${name}`),
  checkWatch: () => request('POST', '/api/admin/settings/watch/check', {}),
  testNotify: () => request('POST', '/api/admin/settings/notify/test', {}),
  checkEventSkills: () => request('POST', '/api/admin/settings/event-skills/check', {}),
  testUmamoe: () => request('POST', '/api/admin/settings/umamoe/test', {}),
};

export function formatDay(iso) {
  if (!iso) return '-';
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleDateString('fr-FR', { dateStyle: 'short' });
}

// Âge d'une date en clair : « aujourd'hui », « il y a 3 j », « il y a 2 mois ».
export function formatAge(iso) {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  const days = Math.floor((Date.now() - date.getTime()) / 86400000);
  if (days <= 0) return "aujourd'hui";
  if (days === 1) return 'hier';
  if (days < 60) return `il y a ${days} j`;
  return `il y a ${Math.round(days / 30)} mois`;
}

// Date ISO 8601 (UTC) lisible, à l'heure locale du téléphone.
export function formatDate(iso) {
  if (!iso) return '-';
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' });
}
