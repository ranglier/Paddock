// Référentiel du jeu (master.mdb) : recherche d'un skill, d'une uma ou d'une carte support, et leur fiche.
import { bridge } from '../api.js';
import {
  APTITUDE_LABELS, Back, Empty, ErrorBox, Fresh, Grade, Loaded, Loading, PageHead, Segments, TableWrap, freshnessAt,
  useLoad,
} from '../ui.jsx';
import { FilterBar, useFilters } from '../filters.jsx';
import { CardTypeBadge, EffectBadge, EntityBadges, RarityBadge, SkillRarityBadge } from '../badges.jsx';

const KINDS = { skill: 'Skills', uma: 'Umas', support_card: 'Cartes support' };
const DURATION = { permanent: 'permanente', instant: 'instantanée', unknown: 'inconnue' };
const FLAG_LABELS = {
  depends_on_position: 'dépend de la position', depends_on_other_runner: 'dépend d\'une autre coureuse',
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

function SearchPage({ kind }) {
  const state = useFilters('ref.search', { q: '' });
  const q = state.filters.q;
  const kinds = kind ? [kind] : Object.keys(KINDS);
  const status = useLoad(() => bridge.list('skill', {}, 0, 1), []);
  const results = useLoad(() => (q ? bridge.search(q, kinds, 30) : Promise.resolve(null)), [q, kind]);
  const empty = status.data && !freshnessAt(status.data.freshness);
  const items = results.data?.items || [];
  return (
    <>
      <PageHead title="Référentiel" subtitle="Skills, umas et cartes support du jeu (serveur Global)." />
      <Segments base="ref" current={kind} label="Type d'objet"
        items={[['', 'Tout'], ['skill', 'Skills'], ['uma', 'Umas'], ['support_card', 'Cartes']]} />
      <FilterBar id="ref" state={state} search={{ key: 'q', label: 'Nom à chercher', placeholder: 'Nom en anglais' }}
        total={results.data && q ? items.length : undefined} unit="résultat(s)" />
      {status.error && <ErrorBox error={status.error} onRetry={status.reload} />}
      {empty && <RefEmptyHint />}
      {results.error && <ErrorBox error={results.error} onRetry={results.reload} />}
      {results.loading && q && <Loading />}
      {results.data && (items.length === 0 ? <Empty>Aucun résultat pour « {q} ».</Empty> : (
        kinds.map((k) => {
          const list = items.filter((it) => it.kind === k);
          if (!list.length) return null;
          return (
            <section key={k}>
              {kinds.length > 1 && <h2 className="section-title">{KINDS[k]}</h2>}
              <ul className="rows links">
                {list.map((it) => (
                  <li key={`${k}-${it.id}`}>
                    <a href={`#/ref/${k}/${it.id}`}>
                      <span className="row-head"><strong>{it.label}</strong></span>
                      <span className="row-meta badges"><EntityBadges kind={k} item={it} />
                        {it.snippet && <span className="clamp">{it.snippet}</span>}</span>
                    </a>
                  </li>
                ))}
              </ul>
            </section>
          );
        })
      ))}
      {status.data && <div className="minor"><Fresh label="Référentiel" at={freshnessAt(status.data.freshness)} />
      </div>}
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
        {items.map((it) => (
          <li key={it.id}><a href={`#/ref/${kind}/${it.id}`}>{it.name || `${kind} ${it.id}`}</a>
            {extra ? <span className="row-meta">{extra(it)}</span> : null}</li>
        ))}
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
      const flags = Object.keys(FLAG_LABELS).filter((k) => profile[k]?.length);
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
                  {flags.map((k) => <li key={k}>{FLAG_LABELS[k]} : <code>{profile[k].join(', ')}</code></li>)}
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
            {!s.unique_of?.length && !s.own_skill_of?.length && !s.hint_from?.length && (
              <p className="muted small">Aucune uma ni carte enregistrée.</p>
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
        <PageHead back={back} title={u.name || `Uma ${u.id}`} subtitle="Uma : aptitudes de base et skills." />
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
            subtitle={<span className="badges"><RarityBadge rarity={c.rarity} />
              <CardTypeBadge typeLabel={c.type_label} supportCardType={c.support_card_type} /></span>} />
          <section className="card">
            <dl className="kv">
              <OwnedLine id={c.id} />
            </dl>
          </section>
          <section className="card">
            <h2>Indices de skills ({c.hints?.length || 0})</h2>
            {c.hints?.length ? (
              <TableWrap label="Indices">
                <thead><tr><th scope="col">Skill</th><th scope="col" className="num">Coût</th></tr></thead>
                <tbody>
                  {c.hints.map((h) => (
                    <tr key={h.skill_id}>
                      <td><a href={`#/ref/skill/${h.skill_id}`}>{h.name || `skill ${h.skill_id}`}</a></td>
                      <td className="num">{h.need_skill_point ?? '-'}</td>
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            ) : <p className="muted">Aucun indice.</p>}
          </section>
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
  const back = <Back href={`#/ref/${kind}`} history>Retour</Back>;
  if (id && kind === 'skill') return <SkillSheet id={id} back={back} />;
  if (id && kind === 'uma') return <UmaSheet id={id} back={back} />;
  if (id && kind === 'support_card') return <SupportSheet id={id} back={back} />;
  return <SearchPage kind={KINDS[kind] ? kind : ''} />;
}
