-- Parent partagé d'un prêteur, relevé sur uma.moe (profil public du prêteur) et gardé pour ne pas rappeler le
-- service : un appel par prêteur au plus, nouvel appel seulement sur demande explicite (docs/fr/veille.md).
-- Par compte : chaque compte a sa copie (accès refusé par défaut). Identifiant du prêteur stocké (règle du dépôt) ;
-- jamais celui du compte de jeu de l'utilisateur.
-- outcome 'ok' : réponse conforme ; 'unavailable' : réponse reçue mais inexploitable (profil introuvable, parent
-- masqué, forme inattendue), gardée pour ne pas réessayer en boucle.
-- wins_json : {"main": [...] | null, "left": ..., "right": ...} ; null = victoires inconnues (champ absent ou vide).
CREATE TABLE umamoe_lender_parents (
    account_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    lender_id     TEXT NOT NULL,
    outcome       TEXT NOT NULL CHECK (outcome IN ('ok', 'unavailable')),
    card_id       INTEGER,
    left_card_id  INTEGER,
    right_card_id INTEGER,
    wins_json     TEXT NOT NULL DEFAULT '{}',
    message       TEXT NOT NULL DEFAULT '',
    route         TEXT NOT NULL,
    http_status   INTEGER,
    fetched_at    TEXT NOT NULL,
    PRIMARY KEY (account_id, lender_id)
);
