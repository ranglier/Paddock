-- Relevés de course d'une préparation (voir docs/fr/releves-course.md) : ce que le joueur a vu en Champions Meeting,
-- écrit par Claude après lecture des images. Un arbre par compte : entrée > courses > coureuses alignées, et
-- entrée > fiches adverses > skills. Suppression en cascade depuis la préparation.
-- NULL veut dire « non relevé », partout : jamais zéro, jamais « non vu ».
-- Aucune colonne ne porte le nom ni l'identifiant d'un joueur adverse.

CREATE TABLE race_entries (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    preparation_id INTEGER NOT NULL REFERENCES prep_preparations(id) ON DELETE CASCADE,
    held_on        TEXT NOT NULL,                      -- date de l'entrée (AAAA-MM-JJ)
    label          TEXT NOT NULL DEFAULT '',           -- manche ou étiquette libre
    note           TEXT NOT NULL DEFAULT '',
    source         TEXT NOT NULL CHECK (source IN ('capture', 'video', 'story')),
    revision       INTEGER NOT NULL DEFAULT 1,         -- couvre toute l'entrée, courses et fiches comprises
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX idx_race_entries_prep ON race_entries (account_id, preparation_id, held_on);
CREATE INDEX idx_race_entries_parent ON race_entries (preparation_id);

CREATE TABLE race_results (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    entry_id       INTEGER NOT NULL REFERENCES race_entries(id) ON DELETE CASCADE,
    number         INTEGER NOT NULL,
    winner_card_id INTEGER,                            -- carte d'uma du référentiel, sans clé étrangère
    winner_style   TEXT CHECK (winner_style IN ('front', 'pace', 'late', 'end')),
    time_ms        INTEGER,
    team_won       INTEGER CHECK (team_won IN (0, 1)), -- résultat déclaré ; les places relevées le précisent
    UNIQUE (entry_id, number)
);
CREATE INDEX idx_race_results_account ON race_results (account_id);

-- Coureuses de l'équipe du joueur. trained_chara_id sans clé étrangère : une saisie par capture cède sa place à la
-- vétérane importée (paddock.roster.captures) ; card_id est gardé si la vétérane disparaît.
CREATE TABLE race_runners (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    race_id          INTEGER NOT NULL REFERENCES race_results(id) ON DELETE CASCADE,
    trained_chara_id INTEGER,
    card_id          INTEGER NOT NULL,
    place            INTEGER
);
CREATE INDEX idx_race_runners_race ON race_runners (race_id);
CREATE INDEX idx_race_runners_veteran ON race_runners (account_id, trained_chara_id);

CREATE TABLE race_opponents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    entry_id    INTEGER NOT NULL REFERENCES race_entries(id) ON DELETE CASCADE,
    race_number INTEGER,                               -- numéro d'une course de l'entrée ; NULL : non relevée
    card_id     INTEGER NOT NULL,
    style       TEXT CHECK (style IN ('front', 'pace', 'late', 'end')),
    role        TEXT NOT NULL DEFAULT 'unknown' CHECK (role IN ('ace', 'debuffer', 'unknown')),
    speed       INTEGER,
    stamina     INTEGER,
    power       INTEGER,
    guts        INTEGER,
    wiz         INTEGER,
    rank        TEXT,
    rank_score  INTEGER,
    place       INTEGER,
    scenario_id INTEGER
);
CREATE INDEX idx_race_opponents_entry ON race_opponents (entry_id);
CREATE INDEX idx_race_opponents_account ON race_opponents (account_id);

-- Skills lus sur une fiche adverse. activation NULL : non relevé, distinct de not_seen (regardé, pas vu).
CREATE TABLE race_opponent_skills (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    opponent_id INTEGER NOT NULL REFERENCES race_opponents(id) ON DELETE CASCADE,
    skill_id    INTEGER NOT NULL,
    is_unique   INTEGER NOT NULL DEFAULT 0 CHECK (is_unique IN (0, 1)),
    activation  TEXT CHECK (activation IN ('seen', 'not_seen')),
    UNIQUE (opponent_id, skill_id)
);
CREATE INDEX idx_race_opponent_skills_skill ON race_opponent_skills (account_id, skill_id);
