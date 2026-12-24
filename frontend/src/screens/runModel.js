// Fiche de run : mise en forme, sans calcul ni jugement, de ce que sert get run:<id> (docs/fr/preparations.md) pour
// les vues « Lancer la run » et « Acheter les skills », et pour l'accueil. Testé par tests/runModel.test.mjs.
import { readStore, writeStore } from '../storage.js';

function affinityText(a) {
  if (!a?.available) return null;
  return a.exact ? String(a.value) : `${a.min} à ${a.max}`;
}

// Prêteurs, un par ligne : le principal puis les remplaçants, dans l'ordre saisi. Nom et score saisis, à défaut ceux
// du relevé gardé (fromReading, readAt) ; readScore : score du relevé quand il diffère du score saisi.
// Affinité calculée par le serveur : posée sur le prêteur qu'elle concerne (affinity.lender), jamais sur un autre.
export function lendersOf(run) {
  const lent = run?.parents?.borrowed;
  if (!lent) return [];
  const about = run.parents.affinity?.lender;
  const row = (item, main) => {
    const concerned = about ? (about.role === 'alternate' ? !main && item.lender_id === about.lender_id : main) : main;
    const computed = concerned ? affinityText(run.parents.affinity) : null;
    const read = item.lender || {};
    const score = item.score ?? read.parent_rank ?? null;
    return {
      id: item.lender_id || null, name: item.lender_name || read.name || null, cardId: item.card_id ?? null,
      uma: item.uma?.name || null, score,
      affinity: computed ?? (item.affinity === undefined || item.affinity === null ? null : String(item.affinity)),
      note: item.note || '', main, chosen: Boolean(item.lender_id) && item.lender_id === lent.chosen_lender_id,
      fromReading: Boolean((!item.score && read.parent_rank) || (!item.lender_name && read.name)),
      readScore: item.score && read.parent_rank && read.parent_rank !== item.score ? read.parent_rank : null,
      readAt: read.date || null,
    };
  };
  return [row(lent, true), ...(lent.alternates || []).map((item) => row(item, false))];
}

// Ce dont dépend la condition d'un skill, d'après les drapeaux servis (flags ou condition_profile) : [clé, libellé].
// « dans un des cas » : une branche « @ » ou un bloc de la condition s'en passe.
const DEPENDENCIES = [['depends_on_position', 'position_in_all_cases', 'dépend de la position'],
  ['depends_on_other_runner', 'other_runner_in_all_cases', 'dépend d\'une autre coureuse']];

export function dependencies(flags) {
  return DEPENDENCIES.filter(([key]) => flags?.[key]?.length)
    .map(([key, always, label]) => [key, flags[always] === false ? `${label} dans un des cas` : label]);
}

export function conditionMarks(skill) {
  return dependencies(skill?.flags).map(([, label]) => label);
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

// Accueil : préparations en cours, à défaut le dernier brouillon ; hidden : non terminées, non montrées.
export function homePreps(inProgress, drafts) {
  const shown = inProgress.items?.length ? inProgress.items : (drafts.items || []).slice(0, 1);
  return { shown, hidden: (inProgress.total || 0) + (drafts.total || 0) - shown.length };
}

// Résultats de Promise.allSettled rangés avec leur préparation : { prep, tree } ou { prep, error }.
export function settledPreps(preps, results) {
  return preps.map((prep, i) => (results[i].status === 'fulfilled' ? { prep, tree: results[i].value }
    : { prep, error: results[i].reason }));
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
