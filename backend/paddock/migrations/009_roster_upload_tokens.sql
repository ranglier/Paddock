-- Jeton d'envoi du roster (roster/tokens.py) : un par compte, propre à l'envoi des fichiers d'export (script de
-- synchronisation), distinct des jetons OAuth du connecteur. Il ne donne accès qu'à POST /api/roster/preview et
-- POST /api/roster/upload. Gardé sous forme d'empreinte (SHA-256) : montré une seule fois, à sa création ; en créer
-- un nouveau remplace l'ancien. Révoqué par le compte, par un changement de mot de passe, une désactivation, et
-- supprimé avec le compte.

CREATE TABLE roster_upload_tokens (
    account_id   INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    token_hash   TEXT NOT NULL UNIQUE,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    last_used_at TEXT
);
