-- Veille des changements du jeu (J6) : versions observées, alertes, planification, journal des appels sortants.
-- Tables communes à l'instance (aucune donnée de compte).

-- Une ligne par version distincte observée ; last_seen_at avance à chaque relevé identique.
CREATE TABLE watch_versions (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    region           TEXT NOT NULL CHECK (region IN ('global', 'jp')),
    app_version      TEXT NOT NULL,
    resource_version TEXT NOT NULL,
    -- updated_at annoncé par la source (uma.moe), tel quel.
    announced_at     TEXT,
    observed_at      TEXT NOT NULL,
    last_seen_at     TEXT NOT NULL
);
CREATE INDEX idx_watch_versions_region ON watch_versions (region, id);

-- kind : game_version_changed, reference_changed (liste ouverte, documentée dans docs/fr/veille.md).
CREATE TABLE watch_alerts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    detail     TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(detail)),
    state      TEXT NOT NULL DEFAULT 'new' CHECK (state IN ('new', 'seen', 'done')),
    state_at   TEXT,
    state_by   INTEGER REFERENCES users(id) ON DELETE SET NULL,
    -- Tentative de notification faite (réussie ou non) : une alerte n'est jamais notifiée deux fois.
    notified_at TEXT
);
CREATE INDEX idx_watch_alerts_state ON watch_alerts (state, id);

-- État d'une tâche planifiée (task : « version:global »…).
CREATE TABLE watch_schedule (
    task              TEXT PRIMARY KEY,
    last_attempt_at   TEXT,
    last_success_at   TEXT,
    next_due_at       TEXT,
    last_error        TEXT,
    retry_after_until TEXT
);

-- Journal des appels sortants : route sans paramètre ni secret. Purgé au-delà de 2000 lignes
-- (valeur reprise par OUTBOUND_LOG_MAX dans watch/http.py).
CREATE TABLE outbound_calls (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    called_at   TEXT NOT NULL,
    service     TEXT NOT NULL,
    route       TEXT NOT NULL,
    status      INTEGER,
    duration_ms INTEGER NOT NULL,
    error       TEXT
);
CREATE INDEX idx_outbound_calls_service ON outbound_calls (service, route, called_at);

CREATE TRIGGER trg_outbound_calls_purge AFTER INSERT ON outbound_calls BEGIN
    DELETE FROM outbound_calls WHERE id <= NEW.id - 2000;
END;
