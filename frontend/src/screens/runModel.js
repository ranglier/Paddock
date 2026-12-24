// Fiche de run : mise en forme, sans calcul ni jugement, de ce que sert get run:<id> (docs/fr/preparations.md) pour
// les vues « Lancer la run » et « Acheter les skills », et pour l'accueil. Testé par tests/runModel.test.mjs.
import { formatDay } from '../api.js';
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

// Provenance des skills d'événements, à montrer partout où ils le sont.
export const eventSource = (meta) => `Source : GameTora (guide), relevé du ${formatDay(meta.read_at)}. `
  + 'Une chaîne d\'événements peut ne pas aller au bout ; le skill reste à acheter.';

// Cartes du deck dont un événement peut donner ce skill en indice (bloc event_hints) ; null sinon.
export function eventHint(run, skillId) {
  const cards = run?.event_hints?.skills?.find((s) => s.skill_id === skillId)?.cards;
  if (!cards?.length) return null;
  const names = new Map((run.deck || []).map((c) => [c.support_card_id, c.name]));
  return { label: 'indice possible par événement', note: eventSource(run.event_hints),
    cards: cards.map((id) => ({ id, name: names.get(id) || `carte ${id}` })) };
}

// Ce que la vue des achats ne peut pas montrer : relevé jamais fait, ou liste raccourcie par le serveur.
export function eventNote(run) {
  const hints = run?.event_hints;
  if (hints?.state === 'not_fetched') return 'Événements de carte non renseignés.';
  if (!hints?.trimmed) return null;
  const shown = hints.skills.length;
  return `Indices possibles par événement montrés pour ${shown} skill${shown > 1 ? 's' : ''} sur `
    + `${hints.skills_total} ; les autres sont sur leur fiche.`;
}

// Chaîne de l'unique (bloc unique_chain) : line, une ligne de faits ; au toucher, conditions brutes, skills comptés
// (marks : repères) et notes. null si l'unique ne demande aucun déclenchement de skill.
const plural = (n, one, many) => `${n} ${n > 1 ? many : one}`;

// « 3 récupérations demandées », « selon le cas : 3 ou 1 », « dans un des cas ».
function demanded(chain) {
  const heal = chain.counter === 'activate_count_heal';
  const partial = chain.in_all_cases === false;
  if (chain.needs_by_case) {
    return `${heal ? 'récupérations demandées' : 'déclenchements de skills demandés'} selon le cas : `
      + `${chain.needs_by_case.join(' ou ')}${partial ? ', pas dans tous les cas' : ''} ; `;
  }
  if (chain.needs === null) return `nombre de ${heal ? 'récupérations' : 'déclenchements de skills'} demandé non lu, `;
  return `${heal ? plural(chain.needs, 'récupération demandée', 'récupérations demandées')
    : plural(chain.needs, 'déclenchement de skill demandé', 'déclenchements de skills demandés')}`
    + `${partial ? ' dans un des cas' : ''}, `;
}

// Comptes servis (counts, sur la liste entière) : jamais déduits de counted_skills, qui peut être tronquée.
function countedFacts(counts = {}) {
  const some = counts.position_some_cases;
  return [
    counts.position && `${plural(counts.position, 'dépend', 'dépendent')} de la position`,
    some && (counts.position ? `${plural(some, 'en dépend', 'en dépendent')} dans un des cas`
      : `${plural(some, 'dépend', 'dépendent')} de la position dans un des cas`),
    counts.position_unknown && `${counts.position_unknown} à la condition inconnue`,
    counts.unverified && `${counts.unverified} au compte non établi`].filter(Boolean).join(', ');
}

export function uniqueChain(chain) {
  if (!chain) return null;
  const skills = (chain.counted_skills || []).map((s) => ({ id: s.skill_id, name: s.name, marks: [
    s.position_dependent && (s.position_in_all_cases === false ? 'dépend de la position dans un des cas'
      : 'dépend de la position'),
    s.position_dependent === null && 'condition inconnue', s.unverified && 'compte non établi',
    s.choice && 'liste au choix'].filter(Boolean) }));
  const facts = countedFacts(chain.counts);
  let line = `Unique : ${demanded(chain)}`;
  if (chain.planned === null) line += 'nombre prévu non établi';
  else if (chain.planned_max > chain.planned) {
    line += `${plural(chain.planned, 'prévue', 'prévues')} d'office, jusqu'à ${chain.planned_max} selon une liste au `
      + `choix${facts && ` ; sur ces ${chain.planned_max}, ${facts}`}`;
  } else line += `${plural(chain.planned, 'prévue', 'prévues')}${facts && `, dont ${facts}`}`;
  if (chain.other_counters?.length) line += ' ; d\'autres déclenchements sont demandés';
  if (chain.unparsed?.length && (chain.needs !== null || chain.needs_by_case)) line += ' ; condition non lue en entier';
  const chance = chain.wit_only_chance;
  const others = (chain.other_counters || []).map((c) => `${c.counter} (${c.needs_by_case
    ? `${c.needs_by_case.join(' ou ')} selon le cas` : c.needs ?? 'nombre non lu'})`);
  const notes = [
    typeof chance === 'number' && `${plural(chain.needs, 'skill donné part', 'skills donnés partent tous')} dans `
      + `${Math.round(chance * 100)} % des cas, au seul test de Wit (cible ${chain.wit_used}) : estimation, la `
      + 'position n\'est pas prise en compte.',
    others.length > 0 && `Aussi demandé : ${others.join(', ')}.`,
    chain.unparsed?.length && `Non lu : ${chain.unparsed.join(', ')}.`,
    chain.unverified && `Non établi : ${chain.unverified}.`].filter(Boolean);
  return { line, conditions: chain.conditions || [], skills, notes,
    more: Math.max(0, (chain.planned_max || 0) - skills.length) };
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
