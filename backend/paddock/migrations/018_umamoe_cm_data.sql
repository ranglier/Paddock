-- CM Data de uma.moe (outil cm_data, docs/fr/veille.md) : réponses lues et validées, gardées pour ne pas rappeler le
-- service. Cache commun à l'instance, sans colonne de compte : agrégats publics, identiques pour tous les comptes,
-- qui ne contiennent rien du compte qui a déclenché l'appel (ni identifiant de joueur, ni clé).
-- dataset : 'manifest' (liste des snapshots) ou 'summary:<snapshot_id>' (résumé d'un snapshot).
-- payload_json : forme normalisée par paddock.umamoe.cm_data (jamais la réponse brute) ; warnings_json : anomalies
-- relevées à la lecture (valeurs hors bornes, sommes incohérentes). Une réponse vide ou de forme inattendue n'est
-- jamais gardée.
CREATE TABLE umamoe_cm_data (
    dataset       TEXT PRIMARY KEY,
    route         TEXT NOT NULL,
    payload_json  TEXT NOT NULL,
    warnings_json TEXT NOT NULL DEFAULT '[]',
    fetched_at    TEXT NOT NULL,
    expires_at    TEXT NOT NULL
);
