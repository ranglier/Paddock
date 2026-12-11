-- Roster d'un compte, alimenté par l'import des exports d'umadump (voir docs/fr/roster.md).
-- Identifiants du jeu stockés tels quels ; leur traduction en noms relève du référentiel (tables ref_*).
-- L'identifiant du compte de jeu de l'utilisateur n'est jamais stocké. Celui d'un prêteur de parent l'est
-- (roster_veteran_ancestors.lender_viewer_id), visible du seul compte concerné.
-- Dates du jeu (obtained_at, created_at) : heure de l'export, au format ISO sans fuseau (fuseau non vérifié).
-- Dates de Paddock (imported_at, updated_at, left_at…) : ISO 8601 en UTC.

-- Journal des imports. Empreintes SHA-256 des fichiers reçus ; NULL pour une famille absente de l'envoi.
CREATE TABLE roster_imports (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    imported_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    origin         TEXT NOT NULL CHECK (origin IN ('sync', 'manual')),
    card_sha256    TEXT,
    support_sha256 TEXT,
    trained_sha256 TEXT,
    summary        TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX idx_roster_imports_account ON roster_imports (account_id, imported_at);

CREATE TABLE roster_umas (
    account_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    card_id      INTEGER NOT NULL,
    rarity       INTEGER NOT NULL,              -- étoiles
    talent_level INTEGER NOT NULL,              -- niveau d'éveil
    obtained_at  TEXT NOT NULL,
    skills       TEXT NOT NULL DEFAULT '[]',    -- skill_data_array : [[skill_id, niveau], …]
    source       TEXT NOT NULL DEFAULT 'umadump',
    import_id    INTEGER,
    updated_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    PRIMARY KEY (account_id, card_id)
);

CREATE TABLE roster_supports (
    account_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    support_card_id   INTEGER NOT NULL,
    limit_break_count INTEGER NOT NULL,
    level             INTEGER NOT NULL,
    max_level         INTEGER NOT NULL,
    exp               INTEGER NOT NULL,
    stock             INTEGER NOT NULL DEFAULT 0,
    favorite          INTEGER NOT NULL DEFAULT 0,
    obtained_at       TEXT NOT NULL,
    source            TEXT NOT NULL DEFAULT 'umadump',
    import_id         INTEGER,
    updated_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    PRIMARY KEY (account_id, support_card_id)
);

-- Vétérans : jamais supprimés par un import. Absent d'un nouvel export : left_at renseigné ; réapparu : remis à NULL.
CREATE TABLE roster_veterans (
    account_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    trained_chara_id INTEGER NOT NULL,
    card_id          INTEGER NOT NULL,
    speed            INTEGER NOT NULL,
    stamina          INTEGER NOT NULL,
    power            INTEGER NOT NULL,
    wiz              INTEGER NOT NULL,
    guts             INTEGER NOT NULL,
    apt_turf         INTEGER NOT NULL,
    apt_dirt         INTEGER NOT NULL,
    apt_short        INTEGER NOT NULL,
    apt_mile         INTEGER NOT NULL,
    apt_middle       INTEGER NOT NULL,
    apt_long         INTEGER NOT NULL,
    apt_front        INTEGER NOT NULL,
    apt_pace         INTEGER NOT NULL,
    apt_late         INTEGER NOT NULL,
    apt_end          INTEGER NOT NULL,
    running_style    INTEGER NOT NULL,
    rank             INTEGER NOT NULL,
    rank_score       INTEGER NOT NULL,
    chara_grade      INTEGER NOT NULL,
    rarity           INTEGER NOT NULL,
    talent_level     INTEGER NOT NULL,
    scenario_id      INTEGER NOT NULL,
    fans             INTEGER NOT NULL,
    wins             INTEGER NOT NULL,
    locked           INTEGER NOT NULL DEFAULT 0,
    created_at       TEXT NOT NULL,
    fingerprint      TEXT NOT NULL,
    first_seen_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    left_at          TEXT,
    source           TEXT NOT NULL DEFAULT 'umadump',
    import_id        INTEGER,
    updated_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    PRIMARY KEY (account_id, trained_chara_id)
);
CREATE INDEX idx_roster_veterans_card ON roster_veterans (account_id, card_id);

-- Tables filles : remplacées en bloc quand l'empreinte du vétéran change.
CREATE TABLE roster_veteran_skills (
    account_id       INTEGER NOT NULL,
    trained_chara_id INTEGER NOT NULL,
    skill_id         INTEGER NOT NULL,
    level            INTEGER NOT NULL,
    PRIMARY KEY (account_id, trained_chara_id, skill_id),
    FOREIGN KEY (account_id, trained_chara_id) REFERENCES roster_veterans (account_id, trained_chara_id)
        ON DELETE CASCADE
);
CREATE INDEX idx_roster_veteran_skills_skill ON roster_veteran_skills (account_id, skill_id);

-- Facteurs (étincelles) : position_id 0 pour le vétéran lui-même, 10 à 22 pour ses ancêtres.
CREATE TABLE roster_veteran_factors (
    account_id       INTEGER NOT NULL,
    trained_chara_id INTEGER NOT NULL,
    position_id      INTEGER NOT NULL CHECK (position_id IN (0, 10, 11, 12, 20, 21, 22)),
    factor_id        INTEGER NOT NULL,
    level            INTEGER NOT NULL,
    PRIMARY KEY (account_id, trained_chara_id, position_id, factor_id),
    FOREIGN KEY (account_id, trained_chara_id) REFERENCES roster_veterans (account_id, trained_chara_id)
        ON DELETE CASCADE
);
CREATE INDEX idx_roster_veteran_factors_factor ON roster_veteran_factors (account_id, factor_id);

-- Lignée : 10 et 20 les parents, 11 et 12 les parents de 10, 21 et 22 ceux de 20.
CREATE TABLE roster_veteran_ancestors (
    account_id       INTEGER NOT NULL,
    trained_chara_id INTEGER NOT NULL,
    position_id      INTEGER NOT NULL CHECK (position_id IN (10, 11, 12, 20, 21, 22)),
    card_id          INTEGER NOT NULL,
    rank             INTEGER NOT NULL,
    rarity           INTEGER NOT NULL,
    talent_level     INTEGER NOT NULL,
    lender_viewer_id INTEGER,
    PRIMARY KEY (account_id, trained_chara_id, position_id),
    FOREIGN KEY (account_id, trained_chara_id) REFERENCES roster_veterans (account_id, trained_chara_id)
        ON DELETE CASCADE
);

-- Victoires (win_saddle_id_array) : position_id 0 pour le vétéran, 10 à 22 pour ses ancêtres.
CREATE TABLE roster_veteran_saddles (
    account_id       INTEGER NOT NULL,
    trained_chara_id INTEGER NOT NULL,
    position_id      INTEGER NOT NULL CHECK (position_id IN (0, 10, 11, 12, 20, 21, 22)),
    saddle_id        INTEGER NOT NULL,
    PRIMARY KEY (account_id, trained_chara_id, position_id, saddle_id),
    FOREIGN KEY (account_id, trained_chara_id) REFERENCES roster_veterans (account_id, trained_chara_id)
        ON DELETE CASCADE
);

-- Deck de cartes support utilisé pendant la run (slot : champ position de l'export, 1 à 6).
CREATE TABLE roster_veteran_deck (
    account_id        INTEGER NOT NULL,
    trained_chara_id  INTEGER NOT NULL,
    slot              INTEGER NOT NULL,
    support_card_id   INTEGER NOT NULL,
    limit_break_count INTEGER NOT NULL,
    exp               INTEGER NOT NULL,
    PRIMARY KEY (account_id, trained_chara_id, slot),
    FOREIGN KEY (account_id, trained_chara_id) REFERENCES roster_veterans (account_id, trained_chara_id)
        ON DELETE CASCADE
);

-- Annotations : saisies dans Paddock, jamais touchées par un import. Sans clé étrangère vers roster_veterans.
-- prep_id : rattachement facultatif à une préparation (clé étrangère ajoutée avec le domaine prep).
CREATE TABLE roster_veteran_notes (
    account_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    trained_chara_id INTEGER NOT NULL,
    keep_parent      INTEGER NOT NULL DEFAULT 0,
    candidate        INTEGER NOT NULL DEFAULT 0,
    reserve          INTEGER NOT NULL DEFAULT 0,
    note             TEXT NOT NULL DEFAULT '',
    prep_id          INTEGER,
    updated_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    PRIMARY KEY (account_id, trained_chara_id)
);
