-- Vétéranes saisies depuis une capture d'écran (voir docs/fr/roster.md, « Vétéranes saisies par capture »).
-- La vétérane provisoire est une ligne de roster_veterans du compte, source = 'capture', d'identifiant négatif
-- (jamais un identifiant du jeu, toujours positif) : annotations, rattachements de préparation et lectures la
-- traitent comme un vétéran. Les champs qu'une capture ne montre pas (lignée, facteurs, deck, victoires, fans,
-- rang, style retenu, rareté, éveil, scénario si inconnu) ne sont pas renseignés : tables filles vides, colonnes à 0,
-- lues comme « inconnu » pour source = 'capture'.
-- Cette table porte ce qui est propre à la saisie. id : compteur jamais réutilisé ; trained_chara_id = -id.
CREATE TABLE roster_veteran_captures (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    trained_chara_id  INTEGER NOT NULL CHECK (trained_chara_id < 0),
    captured_at       TEXT NOT NULL,                       -- date de la capture (AAAA-MM-JJ), donnée par Claude
    state             TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'unmatched', 'ambiguous')),
    checked_import_id INTEGER,                             -- dernier import qui l'a cherchée sans la remplacer
    checked_at        TEXT,
    matches           TEXT NOT NULL DEFAULT '[]',          -- état ambiguous : vétérans importés de même signature
    revision          INTEGER NOT NULL DEFAULT 1,
    created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    UNIQUE (account_id, trained_chara_id),
    FOREIGN KEY (account_id, trained_chara_id) REFERENCES roster_veterans (account_id, trained_chara_id)
        ON DELETE CASCADE
);
CREATE INDEX idx_roster_veteran_captures_account ON roster_veteran_captures (account_id, state);
