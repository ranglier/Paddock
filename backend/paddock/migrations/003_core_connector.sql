-- Connecteur Claude (serveur MCP sous /mcp, autorisation OAuth 2.1 avec PKCE). Repris de Maze (migrations 015 et
-- 024), sans droits par campagne : chaque compte autorise Claude pour lui-même et ne lui ouvre que ses données.

-- Réglage de l'instance : une seule ligne. Connecteur coupé tant que l'administrateur ne l'a pas activé.
CREATE TABLE mcp_settings (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    enabled    INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
INSERT INTO mcp_settings (id) VALUES (1);

-- Client OAuth d'un compte (identifiant et secret saisis dans claude.ai) : un par compte, remplacé quand le compte
-- en génère un nouveau. Le secret n'est gardé que sous forme d'empreinte (SHA-256) : il n'est montré qu'à sa création.
CREATE TABLE mcp_clients (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id  INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    client_id   TEXT NOT NULL UNIQUE,
    secret_hash TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- Jetons délivrés à Claude (empreintes SHA-256). Valables seulement pour un compte actif dont la clé de session n'a
-- pas changé depuis l'autorisation (mot de passe changé, compte désactivé : jetons refusés).
CREATE TABLE mcp_tokens (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    client_id          INTEGER NOT NULL REFERENCES mcp_clients(id) ON DELETE CASCADE,
    session_key        TEXT NOT NULL,
    access_hash        TEXT NOT NULL UNIQUE,
    refresh_hash       TEXT NOT NULL UNIQUE,
    access_expires_at  INTEGER NOT NULL,
    refresh_expires_at INTEGER NOT NULL,
    -- Date de l'autorisation, conservée quand Claude renouvelle ses jetons.
    authorized_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    last_used_at       TEXT
);
CREATE INDEX ix_mcp_tokens_account ON mcp_tokens (account_id);

-- Journal des appels d'outils (les KEEP_LOG plus récents sont gardés, core/connector.py).
CREATE TABLE mcp_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    account_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    tool       TEXT NOT NULL,
    target     TEXT NOT NULL DEFAULT '',
    ok         INTEGER NOT NULL DEFAULT 1,
    detail     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX ix_mcp_log_account ON mcp_log (account_id, id);
