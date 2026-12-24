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

-- Liste event_skills des cartes où event_skills_en l'a remplacée : gardée pour comparaison, jamais servie (le sens de
-- event_skills_en n'est pas établi).
CREATE TABLE ref_support_card_event_skills_replaced (
    support_card_id INTEGER NOT NULL,
    skill_id        INTEGER NOT NULL,
    PRIMARY KEY (support_card_id, skill_id)
);

-- Une ligne par jeu de données lu (empreinte nouvelle, ou nouvelle version du lecteur). Dates des essais, échéance et
-- dernière erreur : watch_schedule, tâche « event_skills:gametora ». reader_version : règles de lecture appliquées
-- (READER_VERSION) ; pairs : couples lus, connus ou non ; unreadable : cartes du jeu de données non lues ; kept et
-- discarded : couples gardés, couples et cartes écartés, tenus à jour par les imports du référentiel.
CREATE TABLE ref_event_skill_reads (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    read_at        TEXT NOT NULL,
    manifest_hash  TEXT NOT NULL,
    reader_version INTEGER NOT NULL,
    pairs          INTEGER NOT NULL,
    unreadable     INTEGER NOT NULL DEFAULT 0,
    kept           INTEGER NOT NULL DEFAULT 0,
    discarded      INTEGER NOT NULL DEFAULT 0
);

-- Dernier essai (une seule ligne) : décide de l'attente avant le suivant. Écrite avant l'appel (outcome « started »),
-- dans la transaction qui réserve l'échéance : le plafond tient entre processus.
CREATE TABLE ref_event_skill_attempt (
    id             INTEGER PRIMARY KEY CHECK (id = 1),
    reader_version INTEGER NOT NULL,
    outcome        TEXT NOT NULL CHECK (outcome IN ('started', 'ok', 'format', 'http', 'network', 'database'))
);
