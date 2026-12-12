import { bridge, formatAge, formatDate, formatDay } from '../api.js';
import { Empty, ErrorBox, Fresh, Loading, freshnessAt, useLoad } from '../ui.jsx';
import { PREP_KIND, PREP_OPEN_STATES, prepStateLabel, prepTitle } from './prepModel.js';

const KIND_LABELS = { skill: 'skills', support_card: 'cartes support', uma: 'umas', factor: 'facteurs' };

function RosterFreshness() {
  const load = useLoad(() => bridge.tool('roster_status'), []);
  const ref = useLoad(() => bridge.list('skill', {}, 0, 1), []);
  const s = load.data;
  const refAt = freshnessAt(ref.data?.freshness);
  return (
    <section className="card">
      <h2>Fraîcheur des données</h2>
      {load.error && <ErrorBox error={load.error} onRetry={load.reload} />}
      {load.loading && !s && <Loading />}
      {s && (
        <>
          <Fresh label={`Umas (${s.umas?.count ?? 0})`} at={freshnessAt(s.umas)} />
          <Fresh label={`Cartes support (${s.supports?.count ?? 0})`} at={freshnessAt(s.supports)} />
          <Fresh label={`Vétérans (${s.veterans?.in_game ?? 0} en jeu, ${s.veterans?.left ?? 0} sortis)`}
            at={freshnessAt(s.veterans)} />
          {s.last_import && (
            <p className="muted small">Dernier import : {formatDate(s.last_import.imported_at)}
              {' '}({s.last_import.origin === 'sync' ? 'script' : 'dépôt manuel'},
              {' '}{s.last_import.changes ?? 0} ligne(s) touchée(s)).</p>
          )}
          {!s.imports && (
            <p className="warning small">Aucun import pour ce compte : passez par <a href="#/import">Import</a>.</p>
          )}
        </>
      )}
      {ref.error && <ErrorBox error={ref.error} onRetry={ref.reload} />}
      {ref.data && (
        <Fresh label="Référentiel du jeu (master.mdb)" at={refAt}
          extra={ref.data.freshness?.resource_version ? `version ${ref.data.freshness.resource_version}` : null} />
      )}
      {ref.data && !refAt && (
        <p className="muted small">Le référentiel s'importe en joignant master.mdb à un envoi (administrateur).</p>
      )}
    </section>
  );
}

function OpenPreps() {
  const load = useLoad(() => bridge.list(PREP_KIND, {}, 0, 20), []);
  const items = (load.data?.items || []).filter((p) => PREP_OPEN_STATES.includes(p.state));
  return (
    <section className="card">
      <h2>Préparations en cours</h2>
      {load.error && <ErrorBox error={load.error} onRetry={load.reload} />}
      {load.loading && !load.data && <Loading />}
      {load.data && items.length === 0 && <Empty>Aucune préparation en cours. Demandez-en une à Claude.</Empty>}
      {items.length > 0 && (
        <ul className="rows links">
          {items.map((p) => (
            <li key={p.id}>
              <a href={`#/preps/${p.id}`}>
                <strong>{prepTitle(p)}</strong>
                <span className="muted small">{prepStateLabel(p)} · modifiée le {formatDate(p.updated_at)}</span>
              </a>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function NotesCounter() {
  const load = useLoad(() => bridge.tool('notes_to_review', { limit: 1 }), []);
  return (
    <section className="card">
      <h2>Connaissance</h2>
      {load.error && <ErrorBox error={load.error} onRetry={load.reload} />}
      {load.loading && !load.data && <Loading />}
      {load.data && (load.data.total > 0 ? (
        <a className="counter" href="#/notes/revue">
          <span className="big warning">{load.data.total}</span>
          <span>note{load.data.total > 1 ? 's' : ''} à revoir</span>
        </a>
      ) : <p className="muted">Aucune note à revoir.</p>)}
    </section>
  );
}

function WatchAlerts() {
  const load = useLoad(() => bridge.tool('watch_status', { limit: 5 }), []);
  const w = load.data;
  return (
    <section className="card">
      <h2>Veille du jeu</h2>
      {load.error && <ErrorBox error={load.error} onRetry={load.reload} />}
      {load.loading && !w && <Loading />}
      {w && (
        <>
          {w.version ? (
            <p className="small">Version relevée : {w.version.app_version || '-'}
              {w.version.resource_version ? ` (ressources ${w.version.resource_version})` : ''}
              <span className="muted"> · vue le {formatDate(w.version.last_seen_at || w.version.observed_at)}</span></p>
          ) : <p className="muted small">{w.enabled ? 'Aucune version relevée pour l\'instant.'
            : 'Relevé de version désactivé sur cette instance.'}</p>}
          {w.alerts?.total > 0 ? (
            <ul className="rows">
              {w.alerts.items.map((a) => (
                <li key={a.id}>
                  <strong className="warning">{a.label}</strong>
                  <span className="muted small"> · {formatDate(a.created_at)}{a.state === 'seen' ? ' · vue' : ''}</span>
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
                </li>
              ))}
            </ul>
          ) : <p className="muted small">Aucune alerte non traitée.</p>}
          {w.alerts?.total > (w.alerts?.items?.length || 0) && (
            <p className="muted small">{w.alerts.total - w.alerts.items.length} autre(s) alerte(s).</p>
          )}
          {w.announcements_url && (
            <p className="small"><a href={w.announcements_url} target="_blank" rel="noreferrer noopener">
              Annonces officielles du jeu</a> (à lire soi-même : Paddock ne les lit pas)</p>
          )}
        </>
      )}
    </section>
  );
}

function ReferenceDocs({ isAdmin }) {
  const load = useLoad(() => bridge.tool('doc_sources'), []);
  const documents = load.data?.documents || [];
  const failed = (load.data?.sources || []).filter((s) => s.last_status === 'error');
  return (
    <section className="card">
      <h2>Documents de référence</h2>
      {load.error && <ErrorBox error={load.error} onRetry={load.reload} />}
      {load.loading && !load.data && <Loading />}
      {load.data && documents.length === 0 && (
        <p className="muted small">Aucun document importé.{isAdmin
          ? <> Déclarez son adresse dans <a href="#/docs">Documents de référence</a>.</>
          : ' Un administrateur le déclare.'}</p>
      )}
      {documents.length > 0 && (
        <ul className="rows">
          {documents.map((d) => (
            <li key={d.title}>
              <strong>{d.title}</strong>
              <p className="muted small">Version {d.source_id ? `du ${formatDay(d.version)}` : d.version || '-'}
                {' · '}{d.last_checked_at
                  ? `vérifié ${formatAge(d.last_checked_at)} (${formatDate(d.last_checked_at)})`
                  : `importé le ${formatDate(d.imported_at)}, sans vérification automatique`}</p>
            </li>
          ))}
        </ul>
      )}
      {failed.map((s) => (
        <p key={s.id} className="error small">{s.title} : dernière vérification en échec : {s.last_error}.</p>
      ))}
    </section>
  );
}

export default function Home({ user }) {
  return (
    <>
      <h1>Bonjour {user.display_name || user.username}</h1>
      <RosterFreshness />
      <OpenPreps />
      <NotesCounter />
      <ReferenceDocs isAdmin={user.role === 'admin'} />
      <WatchAlerts />
    </>
  );
}
