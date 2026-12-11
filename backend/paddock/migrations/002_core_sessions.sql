-- Sessions et limitation des tentatives de connexion. Repris de Maze (migration 029).
-- Les sessions elles-mêmes sont des cookies signés : elles sont invalidées par users.session_epoch et
-- users.session_key (migration 001), sans table.

-- Adresses qui se sont connectées à un compte par mot de passe (connexion, autorisation du connecteur Claude) : une
-- adresse connue a sa propre file d'essais pour ce compte (core/throttle.py), qu'un flot d'essais venu d'ailleurs ne
-- retarde ni ne refuse. 30 jours après la dernière connexion réussie, 32 adresses par compte au plus.
CREATE TABLE login_addresses (
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    address       TEXT NOT NULL,
    last_login_at TEXT NOT NULL,
    PRIMARY KEY (user_id, address)
);
CREATE INDEX ix_login_addresses_last ON login_addresses(last_login_at);
