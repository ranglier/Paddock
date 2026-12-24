// Serveur de démonstration de l'interface, hors du paquet de l'appli : sert dist/ et répond aux routes de l'API
// avec des données FACTICES inventées (aucun nom ni donnée du jeu, aucune donnée personnelle).
// Usage : node dev/mock-server.mjs [port]   ; MOCK_EMPTY=1 : compte et référentiel vides.
// Routes de test : GET /__mock/expire (la session expire), GET /__mock/offline (le pont répond 404),
// GET /__mock/updater (service de mise à jour installé ou non ; MOCK_UPDATE_FAIL=1 : la mise à jour est annulée),
// GET /__mock/settings-env (réglages fixés ou non par la configuration du serveur).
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
    event_from: { ...EVENT_META, cards: [{ id: 70002, name: SUPPORTS[1].name, rarity: 3, type_label: 'Stamina' }] },
    freshness: refFresh,
  };
}

// --- Roster factice ---
const rosterFresh = (family) => ({ family, source: 'umadump', last_import_at: EMPTY ? null : ago(1),
  origin: EMPTY ? null : 'sync' });
const OWNED_UMAS = EMPTY ? [] : UMAS.map((u, i) => ({ id: u.id, card_id: u.id, name: u.name, title: u.title,
  rarity: 3 + i % 3,
  talent_level: 1 + i, obtained_at: '2026-05-0' + (i + 1) + 'T10:00:00', skills: [], source: 'umadump',
  updated_at: ago(1) }));
const OWNED_SUPPORTS = EMPTY ? [] : SUPPORTS.map((c, i) => ({ id: c.id, support_card_id: c.id,
  name: c.name, title: c.title, limit_break_count: [4, 2, 0][i], level: [50, 40, 25][i], max_level: [50, 45, 35][i],
  exp: 1000 * i, stock: 0, favorite: i === 0, obtained_at: '2026-06-01T09:00:00', source: 'umadump',
  updated_at: ago(1) }));
// color : comme le serveur (roster/names.py), blue pour factor_type 1, pink pour 2, null sinon.
const FACTOR_TYPES = { Speed: 1, Stamina: 1, Power: 1, Gazon: 2, Medium: 2 };
const factor = (id, name, stars) => ({ factor_id: id, name, stars, level: 0, factor_type: FACTOR_TYPES[name] || 4,
  color: { 1: 'blue', 2: 'pink' }[FACTOR_TYPES[name]] || null });
function veteran(id, cardId, score, apt, extra = {}) {
  return {
    id, card_id: cardId, name: umaName(cardId), title: null, created_at: ago(10 + id % 7), scenario_id: 1,
    scenario_name: 'Scénario inventé', rank: 12, rank_score: score,
    stats: { speed: 1100 + id % 90, stamina: 720 + id % 50, power: 900, guts: 410, wiz: 650 },
    aptitudes: { turf: 'A', dirt: 'G', short: 'C', mile: 'B', middle: apt, long: 'B', front: 'C', pace: 'A',
      late: 'B', end: 'E' },
    running_style: 2, status: 'in_game', left_at: null,
    annotation: { tags: [], note: '', updated_at: null }, ...extra,
  };
}
const VETERANS = EMPTY ? [] : [
  veteran(101, 900101, 14210, 'A', { annotation: { tags: ['keep_parent'], note: 'Bonne lignée Speed.',
    updated_at: ago(3) } }),
  veteran(102, 900301, 13950, 'S', { annotation: { tags: ['candidate'], note: '', updated_at: ago(1) } }),
  veteran(103, 900201, 12020, 'B'),
  veteran(104, 900101, 11880, 'A', { status: 'left', left_at: ago(20) }),
  // Vétérane saisie par Claude depuis une capture d'écran (roster/captures.py) : id négatif, champs inconnus à null.
  veteran(-1, 900101, 14250, 'A', { provenance: 'capture', rank: null, running_style: null, scenario_id: null,
    scenario_name: null, created_at: '2026-12-18', capture: { captured_at: '2026-12-18', state: 'unmatched',
      state_text: "non retrouvée dans l'export du 2026-12-18", checked_at: ago(0), revision: 1,
      label: 'saisie depuis une capture du 2026-12-18' },
    unknown: ['ancestors', 'factors', 'win_saddles', 'deck', 'fans', 'wins', 'rank', 'running_style',
      'scenario_id'] }),
];
VETERANS.forEach((v) => { v.provenance = v.provenance || 'import'; });
function veteranDetail(v) {
  if (v.provenance === 'capture') {
    return { ...v, chara_grade: null, rarity: null, talent_level: null, fans: null, wins: null, locked: null,
      skills: [{ skill_id: 80005, name: skillName(80005), level: 3 }, { skill_id: 80001, name: skillName(80001),
        level: null }], factors: null, saddles: null, win_saddles: null, ancestors: null, deck: null,
      first_seen_at: ago(0), source: 'capture', updated_at: ago(0), freshness: rosterFresh('veterans') };
  }
  return {
    ...v, chara_grade: 1, rarity: 3, talent_level: 3, fans: 182000, locked: true, wins: 7,
    win_saddles: [{ saddle_id: 5001, name: 'Couronne inventée', win_saddle_type: 1 },
      { saddle_id: 5002, name: 'Grand prix inventé', win_saddle_type: 1 }],
    skills: [{ skill_id: 80005, name: skillName(80005), level: 3 },
      { skill_id: 80001, name: skillName(80001), level: 1 },
      { skill_id: 80002, name: skillName(80002), level: 1 }, { skill_id: 99999, level: 1 }],
    factors: [factor(1, 'Speed', 3), factor(12, 'Gazon', 2), factor(300, 'Souffle long', 1)],
    saddles: [5001, 5002],
    ancestors: [10, 20, 11, 12, 21, 22].map((p, i) => ({
      position_id: p, role: { 10: 'parent 1', 20: 'parent 2', 11: 'parent 1 du parent 1', 12: 'parent 2 du parent 1',
        21: 'parent 1 du parent 2', 22: 'parent 2 du parent 2' }[p],
      card_id: UMAS[i % 3].id, name: UMAS[i % 3].name, rank: 10, rarity: 3, talent_level: 2,
      factors: [factor(1 + i % 3, ['Speed', 'Stamina', 'Power'][i % 3], 1 + (i % 3)), factor(13, 'Medium', 1)],
      saddles: [5001], win_saddles: [{ saddle_id: 5001, name: 'Couronne inventée', win_saddle_type: 1 }],
      lender_viewer_id: p === 20 ? 123456789 : null })),
    deck: [1, 2, 3, 4, 5, 6].map((slot) => ({ slot, support_card_id: SUPPORTS[slot % 3].id,
      name: SUPPORTS[slot % 3].name, limit_break_count: 4 - slot % 3, exp: 0 })),
    first_seen_at: ago(12), source: 'umadump', updated_at: ago(1), freshness: rosterFresh('veterans'),
  };
}

// --- Connaissance factice ---
const NOTES = [
  { id: 11, level: 'fact', level_label: 'fait', title: 'Durée des skills', text: 'La durée d\'un skill dépend de la '
    + 'longueur de la course (note inventée pour la démonstration).', status: 'document', status_label: 'document',
  state: 'to_validate', state_label: 'à valider', author: 'claude', scope: 'account', scope_label: 'compte',
  source: { label: 'Document de référence (démo)', url: null, date: '2025-11-14' }, source_note_id: 501,
  source_section_id: 501, links: [{ type: 'skill', key: '80001', name: 'Souffle long' }], age_days: 0, created_at: ago(0), updated_at: ago(0), reviewed_at: null, due: true,
  due_reasons: ['proposée par Claude'] },
  { id: 12, level: 'rule', level_label: 'règle', title: null, text: 'Toujours vérifier l\'aptitude Medium avant de '
    + 'garder une run (règle inventée).', status: 'heuristic', status_label: 'heuristique', state: 'validated',
  state_label: 'validée', author: 'player', scope: 'account', scope_label: 'compte',
  source: { label: 'Joueur', url: null, date: null }, source_note_id: null, source_section_id: null,
  links: [], age_days: 200, created_at: ago(200), updated_at: ago(200), reviewed_at: ago(200), due: true,
  due_reasons: ['six mois sans revue'] },
  { id: 13, level: 'fact', level_label: 'fait', title: 'Effet de piste', text: 'Fait inventé, vérifié en jeu pour '
    + 'la démonstration.', status: 'verified_in_game', status_label: 'vérifié en jeu', state: 'to_fix',
  state_label: 'à corriger', author: 'player', scope: 'account', scope_label: 'compte',
  source: { label: 'Essai en jeu', url: null,
    date: '2026-11-30' }, source_note_id: null, source_section_id: null,
  links: [{ type: 'cm', key: '3', name: 'Coupe de démonstration' }], age_days: 11, created_at: ago(11), updated_at: ago(11),
  reviewed_at: ago(11), due: true, due_reasons: ['marquée à corriger'] },
];
const SECTIONS = [
  { id: 501, doc_title: 'Document de référence (démo)', doc_version: '2025-11-14', source_date: '2025-11-14',
    source_url: null, section_path: ['Mécaniques', 'Skills', 'Durée'], title: 'Durée', stale: false,
    updated_at: ago(30), source_checked_at: ago(2), excerpt: 'Texte inventé : la durée de base est multipliée par '
      + 'la distance divisée par mille.' },
  // Texte qui ressemble à du HTML : l'interface doit l'afficher tel quel, jamais l'interpréter.
  { id: 502, doc_title: 'Document de référence (démo)', doc_version: '2025-11-14', source_date: '2025-11-14',
    source_url: null, section_path: ['Mécaniques', 'Balises'], title: 'Balises', stale: false, updated_at: ago(30),
    source_checked_at: ago(2), excerpt: 'Texte inventé <b>pas gras</b> <img src=x onerror="alert(1)"> '
      + '<script>alert(2)</script> fin. ' },
];

// --- Sources des textes de référence (contrat docs/fr/connaissance.md, section « Sources ») ---
let nextSourceId = 3;
const DOC_SOURCES = EMPTY ? [] : [
  { id: 1, title: 'Document de référence (démo)', url: 'https://docs.google.com/document/d/DEMO/edit',
    interval_days: 7, enabled: true, last_checked_at: ago(2), last_changed_at: ago(30), content_size: 312000,
    last_status: 'unchanged', last_status_label: 'inchangé', last_error: null, next_due_at: ago(-5),
    retry_after_until: null, doc_version: ago(30).slice(0, 10), changelog_date: '2025-11-14', days_since_check: 2,
    days_since_change: 30, created_at: ago(40), updated_at: ago(30) },
  { id: 2, title: 'Guide privé (démo)', url: 'https://docs.google.com/document/d/PRIVE/edit', interval_days: 14,
    enabled: false, last_checked_at: ago(1), last_changed_at: null, content_size: null, last_status: 'error',
    last_status_label: 'erreur', last_error: "le document n'est pas accessible publiquement (redirection vers la "
      + 'connexion Google)', next_due_at: ago(-13), retry_after_until: null, doc_version: null, changelog_date: null,
    days_since_check: 1, days_since_change: null, created_at: ago(1), updated_at: ago(1) },
];
const UPLOADED_DOCS = [];
const docDocuments = () => [
  ...(EMPTY ? [] : [{ title: SECTIONS[0].doc_title, version: DOC_SOURCES[0]?.doc_version || '2025-11-14',
    imported_at: ago(30), sections: 343, last_checked_at: DOC_SOURCES[0]?.last_checked_at || null,
    last_status: DOC_SOURCES[0]?.last_status || null, changelog_date: '2025-11-14', source_id: DOC_SOURCES[0]?.id,
    loaded_by: 'adresse déclarée' }]),
  ...UPLOADED_DOCS,
];
const docsState = () => ({ sources: DOC_SOURCES, documents: docDocuments(), allowed_hosts: ['docs.google.com'],
  max_bytes: 8 * 1024 * 1024, min_interval_days: 1, default_interval_days: 7 });
const checkSource = (s) => {
  s.last_checked_at = new Date().toISOString().replace(/\.\d+Z$/, 'Z');
  s.days_since_check = 0;
  if (s.url.includes('PRIVE')) {
    Object.assign(s, { last_status: 'error', last_status_label: 'erreur' });
    return { source_id: s.id, title: s.title, status: 'error', message: s.last_error, summary: null };
  }
  const first = !s.doc_version;
  Object.assign(s, { last_status: first ? 'ok' : 'unchanged', last_status_label: first ? 'réussie (document '
    + 'importé)' : 'inchangé', last_error: null, doc_version: s.doc_version || s.last_checked_at.slice(0, 10),
  next_due_at: new Date(Date.now() + s.interval_days * 86400000).toISOString() });
  return { source_id: s.id, title: s.title, status: first ? 'ok' : 'unchanged', message: null,
    summary: first ? { sections: 12, added: 12, unchanged: 0, modified: 0, removed: 0, flagged_facts: 0 } : null };
};

// --- Préparations factices (contrat docs/fr/preparations.md) ---
const vetSummary = (id) => {
  const v = VETERANS.find((x) => x.id === id);
  if (!v) return null;
  const a = v.aptitudes;
  return { id: v.id, card_id: v.card_id, name: umaName(v.card_id), title: null, rank_score: v.rank_score, rank: 12,
    scenario_id: 1, stats: v.stats, created_at: v.created_at, status: v.status,
    aptitudes: { turf: a.turf, dirt: a.dirt, sprint: a.short, mile: a.mile, medium: a.middle, long: a.long,
      front: a.front, pace: a.pace, late: a.late, end: a.end } };
};
const attach = (runId, vid, label, note = '') => ({ run_id: runId, veteran_id: vid, label, note, revision: 1,
  label_text: { candidate: 'candidate', reserve: 'réserve', discarded: 'écarté' }[label], created_at: ago(1),
  updated_at: ago(1), veteran: vetSummary(vid) });
// Faits d'un skill dans une run lue en entier (docs/fr/preparations.md, « Faits des skills »), conditions inventées.
const CONDITIONS = { 80002: 'corner!=0&order_rate<=50@is_lastspurt==1', 80003: 'is_lastspurt==1&bashin_diff_behind<=1',
  80004: 'near_count>=1' };
const sk = (id) => {
  const condition = CONDITIONS[id] || 'phase==1';
  const has = (...names) => names.filter((n) => condition.includes(n));
  return { skill_id: id, name: skillName(id), need_skill_point: SKILLS.find((s) => s.id === id)?.need_skill_point,
    conditions: [{ precondition: null, condition }],
    flags: { depends_on_position: has('order_rate', 'bashin_diff_behind'),
      position_in_all_cases: !condition.includes('@'), other_runner_in_all_cases: true,
      depends_on_other_runner: has('bashin_diff_behind', 'near_count'), random_point: [] } };
};
// Skills d'événements : relevé factice (docs/fr/referentiel.md).
const EVENT_META = { state: 'fetched', state_label: 'relevé', source: 'GameTora', status: 'guide',
  read_at: '2026-12-24T10:00:00Z', checked_at: '2026-12-24T10:00:00Z' };
const RUN = {
  event_hints: { ...EVENT_META, skills: [{ skill_id: 80001, cards: [70002] }, { skill_id: 80002, cards: [70001] }],
    skills_total: 2, trimmed: null },
  id: 77, candidate_id: 40, preparation_id: 1, kind: 'build', label: 'Run principale', card_id: 900301,
  uma: { name: '[Lanterne] Perle des Dunes', title: '[Lanterne]' },
  scenario_id: 1, scenario: { name: 'Scénario inventé' },
  deck: [
    { support_card_id: 70001, source: 'owned', name: '[Thé du matin] Brume d\'Avril', title: '[Thé du matin]',
      type_label: 'Speed',
      owned: { level: 50, limit_break_count: 4 } },
    { support_card_id: 70002, source: 'owned', name: '[Carnet bleu] Perle des Dunes', title: '[Carnet bleu]',
      type_label: 'Stamina', owned: { level: 40, limit_break_count: 2 } },
    { support_card_id: 70003, source: 'borrowed', name: '[Pas de côté] Comète Tranquille', title: '[Pas de côté]',
      type_label: 'Wit', owned: null }],
  // Contrôle de deck (docs/fr/preparations.md, « Bloc deck_check ») : déduit par le serveur ; ici écrit à la main,
  // données inventées.
  deck_check: {
    uma: { card_id: 900301, chara_id: 1003, talent_level: 2 }, scenario_id: 1, target_category: 'medium',
    notices: 5, keep_skills_total: 2, summary: false,
    rule: 'Faits déduits du deck saisi, du référentiel et du roster (texte du serveur).',
    facts: [
      { code: 'deck_size', level: 'notice', text: '3 cartes sur 6, dont 1 empruntée', source: 'deck saisi dans la run',
        count: 3, expected: 6, borrowed: 1 },
      { code: 'scenario_card', level: 'notice', state: 'absent', scenario_id: 1,
        text: 'Aucune carte Pal ou Group du scénario Scénario inventé dans le deck ; reliée(s) : [Lanterne verte] '
          + 'Guide inventée (possédée, niveau 45 sur 50)',
        source: 'référentiel : lien scénario-carte déduit de master.mdb (statut : relevé sur les données)',
        cards: [{ support_card_id: 70009, name: '[Lanterne verte] Guide inventée', type_label: 'Pal', in_deck: false,
          owned: { level: 45, max_level: 50, limit_break_count: 3 } }] },
      { code: 'own_character', level: 'notice', cards: [70002], checked: true,
        text: 'Carte du personnage de l\'uma entraînée (inutilisable avec elle) : [Carnet bleu] Perle des Dunes',
        source: 'Reference Document, « Support Card Restrictions » (statut : document)' },
      { code: 'same_character', level: 'info', groups: [], unknown: [], text: 'Aucun personnage en double dans le deck',
        source: 'Reference Document, « Support Card Restrictions » (statut : document)' },
      { code: 'card', level: 'info', support_card_id: 70001, source_kind: 'owned', card_level: 50, max_level: 50,
        gap: 0, limit_break_count: 4, unique_effect: { unlock_level: 30, unlocked: true },
        text: '[Thé du matin] Brume d\'Avril : niveau 50 sur 50 (LB4) ; effet unique débloqué (niveau 30)',
        source: 'roster du compte ; master.mdb' },
      { code: 'card', level: 'notice', support_card_id: 70002, source_kind: 'owned', card_level: 40, max_level: 45,
        gap: 5, limit_break_count: 2, unique_effect: { unlock_level: 45, unlocked: false },
        text: '[Carnet bleu] Perle des Dunes : niveau 40 sur 45 (LB2), 5 niveaux sous le maximum ; effet unique '
          + 'verrouillé jusqu\'au niveau 45', source: 'roster du compte ; master.mdb' },
      { code: 'card', level: 'info', support_card_id: 70003, source_kind: 'borrowed', card_level: null,
        max_level: null, gap: null, limit_break_count: null, unique_effect: null,
        text: '[Pas de côté] Comète Tranquille : empruntée, niveau non connu', source: 'deck saisi dans la run' },
      { code: 'types', level: 'info', counts: { Speed: 1, Stamina: 1, Wit: 1 },
        text: 'Types : Speed 1, Stamina 1, Wit 1',
        source: 'référentiel : type des cartes' },
      { code: 'keep_skill', level: 'info', skill_id: 80002, name: skillName(80002), hint_cards: [70001],
        own_skill: null, event_cards: [70001],
        text: `${skillName(80002)} : indice sur 1 carte du deck ; indice possible par événement sur 1 carte `
          + '([Thé du matin] Brume d\'Avril)', source: 'master.mdb, indices' },
      { code: 'keep_skill', level: 'info', skill_id: 80001, name: skillName(80001), hint_cards: [],
        own_skill: { need_rank: 0, available: true },
        text: `${skillName(80001)} : indice sur 0 carte du deck ; skill propre de l'uma (rang 0), disponible à `
          + 'l\'éveil 2',
        source: 'master.mdb, indices et rangs des skills propres' },
      { code: 'locked_skills', level: 'notice', talent_level: 2, total: 1,
        skills: [{ skill_id: 80004, name: skillName(80004), need_rank: 4 }],
        text: `Skills propres verrouillés à l'éveil actuel 2 : ${skillName(80004)} (rang 4)`,
        source: 'master.mdb, rangs des skills propres ; éveil : roster du compte' },
      { code: 'borrowed_parent', level: 'info', state: 'unknown', target_category: 'medium', pink: null,
        observed_at: null, text: 'Étincelle rose du parent emprunté inconnue (aucun vétéran du compte entraîné avec '
          + 'ce parent)', source: 'lignée des vétérans du compte' }],
  },
  stat_targets: { speed: 1150, stamina: 750, power: 900, wiz: 600 },
  keep_rule: [
    { type: 'aptitude_min', aptitude: 'medium', min: 'A', label: 'Medium A' },
    { type: 'stat_min', stat: 'speed', min: 1100, label: '' },
    { type: 'skills_all', skill_ids: [80002], skills: [sk(80002)], label: 'le virage' },
    { type: 'skills_count', skill_ids: [80001, 80003], min: 1, skills: [sk(80001), sk(80003)], label: '' }],
  purchases: [
    { category: 'corner', label: 'Virages', rank: 1, reason: 'La piste inventée a deux longs virages.',
      skills: [{ ...sk(80002), note: 'dès que l\'indice tombe' }] },
    { category: 'accel', label: 'Accélération', rank: 2, reason: 'Fin de course courte (raison inventée).',
      skills: [sk(80003)] },
    { category: 'other', label: 'Reste des points', rank: 3, reason: '', skills: [sk(80001), sk(80004)] }],
  unique_chain: { unique: 'Unique inventé', counter: 'activate_count_heal', needs: 3, planned: 2, planned_max: 3,
    spare: -1,
    counted_skills: [{ skill_id: 80001, name: skillName(80001), position_dependent: true, choice: true },
      { skill_id: 80002, name: skillName(80002), position_dependent: true, position_in_all_cases: false },
      { skill_id: 80004, name: skillName(80004), position_dependent: false }],
    position_dependent: [skillName(80001), skillName(80002)],
    counts: { position: 1, position_some_cases: 1 }, wit_only_chance: null, wit_used: 600,
    status: { counts: 'données du jeu', wit_only_chance: 'heuristique' },
    ignores: 'position', conditions: ['activate_count_heal>=3&distance_rate>=50'], rule: 'règle inventée' },
  parents: { owned: { veteran_id: 101, veteran: vetSummary(101) },
    affinity: { available: true, exact: true, value: 158, min: 158, max: 158, symbol_certain: 'double cercle',
      status_label: 'vérifié en jeu', missing: [], lender: { lender_id: '000000000002', name: 'Remplaçante inventée',
        role: 'alternate', label: 'Remplaçante inventée (remplaçant utilisé)' },
      borrowed_source: { source: 'umamoe', date: '2026-12-19T05:00:00Z',
        status_label: 'guide' } },
    borrowed: { lender_id: '000000000001', lender_name: 'Prêteur inventé', card_id: 900201,
      uma: { name: umaName(900201) }, score: 18000, chosen_lender_id: '000000000002',
      alternates: [
        { lender_id: '000000000002', lender_name: 'Remplaçante inventée', card_id: 900101,
          uma: { name: umaName(900101) }, score: 17450, affinity: 151, note: 'Si le premier est plein (inventé).',
          lender: null },
        { lender_id: '000000000003', uma: null, lender: null }],
      description: '3 étoiles Stamina, 2 étoiles Medium (inventé)',
      lender: { name: 'Prêteur inventé', parent_rank: 18294, source: 'umamoe', status: 'guide',
        status_label: 'guide', date: '2026-12-19T05:00:00Z' } } },
  reasons: 'Raisons rédigées par Claude (texte inventé pour la démonstration).',
  position: 1, revision: 4, created_at: ago(5), updated_at: ago(1), detail: true,
  veterans: [attach(77, 102, 'candidate', 'Medium S'), attach(77, 103, 'reserve')],
};
// Comme le serveur : get d'une préparation montre les 5 premiers rattachements par run (veterans_total,
// veterans_more) ; get run:<id> rend la run entière.
const PREVIEW = 5;
// Comme le serveur : dans get d'une préparation, deck_check est réduit au nombre de faits notice par code.
const deckSummary = (run) => {
  const codes = {};
  run.deck_check.facts.filter((f) => f.level === 'notice')
    .forEach((f) => { codes[f.code] = (codes[f.code] || 0) + 1; });
  return { summary: true, notices: run.deck_check.notices, notice_codes: codes,
    facts_total: run.deck_check.facts.length,
    more: `contrôles du deck en entier : get (kind preparation, id run:${run.id})` };
};
// Deuxième run de la même uma, enregistrée avant les prêteurs structurés, parent emprunté non résolu.
const RUN_BEFORE = { ...RUN, id: 78, position: 2, reasons: '', veterans: [],
  label: 'Run principale avec un titre volontairement très long, pour vérifier le retour à la ligne sur téléphone',
  parents: { owned: RUN.parents.owned,
    borrowed: { lender_id: '000000000004', description: 'Remplaçants nommés dans le texte (inventé).', uma: null,
      lender: { name: 'Relevé inventé', parent_rank: 18294, source: 'umamoe', status: 'guide', status_label: 'guide',
        date: '2026-12-19T05:00:00Z' } },
    affinity: { available: false, missing: ['Lignée de ce parent emprunté encore inconnue de Paddock (démo).'] } } };
const RUNS = [RUN, RUN_BEFORE];
const runOut = (run, preview) => ({ ...run, deck_check: preview ? deckSummary(run) : run.deck_check,
  veterans: preview ? run.veterans.slice(0, PREVIEW) : run.veterans,
  veterans_total: run.veterans.length, veterans_more: preview && run.veterans.length > PREVIEW
    ? `${PREVIEW} sur ${run.veterans.length} : liste entière par get (kind preparation, id run:${run.id})` : null });
// Bloc team (docs/fr/preparations.md, « Bloc team ») : déduit par le serveur ; ici écrit à la main, données inventées.
const CHARA = { 900101: 1001, 900201: 1002, 900301: 1003 };
const teamCandidate = (id, cardId, role, style, position) => ({ id, card_id: cardId, name: umaName(cardId),
  title: null, role, style, position });
const teamVet = (vid, runId, runLabel, note, keep, apts) => {
  const v = vetSummary(vid);
  return { id: v.id, card_id: v.card_id, chara_id: CHARA[v.card_id], name: v.name, title: null,
    rank_score: v.rank_score, provenance: 'import', run: { id: runId, label: runLabel, position: 1 },
    stats: v.stats, aptitudes: Object.fromEntries(apts.map((k) => [k, v.aptitudes[k]])), status: v.status,
    capture: null, created_at: v.created_at, note, attached_at: ago(2), attachment_updated_at: ago(1),
    keep_skills: keep, keep_skills_total: keep.length };
};
const member = (candidate, veteran, others = []) => ({ candidate, veteran, ambiguous: others.length > 0,
  others, others_total: others.length });
const TEAM_RULE = 'Déduit : par candidate, le rattachement « candidate » d\'une run build (texte du serveur).';
const TEAMS = {
  1: { size: 3, target: { surface: 'turf', distance_category: 'medium' }, empty_slots: 0, extra: [],
    duplicates: [], chara_unknown: [], rule: TEAM_RULE,
    members: [
      member(teamCandidate(40, 900301, 'as', 'pace', 1),
        teamVet(102, 77, 'Run principale', 'Medium S, virage pris.', [
          { ...sk(80002), present: true }, { ...sk(80001), present: true }, { ...sk(80003), present: false }],
        ['turf', 'medium', 'pace'])),
      member(teamCandidate(41, 900201, 'debuffer', 'late', 2),
        teamVet(103, 78, 'Run debuff', '', [{ ...sk(80004), present: true }], ['turf', 'medium', 'late']),
        [{ veteran_id: 101, run_id: 79, updated_at: ago(4) }]),
      member(teamCandidate(42, 900101, 'soutien', 'front', 3), null)] },
  3: { size: 3, target: { surface: 'turf', distance_category: 'mile' }, empty_slots: 1, extra: [],
    chara_unknown: [], rule: TEAM_RULE,
    duplicates: [{ chara_id: 1001, name: umaName(900101), veteran_ids: [101, 104], candidate_ids: [50, 51] }],
    members: [
      member(teamCandidate(50, 900101, 'as', 'pace', 1), teamVet(101, 90, 'Run A', '', [], ['turf', 'mile', 'pace'])),
      member(teamCandidate(51, 900101, 'debuffer', 'end', 2),
        teamVet(104, 91, 'Run B', 'Sortie du jeu, gardée pour mémoire.', [], ['turf', 'mile', 'end']))] },
};
const emptyTeam = { size: 3, target: { surface: null, distance_category: null }, members: [], empty_slots: 3,
  extra: [], duplicates: [], chara_unknown: [], rule: TEAM_RULE };
// Relevés de course (docs/fr/releves-course.md), données inventées ; opponents : bloc « face au peloton » d'une run.
const ENTRIES = [{ id: 1, preparation_id: 1, date: '2026-12-01', label: 'manche 1', note: 'Relevé inventé.',
  source: 'video', source_label: 'vidéo', revision: 1, created_at: ago(1), updated_at: ago(1), races_total: 2,
  races_known: 1, wins: 1, opponents_total: 2,
  races: [{ number: 1, won: true, winner_card_id: 900301, winner_uma: { name: umaName(900301) }, winner_style: 'pace',
    time: '2:01.3', team: [{ veteran_id: 102, card_id: 900301, uma: { name: umaName(900301) }, place: 1 }] },
  { number: 2, won: null, winner_card_id: null, winner_uma: null, winner_style: null, time: null, team: [] }],
  opponents: [{ card_id: 900201, uma: { name: umaName(900201) }, race: 1, style: 'late', role: 'ace',
    stats: { speed: 1200, stamina: 800, power: 950, guts: 640, wiz: null }, rank: 'SS', rank_score: 14000, place: 2,
    scenario_id: null, scenario: null, unique: { ...sk(80004), activation: 'seen' },
    skills: [{ ...sk(80001), activation: 'not_seen' }, { ...sk(80002), activation: null }] },
  { card_id: 900101, uma: { name: umaName(900101) }, race: null, style: null, role: 'unknown',
    stats: { speed: 1100, stamina: 700, power: 900, guts: 720, wiz: 600 }, rank: null, rank_score: null, place: null,
    scenario_id: null, scenario: null, unique: null, skills: [] }] }];
const seenStat = (min, median, max, count = 2) => ({ min, median, max, count });
const OPPONENTS = { from: 'Coupe de démonstration, 2000 m', preparation_id: 1, same_preparation: true, count: 2,
  speed: seenStat(1100, 1150, 1200), stamina: seenStat(700, 750, 800), power: seenStat(900, 925, 950),
  guts: seenStat(640, 680, 720), wiz: seenStat(600, 600, 600, 1), last_entry_date: '2026-12-01',
  bias: 'fiches ouvertes par le joueur ; débuffeuses exclues', by_role_excluded: { debuffer: 0 } };
const prepEntries = (prepId) => ENTRIES.filter((e) => e.preparation_id === prepId);
const prepOut = (p) => ({ ...p, entries: { total: prepEntries(p.id).length }, team: TEAMS[p.id] || emptyTeam,
  trimmed: null,
  limits: { candidates: 8, runs_per_candidate: 6, veterans_per_run: 60,
  veterans_shown_per_run: PREVIEW },
candidates: p.candidates.map((c) => ({ ...c, runs: c.runs.map((r) => runOut(r, true)) })) });
// Team Trials (docs/fr/team-trials.md) : places et file en mémoire, mêmes révisions et mêmes refus que le serveur.
const TRIALS = { sprint: ['Sprint', 'turf', 'sprint'], mile: ['Mile', 'turf', 'mile'],
  medium: ['Medium', 'turf', 'medium'], long: ['Long', 'turf', 'long'], dirt: ['Dirt', 'dirt', 'mile'] };
const SLOTS = {};
for (const c of Object.keys(TRIALS)) for (const n of [1, 2, 3]) {
  SLOTS[`${c}:${n}`] = { category: c, position: n, revision: 0, style: null, note: '', updated_at: null, vet: null };
}
if (!EMPTY) {
  const put = (key, vet, style, note = '') => Object.assign(SLOTS[key], { vet, style, note, revision: 1,
    updated_at: ago(2) });
  put('medium:1', 102, 'pace', 'Note inventée.');
  put('medium:2', 101, 'late');
  put('mile:1', 104, 'front');
  put('mile:2', 103, null);
  put('long:3', -1, 'pace');
}
const lineOf = (id, title, category, slot, runId = null, reason = '') => ({ id, title, category, slot, reason,
  run_id: runId, state: 'todo', revision: 1, created_at: ago(2), updated_at: ago(2), closed_at: null });
let QUEUE = EMPTY ? [] : [
  lineOf(1, 'Refaire le Mile 1', 'mile', 1, null, 'Raison inventée, assez longue pour vérifier le retour à la ligne '
    + 'puis la coupure du texte sur un écran étroit de téléphone.'),
  lineOf(2, 'Run Pace pour le Medium', 'medium', 3, 77), lineOf(3, 'Essai sur terre', 'dirt', null)];
const CLOSED = EMPTY ? [] : Array.from({ length: 13 }, (_, i) => ({ ...lineOf(100 + i, `Run close ${i + 1}`, 'long', 3,
  null, i ? '' : 'Raison inventée d\'une run close.'), state: 'done', closed_at: ago(3 + i) }));
const trialsSlot = ({ vet, ...slot }) => {
  const v = vet === null ? null : VETERANS.find((x) => x.id === vet);
  if (!v) return { ...slot, note_cut: false, veteran: null };
  const all = vetSummary(v.id).aptitudes;
  const keys = [...TRIALS[slot.category].slice(1), slot.style].filter(Boolean);
  const aptitudes = Object.fromEntries(keys.map((k) => [k, all[k]]));
  return { ...slot, note_cut: false, veteran: { id: v.id, card_id: v.card_id, chara_id: CHARA[v.card_id],
    name: v.name, title: null,
    rank_score: v.rank_score, stats: v.stats, aptitudes, below_a: keys.filter((k) => !'SA'.includes(all[k])),
    skills: { white: 9, gold: 1, unique: 1, other: 0 }, scenario: { id: v.scenario_id, name: v.scenario_name },
    created_at: v.created_at, status: v.status, left_at: v.left_at, provenance: v.provenance,
    capture: v.capture || null } };
};
const trialsLine = ({ run_id: runId, ...line }) => {
  const run = RUNS.find((r) => r.id === runId);
  const rank = QUEUE.findIndex((l) => l.id === line.id);
  return { ...line, position: rank < 0 ? null : rank + 1, reason_cut: false, title_cut: false,
    run: run ? { id: run.id, label: run.label, kind: run.kind, preparation_id: 1, preparation_title: 'CM inventé',
      card_id: run.card_id, uma: umaName(run.card_id), cut: false } : null };
};
// Comme le serveur : une ligne close est servie sans sa raison (has_reason) ; ici, une raison longue est coupée.
const trialsClosed = (offset, limit) => {
  const items = CLOSED.slice(offset, offset + limit).map((l) => {
    const { reason, ...line } = trialsLine(l);
    return { ...line, has_reason: Boolean(reason) };
  });
  const after = offset + items.length;
  return { items, total: CLOSED.length, offset, limit, next_offset: after < CLOSED.length ? after : null };
};
const trialsCut = (line) => (line.reason.length > 60
  ? { ...line, reason: line.reason.slice(0, 60), reason_cut: true } : line);
function trialsTeam(args = {}) {
  const slots = Object.values(SLOTS).map(trialsSlot);
  const byChara = {};
  slots.filter((s) => s.veteran).forEach((s) => (byChara[s.veteran.chara_id] ||= []).push(s));
  return {
    categories: Object.entries(TRIALS).map(([key, [label, surface, distance]], i) => ({ category: key, label, surface,
      distance, slots: slots.filter((s) => s.category === key),
      coverage: { veteran_characters: i, owned_characters: 2 * i } })),
    filled: slots.filter((s) => s.veteran).length, empty: slots.filter((s) => !s.veteran).length,
    duplicates: Object.entries(byChara).filter(([, g]) => g.length > 1).map(([id, g]) => ({ chara_id: Number(id),
      name: g[0].veteran.name.replace(/^\[.*\] /, ''),
      places: g.map((s) => ({ category: s.category, position: s.position, veteran_id: s.veteran.id })) })),
    chara_unknown: EMPTY ? [] : [103], trimmed: null,
    queue: { items: QUEUE.map((l) => trialsCut(trialsLine(l))), total: QUEUE.length, limit: 30 },
    closed: trialsClosed(args.closed_offset || 0, args.closed_limit ?? 10),
    rule: 'Texte du serveur.', scoring: 'Texte du serveur.', freshness: rosterFresh('veterans'),
  };
}
function trialsTool(name, args) {
  const check = (row) => {
    if (args.base_revision !== row.revision) {
      throw Object.assign(new Error('Révision périmée (base_revision) ; relire (trials_team) puis réessayer'),
        { status: 409 });
    }
    row.revision += 1;
    row.updated_at = new Date().toISOString();
  };
  if (name === 'trials_team') {
    if (args.line_id) return { line: trialsLine([...QUEUE, ...CLOSED].find((l) => l.id === args.line_id)) };
    if (args.category) return { slot: trialsSlot(SLOTS[`${args.category}:${args.position}`]) };
    return trialsTeam(args);
  }
  if (name === 'trials_slot_set') {
    const slot = SLOTS[`${args.category}:${args.position}`];
    check(slot);
    if ('veteran_id' in args) slot.vet = args.veteran_id;
    for (const k of ['style', 'note']) if (k in args) slot[k] = args[k];
    return { slot: trialsSlot(slot), duplicates: trialsTeam().duplicates };
  }
  if (name === 'trials_queue_add') {
    QUEUE.push(lineOf(Date.now(), args.title, args.category, args.slot, args.run_id, args.reason));
    return { item: trialsLine(QUEUE.at(-1)) };
  }
  if (name === 'trials_queue_update') {
    const line = [...QUEUE, ...CLOSED].find((l) => l.id === args.id);
    check(line);
    Object.assign(line, args.changes);
    if (args.changes.state) {
      QUEUE = QUEUE.filter((l) => l !== line);
      if (CLOSED.includes(line)) CLOSED.splice(CLOSED.indexOf(line), 1);
      line.closed_at = line.state === 'todo' ? null : line.updated_at;
      if (line.state === 'todo') QUEUE.push(line);
      else CLOSED.unshift(line);
    }
    return { item: trialsLine(line) };
  }
  QUEUE = args.lines.map((l) => QUEUE.find((x) => x.id === l.id));
  return { order: QUEUE.map(trialsLine) };
}
const PREPS = EMPTY ? [] : [{
  id: 1, title: 'CM inventé, Pace', state: 'in_progress', state_label: 'en cours',
  notes: 'Notes libres de la préparation.', revision: 3, created_at: ago(6), updated_at: ago(1),
  target: { cm_id: 3, cm: { id: 3, name: 'Coupe de démonstration', start_at: ago(-10), end_at: ago(-17),
    date_status: 'confirmed', date_source: 'master.mdb', found: true, track_name: 'Hippodrome inventé',
    distance: 2200, surface: 'turf', turn_label: 'right' },
  description: { racecourse: 'Hippodrome inventé', surface: 'turf', distance: 2200, distance_category: 'medium',
    direction: 'right', season: 'winter', weather: 'sunny', ground_condition: 'firm', start_at: null, end_at: null,
    date_status: null } },
  counts: { candidates: 3, runs: 2, veterans: 2 },
  candidates: [{ id: 40, preparation_id: 1, card_id: 900301,
    uma: { name: '[Lanterne] Perle des Dunes', title: '[Lanterne]' },
    owned: true, role: 'as', style: 'pace', position: 1, revision: 1, runs: RUNS },
  { id: 41, preparation_id: 1, card_id: 900201, uma: { name: umaName(900201), title: null }, owned: true,
    role: 'debuffer', style: 'late', position: 2, revision: 1, runs: [] },
  { id: 42, preparation_id: 1, card_id: 900101, uma: { name: umaName(900101), title: null }, owned: true,
    role: 'soutien', style: 'front', position: 3, revision: 1, runs: [] }],
  freshness: { reference: refFresh, veterans: rosterFresh('veterans') },
}, { id: 2, title: 'Brouillon de démonstration', state: 'draft', state_label: 'brouillon', notes: '', revision: 1,
  created_at: ago(3), updated_at: ago(3), target: { cm_id: null, cm: null, description: {} },
  counts: { candidates: 0, runs: 0, veterans: 0 }, candidates: [], freshness: {} },
{ id: 3, title: 'Équipe en doublon (démonstration)', state: 'in_progress', state_label: 'en cours',
  notes: '', revision: 1, created_at: ago(2), updated_at: ago(2),
  target: { cm_id: null, cm: null, description: { surface: 'turf', distance: 1600, distance_category: 'mile' } },
  counts: { candidates: 2, runs: 0, veterans: 0 }, candidates: [
    { id: 50, preparation_id: 3, card_id: 900101, uma: { name: umaName(900101), title: null }, owned: true,
      role: 'as', style: 'pace', position: 1, revision: 1, runs: [] },
    { id: 51, preparation_id: 3, card_id: 900101, uma: { name: umaName(900101), title: null }, owned: true,
      role: 'debuffer', style: 'end', position: 2, revision: 1, runs: [] }], freshness: {} }];
const prepSummary = (p) => ({ id: p.id, title: p.title, state: p.state, state_label: p.state_label,
  target: { cm_id: p.target.cm_id, cm_name: p.target.cm?.name || null, racecourse: p.target.description.racecourse,
    surface: p.target.description.surface, distance: p.target.description.distance,
    start_at: p.target.cm?.start_at, end_at: p.target.cm?.end_at, date_status: p.target.cm?.date_status },
  candidates: p.counts.candidates, runs: p.counts.runs, revision: p.revision, created_at: p.created_at,
  updated_at: p.updated_at });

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

// Tris factices, même contrat que le serveur (Kind.sorts) : clé, libellé, sens par défaut, groupe ; valeur lue sur
// l'objet. Valeurs absentes en dernier, égalités départagées par identifiant.
const S = (key, label, direction, get, group = null) => ({ key, label, direction, group, get });
const APT_KEYS = { turf: 'Gazon', dirt: 'Terre', short: 'Sprint', mile: 'Mile', middle: 'Medium', long: 'Long',
  front: 'Front', pace: 'Pace', late: 'Late', end: 'End' };
const GRADES = 'GFEDCBAS';
const byName = (o) => (o.name || '').replace(/^\[[^\]]*\]\s*/, '').toLowerCase();
const MOCK_SORTS = {
  veteran: [S('rank_score', 'Score', 'desc', (v) => v.rank_score), S('created_at', 'Date de la run', 'desc',
    (v) => v.created_at), S('name', 'Nom (personnage, puis tenue)', 'asc', byName),
  ...['speed', 'stamina', 'power', 'guts', 'wiz'].map((k) => S(k, k === 'wiz' ? 'Wit' : k[0].toUpperCase()
    + k.slice(1), 'desc', (v) => v.stats[k], 'Stat')),
  ...Object.entries(APT_KEYS).map(([k, l]) => S(`apt_${k}`, `Aptitude ${l}`, 'desc',
    (v) => GRADES.indexOf(v.aptitudes[k]), 'Aptitude'))],
  owned_uma: [S('name', 'Nom (personnage, puis tenue)', 'asc', byName), S('rarity', 'Étoiles', 'desc', (u) => u.rarity),
    S('talent_level', "Niveau d'éveil", 'desc', (u) => u.talent_level)],
  owned_support: [S('name', 'Nom (personnage, puis tenue)', 'asc', byName),
    S('limit_break', 'Limit breaks', 'desc', (c) => c.limit_break_count), S('level', 'Niveau', 'desc', (c) => c.level)],
  skill: [S('name', 'Nom', 'asc', (s) => s.name.toLowerCase()), S('rarity', 'Rareté', 'desc', (s) => s.rarity),
    S('cost', 'Coût en points de skill', 'asc', (s) => s.need_skill_point)],
  uma: [S('name', 'Nom (personnage, puis tenue)', 'asc', byName)],
  support_card: [S('name', 'Nom (personnage, puis tenue)', 'asc', byName),
    S('rarity', 'Rareté', 'desc', (c) => c.rarity)],
  note: [S('updated_at', 'Mise à jour', 'desc', (n) => n.updated_at), S('title', 'Titre', 'asc',
    (n) => (n.title || n.text).toLowerCase())],
  preparation: [S('updated_at', 'Modification', 'desc', (x) => x.updated_at),
    S('title', 'Titre', 'asc', (x) => x.title.toLowerCase())],
};

function sorted(kind, items, url) {
  const key = url.searchParams.get('sort');
  if (!key) return { items, sort: null };
  const spec = (MOCK_SORTS[kind] || []).find((x) => x.key === key);
  if (!spec) return { error: `Tri inconnu pour ${kind} : '${key}'` };
  const direction = url.searchParams.get('direction') || spec.direction;
  const sign = direction === 'desc' ? -1 : 1;
  const out = [...items].sort((a, b) => {
    const [x, y] = [spec.get(a), spec.get(b)];
    if (x == null || y == null) return (x == null) - (y == null) || a.id - b.id;
    return (x < y ? -1 : x > y ? 1 : 0) * sign || a.id - b.id;
  });
  return { items: out, sort: { key, direction, label: spec.label } };
}

function listKind(kind, url) {
  const result = listKindRaw(kind, url);
  if (!result) return result;
  const all = result.all || [];
  const s = sorted(kind, all, url);
  if (s.error) return { error: s.error };
  return { ...page(s.items, url, result.extra), sort: s.sort };
}

const ownedUma = (id) => { const o = OWNED_UMAS.find((u) => u.card_id === id);
  return o ? { rarity: o.rarity, talent_level: o.talent_level } : null; };
const ownedCard = (id) => { const o = OWNED_SUPPORTS.find((c) => c.support_card_id === id);
  return o ? { limit_break_count: o.limit_break_count, level: o.level, max_level: o.max_level } : null; };

function listKindRaw(kind, url) {
  const f = Object.fromEntries(url.searchParams);
  const like = (s) => !f.name || String(s).toLowerCase().includes(f.name.toLowerCase());
  const page = (all, _url, extra = {}) => ({ all, extra });
  switch (kind) {
    case 'skill': return page(EMPTY ? [] : SKILLS.filter((s) => like(s.name)
      && (!f.rarity || s.rarity === Number(f.rarity))), url, { freshness: refFresh });
    case 'uma': return page(EMPTY ? [] : UMAS.filter((s) => like(s.name))
      .map((u) => ({ ...u, owned: ownedUma(u.id) })), url, { freshness: refFresh });
    case 'support_card': return page(EMPTY ? [] : SUPPORTS.filter((s) => like(s.name)
      && (!f.rarity || s.rarity === Number(f.rarity))).map((c) => ({ ...c, owned: ownedCard(c.id) })), url,
    { freshness: refFresh });
    case 'race': case 'cm': case 'scenario': case 'factor':
      return page([], url, { freshness: refFresh });
    case 'owned_uma': return page(OWNED_UMAS.filter((u) => like(u.name)
      && (!f.min_rarity || u.rarity >= Number(f.min_rarity))
      && (!f.min_talent_level || u.talent_level >= Number(f.min_talent_level))), url,
    { freshness: rosterFresh('umas') });
    case 'owned_support': return page(OWNED_SUPPORTS.filter((c) => {
      const ref = SUPPORTS.find((x) => x.id === c.support_card_id) || {};
      return (!f.min_limit_break || c.limit_break_count >= Number(f.min_limit_break))
        && (!f.min_level || c.level >= Number(f.min_level)) && (!f.max_level || c.level <= Number(f.max_level))
        && (!f.at_max_level || (f.at_max_level === 'yes') === (c.level >= c.max_level))
        && (!f.support_card_id || c.support_card_id === Number(f.support_card_id))
        // Indices factices : chaque carte donne les quatre premiers skills (voir getKind support_card).
        && (!f.hint_skill_id || SKILLS.slice(0, 4).some((s) => s.id === Number(f.hint_skill_id)))
        && (!f.rarity || ref.rarity === Number(f.rarity))
        && (!f.type || String(ref.type_label).toLowerCase() === String(f.type).toLowerCase());
    }), url, { freshness: rosterFresh('supports') });
    case 'veteran': {
      const status = f.status || 'in_game';
      if (f.card_id) return page(VETERANS.filter((v) => v.card_id === Number(f.card_id)
        && (status === 'all' || v.status === status)), url, { freshness: rosterFresh('veterans') });
      const order = 'GFEDCBAS';
      const items = VETERANS.filter((v) => (status === 'all' || v.status === status) && like(v.name)
        && (!f.provenance || f.provenance === 'all' || v.provenance === f.provenance)
        && (!f.tag || v.annotation.tags.includes(f.tag))
        && (!f.distance || order.indexOf(v.aptitudes[f.distance]) >= order.indexOf(f.distance_min || 'A'))
        && (!f.ground || order.indexOf(v.aptitudes[f.ground]) >= order.indexOf(f.ground_min || 'A'))
        && (!f.style || order.indexOf(v.aptitudes[f.style]) >= order.indexOf(f.style_min || 'A')));
      return page(items, url, { freshness: rosterFresh('veterans') });
    }
    case 'note': return page(NOTES.filter((n) => !f.query || n.text.toLowerCase().includes(f.query.toLowerCase())),
      url);
    case PREP_KIND: return page(PREPS.filter((x) => !f.state || x.state === f.state).map(prepSummary), url);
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
        need_skill_point: s.need_skill_point })), freshness: refFresh,
      event_skills: { ...EVENT_META, source_field: 'event_skills', skills: SKILLS.slice(3, 5).map((s) => ({
        skill_id: s.id, name: s.name, rarity: s.rarity, need_skill_point: s.need_skill_point, compatible: true,
        conflicts: [] })) } };
    }
    case 'owned_uma': return OWNED_UMAS.find((x) => x.id === n);
    case 'owned_support': return OWNED_SUPPORTS.find((x) => x.id === n);
    case 'veteran': { const v = VETERANS.find((x) => x.id === n); return v && veteranDetail(v); }
    case 'note': return NOTES.find((x) => x.id === n);
    case 'doc_section': { const s = SECTIONS.find((x) => x.id === n); return s && { ...s, text: s.excerpt.repeat(4) }; }
    case PREP_KIND: {
      const node = String(id).match(/^(run|candidate|entry):(\d+)$/);
      if (node && node[1] === 'run') {
        const run = RUNS.find((r) => r.id === Number(node[2]));
        return run ? { node: 'run', item: runOut(run, false), opponents: OPPONENTS, freshness: PREPS[0].freshness }
          : null;
      }
      if (node && node[1] === 'entry') {
        const item = ENTRIES.find((e) => e.id === Number(node[2]));
        return item ? { node: 'entry', item, freshness: PREPS[0].freshness } : null;
      }
      const p = PREPS.find((x) => x.id === n);
      return p && prepOut(p);
    }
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
      captures: { count: VETERANS.filter((v) => v.provenance === 'capture').length, pending: 0,
        unmatched: VETERANS.filter((v) => v.provenance === 'capture').length, ambiguous: 0, last_check: null },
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
    case 'notes_for': {
      const keys = (args.objects || []).map((o) => `${o.type}:${o.key}`);
      const items = NOTES.filter((n) => n.links.some((l) => keys.includes(`${l.type}:${l.key}`)));
      return { items, total: items.length };
    }
    case 'doc_search': return { results: SECTIONS, documents: docDocuments(), note: 'Extraits bornés.' };
    case 'doc_sources': return { sources: DOC_SOURCES, documents: docDocuments(), note: '' };
    case 'watch_status': return {
      enabled: settingsState().watch.enabled.value,
      version: { region: 'global', app_version: '9.9.9', resource_version: 'demo-42',
        observed_at: ago(3), last_seen_at: ago(0) }, version_source: 'https://example.invalid/api/ver',
      schedule: {}, alerts: { items: EMPTY ? [] : [{ id: 7, kind: 'reference_changed', label: 'Référentiel modifié',
        created_at: ago(2), state: 'new', detail: { message: 'Référentiel modifié : vérifier les connaissances qui '
          + 'citent ces objets.', objects_count: { skill: 3, support_card: 1 } } }], total: EMPTY ? 0 : 1 },
      announcements_url: 'https://umamusume.com/news/', note: '' };
    case 'capture_list': {
      const items = VETERANS.filter((v) => v.provenance === 'capture').map((v) => ({
        id: v.id, card_id: v.card_id, name: v.name, provenance: 'capture', captured_at: v.capture.captured_at,
        state: v.capture.state, state_text: v.capture.state_text, checked_at: v.capture.checked_at,
        revision: v.capture.revision, rank_score: v.rank_score, stats: v.stats, aptitudes: v.aptitudes,
        skills: [], scenario_id: null, unknown: v.unknown, annotated: false, attached_runs: [], matches: [],
        candidates: [
          { veteran_id: 101, created_at: ago(1), rank_score: 14210, status: 'in_game', differing_fields: 2,
            differences: { rank_score: { capture: 14250, veteran: 14210, gap: -40 },
              stats: { speed: { capture: 1112, veteran: 1111, gap: -1 } } } },
          { veteran_id: 104, created_at: ago(20), rank_score: 11880, status: 'left', differing_fields: 9,
            differences: { rank_score: { capture: 14250, veteran: 11880, gap: -2370 } } }] }));
      return { items, total: items.length, offset: 0, limit: 50,
        counts: { count: items.length, pending: 0, unmatched: items.length, ambiguous: 0 } };
    }
    case 'capture_confirm':
    case 'capture_delete': {
      const i = VETERANS.findIndex((v) => v.id === args.id && v.provenance === 'capture');
      if (i < 0) throw Object.assign(new Error('Vétérane saisie par capture introuvable'), { status: 404 });
      VETERANS.splice(i, 1);
      return name === 'capture_delete' ? { deleted: args.id, detached_from_runs: [] }
        : { id: args.id, veteran_id: args.veteran_id, inherited: { annotation: false, attachments: [],
          owned_parent_of_runs: [] }, kept_existing: [], differences: {}, differing_fields: 0 };
    }
    case 'annotate_veteran': {
      const v = VETERANS.find((x) => x.id === args.id);
      if (!v) throw new Error('Vétéran introuvable dans ce compte');
      for (const k of ['tags', 'note']) if (k in args) v.annotation[k] = args[k];
      v.annotation.updated_at = new Date().toISOString();
      return { id: v.id, annotation: v.annotation, freshness: rosterFresh('veterans') };
    }
    case 'trials_team': case 'trials_slot_set': case 'trials_queue_add': case 'trials_queue_update':
    case 'trials_queue_reorder': return trialsTool(name, args);
    default: return prepTool(name, args);
  }
}

function prepTool(name, args) {
  const conflict = () => {
    throw Object.assign(new Error('Révision périmée : la préparation a changé, relisez-la.'), { status: 409 });
  };
  if (name === 'prep_update' && args.node === 'preparation') {
    const p = PREPS.find((x) => x.id === args.id);
    if (!p) throw new Error('Préparation introuvable');
    if (args.base_revision !== p.revision) conflict();
    Object.assign(p, args.changes, { revision: p.revision + 1, updated_at: new Date().toISOString() });
    p.state_label = { draft: 'brouillon', in_progress: 'en cours', done: 'terminée' }[p.state];
    return { node: 'preparation', item: p, preparation_id: p.id, preparation_updated_at: p.updated_at };
  }
  if (name === 'prep_attach_veteran') {
    const found = RUN.veterans.find((a) => a.veteran_id === args.veteran_id);
    if (found) {
      if (args.base_revision !== found.revision) conflict();
      Object.assign(found, { label: args.label, note: args.note ?? found.note, revision: found.revision + 1,
        label_text: { candidate: 'candidate', reserve: 'réserve', discarded: 'écarté' }[args.label] });
      return { item: found, preparation_id: 1 };
    }
    const item = attach(RUN.id, args.veteran_id, args.label || 'candidate');
    RUN.veterans.push(item);
    return { item, preparation_id: 1 };
  }
  if (name === 'prep_detach_veteran') {
    RUN.veterans = RUN.veterans.filter((a) => a.veteran_id !== args.veteran_id);
    return { removed: { run_id: args.run_id, veteran_id: args.veteran_id }, preparation_id: 1 };
  }
  if (name === 'entry_list') {
    const items = prepEntries(args.preparation_id);
    return { items, total: items.length, offset: 0, limit: 40, next_offset: null, trimmed: null };
  }
  if (name === 'run_compare') {
    const items = RUN.veterans.map((a) => {
      const v = vetSummary(a.veteran_id);
      const stats = Object.fromEntries(['speed', 'stamina', 'power', 'guts', 'wiz'].map((k) => {
        const target = RUN.stat_targets[k] ?? null;
        return [k, { value: v.stats[k], target, gap: target === null ? null : v.stats[k] - target }];
      }));
      const medium = 'GFEDCBAS'.indexOf(v.aptitudes.medium) >= 'GFEDCBAS'.indexOf('A');
      const rule = [
        { index: 0, type: 'aptitude_min', label: 'Medium A', result: medium ? 'met' : 'not_met', expected: 'A',
          observed: v.aptitudes.medium },
        { index: 1, type: 'stat_min', label: '', result: v.stats.speed >= 1100 ? 'met' : 'not_met' },
        { index: 2, type: 'skills_all', label: 'le virage', result: a.veteran_id === 102 ? 'met' : 'not_met' },
        { index: 3, type: 'skills_count', label: '', result: 'unknown' }];
      const satisfied = rule.some((r) => r.result === 'not_met') ? false : rule.every((r) => r.result === 'met')
        ? true : null;
      return { veteran_id: a.veteran_id, label: a.label, label_text: a.label_text, note: a.note,
        revision: a.revision, attached_at: a.created_at, found: true, veteran: v, stats, rule, rule_satisfied: satisfied,
        skills: { present: [sk(80002)], absent: a.veteran_id === 102 ? [sk(80003)] : [sk(80003), sk(80004)] } };
    });
    return { run: { id: RUN.id, kind: RUN.kind, label: RUN.label, card_id: RUN.card_id, uma: RUN.uma,
      candidate_id: 40, preparation_id: 1 }, stat_targets: RUN.stat_targets, opponents: OPPONENTS,
    keep_rule: RUN.keep_rule,
    expected_skills: [{ ...sk(80002), from: ['purchases', 'keep_rule'] }, { ...sk(80003), from: ['purchases'] },
      { ...sk(80001), from: ['purchases'] }, { ...sk(80004), from: ['purchases'] }],
    veterans: { items, total: items.length, offset: 0, limit: 25 },
    freshness: { reference: refFresh, veterans: rosterFresh('veterans') } };
  }
  const e = new Error(`Outil inconnu : ${name}`);
  e.status = 404;
  throw e;
}

let uploadToken = { exists: false, created_at: null, last_used_at: null };
const SUMMARY = {
  families: ['umas', 'supports', 'veterans'], changes: 4,
  umas: { new: [900301], changed: [{ card_id: 900101, before: { rarity: 3, talent_level: 2 },
    after: { rarity: 4, talent_level: 2 } }], removed: [], updated_quietly: 0, total: 3,
    names: { 900301: umaName(900301), 900101: umaName(900101) } },
  supports: { new: [], changed: [{ support_card_id: 70002, before: { limit_break_count: 1, level: 35 },
    after: { limit_break_count: 2, level: 40 } }], removed: [], updated_quietly: 1, total: 3,
    names: { 70002: supportName(70002) } },
  veterans: { new: [105], changed: [], left: [], restored: [], total: 5, names: { 105: umaName(900101) } },
  captures: { total: 2, replaced: [{ id: -2, card_id: 900101, captured_at: '2026-12-16', veteran_id: 105,
    inherited: { annotation: true, attachments: [77], owned_parent_of_runs: [] }, kept_existing: [] }],
  unmatched: [{ id: -1, card_id: 900101, captured_at: '2026-12-18' }], ambiguous: [],
  message: '1 vétérane saisie par capture remplacée, 1 non retrouvée' },
};

// --- Réglages de l'instance (Administration > Réglages) : aucun secret n'est jamais renvoyé ---
const FIELD_SPEC = {
  watch_enabled: { label: 'Veille de la version du jeu', def: false, env: 'PADDOCK_WATCH_ENABLED' },
  watch_interval_hours: { label: 'Intervalle de la veille (heures)', def: 24, min: 1, max: 720,
    env: 'PADDOCK_WATCH_INTERVAL_HOURS' },
  notify_url: { label: 'Adresse de notification', def: '', env: 'PADDOCK_NOTIFY_URL' },
  umamoe_search_enabled: { label: 'Recherche de parents sur uma.moe', def: true },
  umamoe_max_per_day: { label: "Plafond d'appels uma.moe par 24 h", def: 30, min: 1, max: 100 },
  event_skills_enabled: { label: 'Relevé hebdomadaire des skills d\'événements (GameTora)', def: false },
  umamoe_max_per_minute: { label: "Plafond d'appels uma.moe par minute", def: 2, min: 1, max: 5 },
};
const mockSettings = { values: {}, secrets: {}, envLocked: false, calls: 0, lastError: null, lastSuccess: null,
  watchChecked: null, eventsRead: null };
function field(key) {
  const spec = FIELD_SPEC[key];
  if (mockSettings.envLocked && key === 'watch_enabled') {
    return { value: true, source: 'env', locked: true, updated_at: null, label: spec.label, env: spec.env };
  }
  const has = key in mockSettings.values;
  return { value: has ? mockSettings.values[key] : spec.def, source: has ? 'admin' : 'default', locked: false,
    updated_at: has ? ago(0) : null, label: spec.label, env: null,
    ...(spec.min !== undefined ? { min: spec.min, max: spec.max } : {}) };
}
function secret(name, label, env) {
  if (mockSettings.envLocked && name === 'umamoe_api_key') {
    return { defined: true, source: 'env', locked: true, set_at: null, env, label };
  }
  const at = mockSettings.secrets[name];
  return { defined: Boolean(at), source: at ? 'admin' : null, locked: false, set_at: at || null, env: null, label };
}
function settingsState() {
  const day = field('umamoe_max_per_day').value;
  return {
    sections: ['watch', 'notify', 'umamoe', 'event_skills'],
    event_skills: { enabled: field('event_skills_enabled'), interval_days: 7, manual_spacing_hours: 24,
      source: 'https://example.invalid/manifest.json',
      status: { read_at: mockSettings.eventsRead, checked_at: mockSettings.eventsRead, kept: 3, discarded: 2,
        last_attempt_at: mockSettings.eventsRead, next_due_at: null, last_error: null, retry_after_until: null } },
    watch: { enabled: field('watch_enabled'), interval_hours: field('watch_interval_hours'),
      status: { last_attempt_at: mockSettings.watchChecked, last_success_at: mockSettings.watchChecked,
        next_due_at: null, last_error: null, retry_after_until: null,
        version: { app_version: '9.9.9', resource_version: 'demo-42', observed_at: ago(3), last_seen_at: ago(0) } },
      source: 'https://example.invalid/api/ver', manual_spacing_minutes: 10 },
    notify: { url: field('notify_url'), token: secret('notify_token', 'Jeton de notification') },
    umamoe: { api_key: secret('umamoe_api_key', "Clé d'API uma.moe", 'PADDOCK_UMAMOE_API_KEY_FILE'),
      search_enabled: field('umamoe_search_enabled'), max_per_day: field('umamoe_max_per_day'),
      max_per_minute: field('umamoe_max_per_minute'), max_per_hour: 30,
      usage: { last_24h: mockSettings.calls, last_7d: mockSettings.calls + 4, version_7d: 7, max_per_day: day,
        max_per_minute: field('umamoe_max_per_minute').value, remaining_today: Math.max(0, day - mockSettings.calls) },
      status: { last_attempt_at: mockSettings.lastSuccess, last_success_at: mockSettings.lastSuccess,
        last_error: mockSettings.lastError, retry_after_until: null } },
  };
}
async function settingsRoute(req, res, p) {
  const body = async () => {
    try { return JSON.parse((await readBody(req)).toString() || '{}'); } catch { return {}; }
  };
  if (p === '/api/admin/settings' && req.method === 'GET') return sendJson(res, 200, settingsState());
  if (p === '/api/admin/settings' && req.method === 'PATCH') {
    const changes = await body();
    for (const [key, value] of Object.entries(changes)) {
      const spec = FIELD_SPEC[key];
      if (!spec) return fail(res, 400, `Réglage inconnu : ${key}`);
      if (spec.min !== undefined && !(value >= spec.min && value <= spec.max)) {
        return fail(res, 400, `${spec.label} : entre ${spec.min} et ${spec.max}`);
      }
      if (value === '') delete mockSettings.values[key]; else mockSettings.values[key] = value;
    }
    return sendJson(res, 200, settingsState());
  }
  const sec = p.match(/^\/api\/admin\/settings\/secrets\/(umamoe_api_key|notify_token)$/);
  if (sec && req.method === 'PUT') {
    const { value } = await body();
    if (!value || /\s/.test(value)) return fail(res, 400, 'Valeur mal formée : caractères ASCII visibles, sans espace');
    mockSettings.secrets[sec[1]] = new Date().toISOString().replace(/\.\d+Z$/, 'Z');
    return sendJson(res, 200, settingsState());
  }
  if (sec && req.method === 'DELETE') {
    delete mockSettings.secrets[sec[1]];
    return sendJson(res, 200, settingsState());
  }
  if (p === '/api/admin/settings/watch/check') {
    const now = new Date().toISOString().replace(/\.\d+Z$/, 'Z');
    if (mockSettings.watchChecked) {
      return sendJson(res, 200, { check: { status: 'deferred', message: 'Relevé fait il y a moins de 10 minutes : '
        + 'réessayer plus tard', alert_id: null }, ...settingsState() });
    }
    mockSettings.watchChecked = now;
    return sendJson(res, 200, { check: { status: 'ok', alert_id: null, message: null }, ...settingsState() });
  }
  if (p === '/api/admin/settings/event-skills/check') {
    const done = Boolean(mockSettings.eventsRead);
    mockSettings.eventsRead ||= new Date().toISOString().replace(/\.\d+Z$/, 'Z');
    return sendJson(res, 200, { check: { status: done ? 'deferred' : 'ok', kept: 3, discarded: 2,
      message: done ? 'Un relevé par 24 h au plus : réessayer plus tard' : null }, ...settingsState() });
  }
  if (p === '/api/admin/settings/notify/test') {
    return sendJson(res, 200, { test: { outcome: 'ok', message: 'Notification d\'essai acceptée par le service '
      + '(statut 200).', status: 200 } });
  }
  if (p === '/api/admin/settings/umamoe/test') {
    mockSettings.calls += 1;
    mockSettings.lastError = 'http_401';
    return sendJson(res, 200, { test: { outcome: 'refused', message: 'uma.moe a refusé la clé (401) : la vérifier '
      + 'dans Administration > Réglages (ou dans la configuration du serveur si elle y est fixée)', status: 401 },
    ...settingsState() });
  }
  return null;
}

// --- Mise à jour depuis l'administration (service paddock-updater simulé) ---
let updaterInstalled = !EMPTY;
let updater = {
  state: 'idle', current: 'a1b2c3d', available: 'e4f5a6b', branch: 'main', checked_at: ago(0),
  started_at: null, finished_at: null, message: null, check_message: '2 modification(s) disponible(s).',
  commits: [
    { hash: 'e4f5a6b', date: ago(1), subject: 'Préparations : niveaux de skills dans la comparaison' },
    { hash: 'c7d8e9f', date: ago(2), subject: 'Import : documents de référence' },
  ],
  log: '',
};
let systemVersion = 'a1b2c3d';
let pendingUntil = 0;
let pendingAction = null;

function systemState() {
  if (!updaterInstalled) {
    return { version: systemVersion, updater: { installed: false, help: "Le service de mise à jour n'est pas "
      + "installé sur le serveur : marche à suivre dans docs/fr/installation.md, section « Mises à jour »." } };
  }
  if (pendingAction && Date.now() >= pendingUntil) {
    const fail = process.env.MOCK_UPDATE_FAIL === '1';
    if (pendingAction === 'update' && !fail) {
      systemVersion = updater.available;
      updater = { ...updater, state: 'success', current: updater.available, commits: [], finished_at: ago(0),
        message: `Mise à jour terminée (version ${updater.available}).`, check_message: 'Paddock est à jour.',
        log: '[10:00:01] Récupération du code (branche main)\n[10:00:40] Construction de l\'image\n'
          + '[10:01:30] Sauvegarde avant mise à jour\n[10:01:35] Redémarrage\nPaddock est opérationnel.' };
    } else if (pendingAction === 'update') {
      updater = { ...updater, state: 'rolledback', finished_at: ago(0), message: 'La nouvelle version ne '
        + 'répondait pas : retour automatique à la version précédente (a1b2c3d), de nouveau en service. '
        + 'Voir le journal.',
        log: 'Paddock ne répond pas après 180 s.\nRetour automatique à la version précédente' };
    } else {
      updater = { ...updater, state: updater.state === 'checking' ? 'idle' : updater.state, checked_at: ago(0) };
    }
    pendingAction = null;
  }
  const pending = Boolean(pendingAction) && Date.now() < pendingUntil - 4000;
  const state = pendingAction && !pending ? (pendingAction === 'update' ? 'updating' : 'checking') : updater.state;
  return { version: systemVersion, updater: { installed: true, ...updater, state, pending,
    check_failed: false } };
}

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
  if (p === '/api/admin/docs') return sendJson(res, 200, docsState());
  if (p === '/api/admin/docs/sources' && req.method === 'POST') {
    const data = JSON.parse((await readBody(req)).toString() || '{}');
    if (!/^https:\/\/docs\.google\.com\/document\/(u\/\d+\/)?d\/[A-Za-z0-9_-]{4,}/.test(data.url || '')) {
      return fail(res, 400, 'Hôte non autorisé ou lien Google Docs attendu');
    }
    if (DOC_SOURCES.some((s) => s.title === data.title)) return fail(res, 409, `Une source porte déjà ce titre`);
    const source = { id: nextSourceId++, title: data.title, url: data.url, interval_days: Math.max(1,
      data.interval_days || 7), enabled: true, last_checked_at: null, last_changed_at: null, content_size: null,
    last_status: null, last_status_label: 'jamais vérifiée', last_error: null, next_due_at: ago(0),
    retry_after_until: null, doc_version: null, changelog_date: null, days_since_check: null,
    days_since_change: null, created_at: ago(0), updated_at: ago(0) };
    DOC_SOURCES.push(source);
    return sendJson(res, 201, { source, check: checkSource(source) });
  }
  if (p === '/api/admin/docs/upload' && req.method === 'POST') {
    const body = (await readBody(req)).toString('utf8');
    const field = (name) => (body.match(new RegExp(`name="${name}"\\r\\n\\r\\n([^\\r]*)`)) || [])[1] || '';
    const title = field('title');
    const version = field('version');
    const summary = { sections: 5, added: 5, unchanged: 0, modified: 0, removed: 0, flagged_facts: 0 };
    UPLOADED_DOCS.push({ title, version, imported_at: new Date().toISOString(), sections: 5, last_checked_at: null,
      last_status: null, changelog_date: null, source_id: null, loaded_by: 'envoi manuel ou ligne de commande' });
    return sendJson(res, 200, { title, version, summary, alert_id: null });
  }
  let d = p.match(/^\/api\/admin\/docs\/sources\/(\d+)(\/check)?$/);
  if (d) {
    const source = DOC_SOURCES.find((s) => s.id === Number(d[1]));
    if (!source) return fail(res, 404, 'Source introuvable');
    if (d[2] && req.method === 'POST') return sendJson(res, 200, { check: checkSource(source), source });
    if (req.method === 'PATCH') {
      const data = JSON.parse((await readBody(req)).toString() || '{}');
      if ('enabled' in data) source.enabled = Boolean(data.enabled);
      if (data.interval_days) source.interval_days = Math.max(1, data.interval_days);
      return sendJson(res, 200, source);
    }
    if (req.method === 'DELETE') {
      DOC_SOURCES.splice(DOC_SOURCES.indexOf(source), 1);
      return sendJson(res, 200, { deleted: true });
    }
  }
  if (p === '/__mock/updater') {
    updaterInstalled = !updaterInstalled;
    return sendJson(res, 200, { updaterInstalled });
  }
  if (p === '/__mock/settings-env') {
    mockSettings.envLocked = !mockSettings.envLocked;
    return sendJson(res, 200, { envLocked: mockSettings.envLocked });
  }
  if (p.startsWith('/api/admin/settings') && (await settingsRoute(req, res, p)) !== null) return undefined;
  if (p === '/api/admin/system') return sendJson(res, 200, systemState());
  const action = p.match(/^\/api\/admin\/system\/(check|update)$/);
  if (action && req.method === 'POST') {
    const current = systemState();
    if (!current.updater.installed) return fail(res, 503, current.updater.help);
    if (pendingAction) return fail(res, 409, 'Une opération est déjà en cours');
    pendingAction = action[1];
    pendingUntil = Date.now() + (pendingAction === 'update' ? 9000 : 5000);
    return sendJson(res, 202, { requested: pendingAction });
  }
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
      return sendJson(res, 400, { detail: 'casse.json : nom de fichier refusé' });
    }
    // Comme le serveur (docs/fr/roster.md) : master.mdb traité par la chaîne du référentiel, bloc reference.
    const master = body.includes('filename="master.mdb"');
    const reference = !master ? null : p.endsWith('preview') ? { status: 'will_import' }
      : { status: 'imported', import: { import_id: 4, imported_at: new Date().toISOString(), sha256: 'f'.repeat(64),
        duration_ms: 300, changed: false }, warnings: [], comparison: { changed: false, objects: {},
        objects_count: {}, objects_truncated: false }, alert_id: null, flagged_notes: 0, notified: 0 };
    const out = { ...SUMMARY, warnings: [], not_handled: [], reference };
    if (p.endsWith('upload')) Object.assign(out, { import_id: 5, imported_at: new Date().toISOString(),
      origin: 'manual' });
    return sendJson(res, 200, out);
  }
  if (bridgeDown) return fail(res, 404, 'Not Found');
  if (p === '/api/registry') {
    return sendJson(res, 200, { tools: [], kinds: Object.entries(MOCK_SORTS).map(([name, sorts]) => ({ name,
      sorts: sorts.map(({ key, label, direction, group }) => ({ key, label, direction, group })) })) });
  }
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
    const found = Object.fromEntries(kinds.map((k) => [k, items.filter((i) => i.kind === k).length]));
    return sendJson(res, 200, { items, searched: kinds, found, truncated: false });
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
    if (out?.error) return fail(res, 400, out.error);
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
