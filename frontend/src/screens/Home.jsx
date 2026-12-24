// Accueil : les préparations en cours d'abord (et leurs runs, pour le jeu), puis les alertes s'il y en a, puis le
// reste, plus bas et plus petit (épinglés, fraîcheur des données). Des faits datés, aucun classement.
import { bridge, formatAge, formatDate, formatDay } from '../api.js';
import { EntityArt, UmaArt, hasArt } from '../art.jsx';
import { APTITUDE_LABELS, KindBadge } from '../badges.jsx';
import { Icon } from '../icons.jsx';
import { EntityLink, usePins } from '../links.jsx';
import { ErrorBox, Loading, PageHead, freshnessAt, useLoad } from '../ui.jsx';
import { PREP_KIND, cardName, prepStateLabel, prepTitle } from './prepModel.js';
import { firstTodo, placeLabel, runHref } from './trialsModel.js';
import { homePreps, runTitles, settledPreps } from './runModel.js';

const PREPS_SHOWN = 5;
const KIND_LABELS = { skill: 'skills', support_card: 'cartes support', uma: 'umas', factor: 'facteurs' };

function targetLine(t) {
  if (!t) return '';
  return [t.cm_name || t.cm?.name, t.racecourse, t.distance && `${t.distance} m`].filter(Boolean).join(' · ');
}

// Une run : son titre entier, ce qui la distingue des autres, et ses deux vues en un geste.
function RunCard({ run, title, candidate, prepId }) {
  const href = `#/preps/${prepId}/run/${run.id}`;
  const about = [candidate.role, candidate.style && APTITUDE_LABELS[candidate.style],
    run.kind === 'parent' ? `parent : ${cardName(run.uma, run.card_id, 'uma')}` : null].filter(Boolean).join(' · ');
  const named = `${title}, ${cardName(candidate.uma, candidate.card_id, 'uma')}`;
  return (
    <li>
      <div className="art-row">
        <UmaArt cardId={candidate.card_id} name={cardName(candidate.uma, candidate.card_id)} />
        <div className="run-text">
          <strong>{title}</strong>
          <span className="small muted">{cardName(candidate.uma, candidate.card_id, 'uma')}</span>
          {about && <span className="small muted">{about}</span>}
        </div>
      </div>
      <div className="run-actions">
        <a className="button" href={href} aria-label={`Lancer la run : ${named}`}>Lancer la run</a>
        <a className="button" href={`${href}/skills`} aria-label={`Acheter les skills : ${named}`}>Acheter les
          skills</a>
      </div>
    </li>
  );
}

function PrepNow({ tree }) {
  const runs = (tree.candidates || []).flatMap((candidate) => (candidate.runs || [])
    .map((run) => ({ run, candidate })));
  const titles = runTitles(runs.map((r) => r.run));
  const id = `prep-title-${tree.id}`;
  return (
    <section className="panel prep-now" aria-labelledby={id}>
      <span className="eyebrow">Préparation {prepStateLabel(tree)}</span>
      <h2 id={id}><a href={`#/preps/${tree.id}`}>{prepTitle(tree)}</a></h2>
      <p className="target">
        {targetLine(tree.target)}
        {tree.target?.cm?.end_at && <> · jusqu'au {formatDay(tree.target.cm.end_at)}</>}
      </p>
      {runs.length ? (
        <ul className="run-links" aria-label="Runs planifiées">
          {runs.map(({ run, candidate }, i) => (
            <RunCard key={run.id} run={run} title={titles[i]} candidate={candidate} prepId={tree.id} />
          ))}
        </ul>
      ) : <p className="small muted">Aucune run planifiée dans cette préparation.</p>}
      <p className="prep-foot">Modifiée le {formatDate(tree.updated_at)}</p>
    </section>
  );
}

// Préparations en cours, la plus récemment modifiée d'abord ; sans aucune, le dernier brouillon.
function CurrentPreps() {
  const load = useLoad(async () => {
    const byState = (state, limit) => bridge.list(PREP_KIND, { state, sort: 'updated_at' }, 0, limit);
    const { shown, hidden } = homePreps(await byState('in_progress', PREPS_SHOWN), await byState('draft', 1));
    const results = await Promise.allSettled(shown.map((p) => bridge.get(PREP_KIND, p.id)));
    return { preps: settledPreps(shown, results), hidden };
  }, []);
  if (load.error) return <ErrorBox error={load.error} onRetry={load.reload} />;
  if (load.loading && !load.data) return <section className="panel"><Loading /></section>;
  const { preps, hidden } = load.data;
  if (!preps.length) {
    return (
      <section className="panel prep-now" aria-labelledby="prep-title">
        <span className="eyebrow">Préparation</span>
        <h2 id="prep-title">Aucune préparation en cours</h2>
        <p className="target">Elles se rédigent avec Claude ; les terminées restent dans
          {' '}<a href="#/preps/done">Préparations</a>.</p>
      </section>
    );
  }
  return (
    <>
      {preps.map(({ prep, tree, error }) => (tree ? <PrepNow key={prep.id} tree={tree} /> : (
        <section key={prep.id} className="panel prep-now" aria-label={prepTitle(prep)}>
          <h2><a href={`#/preps/${prep.id}`}>{prepTitle(prep)}</a></h2>
          <ErrorBox error={error} onRetry={load.reload} />
        </section>
      )))}
      {hidden > 0 && (
        <p className="all-preps"><a href="#/preps/all">Toutes les préparations</a>
          <span className="muted small"> · {hidden} non affichée(s) ici</span></p>
      )}
    </>
  );
}

// Team Trials : accès à l'écran et première ligne de la file, dans l'ordre posé par le joueur ou par Claude.
function TrialsNow() {
  const load = useLoad(() => bridge.tool('trials_team', { closed_limit: 0 }), []);
  const line = firstTodo(load.data);
  return (
    <section className="card" aria-labelledby="trials-title">
      <div className="card-head"><h2 id="trials-title">Team Trials</h2><a href="#/trials">Équipe et runs</a></div>
      {load.error && <ErrorBox error={load.error} onRetry={load.reload} />}
      {line && (
        <ul className="rows links"><li><a href={runHref(line.run) || '#/trials'}>
          <strong>{line.title}</strong>
          <span className="row-meta">première run à faire · {placeLabel(line.category, line.slot)}</span></a></li></ul>
      )}
    </section>
  );
}

// Alertes : veille du jeu, notes à revoir, documents en échec, données jamais importées.
function Alerts({ roster, reference }) {
  const notes = useLoad(() => bridge.tool('notes_to_review', { limit: 1 }), []);
  const watch = useLoad(() => bridge.tool('watch_status', { limit: 5 }), []);
  const docs = useLoad(() => bridge.tool('doc_sources'), []);
  const items = [];
  if (roster && !roster.imports) {
    items.push({ key: 'roster', tone: '!',
      text: <>Aucun import du roster : passez par <a href="#/import">Import</a>.</> });
  }
  if (reference && !freshnessAt(reference.freshness)) {
    items.push({ key: 'ref', tone: '!', text: 'Référentiel du jeu jamais importé (master.mdb, administrateur).' });
  }
  if (notes.data?.total > 0) {
    items.push({ key: 'notes', tone: '!', text: <a href="#/notes">{notes.data.total} note(s) de connaissance à
      revoir</a> });
  }
  for (const a of watch.data?.alerts?.items || []) {
    items.push({
      key: `w${a.id}`, tone: '!',
      text: (
        <>
          <strong>{a.label}</strong><span className="muted small"> · {formatDate(a.created_at)}
            {a.state === 'seen' ? ' · vue' : ''}</span>
          {a.detail?.message && <p className="small">{a.detail.message}</p>}
          {a.kind === 'reference_doc_changed' && (
            <p className="muted small">{a.detail.title} (version {a.detail.version}) : {a.detail.added ?? 0}
              {' '}section(s) ajoutée(s), {a.detail.modified ?? 0} modifiée(s), {a.detail.removed ?? 0}
              {' '}disparue(s)</p>
          )}
          {a.detail?.objects_count && (
            <p className="muted small">Objets touchés : {Object.entries(a.detail.objects_count)
              .map(([k, n]) => `${KIND_LABELS[k] || k} : ${n}`).join(', ')}</p>
          )}
        </>
      ),
    });
  }
  const more = (watch.data?.alerts?.total || 0) - (watch.data?.alerts?.items?.length || 0);
  if (more > 0) items.push({ key: 'wmore', tone: '!', text: `${more} autre(s) alerte(s) de veille.` });
  for (const s of (docs.data?.sources || []).filter((x) => x.last_status === 'error')) {
    items.push({ key: `d${s.id}`, tone: 'x',
      text: `${s.title} : dernière vérification en échec : ${s.last_error}.` });
  }
  const loading = (notes.loading && !notes.data) || (watch.loading && !watch.data);
  const errors = [notes, watch].filter((l) => l.error);
  // Rien à signaler : pas de bloc du tout.
  if (loading || (!items.length && !errors.length)) return null;
  return (
    <section className="card" aria-labelledby="alerts-title">
      <div className="card-head"><h2 id="alerts-title">Alertes <span className="muted">{items.length || ''}</span></h2>
      </div>
      {errors.map((l, i) => <ErrorBox key={i} error={l.error} onRetry={l.reload} />)}
      {items.length > 0 && (
        <ul className="alert-list">
          {items.map((it) => (
            <li key={it.key}>
              <span className={`mark ${it.tone === 'x' ? 'error' : ''}`} aria-hidden="true" />
              <div className="body">{it.text}</div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function FreshLine({ n, what, at, href }) {
  return (
    <li>
      <a href={href} title={at ? `import du ${formatDate(at)}` : undefined}>
        {n !== undefined && <span className="n">{n}</span>}
        <span className="what">{what}</span>
        <span className="when">{at ? formatAge(at) : <span className="warning">jamais importé</span>}</span>
      </a>
    </li>
  );
}

// Fraîcheur : roster (umas, cartes, vétérans), référentiel, documents de référence, version du jeu relevée,
// lien vers les annonces officielles (à lire soi-même).
function Freshness({ roster, reference, isAdmin }) {
  const docs = useLoad(() => bridge.tool('doc_sources'), []);
  const watch = useLoad(() => bridge.tool('watch_status', { limit: 1 }), []);
  const s = roster.data;
  const refAt = freshnessAt(reference.data?.freshness);
  const w = watch.data;
  return (
    <section className="card minor" aria-labelledby="fresh-title">
      <div className="card-head"><h2 id="fresh-title">Données</h2><a href="#/import">Importer</a></div>
      {roster.error && <ErrorBox error={roster.error} onRetry={roster.reload} />}
      {reference.error && <ErrorBox error={reference.error} onRetry={reference.reload} />}
      {(roster.loading && !s) && <Loading />}
      {s && (
        <ul className="fresh-list">
          <FreshLine n={s.veterans?.in_game ?? 0} what={`vétérans en jeu (${s.veterans?.left ?? 0} sortis)`}
            at={freshnessAt(s.veterans)} href="#/roster/veterans" />
          <FreshLine n={s.umas?.count ?? 0} what="umas" at={freshnessAt(s.umas)} href="#/roster/umas" />
          <FreshLine n={s.supports?.count ?? 0} what="cartes support" at={freshnessAt(s.supports)}
            href="#/roster/supports" />
          {reference.data && <FreshLine what="référentiel du jeu" at={refAt} href="#/ref" />}
        </ul>
      )}
      {s?.last_import && (
        <p className="muted">Dernier import le {formatDate(s.last_import.imported_at)}
          {' '}({s.last_import.origin === 'sync' ? 'script' : 'dépôt manuel'},
          {' '}{s.last_import.changes ?? 0} ligne(s) touchée(s)).</p>
      )}
      {reference.data?.freshness?.resource_version && (
        <p className="muted">Référentiel : version {reference.data.freshness.resource_version}.</p>
      )}
      {w?.version && (
        <p className="muted">Version du jeu relevée : {w.version.app_version || '-'}
          {w.version.resource_version ? ` (ressources ${w.version.resource_version})` : ''}, vue le
          {' '}{formatDate(w.version.last_seen_at || w.version.observed_at)}.</p>
      )}
      {w && !w.version && w.enabled && <p className="muted">Aucune version du jeu relevée pour l'instant.</p>}
      {w && !w.enabled && (
        <p className="muted">Relevé de la version du jeu désactivé sur cette instance.{isAdmin
          ? <> <a href="#/admin/reglages?section=watch">L'activer</a>.</> : ' Un administrateur l\'active.'}</p>
      )}
      {docs.error && <ErrorBox error={docs.error} onRetry={docs.reload} />}
      {docs.data && !(docs.data.documents || []).length && (
        <p className="muted">Aucun document de référence importé.{isAdmin
          ? <> <a href="#/docs">Le déclarer</a>.</> : ' Un administrateur le déclare.'}</p>
      )}
      {(docs.data?.documents || []).map((d) => (
        <p key={d.title} className="muted">{d.title} : version {d.source_id ? `du ${formatDay(d.version)}`
          : d.version || '-'}{', '}{d.last_checked_at
          ? `vérifié ${formatAge(d.last_checked_at)}`
          : `importé le ${formatDate(d.imported_at)}, sans vérification automatique`}.</p>
      ))}
      {w?.announcements_url && (
        <p><a href={w.announcements_url} target="_blank" rel="noreferrer noopener">Annonces officielles du jeu</a>
          <span className="muted"> (à lire soi-même)</span></p>
      )}
    </section>
  );
}

// Épinglés : rien si aucun ; l'aide d'une ligne seulement quand la liste est vide est superflue.
function Pins() {
  const { pins, toggle } = usePins();
  if (!pins.length) return null;
  return (
    <section className="card minor" aria-labelledby="pins-title">
      <h2 id="pins-title">Épinglés</h2>
      <ul className="rows">
        {pins.map((p) => (
          <li key={`${p.kind}-${p.id}`} className="item-row">
            <EntityLink kind={p.kind} id={p.id} className={hasArt(p.kind) ? 'item-main art-row' : 'item-main'}>
              {hasArt(p.kind) && <EntityArt kind={p.kind} id={p.id} label={p.label} />}
              <span className="row-head"><strong>{p.label || p.id}</strong><KindBadge kind={p.kind} /></span>
            </EntityLink>
            <button type="button" className="quick" aria-pressed="true" onClick={() => toggle(p.kind, p.id)}
              aria-label={`Retirer ${p.label || p.id} des épingles`} title="Retirer"><Icon name="star" /></button>
          </li>
        ))}
      </ul>
    </section>
  );
}

const DAY = new Intl.DateTimeFormat('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' });

export default function Home({ user }) {
  const roster = useLoad(() => bridge.tool('roster_status'), []);
  const reference = useLoad(() => bridge.list('skill', {}, 0, 1), []);
  const today = DAY.format(new Date());
  return (
    <>
      <PageHead title={`Bonjour ${user.display_name || user.username}`}
        subtitle={`${today.charAt(0).toUpperCase()}${today.slice(1)}`} />
      <CurrentPreps />
      <TrialsNow />
      <Alerts roster={roster.data} reference={reference.data} />
      <Pins />
      <Freshness roster={roster} reference={reference} isAdmin={user.role === 'admin'} />
    </>
  );
}
