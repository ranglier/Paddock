-- Nom du prêteur et score du parent partagé, lus dans le même relevé du profil public sur uma.moe
-- (trainer.name et inheritance.parent_rank, champs documentés du schéma OpenAPI) : ils servent à retrouver le parent
-- dans le jeu. NULL : relevé antérieur à cette migration, ou valeur absente ou hors forme dans la réponse.
-- Le nom est le pseudonyme public du prêteur ; jamais celui du compte de jeu de l'utilisateur.
ALTER TABLE umamoe_lender_parents ADD COLUMN trainer_name TEXT;
ALTER TABLE umamoe_lender_parents ADD COLUMN parent_rank INTEGER;
