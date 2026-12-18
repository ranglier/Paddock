-- Type des cartes support sans entraînement (command_id 0), resté vide à l'import : 2 = Pal, 3 = Group
-- (support_card_type ; termes du jeu, correspondance relevée sur les données, voir ref/importer.py).
-- Rattrapage des cartes déjà importées ; les imports suivants posent le libellé eux-mêmes.
UPDATE ref_support_cards SET type_label = 'Pal' WHERE type_label IS NULL AND support_card_type = 2;
UPDATE ref_support_cards SET type_label = 'Group' WHERE type_label IS NULL AND support_card_type = 3;
