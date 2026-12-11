# Règles de ce dépôt

Paddock : roster Umamusume (serveur Global) et préparation des Champions Meetings. Lire `docs/fr/architecture.md`
avant toute modification.

## Conventions

- Identifiants en anglais ; commentaires, messages, documentation et messages de commit en français.
- Un test est écrit avant le correctif ou la fonction qu'il couvre. Tests : `unittest`, bibliothèque standard,
  lancés par `cd backend && python -m unittest discover -s tests -t .`.
- Migrations SQL numérotées sans trou (`NNN_description.sql`) ; une migration appliquée n'est jamais modifiée.
- Dépendances épinglées. Toute nouvelle dépendance est justifiée dans la description de la demande de fusion.
- Lignes de 120 caractères au plus.

## Interdits

- Aucune donnée du jeu dans le dépôt : ni `master.mdb`, ni extrait de ses tables, ni textes ou images du jeu.
  Les tests construisent de petites bases factices.
- Aucune donnée personnelle : ni export de compte, ni identifiant de joueur.
- Aucun secret, aucun élément d'infrastructure (nom d'hôte, adresse IP, chemin de serveur).
- Aucun code sous licence GPL ou sans licence n'est copié. Une formule reprise d'une source est citée avec son
  statut : vérifiée en jeu, document, guide, heuristique.

## Principes du produit

- L'appli fournit des faits et des calculs ; elle ne classe pas, ne note pas, ne recommande pas.
- Toujours le serveur Global.
- Chaque donnée porte sa source et sa date de mise à jour.
- L'identifiant du compte de jeu de l'utilisateur n'est jamais stocké ; celui des prêteurs de parents l'est.
- Accès refusé par défaut : toute lecture de données d'un compte filtre sur le compte du contexte.
