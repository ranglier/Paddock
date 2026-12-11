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
  display_name: 'Nom affiché', role: 'Rôle',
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
  return data?.detail || `Erreur ${status}`;
}

let unauthorizedHandler = () => {};
export function onUnauthorized(fn) {
  unauthorizedHandler = fn;
}

export async function request(method, url, body) {
  const options = { method, credentials: 'same-origin', headers: { Accept: 'application/json' } };
  if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(url, options);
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
};

// Date ISO 8601 (UTC) lisible, à l'heure locale du téléphone.
export function formatDate(iso) {
  if (!iso) return '-';
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' });
}
