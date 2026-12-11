// Serveur de démonstration de l'interface, hors du paquet de l'appli : sert dist/ et répond aux routes de l'API
// avec des données FACTICES inventées (aucun nom ni donnée du jeu, aucune donnée personnelle).
// Usage : node dev/mock-server.mjs [port]   ; MOCK_EMPTY=1 : compte et référentiel vides.
// Routes de test : GET /__mock/expire (la session expire), GET /__mock/offline (le pont répond 404).
import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'dist');
const port = Number(process.argv[2] || 5173);
const EMPTY = process.env.MOCK_EMPTY === '1';
const NOW = Date.now();
const ago = (days) => new Date(NOW - days * 86400000).toISOString().replace(/\.\d+Z$/, 'Z');

let session = null;
let bridgeDown = false;
const user = { id: 1, username: 'demo', display_name: 'Joueuse de démo', role: 'admin' };

// --- Référentiel factice ---
const refFresh = EMPTY ? { imported_at: null, sha256: null, source: 'master.mdb', note: 'référentiel jamais importé' }
  : { import_id: 3, imported_at: ago(2), sha256: 'f'.repeat(64), resource_version: '1.0.demo', source: 'master.mdb' };
const UMAS = [
  { id: 900101, name: '[Aube Claire] Brume d\'Avril', title: 'Aube Claire', chara_id: 9001, default_rarity: 3 },
  { id: 900201, name: '[Vent du Soir] Comète Tranquille', title: 'Vent du Soir', chara_id: 9002, default_rarity: 2 },
  { id: 900301, name: '[Lanterne] Perle des Dunes', title: 'Lanterne', chara_id: 9003, default_rarity: 3 },
];
const SKILLS = [
  { id: 80001, name: 'Souffle long', rarity: 1, need_skill_point: 160,
    description: 'Augmente un peu la vitesse en ligne droite (texte inventé).' },
  { id: 80002, name: 'Virage serré', rarity: 2, need_skill_point: 200,
    description: 'Augmente la vitesse dans les virages en milieu de course (texte inventé).' },
  { id: 80003, name: 'Dernier élan', rarity: 1, need_skill_point: 180,
    description: 'Accélère en fin de course quand la coureuse est devant (texte inventé).' },
  { id: 80004, name: 'Regard froid', rarity: 1, need_skill_point: 130, description: 'Débuff inventé.' },
  { id: 80005, name: 'Cœur d\'airain', rarity: 3, need_skill_point: null, description: 'Unique inventé.' },
];
const SUPPORTS = [
  { id: 70001, name: '[Thé du matin] Brume d\'Avril', title: 'Thé du matin', rarity: 3, type_label: 'Speed',
    support_card_type: 1 },
  { id: 70002, name: '[Carnet bleu] Perle des Dunes', title: 'Carnet bleu', rarity: 3, type_label: 'Stamina',
    support_card_type: 1 },
  { id: 70003, name: '[Pas de côté] Comète Tranquille', title: 'Pas de côté', rarity: 2, type_label: 'Wit',
    support_card_type: 1 },
];
const skillName = (id) => SKILLS.find((s) => s.id === id)?.name;
const supportName = (id) => SUPPORTS.find((s) => s.id === id)?.name;
const umaName = (id) => UMAS.find((s) => s.id === id)?.name;

function skillDetail(s) {
  return {
    ...s, group_id: 1, grade_value: 100, skill_category: 2,
    conditions: [{ idx: 1, precondition: null, condition: 'phase==1&corner!=0@phase==2&straight==1',
      duration_base_s: 3, duration_kind: 'timed', cooldown_base_s: 30,
      effects: [{ ability_type: 27, label: 'Vitesse cible', value: 0.15, unit: 'm/s', value_raw: 1500,
        target_type: 1, target_label: 'soi', status: 'brief' }] }],
    condition_profile: { variables: ['phase', 'corner', 'straight'], depends_on_position: [],
      depends_on_other_runner: [], random_point: [], track_or_course: [], race_environment: [],
      style_required: null, distance_required: null, surface_required: null },
    duration_rule: 'durée en course = durée de base x distance de la course / 1000 (document)',
    own_skill_of: [{ id: 900101, name: UMAS[0].name, need_rank: 2 }],
    unique_of: [], hint_from: [{ id: 70001, name: SUPPORTS[0].name, rarity: 3, type_label: 'Speed' }],
    freshness: refFresh,
  };
}

// --- Roster factice ---
const rosterFresh = (family) => ({ family, source: 'umadump', last_import_at: EMPTY ? null : ago(1),
  origin: EMPTY ? null : 'sync' });
const OWNED_UMAS = EMPTY ? [] : UMAS.map((u, i) => ({ id: u.id, card_id: u.id, card_name: u.name, rarity: 3 + i % 3,
  talent_level: 1 + i, obtained_at: '2026-05-0' + (i + 1) + 'T10:00:00', skills: [], source: 'umadump',
  updated_at: ago(1) }));
const OWNED_SUPPORTS = EMPTY ? [] : SUPPORTS.map((c, i) => ({ id: c.id, support_card_id: c.id,
  support_card_name: c.name, limit_break_count: [4, 2, 0][i], level: [50, 40, 25][i], max_level: [50, 45, 35][i],
  exp: 1000 * i, stock: 0, favorite: i === 0, obtained_at: '2026-06-01T09:00:00', source: 'umadump',
  updated_at: ago(1) }));
const factor = (id, name, stars) => ({ factor_id: id, factor_name: name, stars, level: 0 });
function veteran(id, cardId, score, apt, extra = {}) {
  return {
    id, card_id: cardId, card_name: umaName(cardId), created_at: ago(10 + id % 7), scenario_id: 1,
    scenario_name: 'Scénario inventé', rank: 12, rank_score: score,
    stats: { speed: 1100 + id % 90, stamina: 720 + id % 50, power: 900, guts: 410, wiz: 650 },
    aptitudes: { turf: 'A', dirt: 'G', short: 'C', mile: 'B', middle: apt, long: 'B', front: 'C', pace: 'A',
      late: 'B', end: 'E' },
    running_style: 2, status: 'in_game', left_at: null,
    annotation: { tags: [], note: '', prep_id: null, updated_at: null }, ...extra,
  };
}
const VETERANS = EMPTY ? [] : [
  veteran(101, 900101, 14210, 'A', { annotation: { tags: ['keep_parent'], note: 'Bonne lignée Speed.',
    prep_id: null, updated_at: ago(3) } }),
  veteran(102, 900301, 13950, 'S', { annotation: { tags: ['candidate'], note: '', prep_id: 1, updated_at: ago(1) } }),
  veteran(103, 900201, 12020, 'B'),
  veteran(104, 900101, 11880, 'A', { status: 'left', left_at: ago(20) }),
];
function veteranDetail(v) {
  return {
    ...v, chara_grade: 1, rarity: 3, talent_level: 3, fans: 182000, wins: 9, locked: true,
    skills: [{ skill_id: 80005, skill_name: skillName(80005), level: 3 },
      { skill_id: 80001, skill_name: skillName(80001), level: 1 },
      { skill_id: 80002, skill_name: skillName(80002), level: 1 }, { skill_id: 99999, level: 1 }],
    factors: [factor(1, 'Speed', 3), factor(12, 'Gazon', 2), factor(300, 'Souffle long', 1)],
    saddles: [5001, 5002],
    ancestors: [10, 20, 11, 12, 21, 22].map((p, i) => ({
      position_id: p, role: { 10: 'parent 1', 20: 'parent 2', 11: 'parent 1 du parent 1', 12: 'parent 2 du parent 1',
        21: 'parent 1 du parent 2', 22: 'parent 2 du parent 2' }[p],
      card_id: UMAS[i % 3].id, card_name: UMAS[i % 3].name, rank: 10, rarity: 3, talent_level: 2,
      factors: [factor(1 + i % 3, ['Speed', 'Stamina', 'Power'][i % 3], 1 + (i % 3)), factor(13, 'Medium', 1)],
      saddles: [5001], lender_viewer_id: p === 20 ? 123456789 : null })),
    deck: [1, 2, 3, 4, 5, 6].map((slot) => ({ slot, support_card_id: SUPPORTS[slot % 3].id,
      support_card_name: SUPPORTS[slot % 3].name, limit_break_count: 4 - slot % 3, exp: 0 })),
    first_seen_at: ago(12), source: 'umadump', updated_at: ago(1), freshness: rosterFresh('veterans'),
  };
}

// --- Connaissance factice ---
const NOTES = [
  { id: 11, level: 'fact', level_label: 'fait', title: 'Durée des skills', text: 'La durée d\'un skill dépend de la '
    + 'longueur de la course (note inventée pour la démonstration).', status: 'document', status_label: 'document',
  state: 'to_validate', state_label: 'à valider', author: 'claude', scope: 'account',
  source: { label: 'Document de référence (démo)', url: null, date: '2025-11-14' }, links: [{ type: 'skill',
    key: '80001' }], age_days: 0, created_at: ago(0), updated_at: ago(0), reviewed_at: null, due: true,
  due_reasons: ['proposée par Claude'] },
  { id: 12, level: 'rule', level_label: 'règle', title: null, text: 'Toujours vérifier l\'aptitude Medium avant de '
    + 'garder une run (règle inventée).', status: 'heuristic', status_label: 'heuristique', state: 'validated',
  state_label: 'validée', author: 'player', scope: 'account', source: { label: 'Joueur', url: null, date: null },
  links: [], age_days: 200, created_at: ago(200), updated_at: ago(200), reviewed_at: ago(200), due: true,
  due_reasons: ['six mois sans revue'] },
  { id: 13, level: 'fact', level_label: 'fait', title: 'Effet de piste', text: 'Fait inventé, vérifié en jeu pour '
    + 'la démonstration.', status: 'verified_in_game', status_label: 'vérifié en jeu', state: 'to_fix',
  state_label: 'à corriger', author: 'player', scope: 'account', source: { label: 'Essai en jeu', url: null,
    date: '2026-11-30' }, links: [{ type: 'cm', key: '3' }], age_days: 11, created_at: ago(11), updated_at: ago(11),
  reviewed_at: ago(11), due: true, due_reasons: ['marquée à corriger'] },
];
const SECTIONS = [
  { id: 501, doc_title: 'Document de référence (démo)', doc_version: '2025-11-14', source_date: '2025-11-14',
    source_url: null, section_path: ['Mécaniques', 'Skills', 'Durée'], title: 'Durée', stale: false,
    updated_at: ago(30), excerpt: 'Texte inventé : la durée de base est multipliée par la distance divisée par '
      + 'mille.' },
];

// --- Préparations factices (contrat docs/fr/preparations.md) ---
const PREPS = EMPTY ? [] : [];

const sendJson = (res, status, data) => {
  res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8' });
  res.end(JSON.stringify(data));
};
const fail = (res, status, detail) => sendJson(res, status, { detail });
const page = (items, url, extra = {}) => {
  const offset = Number(url.searchParams.get('offset') || 0);
  const limit = Number(url.searchParams.get('limit') || 50);
  return { items: items.slice(offset, offset + limit), total: items.length, offset, limit, ...extra };
};
const readBody = (req) => new Promise((resolve) => {
  const chunks = [];
  req.on('data', (c) => chunks.push(c));
  req.on('end', () => resolve(Buffer.concat(chunks)));
});

function listKind(kind, url) {
  const f = Object.fromEntries(url.searchParams);
  const like = (s) => !f.name || String(s).toLowerCase().includes(f.name.toLowerCase());
  switch (kind) {
    case 'skill': return page(EMPTY ? [] : SKILLS.filter((s) => like(s.name)), url, { freshness: refFresh });
    case 'uma': return page(EMPTY ? [] : UMAS.filter((s) => like(s.name)), url, { freshness: refFresh });
    case 'support_card': return page(EMPTY ? [] : SUPPORTS.filter((s) => like(s.name)), url, { freshness: refFresh });
    case 'owned_uma': return page(OWNED_UMAS, url, { freshness: rosterFresh('umas') });
    case 'owned_support': return page(OWNED_SUPPORTS.filter((c) => !f.min_limit_break
      || c.limit_break_count >= Number(f.min_limit_break)), url, { freshness: rosterFresh('supports') });
    case 'veteran': {
      const status = f.status || 'in_game';
      const order = 'GFEDCBAS';
      const items = VETERANS.filter((v) => (status === 'all' || v.status === status)
        && (!f.tag || v.annotation.tags.includes(f.tag))
        && (!f.distance || order.indexOf(v.aptitudes[f.distance]) >= order.indexOf(f.distance_min || 'A'))
        && (!f.style || order.indexOf(v.aptitudes[f.style]) >= order.indexOf(f.style_min || 'A')));
      return page(items, url, { freshness: rosterFresh('veterans') });
    }
    case 'note': return page(NOTES.filter((n) => !f.query || n.text.toLowerCase().includes(f.query.toLowerCase())),
      url);
    case PREP_KIND: return page(PREPS, url);
    default: return null;
  }
}
const PREP_KIND = 'preparation';

function getKind(kind, id) {
  const n = Number(id);
  switch (kind) {
    case 'skill': { const s = SKILLS.find((x) => x.id === n); return s && skillDetail(s); }
    case 'uma': {
      const u = UMAS.find((x) => x.id === n);
      return u && { ...u, aptitudes: { distance: { short: { grade: 'C' }, mile: { grade: 'B' }, medium: { grade: 'A' },
        long: { grade: 'B' } }, style: { front: { grade: 'C' }, pace: { grade: 'A' }, late: { grade: 'B' },
        end: { grade: 'E' } }, surface: { turf: { grade: 'A' }, dirt: { grade: 'G' } } },
      aptitude_grade_status: 'lettres G à S selon l\'usage courant, non vérifiées dans master.mdb',
      skills: SKILLS.slice(0, 3).map((s, i) => ({ skill_id: s.id, name: s.name, rarity: s.rarity, need_rank: i * 2 })),
      unique_skill: skillDetail(SKILLS[4]), rarities: [], freshness: refFresh };
    }
    case 'support_card': {
      const c = SUPPORTS.find((x) => x.id === n);
      return c && { ...c, effects: [
        { effect_type: 1, name: 'Bonus d\'amitié', levels: { init: 10, lv30: 20, lv50: 25 } },
        { effect_type: 8, name: 'Bonus d\'entraînement', levels: { init: 5, lv50: 10 } }],
      effects_rule: 'paliers bruts, aucune interpolation', unique_effect: null,
      hints: SKILLS.slice(0, 4).map((s) => ({ skill_id: s.id, name: s.name, rarity: s.rarity,
        need_skill_point: s.need_skill_point })), freshness: refFresh };
    }
    case 'owned_uma': return OWNED_UMAS.find((x) => x.id === n);
    case 'owned_support': return OWNED_SUPPORTS.find((x) => x.id === n);
    case 'veteran': { const v = VETERANS.find((x) => x.id === n); return v && veteranDetail(v); }
    case 'note': return NOTES.find((x) => x.id === n);
    case 'doc_section': { const s = SECTIONS.find((x) => x.id === n); return s && { ...s, text: s.excerpt.repeat(4) }; }
    case PREP_KIND: return PREPS.find((x) => x.id === n);
    default: return undefined;
  }
}

function tool(name, args) {
  switch (name) {
    case 'roster_status': return {
      umas: { ...rosterFresh('umas'), count: OWNED_UMAS.length },
      supports: { ...rosterFresh('supports'), count: OWNED_SUPPORTS.length },
      veterans: { ...rosterFresh('veterans'), in_game: VETERANS.filter((v) => v.status === 'in_game').length,
        left: VETERANS.filter((v) => v.status === 'left').length },
      imports: EMPTY ? 0 : 4,
      last_import: EMPTY ? null : { id: 4, imported_at: ago(1), origin: 'sync', changes: 3 },
    };
    case 'notes_to_review': return { items: NOTES.filter((n) => n.due).slice(0, args.limit || 25),
      total: NOTES.filter((n) => n.due).length };
    case 'note_review': {
      const note = NOTES.find((n) => n.id === args.id);
      if (!note) throw new Error('Note introuvable');
      Object.assign(note, { still_true: { state: 'validated', state_label: 'validée' },
        to_fix: { state: 'to_fix', state_label: 'à corriger' }, stale: { state: 'stale', state_label: 'périmée' },
      }[args.verdict], { due: false, reviewed_at: new Date().toISOString(), age_days: 0 });
      return { note };
    }
    case 'doc_search': return { results: SECTIONS, documents: [{ title: SECTIONS[0].doc_title,
      version: '2025-11-14', imported_at: ago(30), sections: 343 }], note: 'Extraits bornés.' };
    case 'watch_status': return {
      enabled: true, version: { region: 'global', app_version: '9.9.9', resource_version: 'demo-42',
        observed_at: ago(3), last_seen_at: ago(0) }, version_source: 'https://example.invalid/api/ver',
      schedule: {}, alerts: { items: EMPTY ? [] : [{ id: 7, kind: 'reference_changed', label: 'Référentiel modifié',
        created_at: ago(2), state: 'new', detail: { message: 'Référentiel modifié : vérifier les connaissances qui '
          + 'citent ces objets.', objects_count: { skill: 3, support_card: 1 } } }], total: EMPTY ? 0 : 1 },
      announcements_url: 'https://umamusume.com/news/', note: '' };
    case 'annotate_veteran': {
      const v = VETERANS.find((x) => x.id === args.id);
      if (!v) throw new Error('Vétéran introuvable dans ce compte');
      for (const k of ['tags', 'note', 'prep_id']) if (k in args) v.annotation[k] = args[k];
      v.annotation.updated_at = new Date().toISOString();
      return { id: v.id, annotation: v.annotation, freshness: rosterFresh('veterans') };
    }
    default: return prepTool(name, args);
  }
}

function prepTool(name) {
  const e = new Error(`Outil inconnu : ${name}`);
  e.status = 404;
  throw e;
}

let uploadToken = { exists: false, created_at: null, last_used_at: null };
const SUMMARY = {
  families: ['umas', 'supports', 'veterans'], changes: 4,
  umas: { new: [900301], changed: [{ card_id: 900101, before: { rarity: 3, talent_level: 2 },
    after: { rarity: 4, talent_level: 2 } }], removed: [], updated_quietly: 0, total: 3 },
  supports: { new: [], changed: [{ support_card_id: 70002, before: { limit_break_count: 1, level: 35 },
    after: { limit_break_count: 2, level: 40 } }], removed: [], updated_quietly: 1, total: 3 },
  veterans: { new: [105], changed: [], left: [], restored: [], total: 5 },
};

async function api(req, res, url) {
  const p = url.pathname;
  if (p === '/__mock/expire') { session = null; return sendJson(res, 200, { ok: true }); }
  if (p === '/__mock/offline') { bridgeDown = !bridgeDown; return sendJson(res, 200, { bridgeDown }); }
  if (p === '/api/auth/status') return sendJson(res, 200, { authenticated: Boolean(session), user: session,
    version: 'demo' });
  if (p === '/api/auth/login') { session = user; return sendJson(res, 200, { user }); }
  if (p === '/api/auth/logout') { session = null; return sendJson(res, 200, { ok: true }); }
  if (!session) return fail(res, 401, 'Session requise');
  if (p === '/api/auth/password') return sendJson(res, 200, { ok: true });
  if (p === '/api/connector') return sendJson(res, 200, { enabled: true, mcp_url: 'https://paddock.example/mcp',
    client_id: null, tokens: [], log: [] });
  if (p === '/api/admin/users') return sendJson(res, 200, [{ ...user, active: true, last_login_at: ago(0) }]);
  if (p === '/api/admin/connector') return sendJson(res, 200, { enabled: true, tokens: [], log: [] });
  if (p === '/api/roster/token') {
    if (req.method === 'POST') {
      uploadToken = { exists: true, created_at: new Date().toISOString(), last_used_at: null };
      return sendJson(res, 200, { ...uploadToken, token: 'pdk_demo_' + Math.random().toString(36).slice(2, 14) });
    }
    if (req.method === 'DELETE') { uploadToken = { exists: false, created_at: null, last_used_at: null };
      return sendJson(res, 200, uploadToken); }
    return sendJson(res, 200, uploadToken);
  }
  if (p === '/api/roster/preview' || p === '/api/roster/upload') {
    const body = (await readBody(req)).toString('latin1');
    if (body.includes('filename="casse.json"')) {
      return sendJson(res, 400, { error: 'casse.json : nom de fichier refusé' });
    }
    const master = body.includes('filename="master.mdb"') ? ['master.mdb'] : [];
    const out = { ...SUMMARY, not_handled: master };
    if (p.endsWith('upload')) Object.assign(out, { import_id: 5, imported_at: new Date().toISOString(),
      origin: 'manual' });
    return sendJson(res, 200, out);
  }
  if (bridgeDown) return fail(res, 404, 'Not Found');
  if (p === '/api/registry') return sendJson(res, 200, { kinds: [], tools: [] });
  if (p === '/api/search') {
    const q = (url.searchParams.get('q') || '').toLowerCase();
    const kinds = (url.searchParams.get('kinds') || '').split(',');
    const pool = { skill: SKILLS, uma: UMAS, support_card: SUPPORTS };
    const items = [];
    for (const k of kinds) for (const o of EMPTY ? [] : pool[k] || []) {
      if (o.name.toLowerCase().includes(q)) items.push({ kind: k, id: o.id, label: o.name, snippet: o.description
        || o.type_label || o.title, freshness: refFresh });
    }
    if (kinds.includes('note')) for (const n of NOTES) if (n.text.toLowerCase().includes(q)) {
      items.push({ kind: 'note', id: n.id, label: n.title || n.text.slice(0, 80), snippet: n.text });
    }
    return sendJson(res, 200, { items });
  }
  let m = p.match(/^\/api\/k\/([a-z_]+)\/(.+)$/);
  if (m) {
    const out = getKind(m[1], decodeURIComponent(m[2]));
    if (out === undefined) return fail(res, 404, `Kind inconnu : ${m[1]}`);
    if (!out) return fail(res, 400, `${m[1]} introuvable : ${m[2]}`);
    return sendJson(res, 200, out);
  }
  m = p.match(/^\/api\/k\/([a-z_]+)$/);
  if (m) {
    const out = listKind(m[1], url);
    return out ? sendJson(res, 200, out) : fail(res, 404, `Kind inconnu : ${m[1]}`);
  }
  m = p.match(/^\/api\/t\/([a-z_]+)$/);
  if (m && req.method === 'POST') {
    let args = {};
    try { args = JSON.parse((await readBody(req)).toString() || '{}'); } catch { /* corps vide */ }
    try { return sendJson(res, 200, tool(m[1], args)); } catch (e) { return fail(res, e.status || 400, e.message); }
  }
  return fail(res, 404, 'Not Found');
}

const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml',
  '.webmanifest': 'application/manifest+json' };

createServer(async (req, res) => {
  const url = new URL(req.url, 'http://localhost');
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/__mock/')) return api(req, res, url);
  const file = path.join(root, path.normalize(url.pathname).replace(/^([/\\])+/, ''));
  try {
    const body = await readFile(file.startsWith(root) && path.extname(file) ? file : path.join(root, 'index.html'));
    res.writeHead(200, { 'Content-Type': TYPES[path.extname(file)] || 'text/html' });
    res.end(body);
  } catch {
    res.writeHead(404);
    res.end();
  }
}).listen(port, () => console.log(`Démo Paddock : http://localhost:${port}`));
