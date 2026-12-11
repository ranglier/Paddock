-- Déconnexion (revue de sécurité, A2) : « Se déconnecter » ferme toutes les sessions de l'interface du compte.
-- session_epoch (migration 001) ne convient pas : son changement renouvelle session_key, à laquelle sont liés les
-- jetons du connecteur Claude (mcp_tokens.session_key) ; une simple déconnexion couperait Claude. web_epoch ne
-- concerne que les cookies de session de l'interface : incrémenté à la déconnexion, comparé à chaque requête.
ALTER TABLE users ADD COLUMN web_epoch INTEGER NOT NULL DEFAULT 0;
