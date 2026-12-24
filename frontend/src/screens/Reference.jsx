// Référentiel du jeu (master.mdb) : listes par famille (filtres, tris, recherche par nom) et fiches des skills,
// umas et cartes support.
import { bridge, formatDay } from '../api.js';
import {
  APTITUDE_LABELS, Back, Empty, Fresh, Grade, Loaded, PageHead, Pager, Segments, Stars, TableWrap,
  freshnessAt, useLoad,
} from '../ui.jsx';
import { FilterBar, SORT_DEFAULTS, useFilters, useSortedList } from '../filters.jsx';
import { CardTypeBadge, EffectBadge, RarityBadge, SkillRarityBadge } from '../badges.jsx';
import { SupportArt, UmaArt } from '../art.jsx';
import { dependencies, eventSource } from './runModel.js';

const DURATION = { permanent: 'permanente', instant: 'instantanée', unknown: 'inconnue' };
const FLAG_LABELS = {
  random_point: 'point aléatoire', track_or_course: 'dépend de la piste', race_environment: 'dépend des conditions',
};

function RefEmptyHint() {
  return (
    <div className="notice warn">
      <p>Référentiel du jeu pas encore importé : un administrateur dépose master.mdb depuis
        {' '}<a href="#/import">Import</a>.</p>
    </div>
  );
}

// Onglets du référentiel : chaque famille se consulte d'emblée (liste paginée du serveur, filtres et tris du
// serveur), la recherche par nom reste dans la barre. Courses, CM, scénarios et facteurs n'ont pas de fiche.
const SKILL_RARITIES = [['1', 'Normal'], ['2', 'Doré'], ['3', 'Unique (3)'], ['4', 'Unique (4)'],
  ['5', 'Unique (5)'], ['6', 'Rareté 6 (sens non établi)']];
const PAGE = 50;
const STYLE_OPTIONS = ['front', 'pace', 'late', 'end'].map((k) => [k, APTITUDE_LABELS[k]]);
const DISTANCE_OPTIONS = ['sprint', 'mile', 'medium', 'long'].map((k) => [k, APTITUDE_LABELS[k]]);
const SURFACE_OPTIONS = [['turf', APTITUDE_LABELS.turf], ['dirt', APTITUDE_LABELS.dirt]];
const CARD_TYPES = [['speed', 'Speed'], ['stamina', 'Stamina'], ['power', 'Power'], ['guts', 'Guts'],
  ['wit', 'Wit'], ['pal', 'Pal'], ['group', 'Group']];

function ownedUma(o) {
  return o ? `possédée · ${o.rarity} étoile${o.rarity > 1 ? 's' : ''} · éveil ${o.talent_level}` : '';
}

function ownedCard(o) {
  return o ? `possédée · niv. ${o.level}/${o.max_level} · LB ${o.limit_break_count}` : '';
}

// Vignette d'une ligne de liste : umas et cartes seulement (pas d'illustration pour les autres familles).
const ART_KINDS = ['uma', 'support_card'];

function RowArt({ kind, item, size }) {
  const name = item.name || '';
  if (kind === 'uma') return <UmaArt cardId={item.id} name={name} size={size} />;
  if (kind === 'support_card') return <SupportArt id={item.id} name={name} size={size} />;
  return null;
}

const TABS = {
  skill: {
    title: 'Skills', unit: 'skill(s)', link: true,
    fields: [{ key: 'rarity', label: 'Rareté', options: SKILL_RARITIES },
      { key: 'style', label: 'Style exigé', options: STYLE_OPTIONS },
      { key: 'distance', label: 'Distance exigée', options: DISTANCE_OPTIONS },
      { key: 'surface', label: 'Surface exigée', options: SURFACE_OPTIONS }],
    row: (it) => ({ side: it.need_skill_point != null ? `${it.need_skill_point} pts` : '',
      meta: <><SkillRarityBadge rarity={it.rarity} />
        {it.description && <span className="clamp">{it.description}</span>}</> }),
  },
  uma: {
    title: 'Umas', unit: 'uma(s)', link: true,
    fields: [{ key: 'rarity', label: 'Étoiles de départ', options: [['1', '1'], ['2', '2'], ['3', '3']] }],
    row: (it) => ({ side: <Stars count={it.default_rarity} />, meta: ownedUma(it.owned) }),
  },
  support_card: {
    title: 'Cartes', unit: 'carte(s)', link: true,
    fields: [{ key: 'rarity', label: 'Rareté', options: [['3', 'SSR'], ['2', 'SR'], ['1', 'R']] },
      { key: 'type', label: 'Type', options: CARD_TYPES }],
    row: (it) => ({ meta: <><RarityBadge rarity={it.rarity} />
      <CardTypeBadge typeLabel={it.type_label} supportCardType={it.support_card_type} />
      {it.owned && <span>{ownedCard(it.owned)}</span>}</> }),
  },
  race: {
    title: 'Courses', unit: 'course(s)',
    fields: [{ key: 'surface', label: 'Surface', options: SURFACE_OPTIONS }],
    row: (it) => ({ side: it.distance ? `${it.distance} m` : '',
      meta: [it.track_name, APTITUDE_LABELS[it.surface] || it.surface].filter(Boolean).join(' · ') }),
  },
  cm: {
    title: 'CM', unit: 'CM',
    fields: [{ key: 'surface', label: 'Surface', options: SURFACE_OPTIONS }],
    row: (it) => ({ side: formatDay(it.start_at),
      meta: [it.track_name, it.distance ? `${it.distance} m` : '', APTITUDE_LABELS[it.surface] || it.surface]
        .filter(Boolean).join(' · ') }),
  },
  scenario: {
    title: 'Scénarios', unit: 'scénario(s)', fields: [],
    row: (it) => ({ meta: it.start_at ? `depuis le ${formatDay(it.start_at)}` : '' }),
  },
  factor: {
    title: 'Facteurs', unit: 'facteur(s)',
    fields: [{ key: 'stars', label: 'Étoiles', options: [['1', '1'], ['2', '2'], ['3', '3']] },
      { key: 'factor_type', label: 'Famille', options: [['1', 'Stats (bleues)'], ['2', 'Aptitudes (roses)']] }],
    row: (it) => ({ side: <Stars count={it.stars} />,
      meta: { 1: 'stats (bleue)', 2: 'aptitudes (rose)' }[it.factor_type] || '' }),
  },
};

function RefList({ kind }) {
  const tab = TABS[kind];
  const defaults = { name: '', ...Object.fromEntries(tab.fields.map((f) => [f.key, ''])), ...SORT_DEFAULTS };
  const state = useFilters(`ref.${kind}`, defaults);
  const { sort: _sort, direction: _direction, ...filters } = state.filters;
  const { sorts, load } = useSortedList(kind, state, filters, PAGE);
  const empty = load.data && !freshnessAt(load.data.freshness);
  return (
    <>
      <FilterBar id={`ref-${kind}`} state={state} fields={tab.fields} sorts={sorts} applied={load.data?.sort}
        total={load.data?.total} unit={tab.unit}
        search={{ key: 'name', label: 'Nom à chercher', placeholder: 'Nom en anglais' }} />
      {empty && <RefEmptyHint />}
      <Loaded load={load}>{(data) => (
        <>
          {data.items.length === 0 ? (!empty && <Empty>Aucun résultat pour ces filtres.</Empty>) : (
            <ul className={tab.link ? 'rows links' : 'rows'}>
              {data.items.map((it) => {
                const { side, meta } = tab.row(it);
                const body = (
                  <>
                    <span className="row-head"><strong>{it.name || `${kind} ${it.id}`}</strong>
                      {side ? <span className="row-side">{side}</span> : null}</span>
                    {meta ? <span className="row-meta badges">{meta}</span> : null}
                  </>
                );
                if (ART_KINDS.includes(kind)) {
                  return (
                    <li key={it.id}><a href={`#/ref/${kind}/${it.id}`} className="art-row">
                      <RowArt kind={kind} item={it} /><span className="art-text">{body}</span></a></li>
                  );
                }
                return <li key={it.id}>{tab.link ? <a href={`#/ref/${kind}/${it.id}`}>{body}</a> : body}</li>;
              })}
            </ul>
          )}
          <Pager offset={state.offset} limit={PAGE} total={data.total} onChange={state.setOffset} />
          <div className="minor"><Fresh label="Référentiel" at={freshnessAt(data.freshness)} /></div>
        </>
      )}</Loaded>
    </>
  );
}

function RefPage({ kind }) {
  return (
    <>
      <PageHead title="Référentiel" subtitle="Données du jeu, serveur Global." />
      <Segments base="ref" current={kind} label="Familles du référentiel"
        items={Object.entries(TABS).map(([k, t]) => [k, t.title])} />
      <RefList key={kind} kind={kind} />
    </>
  );
}

function LinkedNotes({ type, id }) {
  const load = useLoad(() => bridge.tool('notes_for', { objects: [{ type, key: String(id) }], limit: 10 }),
    [type, id]);
  if (load.error || !load.data?.items?.length) return null;
  return (
    <section className="card">
      <h2>Notes de connaissance</h2>
      <ul className="rows links">
        {load.data.items.map((n) => (
          <li key={n.id}>
            <a href={`#/notes/note/${n.id}`}>
              <strong>{n.title || n.text.slice(0, 80)}</strong>
              <span className="row-meta">{n.status_label} · {n.state_label}
                {n.age_days !== undefined ? ` · ${n.age_days} j` : ''}</span>
            </a>
          </li>
        ))}
      </ul>
    </section>
  );
}

function RefLinks({ title, items, kind, extra }) {
  if (!items?.length) return null;
  return (
    <>
      <h3>{title}</h3>
      <ul className="rows compact">
        {items.map((it) => (ART_KINDS.includes(kind) ? (
          <li key={it.id} className="art-row"><RowArt kind={kind} item={it} /><span className="art-text">
            <a href={`#/ref/${kind}/${it.id}`}>{it.name || `${kind} ${it.id}`}</a>
            {extra ? <span className="row-meta">{extra(it)}</span> : null}</span></li>
        ) : (
          <li key={it.id}><a href={`#/ref/${kind}/${it.id}`}>{it.name || `${kind} ${it.id}`}</a>
            {extra ? <span className="row-meta">{extra(it)}</span> : null}</li>
        )))}
      </ul>
    </>
  );
}

// Cartes qui donnent le skill en indice, avec celles du roster du compte marquées (niveau de limit break).
function HintFrom({ skill }) {
  const owned = useLoad(() => (skill.hint_from?.length
    ? bridge.list('owned_support', { hint_skill_id: skill.id }, 0, 100) : Promise.resolve({ items: [] })), [skill.id]);
  const mine = new Map((owned.data?.items || []).map((c) => [String(c.support_card_id), c]));
  return (
    <RefLinks title="Indice donné par" items={skill.hint_from} kind="support_card"
      extra={(c) => (mine.has(String(c.id)) ? ` · possédée, LB ${mine.get(String(c.id)).limit_break_count}`
        : null)} />
  );
}

// Cartes dont un événement peut donner le skill en indice (relevé de GameTora) ; rien si le relevé n'a pas abouti.
function EventFrom({ from }) {
  if (!from?.cards?.length) return null;
  return (
    <>
      <RefLinks title="Indice possible par événement" items={from.cards} kind="support_card" />
      <p className="muted small">{eventSource(from)}</p>
    </>
  );
}

// Indices possibles par événement d'une carte : jamais relevés, aucun, ou la liste.
function EventSkills({ events }) {
  if (!events) return null;
  const { skills } = events;
  return (
    <section className="card">
      <h2>Indices possibles par événement{skills ? ` (${skills.length})` : ''}</h2>
      {!skills && <p className="muted">Non renseigné : le relevé n'a pas encore été fait sur cette instance.</p>}
      {skills?.length === 0 && <p className="muted">Aucun dans ce relevé.</p>}
      {skills?.length > 0 && <SkillCosts label="Indices possibles par événement" skills={skills} />}
      {skills && <p className="muted small">{eventSource(events)}</p>}
    </section>
  );
}

function SkillCosts({ label, skills }) {
  return (
    <TableWrap label={label}>
      <thead><tr><th scope="col">Skill</th><th scope="col" className="num">Coût</th></tr></thead>
      <tbody>
        {skills.map((h) => (
          <tr key={h.skill_id}>
            <td><a href={`#/ref/skill/${h.skill_id}`}>{h.name || `skill ${h.skill_id}`}</a></td>
            <td className="num">{h.need_skill_point ?? '-'}</td>
          </tr>
        ))}
      </tbody>
    </TableWrap>
  );
}

// Carte du roster du compte : niveau et limit breaks, ou « non possédée ».
function OwnedLine({ id }) {
  const owned = useLoad(() => bridge.list('owned_support', { support_card_id: id }, 0, 1), [id]);
  if (!owned.data) return null;
  const c = owned.data.items?.[0];
  return (<><dt>Roster</dt><dd>{c ? `possédée · niveau ${c.level}/${c.max_level} · LB ${c.limit_break_count}`
    : 'non possédée'}</dd></>);
}

function ConditionBlock({ block }) {
  const duration = block.duration_kind === 'timed' ? `${block.duration_base_s} s de base`
    : DURATION[block.duration_kind] || '-';
  return (
    <div className="block">
      {block.precondition && (
        <><p className="muted small">Précondition</p><code className="cond">{block.precondition}</code></>
      )}
      <p className="muted small">Condition</p>
      <code className="cond">{block.condition || '-'}</code>
      <p className="small">Durée : {duration}{block.cooldown_base_s ? ` · recharge ${block.cooldown_base_s} s` : ''}</p>
      {block.effects?.length > 0 && (
        <TableWrap label="Effets">
          <thead><tr><th scope="col">Effet</th><th scope="col" className="num">Valeur</th><th scope="col">Cible</th>
            <th scope="col">Statut</th></tr></thead>
          <tbody>
            {block.effects.map((e, i) => (
              <tr key={i}>
                <td><EffectBadge effect={e} /></td>
                <td className="num">{e.value ?? '-'}{e.unit ? ` ${e.unit}` : ''}</td>
                <td>{e.target_label || e.target_type || '-'}</td>
                <td className="muted">{e.status || '-'}</td>
              </tr>
            ))}
          </tbody>
        </TableWrap>
      )}
    </div>
  );
}

function SkillSheet({ id, back }) {
  const load = useLoad(() => bridge.get('skill', id), [id]);
  return (
    <Loaded load={load}>{(s) => {
      if (s.matches) {
        return (
          <section className="card">
            <PageHead back={back} title="Plusieurs skills portent ce nom" />
            <RefLinks title="Choisir" items={s.matches} kind="skill" />
          </section>
        );
      }
      const profile = s.condition_profile || {};
      const flags = [...dependencies(profile),
        ...Object.entries(FLAG_LABELS).filter(([k]) => profile[k]?.length)];
      return (
        <>
          <PageHead back={back} title={s.name || `Skill ${s.id}`}
            subtitle={<span className="badges"><SkillRarityBadge rarity={s.rarity} />
              <span>{s.need_skill_point ?? '-'} points</span></span>} />
          <section className="card">
            {s.description && <p>{s.description}</p>}
          </section>
          <section className="card">
            <h2>Déclenchement et effets</h2>
            {(s.conditions || []).map((b) => <ConditionBlock key={b.idx} block={b} />)}
            {flags.length > 0 && (
              <>
                <h3>Classe de la condition</h3>
                <ul className="plain small">
                  {flags.map(([k, label]) => <li key={k}>{label} : <code>{profile[k].join(', ')}</code></li>)}
                </ul>
              </>
            )}
            {['style_required', 'distance_required', 'surface_required'].some((k) => profile[k]) && (
              <p className="small">Exige : {['style_required', 'distance_required', 'surface_required']
                .filter((k) => profile[k]).map((k) => String(profile[k])).join(', ')}</p>
            )}
            {s.duration_rule && <p className="muted small">{s.duration_rule}</p>}
          </section>
          <section className="card">
            <h2>Où l'obtenir</h2>
            <RefLinks title="Unique de" items={s.unique_of} kind="uma" />
            <RefLinks title="Skill propre de" items={s.own_skill_of} kind="uma"
              extra={(u) => (u.need_rank ? ` (rang ${u.need_rank})` : '')} />
            <HintFrom skill={s} />
            <EventFrom from={s.event_from} />
            {!s.unique_of?.length && !s.own_skill_of?.length && !s.hint_from?.length
              && !s.event_from?.cards?.length && (
              <p className="muted small">Aucune uma ni carte enregistrée.</p>
            )}
            {s.event_from?.state === 'not_fetched' && (
              <p className="muted small">Événements de carte non renseignés.</p>
            )}
          </section>
          <LinkedNotes type="skill" id={s.id} />
          <section className="card minor">
            <dl className="kv">
              <dt>Rareté (valeur)</dt><dd>{s.rarity ?? '-'}</dd><dt>Identifiant</dt><dd>{s.id}</dd>
            </dl>
            <Fresh label="Référentiel" at={freshnessAt(s.freshness)} />
          </section>
        </>
      );
    }}</Loaded>
  );
}

function UmaSheet({ id, back }) {
  const load = useLoad(() => bridge.get('uma', id), [id]);
  return (
    <Loaded load={load}>{(u) => (
      <>
        <PageHead back={back} title={u.name || `Uma ${u.id}`} subtitle="Uma : aptitudes de base et skills."
          art={<UmaArt cardId={u.id} name={u.name} size="lg" />} />
        <section className="card">
          <h2>Aptitudes de base</h2>
          <dl className="apt-table">
            {[['surface', 'Surface'], ['distance', 'Distance'], ['style', 'Style']].map(([g, label]) => {
              const group = u.aptitudes?.[g] || {};
              return (
                <div key={g}>
                  <dt>{label}</dt>
                  <dd className="apts">{Object.keys(group).map((k) => (
                    <span key={k} className="apt">{APTITUDE_LABELS[k] || k} <Grade value={group[k]?.grade} /></span>
                  ))}</dd>
                </div>
              );
            })}
          </dl>
          {u.aptitude_grade_status && <p className="muted small">{u.aptitude_grade_status}</p>}
        </section>
        <section className="card">
          <h2>Skill unique</h2>
          {u.unique_skill ? (
            <>
              <p><a href={`#/ref/skill/${u.unique_skill.id}`}><strong>{u.unique_skill.name}</strong></a></p>
              {u.unique_skill.description && <p className="small">{u.unique_skill.description}</p>}
              {(u.unique_skill.conditions || []).map((b) => <ConditionBlock key={b.idx} block={b} />)}
            </>
          ) : <p className="muted">Non renseigné.</p>}
        </section>
        <section className="card">
          <h2>Skills propres</h2>
          {u.skills?.length ? (
            <TableWrap label="Skills propres">
              <thead><tr><th scope="col">Skill</th><th scope="col" className="num">Rang requis</th></tr></thead>
              <tbody>
                {u.skills.map((s) => (
                  <tr key={s.skill_id}>
                    <td><a href={`#/ref/skill/${s.skill_id}`}>{s.name || `skill ${s.skill_id}`}</a></td>
                    <td className="num">{s.need_rank || 'dès le départ'}</td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
          ) : <p className="muted">Aucun.</p>}
        </section>
        <LinkedNotes type="uma" id={u.id} />
        <div className="minor"><Fresh label="Référentiel" at={freshnessAt(u.freshness)} /></div>
      </>
    )}</Loaded>
  );
}

function SupportSheet({ id, back }) {
  const load = useLoad(() => bridge.get('support_card', id), [id]);
  return (
    <Loaded load={load}>{(c) => {
      const levels = [...new Set((c.effects || []).flatMap((e) => Object.keys(e.levels || {})))]
        .sort((a, b) => (a === 'init' ? -1 : b === 'init' ? 1 : Number(a.slice(2)) - Number(b.slice(2))));
      return (
        <>
          <PageHead back={back} title={c.name || `Carte ${c.id}`}
            art={<SupportArt id={c.id} name={c.name} size="lg" />}
            subtitle={<span className="badges"><RarityBadge rarity={c.rarity} />
              <CardTypeBadge typeLabel={c.type_label} supportCardType={c.support_card_type} /></span>} />
          <section className="card">
            <dl className="kv">
              <OwnedLine id={c.id} />
            </dl>
          </section>
          <section className="card">
            <h2>Indices de skills ({c.hints?.length || 0})</h2>
            {c.hints?.length ? <SkillCosts label="Indices" skills={c.hints} />
              : <p className="muted">Aucun indice.</p>}
          </section>
          <EventSkills events={c.event_skills} />
          <section className="card">
            <h2>Effets par palier</h2>
            {c.effects?.length ? (
              <TableWrap label="Effets par palier">
                <thead>
                  <tr><th scope="col" className="sticky">Effet</th>
                    {levels.map((l) => (
                      <th key={l} scope="col" className="num">{l === 'init' ? 'départ' : `niv. ${l.slice(2)}`}</th>
                    ))}</tr>
                </thead>
                <tbody>
                  {c.effects.map((e) => (
                    <tr key={e.effect_type}>
                      <th scope="row" className="sticky">{e.name || `effet ${e.effect_type}`}</th>
                      {levels.map((l) => <td key={l} className="num">{e.levels?.[l] ?? ''}</td>)}
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            ) : <p className="muted">Aucun effet enregistré.</p>}
            {c.effects_rule && <p className="muted small">{c.effects_rule}</p>}
            {c.unique_effect && (
              <p className="small">Effet unique : présent, valeurs brutes dont le sens n'est pas établi (voir Claude
                ou le document de référence).</p>
            )}
          </section>
          <LinkedNotes type="support_card" id={c.id} />
          <section className="card minor">
            <dl className="kv"><dt>Identifiant</dt><dd>{c.id}</dd></dl>
            <Fresh label="Référentiel" at={freshnessAt(c.freshness)} />
          </section>
        </>
      );
    }}</Loaded>
  );
}

export default function Reference({ path }) {
  const [kind = '', id] = path;
  const back = <Back href={`#/ref/${kind}`} history>{TABS[kind]?.title || 'Retour'}</Back>;
  if (id && kind === 'skill') return <SkillSheet id={id} back={back} />;
  if (id && kind === 'uma') return <UmaSheet id={id} back={back} />;
  if (id && kind === 'support_card') return <SupportSheet id={id} back={back} />;
  return <RefPage kind={TABS[kind] ? kind : 'skill'} />;
}
