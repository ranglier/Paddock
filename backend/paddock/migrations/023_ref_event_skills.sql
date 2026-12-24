-- Skills que les événements d'une carte support peuvent donner en indice (docs/fr/referentiel.md, « Skills
-- d'événements »). master.mdb ne les relie pas à la carte : relevé du jeu de données public « support-cards » de
-- GameTora par ref/event_skills.py. Commun à l'instance, aucune donnée de compte.
-- source_field : champ du jeu de données qui a servi pour la carte.

CREATE TABLE ref_support_card_event_skills (
    support_card_id INTEGER NOT NULL,
    skill_id        INTEGER NOT NULL,
    source_field    TEXT NOT NULL CHECK (source_field IN ('event_skills', 'event_skills_en')),
    PRIMARY KEY (support_card_id, skill_id)
);
CREATE INDEX idx_ref_event_skills_skill ON ref_support_card_event_skills (skill_id);

-- Couples écartés, carte ou skill absent du référentiel : jamais servis. Ils rejoignent la table du dessus quand un
-- import de master.mdb apporte la carte et le skill, sans nouvel appel.
CREATE TABLE ref_support_card_event_skills_unknown (
    support_card_id INTEGER NOT NULL,
    skill_id        INTEGER NOT NULL,
    source_field    TEXT NOT NULL CHECK (source_field IN ('event_skills', 'event_skills_en')),
    PRIMARY KEY (support_card_id, skill_id)
);

-- Une ligne par jeu de données lu (empreinte nouvelle). Dates des essais, échéance et dernière erreur : watch_schedule,
-- tâche « event_skills:gametora ». unreadable : cartes du jeu de données non lues ; kept et discarded : couples gardés,
-- couples et cartes écartés, tenus à jour par les imports du référentiel.
CREATE TABLE ref_event_skill_reads (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    read_at       TEXT NOT NULL,
    manifest_hash TEXT NOT NULL,
    unreadable    INTEGER NOT NULL DEFAULT 0,
    kept          INTEGER NOT NULL DEFAULT 0,
    discarded     INTEGER NOT NULL DEFAULT 0
);
