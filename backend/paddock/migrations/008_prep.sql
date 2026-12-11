-- J5 : préparations de Champions Meeting (voir docs/fr/preparations.md).
-- Un arbre par compte : préparation > candidate > run planifiée > vétérans rattachés. Suppression en cascade.
-- revision : contrôle de concurrence, +1 à chaque modification du nœud lui-même.
-- Colonnes *_json : listes ou objets validés par paddock.prep.model, texte JSON.

CREATE TABLE prep_preparations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    cm_id       INTEGER,                         -- CM du référentiel (ref_cms.id), sans clé étrangère
    target_json TEXT NOT NULL DEFAULT '{}',      -- cible libre (hippodrome, surface, distance, dates…)
    state       TEXT NOT NULL DEFAULT 'draft' CHECK (state IN ('draft', 'in_progress', 'done')),
    notes       TEXT NOT NULL DEFAULT '',
    revision    INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX idx_prep_preparations_account ON prep_preparations (account_id, updated_at);

CREATE TABLE prep_candidates (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    preparation_id INTEGER NOT NULL REFERENCES prep_preparations(id) ON DELETE CASCADE,
    card_id        INTEGER NOT NULL,
    role           TEXT NOT NULL DEFAULT '',
    style          TEXT CHECK (style IN ('front', 'pace', 'late', 'end')),
    position       INTEGER NOT NULL DEFAULT 0,
    revision       INTEGER NOT NULL DEFAULT 1,
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX idx_prep_candidates_prep ON prep_candidates (preparation_id, position);
CREATE INDEX idx_prep_candidates_account ON prep_candidates (account_id);

CREATE TABLE prep_runs (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    candidate_id      INTEGER NOT NULL REFERENCES prep_candidates(id) ON DELETE CASCADE,
    kind              TEXT NOT NULL CHECK (kind IN ('build', 'parent')),
    label             TEXT NOT NULL DEFAULT '',
    card_id           INTEGER,                   -- run parent : uma entraînée ; build : NULL (la candidate)
    scenario_id       INTEGER,
    deck_json         TEXT NOT NULL DEFAULT '[]',
    stat_targets_json TEXT NOT NULL DEFAULT '{}',
    keep_rule_json    TEXT NOT NULL DEFAULT '[]',
    purchases_json    TEXT NOT NULL DEFAULT '[]',
    parents_json      TEXT NOT NULL DEFAULT '{}',
    reasons           TEXT NOT NULL DEFAULT '',
    position          INTEGER NOT NULL DEFAULT 0,
    revision          INTEGER NOT NULL DEFAULT 1,
    created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    CHECK (kind = 'build' OR card_id IS NOT NULL)
);
CREATE INDEX idx_prep_runs_candidate ON prep_runs (candidate_id, position);
CREATE INDEX idx_prep_runs_account ON prep_runs (account_id);

-- Vétérans obtenus rattachés à une run. Le vétéran doit appartenir au même compte (clé étrangère composée).
CREATE TABLE prep_run_veterans (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    run_id           INTEGER NOT NULL REFERENCES prep_runs(id) ON DELETE CASCADE,
    trained_chara_id INTEGER NOT NULL,
    label            TEXT NOT NULL DEFAULT 'candidate' CHECK (label IN ('candidate', 'reserve', 'discarded')),
    note             TEXT NOT NULL DEFAULT '',
    revision         INTEGER NOT NULL DEFAULT 1,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    UNIQUE (run_id, trained_chara_id),
    FOREIGN KEY (account_id, trained_chara_id) REFERENCES roster_veterans (account_id, trained_chara_id)
        ON DELETE CASCADE
);
CREATE INDEX idx_prep_run_veterans_veteran ON prep_run_veterans (account_id, trained_chara_id);
