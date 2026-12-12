// Accueil : ce qui sert pendant le jeu d'abord (préparation en cours et ses runs), puis raccourcis, alertes,
// fraîcheur des données et objets épinglés. Des faits datés, aucun classement.
import { bridge, formatAge, formatDate, formatDay } from '../api.js';
import { KindBadge } from '../badges.jsx';
import { Icon } from '../icons.jsx';
import { EntityLink, usePins } from '../links.jsx';
import { ErrorBox, Loading, freshnessAt, useLoad } from '../ui.jsx';
import { PREP_KIND, PREP_OPEN_STATES, cardName, prepStateLabel, prepTitle } from './prepModel.js';

const KIND_LABELS = { skill: 'skills', support_card: 'cartes support', uma: 'umas', factor: 'facteurs' };

function targetLine(t) {
  if (!t) return '';
  return [t.cm_name || t.cm?.name, t.racecourse, t.distance && `${t.distance} m`].filter(Boolean).join(' · ');
}

// Préparation en cours la plus récemment modifiée, avec ses runs en accès direct (fiche de run pendant le jeu).
function CurrentPrep() {
  const load = useLoad(async () => {
    const list = await bridge.list(PREP_KIND, {}, 0, 50);
    const open = (list.items || []).filter((p) => PREP_OPEN_STATES.includes(p.state))
      .sort((a, b) => String(b.updated_at || '').localeCompare(String(a.updated_at || '')));
    const tree = open.length ? await bridge.get(PREP_KIND, open[0].id) : null;
    return { open, tree };
  }, []);
  if (load.error) return <ErrorBox error={load.error} onRetry={load.reload} />;
  if (load.loading && !load.data) return <section className="hero"><Loading /></section>;
  const { open, tree } = load.data;
  if (!tree) {
    return (
      <section className="hero" aria-labelledby="prep-title">
        <span className="eyebrow">Préparation</span>
        <h2 id="prep-title">Aucune préparation en cours</h2>
        <p className="small">Les préparations se rédigent avec Claude, par le connecteur. Les terminées restent dans
          {' '}<a href="#/preps/done">Préparations</a>.</p>
      </section>
    );
  }
  const runs = (tree.candidates || []).flatMap((c) => (c.runs || []).map((r) => ({ ...r, candidate: c })));
  const others = open.length - 1;
  return (
    <section className="hero" aria-labelledby="prep-title">
      <span className="eyebrow">Préparation en cours</span>
      <h2 id="prep-title"><a href={`#/preps/${tree.id}`}>{prepTitle(tree)}</a></h2>
      <p className="target small">
        <span className="chip accent">{prepStateLabel(tree)}</span>{' '}
        {targetLine(tree.target)}
        {tree.target?.cm?.end_at && <span className="muted"> · jusqu'au {formatDay(tree.target.cm.end_at)}</span>}
      </p>
      {runs.length ? (
        <ul className="run-links" aria-label="Runs planifiées">
          {runs.map((r) => (
            <li key={r.id}>
              <a href={`#/preps/${tree.id}/run/${r.id}`}>
                <Icon name="flag" />
                <span className="run-text">
                  <strong>{r.label || `Run ${r.id}`}</strong>
                  <span className="small muted">
                    {cardName(r.candidate.uma, r.candidate.card_id, 'uma')}
                    {r.kind === 'parent' ? ' · parent' : ''}
                    {' · '}{r.veterans_total ?? r.veterans?.length ?? 0} vétéran(s)
                  </span>
                </span>
              </a>
            </li>
          ))}
        </ul>
      ) : <p className="small muted">Aucune run planifiée dans cette préparation.</p>}
      <p className="small hero-foot">
        <a href="#/preps">{others > 0 ? `${others} autre(s) préparation(s) en cours` : 'Toutes les préparations'}</a>
        <span className="muted"> · modifiée le {formatDate(tree.updated_at)}</span>
      </p>
    </section>
  );
}

function Shortcuts({ onSearch }) {
  return (
    <ul className="shortcuts" aria-label="Raccourcis">
      <li><button type="button" onClick={onSearch}><Icon name="search" />Rechercher</button></li>
      <li><a href="#/roster/veterans"><Icon name="list" />Vétérans</a></li>
      <li><a href="#/import"><Icon name="upload" />Importer</a></li>
      <li><a href="#/ref"><Icon name="book" />Référentiel</a></li>
    </ul>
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
  return (
    <section className={`card ${items.length ? 'tone-amber' : 'tone-accent'}`} aria-labelledby="alerts-title">
      <div className="card-head"><h2 id="alerts-title">Alertes</h2>
        {items.length > 0 && <span className="fb-count">{items.length}</span>}</div>
      {[notes, watch].map((l, i) => l.error && <ErrorBox key={i} error={l.error} onRetry={l.reload} />)}
      {loading && <Loading />}
      {!loading && (items.length ? (
        <ul className="alert-list">
          {items.map((it) => (
            <li key={it.key}>
              <span className={`mark ${it.tone === 'x' ? 'error' : ''}`} aria-hidden="true">{it.tone}</span>
              <div className="body">{it.text}</div>
            </li>
          ))}
        </ul>
      ) : (
        <ul className="alert-list"><li><span className="mark ok" aria-hidden="true">✓</span>
          <div className="body"><p>Aucune alerte.</p></div></li></ul>
      ))}
      {watch.data?.announcements_url && (
        <p className="small spaced"><a href={watch.data.announcements_url} target="_blank"
          rel="noreferrer noopener">Annonces officielles du jeu</a> (à lire soi-même : Paddock ne les lit pas)</p>
      )}
    </section>
  );
}

function FreshCell({ n, what, at, href }) {
  const Tag = href ? 'a' : 'div';
  return (
    <li>
      <Tag className={`cell${at ? '' : ' never'}`} href={href} title={at ? `import du ${formatDate(at)}` : undefined}>
        {n !== undefined && <span className="n">{n}</span>}
        <span className="what">{what}</span>
        <span className="when">{at ? formatAge(at) : <span className="warning">jamais importé</span>}</span>
      </Tag>
    </li>
  );
}

// Fraîcheur : roster (umas, cartes, vétérans), référentiel, documents de référence, version du jeu relevée.
function Freshness({ roster, reference, isAdmin }) {
  const docs = useLoad(() => bridge.tool('doc_sources'), []);
  const watch = useLoad(() => bridge.tool('watch_status', { limit: 1 }), []);
  const s = roster.data;
  const refAt = freshnessAt(reference.data?.freshness);
  const w = watch.data;
  return (
    <section className="card tone-link" aria-labelledby="fresh-title">
      <div className="card-head"><h2 id="fresh-title">Fraîcheur des données</h2><a href="#/import">Importer</a></div>
      {roster.error && <ErrorBox error={roster.error} onRetry={roster.reload} />}
      {reference.error && <ErrorBox error={reference.error} onRetry={reference.reload} />}
      {(roster.loading && !s) && <Loading />}
      {s && (
        <ul className="fresh-grid">
          <FreshCell n={s.umas?.count ?? 0} what="umas" at={freshnessAt(s.umas)} href="#/roster/umas" />
          <FreshCell n={s.supports?.count ?? 0} what="cartes support" at={freshnessAt(s.supports)}
            href="#/roster/supports" />
          <FreshCell n={s.veterans?.in_game ?? 0} what={`vétérans en jeu (${s.veterans?.left ?? 0} sortis)`}
            at={freshnessAt(s.veterans)} href="#/roster/veterans" />
          {reference.data && <FreshCell what="référentiel (master.mdb)" at={refAt} href="#/ref" />}
        </ul>
      )}
      {s?.last_import && (
        <p className="muted small">Dernier import : {formatDate(s.last_import.imported_at)}
          {' '}({s.last_import.origin === 'sync' ? 'script' : 'dépôt manuel'},
          {' '}{s.last_import.changes ?? 0} ligne(s) touchée(s)).</p>
      )}
      {reference.data?.freshness?.resource_version && (
        <p className="muted small">Référentiel : version {reference.data.freshness.resource_version}.</p>
      )}
      {w && (w.version ? (
        <p className="muted small">Version du jeu relevée : {w.version.app_version || '-'}
          {w.version.resource_version ? ` (ressources ${w.version.resource_version})` : ''}, vue le
          {' '}{formatDate(w.version.last_seen_at || w.version.observed_at)}.</p>
      ) : <p className="muted small">{w.enabled ? 'Aucune version du jeu relevée pour l\'instant.'
        : 'Relevé de la version du jeu désactivé sur cette instance.'}</p>)}
      <h3>Documents de référence</h3>
      {docs.error && <ErrorBox error={docs.error} onRetry={docs.reload} />}
      {docs.data && !(docs.data.documents || []).length && (
        <p className="muted small">Aucun document importé.{isAdmin
          ? <> Déclarez son adresse dans <a href="#/docs">Documents de référence</a>.</>
          : ' Un administrateur le déclare.'}</p>
      )}
      {(docs.data?.documents || []).length > 0 && (
        <ul className="rows">
          {docs.data.documents.map((d) => (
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
    </section>
  );
}

function Pins() {
  const { pins, toggle } = usePins();
  return (
    <section className="card tone-brand" aria-labelledby="pins-title">
      <div className="card-head"><h2 id="pins-title">Épinglés</h2></div>
      {pins.length === 0 ? (
        <p className="muted small">Touchez l'étoile d'un résultat de recherche ou d'une ligne de liste pour le
          retrouver ici. Les épingles restent sur cet appareil.</p>
      ) : (
        <ul className="rows">
          {pins.map((p) => (
            <li key={`${p.kind}-${p.id}`} className="item-row">
              <EntityLink kind={p.kind} id={p.id} className="item-main">
                <span className="row-head"><KindBadge kind={p.kind} /><strong>{p.label || p.id}</strong></span>
              </EntityLink>
              <button type="button" className="quick" aria-pressed="true" onClick={() => toggle(p.kind, p.id)}
                aria-label={`Retirer ${p.label || p.id} des épingles`} title="Retirer"><Icon name="star" /></button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export default function Home({ user, onSearch }) {
  const roster = useLoad(() => bridge.tool('roster_status'), []);
  const reference = useLoad(() => bridge.list('skill', {}, 0, 1), []);
  return (
    <>
      <div className="page-head">
        <div><span className="eyebrow">Accueil</span><h1>Bonjour {user.display_name || user.username}</h1></div>
      </div>
      <CurrentPrep />
      <Shortcuts onSearch={onSearch} />
      <Alerts roster={roster.data} reference={reference.data} />
      <Pins />
      <Freshness roster={roster} reference={reference} isAdmin={user.role === 'admin'} />
    </>
  );
}
