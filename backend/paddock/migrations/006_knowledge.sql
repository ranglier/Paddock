-- Base de connaissance (J4, cadrage section 4.3) : une table de notes à trois niveaux.
--   source : section d'un texte de référence (importée, commune à l'instance) ;
--   fact   : affirmation rattachée à des objets du jeu ;
--   rule   : règle de travail validée par le joueur.
-- account_id NULL : note commune à l'instance ; sinon note propre au compte.
-- Valeurs internes en anglais, libellés français dans paddock.knowledge.model.

CREATE TABLE knowledge_notes (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    level          TEXT NOT NULL CHECK (level IN ('source', 'fact', 'rule')),
    account_id     INTEGER REFERENCES users(id) ON DELETE CASCADE,
    title          TEXT NOT NULL DEFAULT '',
    body           TEXT NOT NULL,
    source_label   TEXT NOT NULL DEFAULT '',
    source_url     TEXT,
    source_date    TEXT,
    status         TEXT NOT NULL CHECK (status IN ('verified_in_game', 'document', 'guide', 'heuristic')),
    state          TEXT NOT NULL DEFAULT 'validated'
                   CHECK (state IN ('to_validate', 'validated', 'to_fix', 'stale')),
    author         TEXT NOT NULL CHECK (author IN ('player', 'claude', 'import')),
    -- Sections de source : document, version, chemin de titres (liste JSON), clé stable et empreinte du texte.
    doc_title      TEXT,
    doc_version    TEXT,
    section_path   TEXT NOT NULL DEFAULT '',
    section_key    TEXT,
    content_hash   TEXT,
    position       INTEGER,
    -- Fait tiré d'une section de source : signalé à revoir quand la section change.
    source_note_id INTEGER REFERENCES knowledge_notes(id) ON DELETE SET NULL,
    -- Signalement « à revoir » posé par l'hygiène (changement du référentiel, d'une source) ; effacé par une revue.
    review_reason  TEXT,
    review_flagged_at TEXT,
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    reviewed_at    TEXT,
    CHECK ((level = 'source') = (section_key IS NOT NULL)),
    CHECK (level <> 'source' OR account_id IS NULL)
);

CREATE INDEX idx_knowledge_notes_account ON knowledge_notes(account_id, level);
CREATE UNIQUE INDEX idx_knowledge_notes_section ON knowledge_notes(doc_title, section_key) WHERE level = 'source';
CREATE INDEX idx_knowledge_notes_source_note ON knowledge_notes(source_note_id);

-- Rattachements d'une note : type d'objet et identifiant du jeu (ou clé libre), en texte.
CREATE TABLE knowledge_links (
    note_id     INTEGER NOT NULL REFERENCES knowledge_notes(id) ON DELETE CASCADE,
    object_type TEXT NOT NULL
                CHECK (object_type IN ('skill', 'uma', 'support_card', 'track', 'cm', 'general')),
    object_key  TEXT NOT NULL,
    PRIMARY KEY (note_id, object_type, object_key)
);

CREATE INDEX idx_knowledge_links_object ON knowledge_links(object_type, object_key);

-- Recherche plein texte (FTS5, présent dans le sqlite3 de Python 3.13), index tenu par déclencheurs.
CREATE VIRTUAL TABLE knowledge_notes_fts USING fts5(
    title, section_path, body,
    content = 'knowledge_notes', content_rowid = 'id',
    tokenize = 'unicode61 remove_diacritics 2'
);

CREATE TRIGGER trg_knowledge_notes_fts_insert AFTER INSERT ON knowledge_notes BEGIN
    INSERT INTO knowledge_notes_fts (rowid, title, section_path, body)
    VALUES (NEW.id, NEW.title, NEW.section_path, NEW.body);
END;

CREATE TRIGGER trg_knowledge_notes_fts_delete AFTER DELETE ON knowledge_notes BEGIN
    INSERT INTO knowledge_notes_fts (knowledge_notes_fts, rowid, title, section_path, body)
    VALUES ('delete', OLD.id, OLD.title, OLD.section_path, OLD.body);
END;

CREATE TRIGGER trg_knowledge_notes_fts_update AFTER UPDATE OF title, section_path, body ON knowledge_notes BEGIN
    INSERT INTO knowledge_notes_fts (knowledge_notes_fts, rowid, title, section_path, body)
    VALUES ('delete', OLD.id, OLD.title, OLD.section_path, OLD.body);
    INSERT INTO knowledge_notes_fts (rowid, title, section_path, body)
    VALUES (NEW.id, NEW.title, NEW.section_path, NEW.body);
END;
