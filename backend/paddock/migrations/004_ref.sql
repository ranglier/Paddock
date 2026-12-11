-- J2 : référentiel du jeu, lu dans master.mdb (voir docs/fr/referentiel.md).
--
-- Clés primaires : identifiants du jeu. Colonnes communes à chaque table ref_* :
--   import_id   dernier import qui a ajouté ou modifié la ligne ;
--   updated_at  date de ce changement ;
--   retired_at  date de l'import où la ligne a disparu de master.mdb (NULL tant qu'elle y est).
-- Une ligne n'est jamais supprimée par l'import : elle est marquée retirée.

CREATE TABLE ref_imports (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    imported_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    source_sha256    TEXT NOT NULL,
    source_size      INTEGER NOT NULL,
    resource_version TEXT,
    duration_ms      INTEGER NOT NULL DEFAULT 0,
    summary          TEXT NOT NULL DEFAULT '{}',
    warnings         TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE ref_characters (
    id          INTEGER PRIMARY KEY,
    name        TEXT,
    birth_year  INTEGER,
    birth_month INTEGER,
    birth_day   INTEGER,
    start_at    TEXT,
    import_id   INTEGER NOT NULL,
    updated_at  TEXT NOT NULL,
    retired_at  TEXT
);
CREATE INDEX ref_characters_name ON ref_characters(name);

CREATE TABLE ref_uma_cards (
    id                INTEGER PRIMARY KEY,
    chara_id          INTEGER,
    name              TEXT,
    title             TEXT,
    default_rarity    INTEGER,
    limited_chara     INTEGER,
    running_style     INTEGER,
    talent_speed      INTEGER,
    talent_stamina    INTEGER,
    talent_power      INTEGER,
    talent_guts       INTEGER,
    talent_wiz        INTEGER,
    apt_short         INTEGER,
    apt_mile          INTEGER,
    apt_medium        INTEGER,
    apt_long          INTEGER,
    apt_front         INTEGER,
    apt_pace          INTEGER,
    apt_late          INTEGER,
    apt_end           INTEGER,
    apt_turf          INTEGER,
    apt_dirt          INTEGER,
    unique_skill_id   INTEGER,
    import_id         INTEGER NOT NULL,
    updated_at        TEXT NOT NULL,
    retired_at        TEXT
);
CREATE INDEX ref_uma_cards_chara ON ref_uma_cards(chara_id);
CREATE INDEX ref_uma_cards_name ON ref_uma_cards(name);
CREATE INDEX ref_uma_cards_unique ON ref_uma_cards(unique_skill_id);

-- Une ligne par carte et par nombre d'étoiles (card_rarity_data) : stats de base, plafonds, niveau de l'unique.
CREATE TABLE ref_uma_card_rarities (
    card_id            INTEGER NOT NULL,
    rarity             INTEGER NOT NULL,
    unique_skill_id    INTEGER,
    unique_skill_level INTEGER,
    speed              INTEGER,
    stamina            INTEGER,
    power              INTEGER,
    guts               INTEGER,
    wiz                INTEGER,
    max_speed          INTEGER,
    max_stamina        INTEGER,
    max_power          INTEGER,
    max_guts           INTEGER,
    max_wiz            INTEGER,
    import_id          INTEGER NOT NULL,
    updated_at         TEXT NOT NULL,
    retired_at         TEXT,
    PRIMARY KEY (card_id, rarity)
);

-- Skills propres d'une carte d'uma (available_skill_set) et rang requis (need_rank).
CREATE TABLE ref_uma_card_skills (
    card_id    INTEGER NOT NULL,
    skill_id   INTEGER NOT NULL,
    need_rank  INTEGER,
    import_id  INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    retired_at TEXT,
    PRIMARY KEY (card_id, skill_id)
);
CREATE INDEX ref_uma_card_skills_skill ON ref_uma_card_skills(skill_id);

-- required_* : valeurs de running_style, distance_type, ground_type exigées par toutes les branches de la
-- condition (liste séparée par des virgules) ; NULL si la condition n'en exige pas. Dérivé à l'import.
CREATE TABLE ref_skills (
    id                 INTEGER PRIMARY KEY,
    name               TEXT,
    description        TEXT,
    rarity             INTEGER,
    group_id           INTEGER,
    grade_value        INTEGER,
    skill_category     INTEGER,
    tag_id             TEXT,
    icon_id            INTEGER,
    unique_skill_id_1  INTEGER,
    unique_skill_id_2  INTEGER,
    is_general_skill   INTEGER,
    need_skill_point   INTEGER,
    required_styles    TEXT,
    required_distances TEXT,
    required_grounds   TEXT,
    start_at           TEXT,
    end_at             TEXT,
    import_id          INTEGER NOT NULL,
    updated_at         TEXT NOT NULL,
    retired_at         TEXT
);
CREATE INDEX ref_skills_name ON ref_skills(name);
CREATE INDEX ref_skills_rarity ON ref_skills(rarity);
CREATE INDEX ref_skills_group ON ref_skills(group_id);

-- Un bloc de déclenchement par ligne (condition_1 / condition_2). Durées en dix-millièmes de seconde (brutes).
CREATE TABLE ref_skill_conditions (
    skill_id      INTEGER NOT NULL,
    idx           INTEGER NOT NULL,
    precondition  TEXT,
    condition     TEXT,
    duration_raw  INTEGER,
    cooldown_raw  INTEGER,
    import_id     INTEGER NOT NULL,
    updated_at    TEXT NOT NULL,
    retired_at    TEXT,
    PRIMARY KEY (skill_id, idx)
);

-- Un effet par ligne : bloc idx, emplacement slot (1 à 3). Valeur brute (à diviser par 10000).
CREATE TABLE ref_skill_effects (
    skill_id                 INTEGER NOT NULL,
    idx                      INTEGER NOT NULL,
    slot                     INTEGER NOT NULL,
    ability_type             INTEGER,
    value_raw                INTEGER,
    value_usage              INTEGER,
    value_level_usage        INTEGER,
    additional_activate_type INTEGER,
    target_type              INTEGER,
    target_value             INTEGER,
    import_id                INTEGER NOT NULL,
    updated_at               TEXT NOT NULL,
    retired_at               TEXT,
    PRIMARY KEY (skill_id, idx, slot)
);
CREATE INDEX ref_skill_effects_type ON ref_skill_effects(ability_type);

CREATE TABLE ref_support_cards (
    id                INTEGER PRIMARY KEY,
    chara_id          INTEGER,
    name              TEXT,
    title             TEXT,
    rarity            INTEGER,
    support_card_type INTEGER,
    command_type      INTEGER,
    command_id        INTEGER,
    type_label        TEXT,
    effect_table_id   INTEGER,
    unique_effect_id  INTEGER,
    skill_set_id      INTEGER,
    start_at          TEXT,
    import_id         INTEGER NOT NULL,
    updated_at        TEXT NOT NULL,
    retired_at        TEXT
);
CREATE INDEX ref_support_cards_chara ON ref_support_cards(chara_id);
CREATE INDEX ref_support_cards_name ON ref_support_cards(name);
CREATE INDEX ref_support_cards_type ON ref_support_cards(command_id);

-- Paliers bruts de support_card_effect_table, -1 (non défini) stocké en NULL. Aucune interpolation.
CREATE TABLE ref_support_card_effects (
    effect_table_id INTEGER NOT NULL,
    effect_type     INTEGER NOT NULL,
    effect_name     TEXT,
    init            INTEGER,
    lv5             INTEGER,
    lv10            INTEGER,
    lv15            INTEGER,
    lv20            INTEGER,
    lv25            INTEGER,
    lv30            INTEGER,
    lv35            INTEGER,
    lv40            INTEGER,
    lv45            INTEGER,
    lv50            INTEGER,
    import_id       INTEGER NOT NULL,
    updated_at      TEXT NOT NULL,
    retired_at      TEXT,
    PRIMARY KEY (effect_table_id, effect_type)
);

CREATE TABLE ref_support_card_unique_effects (
    id           INTEGER PRIMARY KEY,
    name         TEXT,
    unlock_level INTEGER,
    type_0       INTEGER,
    values_0     TEXT,
    type_1       INTEGER,
    values_1     TEXT,
    import_id    INTEGER NOT NULL,
    updated_at   TEXT NOT NULL,
    retired_at   TEXT
);

-- single_mode_hint_gain : gain_type 0 = indice de skill (skill_id renseigné), autres types gardés bruts.
CREATE TABLE ref_support_card_hints (
    id          INTEGER PRIMARY KEY,
    card_id     INTEGER NOT NULL,
    hint_group  INTEGER,
    gain_type   INTEGER,
    value_1     INTEGER,
    value_2     INTEGER,
    skill_id    INTEGER,
    import_id   INTEGER NOT NULL,
    updated_at  TEXT NOT NULL,
    retired_at  TEXT
);
CREATE INDEX ref_support_card_hints_card ON ref_support_card_hints(card_id);
CREATE INDEX ref_support_card_hints_skill ON ref_support_card_hints(skill_id);

CREATE TABLE ref_factors (
    id              INTEGER PRIMARY KEY,
    name            TEXT,
    description     TEXT,
    group_id        INTEGER,
    rarity          INTEGER,
    grade           INTEGER,
    factor_type     INTEGER,
    effect_group_id INTEGER,
    start_at        TEXT,
    end_at          TEXT,
    import_id       INTEGER NOT NULL,
    updated_at      TEXT NOT NULL,
    retired_at      TEXT
);
CREATE INDEX ref_factors_name ON ref_factors(name);
CREATE INDEX ref_factors_group ON ref_factors(group_id);
CREATE INDEX ref_factors_type ON ref_factors(factor_type);

CREATE TABLE ref_succession_relations (
    relation_type  INTEGER PRIMARY KEY,
    relation_point INTEGER,
    import_id      INTEGER NOT NULL,
    updated_at     TEXT NOT NULL,
    retired_at     TEXT
);

CREATE TABLE ref_succession_relation_members (
    id            INTEGER PRIMARY KEY,
    relation_type INTEGER NOT NULL,
    chara_id      INTEGER NOT NULL,
    import_id     INTEGER NOT NULL,
    updated_at    TEXT NOT NULL,
    retired_at    TEXT
);
CREATE INDEX ref_succession_members_chara ON ref_succession_relation_members(chara_id, relation_type);
CREATE INDEX ref_succession_members_relation ON ref_succession_relation_members(relation_type);

CREATE TABLE ref_succession_relation_ranks (
    relation_rank INTEGER PRIMARY KEY,
    value_min     INTEGER,
    value_max     INTEGER,
    import_id     INTEGER NOT NULL,
    updated_at    TEXT NOT NULL,
    retired_at    TEXT
);

-- Victoires (single_mode_wins_saddle) ; race_instance_ids : liste JSON des courses exigées.
CREATE TABLE ref_win_saddles (
    id                INTEGER PRIMARY KEY,
    name              TEXT,
    group_id          INTEGER,
    priority          INTEGER,
    condition         INTEGER,
    win_saddle_type   INTEGER,
    race_instance_ids TEXT,
    import_id         INTEGER NOT NULL,
    updated_at        TEXT NOT NULL,
    retired_at        TEXT
);

CREATE TABLE ref_race_tracks (
    id         INTEGER PRIMARY KEY,
    name       TEXT,
    short_name TEXT,
    area       INTEGER,
    import_id  INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    retired_at TEXT
);

-- race_course_set : ground 1 gazon, 2 dirt ; turn 1 droite, 2 gauche (voir la documentation pour le statut).
CREATE TABLE ref_race_courses (
    id              INTEGER PRIMARY KEY,
    track_id        INTEGER,
    distance        INTEGER,
    ground          INTEGER,
    inout           INTEGER,
    turn            INTEGER,
    fence_set       INTEGER,
    float_lane_max  INTEGER,
    status_stat_1   INTEGER,
    status_stat_2   INTEGER,
    finish_time_min INTEGER,
    finish_time_max INTEGER,
    import_id       INTEGER NOT NULL,
    updated_at      TEXT NOT NULL,
    retired_at      TEXT
);
CREATE INDEX ref_race_courses_track ON ref_race_courses(track_id);
CREATE INDEX ref_race_courses_filter ON ref_race_courses(ground, distance);

CREATE TABLE ref_races (
    id            INTEGER PRIMARY KEY,
    name          TEXT,
    race_group    INTEGER,
    grade         INTEGER,
    course_set_id INTEGER,
    entry_num     INTEGER,
    is_dirtgrade  INTEGER,
    start_at      TEXT,
    import_id     INTEGER NOT NULL,
    updated_at    TEXT NOT NULL,
    retired_at    TEXT
);
CREATE INDEX ref_races_course ON ref_races(course_set_id);
CREATE INDEX ref_races_name ON ref_races(name);

CREATE TABLE ref_race_instances (
    id          INTEGER PRIMARY KEY,
    race_id     INTEGER,
    name        TEXT,
    date        INTEGER,
    time        INTEGER,
    race_number INTEGER,
    import_id   INTEGER NOT NULL,
    updated_at  TEXT NOT NULL,
    retired_at  TEXT
);
CREATE INDEX ref_race_instances_race ON ref_race_instances(race_id);

CREATE TABLE ref_cms (
    id          INTEGER PRIMARY KEY,
    name        TEXT,
    resource_id INTEGER,
    start_at    TEXT,
    end_at      TEXT,
    notice_at   TEXT,
    import_id   INTEGER NOT NULL,
    updated_at  TEXT NOT NULL,
    retired_at  TEXT
);
CREATE INDEX ref_cms_start ON ref_cms(start_at);

CREATE TABLE ref_cm_rounds (
    id           INTEGER PRIMARY KEY,
    cm_id        INTEGER NOT NULL,
    round        INTEGER,
    round_detail INTEGER,
    start_at     TEXT,
    end_at       TEXT,
    import_id    INTEGER NOT NULL,
    updated_at   TEXT NOT NULL,
    retired_at   TEXT
);
CREATE INDEX ref_cm_rounds_cm ON ref_cm_rounds(cm_id);

-- champions_race_condition joint à race_condition (saison, météo, état du terrain, codes bruts).
CREATE TABLE ref_cm_races (
    cm_id             INTEGER NOT NULL,
    round_id          INTEGER NOT NULL,
    race_instance_id  INTEGER,
    race_condition_id INTEGER,
    season            INTEGER,
    weather           INTEGER,
    ground_condition  INTEGER,
    import_id         INTEGER NOT NULL,
    updated_at        TEXT NOT NULL,
    retired_at        TEXT,
    PRIMARY KEY (cm_id, round_id)
);

CREATE TABLE ref_scenarios (
    id          INTEGER PRIMARY KEY,
    name        TEXT,
    description TEXT,
    sort_id     INTEGER,
    start_at    TEXT,
    end_at      TEXT,
    max_speed   INTEGER,
    max_stamina INTEGER,
    max_power   INTEGER,
    max_guts    INTEGER,
    max_wiz     INTEGER,
    import_id   INTEGER NOT NULL,
    updated_at  TEXT NOT NULL,
    retired_at  TEXT
);
