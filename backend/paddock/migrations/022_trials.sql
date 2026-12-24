-- Team Trials : équipe de 15 places et file de runs à faire, par compte (voir docs/fr/team-trials.md).
-- revision : contrôle de concurrence, +1 à chaque modification de la ligne.

-- Une ligne par place déjà remplie ou annotée ; une place sans ligne est vide (lue en révision 0).
-- trained_chara_id : vétérane du compte (négatif : saisie par capture), sans clé étrangère. Un import ne supprime
-- jamais une vétérane ; la fusion et la suppression d'une saisie par capture mettent la place à jour
-- (roster/captures.py).
CREATE TABLE trials_slots (
    account_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    category         TEXT NOT NULL CHECK (category IN ('sprint', 'mile', 'medium', 'long', 'dirt')),
    position         INTEGER NOT NULL CHECK (position BETWEEN 1 AND 3),
    trained_chara_id INTEGER,
    style            TEXT CHECK (style IN ('front', 'pace', 'late', 'end')),
    note             TEXT NOT NULL DEFAULT '',
    revision         INTEGER NOT NULL DEFAULT 1,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    PRIMARY KEY (account_id, category, position)
);

-- File des runs à faire. position : ordre posé par l'utilisateur ou par Claude, jamais calculé ; NULL pour une ligne
-- close. slot : place visée dans la catégorie, facultative. run_id : fiche de run d'une préparation du même compte
-- (contrôlé par paddock.trials.model) ; la ligne survit à la suppression de la run.
CREATE TABLE trials_queue (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    category   TEXT NOT NULL CHECK (category IN ('sprint', 'mile', 'medium', 'long', 'dirt')),
    slot       INTEGER CHECK (slot BETWEEN 1 AND 3),
    run_id     INTEGER REFERENCES prep_runs(id) ON DELETE SET NULL,
    title      TEXT NOT NULL,
    reason     TEXT NOT NULL DEFAULT '',
    state      TEXT NOT NULL DEFAULT 'todo' CHECK (state IN ('todo', 'done', 'dropped')),
    position   INTEGER,
    closed_at  TEXT,
    revision   INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    CHECK ((state = 'todo') = (position IS NOT NULL))
);
CREATE INDEX idx_trials_queue_account ON trials_queue (account_id, state, position);
CREATE INDEX idx_trials_queue_run ON trials_queue (run_id);
-- Run supprimée (directement, ou avec sa candidate ou sa préparation) : la ligne perd son lien, sa révision avance.
CREATE TRIGGER trg_trials_queue_run_removed AFTER UPDATE OF run_id ON trials_queue
WHEN OLD.run_id IS NOT NULL AND NEW.run_id IS NULL AND NEW.revision = OLD.revision
BEGIN
    UPDATE trials_queue SET revision = revision + 1, updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
    WHERE id = NEW.id;
END;
