-- Lien de dépôt demandé par Claude (outil request_upload, roster/depot.py ; repris de la migration 035 de Maze) :
-- Claude ne peut pas transmettre les fichiers d'export joints à la conversation ; il crée un ticket et donne au
-- joueur un lien vers une page de Paddock (/depot/<jeton>) où celui-ci dépose les fichiers, importés dans le compte
-- du jeton du connecteur. Claude interroge ensuite le ticket pour connaître le résultat.
--
-- Jeton conservé haché (SHA-256) ; lien valable 10 minutes, à usage unique. processing : dépôt en cours (un second
-- dépôt simultané est refusé) ; un dépôt refusé (fichier mal formé) rend le ticket au joueur (pending).
-- result : résumé de l'import (JSON). Tickets supprimés un jour après leur échéance, à la création d'un ticket.

CREATE TABLE upload_tickets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash  TEXT NOT NULL UNIQUE,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    expires_at  INTEGER NOT NULL,
    state       TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'processing', 'used', 'expired')),
    result      TEXT,
    used_at     TEXT
);
CREATE INDEX ix_upload_tickets_account ON upload_tickets (account_id);
CREATE INDEX ix_upload_tickets_expires ON upload_tickets (expires_at);
