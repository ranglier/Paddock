-- Lien entre un scénario et ses cartes Pal ou Group, et cartes interdites par scénario (docs/fr/referentiel.md).
--
-- master.mdb ne porte aucune colonne « carte du scénario ». Règle de l'import (statut : relevé sur les données) :
-- un personnage du scénario (single_mode_special_chara) qui n'a aucune carte d'uma (card_data) est relié aux cartes
-- support de ce personnage (support_card_data.chara_id, via 'card') et aux cartes de groupe dont il est membre
-- (support_card_group, via 'group') ; une carte interdite dans ce scénario n'est pas reliée.
-- Colonnes communes import_id, updated_at, retired_at : voir 004_ref.sql.
CREATE TABLE ref_scenario_cards (
    scenario_id     INTEGER NOT NULL,
    support_card_id INTEGER NOT NULL,
    chara_id        INTEGER,
    via             TEXT,
    import_id       INTEGER NOT NULL,
    updated_at      TEXT NOT NULL,
    retired_at      TEXT,
    PRIMARY KEY (scenario_id, support_card_id)
);
CREATE INDEX ref_scenario_cards_card ON ref_scenario_cards(support_card_id);

-- single_mode_restrict_support : carte qu'on ne peut pas prendre dans ce scénario.
CREATE TABLE ref_scenario_restricted_cards (
    scenario_id     INTEGER NOT NULL,
    support_card_id INTEGER NOT NULL,
    import_id       INTEGER NOT NULL,
    updated_at      TEXT NOT NULL,
    retired_at      TEXT,
    PRIMARY KEY (scenario_id, support_card_id)
);
