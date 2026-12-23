// Fiche de run : mise en forme, sans calcul ni jugement, de ce que sert get run:<id> (docs/fr/preparations.md) pour
// les vues « Lancer la run » et « Acheter les skills », et pour l'accueil. Testé par tests/runModel.test.mjs.
import { readStore, writeStore } from '../storage.js';

function affinityText(a) {
  if (!a?.available) return null;
  return a.exact ? String(a.value) : `${a.min} à ${a.max}`;
}

// Prêteurs, un par ligne : le principal puis les remplaçants, dans l'ordre saisi. Nom et score saisis, à défaut ceux
// du relevé gardé (fromReading, readAt) ; readScore : score du relevé quand il diffère du score saisi.
export function lendersOf(run) {
  const lent = run?.parents?.borrowed;
  if (!lent) return [];
  const row = (item, main) => {
    const read = item.lender || {};
    const score = item.score ?? read.parent_rank ?? null;
    return {
      id: item.lender_id || null, name: item.lender_name || read.name || null, cardId: item.card_id ?? null,
      uma: item.uma?.name || null, score,
      affinity: main ? affinityText(run.parents.affinity)
        : item.affinity === undefined || item.affinity === null ? null : String(item.affinity),
      note: item.note || '', main, chosen: Boolean(item.lender_id) && item.lender_id === lent.chosen_lender_id,
      fromReading: Boolean((!item.score && read.parent_rank) || (!item.lender_name && read.name)),
      readScore: item.score && read.parent_rank && read.parent_rank !== item.score ? read.parent_rank : null,
      readAt: read.date || null,
    };
  };
  return [row(lent, true), ...(lent.alternates || []).map((item) => row(item, false))];
}

// Faits tirés de la condition d'un skill (flags servis) ; rien si le serveur ne les donne pas.
export function conditionMarks(skill) {
  const marks = [];
  if (skill?.flags?.depends_on_position?.length) marks.push('dépend de la position');
  if (skill?.flags?.depends_on_other_runner?.length) marks.push('dépend d\'une autre coureuse');
  return marks;
}

// Condition brute, une ligne par bloc.
export function conditionText(skill) {
  return (skill?.conditions || []).map((b) => (b.precondition ? `${b.precondition} puis ${b.condition}` : b.condition));
}

// Achats dans l'ordre des rangs. why : raison de la catégorie et notes des skills, à replier.
export function buyList(run) {
  const kept = new Set((run?.keep_rule || []).flatMap((c) => c.skill_ids || []));
  return [...(run?.purchases || [])].sort((a, b) => a.rank - b.rank).map((cat) => {
    const skills = (cat.skills || []).map((s) => ({ ...s, id: s.skill_id, name: s.name || `skill ${s.skill_id}`,
      cost: s.need_skill_point ?? null, inRule: kept.has(s.skill_id) }));
    return { title: cat.label || cat.category || 'Achats', skills,
      why: [cat.reason, ...skills.map((s) => s.note && `${s.name} : ${s.note}`)].filter(Boolean) };
  });
}

// Skills cochés d'une run, par identifiant de skill : l'ordre des achats peut changer sans déplacer les coches.
// Gardés sur l'appareil, par compte (storage.js) ; jamais envoyés.
const boughtKey = (runId) => `bought.${runId}`;

export function readBought(runId) {
  const raw = readStore(boughtKey(runId), {});
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {};
  return Object.fromEntries(Object.entries(raw).filter(([, on]) => on === true));
}

export function writeBought(runId, marks) {
  const kept = Object.fromEntries(Object.entries(marks).filter(([, on]) => on));
  writeStore(boughtKey(runId), Object.keys(kept).length ? kept : null);
}

// Titres d'une liste de runs : le nom saisi, complété par le numéro de la run quand deux runs portent le même.
export function runTitles(runs) {
  const names = runs.map((r) => String(r.label || '').trim());
  return runs.map((r, i) => {
    if (!names[i]) return `Run ${r.id}`;
    return names.filter((n) => n === names[i]).length > 1 ? `${names[i]} (n° ${r.id})` : names[i];
  });
}

// « [Tenue] Nom » -> tenue et nom du personnage.
export function splitCardName(full) {
  const parts = String(full || '').match(/^\s*(\[[^\]]*\])\s*(.+)$/);
  return parts ? { title: parts[1], name: parts[2] } : { title: null, name: String(full || '') };
}
