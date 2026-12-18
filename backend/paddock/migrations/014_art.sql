-- Illustrations des umas et des cartes support (docs/fr/images.md) : état du cache d'images gardé dans le volume de
-- données (<données>/art/), jamais dans la base ni dans le dépôt. Communes à l'instance, sans donnée de compte.

-- Réglage et état de l'instance : interrupteur, pause globale (Retry-After ou échecs répétés), dernière erreur.
-- pause_reason : retry_after (le service a demandé d'attendre) ou failures (échecs consécutifs).
CREATE TABLE art_settings (
    id                   INTEGER PRIMARY KEY CHECK (id = 1),
    enabled              INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    paused_until         TEXT,
    pause_reason         TEXT CHECK (pause_reason IN ('retry_after', 'failures')),
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_error           TEXT,
    last_error_at        TEXT,
    last_success_at      TEXT,
    updated_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
INSERT INTO art_settings (id) VALUES (1);

-- Une ligne par image demandée à la source. status : ok (fichier en cache), missing (absente de la source, pas
-- redemandée avant retry_at), failed (échec, nouvel essai après retry_at). Le fichier fait foi : présent, il est
-- servi quel que soit l'état noté ici.
CREATE TABLE art_images (
    kind       TEXT NOT NULL CHECK (kind IN ('uma', 'support_card')),
    ref_id     INTEGER NOT NULL,
    variant    TEXT NOT NULL CHECK (variant IN ('thumb', 'full')),
    status     TEXT NOT NULL CHECK (status IN ('ok', 'missing', 'failed')),
    size       INTEGER,
    checked_at TEXT NOT NULL,
    retry_at   TEXT,
    error      TEXT,
    attempts   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (kind, ref_id, variant)
);
CREATE INDEX idx_art_images_status ON art_images (status);

-- Téléchargements tentés (plafonds par minute et par jour de l'instance) ; purgés au-delà d'un jour par le code.
CREATE TABLE art_downloads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL
);
CREATE INDEX idx_art_downloads_at ON art_downloads (at);
