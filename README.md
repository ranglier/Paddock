# Paddock

Appli web auto-hébergée, pensée pour le téléphone, qui tient un roster Umamusume Pretty Derby (serveur Global) et
l'expose à Claude par un connecteur MCP, pour préparer les Champions Meetings.

Paddock fournit des faits datés et des calculs vérifiés ; la synthèse est faite par Claude ; le joueur décide.
Il n'y a pas de moteur de recommandation.

État : en construction. Voir `docs/fr/architecture.md`.

## Tests

```
cd backend
python -m unittest discover -s tests -t .
```

## Licence

MIT. Le socle technique est repris de [Maze](https://github.com/ranglier/Maze), du même auteur
(voir `backend/paddock/core/PROVENANCE.md`). Aucune donnée du jeu n'est distribuée avec ce dépôt.
