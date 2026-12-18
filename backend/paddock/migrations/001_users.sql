-- Comptes utilisateurs. Repris de Maze (migrations 003, 007 et 030), sans les campagnes.
-- Chaque compte Paddock correspond à un compte de jeu : les tables « par compte » portent
-- account_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE.

CREATE TABLE users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name  TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('admin', 'user')),
    active        INTEGER NOT NULL DEFAULT 1,
    -- Incrémenté à chaque changement de mot de passe : invalide les sessions ouvertes.
    session_epoch INTEGER NOT NULL DEFAULT 0,
    session_key   TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    last_login_at TEXT
);

CREATE TRIGGER trg_users_new_session_key AFTER INSERT ON users WHEN NEW.session_key = '' BEGIN
    UPDATE users SET session_key = lower(hex(randomblob(16))) WHERE id = NEW.id;
END;

CREATE TRIGGER trg_users_rotate_session_key AFTER UPDATE OF session_epoch ON users BEGIN
    UPDATE users SET session_key = lower(hex(randomblob(16))) WHERE id = NEW.id;
END;
