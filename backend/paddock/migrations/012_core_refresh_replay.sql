-- Rejeu des jetons de rafraîchissement du connecteur (revue de sécurité, A5). Un jeton de rafraîchissement ne sert
-- qu'une fois (core/connector.py) ; son empreinte est gardée ici jusqu'à son échéance. S'il revient, il a été copié :
-- tous les jetons de ce client pour ce compte sont révoqués (OAuth 2.1, rotation avec détection du rejeu).
CREATE TABLE mcp_refresh_consumed (
    refresh_hash TEXT PRIMARY KEY,
    account_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    client_id    INTEGER NOT NULL REFERENCES mcp_clients(id) ON DELETE CASCADE,
    expires_at   INTEGER NOT NULL
);
CREATE INDEX ix_mcp_refresh_consumed_expires ON mcp_refresh_consumed (expires_at);
