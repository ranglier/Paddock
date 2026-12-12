-- Sources des textes de référence (docs/fr/connaissance.md) : adresses déclarées par un administrateur, vérifiées
-- périodiquement par knowledge/fetch.py. Communes à l'instance. Le titre est celui des sections importées
-- (knowledge_notes.doc_title) : une source par document.
-- last_status : ok (texte changé et importé), unchanged (empreinte identique, rien réimporté), error.

CREATE TABLE doc_sources (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    title             TEXT NOT NULL UNIQUE,
    url               TEXT NOT NULL,
    -- Adresse effectivement appelée (lien Google Docs ramené à son export texte).
    fetch_url         TEXT NOT NULL,
    interval_days     INTEGER NOT NULL DEFAULT 7 CHECK (interval_days >= 1),
    enabled           INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    last_checked_at   TEXT,
    last_changed_at   TEXT,
    content_sha256    TEXT,
    content_size      INTEGER,
    last_status       TEXT CHECK (last_status IN ('ok', 'unchanged', 'error')),
    last_error        TEXT,
    next_due_at       TEXT,
    retry_after_until TEXT,
    -- Version donnée au dernier import (date de la récupération) et date la plus récente du journal des
    -- modifications du document, si elle a pu être lue.
    doc_version       TEXT,
    changelog_date    TEXT,
    created_by        INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE INDEX idx_doc_sources_due ON doc_sources(enabled, next_due_at);
