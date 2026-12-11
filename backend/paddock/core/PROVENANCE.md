# Provenance du socle

Le dossier `core/` reprend des fichiers de Maze (https://github.com/ranglier/Maze, licence MIT, même auteur).
Commit de référence : `15efcb8dac637a1301c9ea357a683b9674499244` (20 novembre 2026).

Chaque brique a été examinée avant d'être reprise : garder, adapter ou abandonner. Ce tableau sert à reporter
les correctifs de Maze.

| Fichier Paddock | Fichier Maze | Verdict | Modifications |
|---|---|---|---|
| `core/db.py` | `backend/maze/db.py` | Adapter | Retrait de l'extraction de texte HTML et de la traduction des messages ; variables d'environnement `PADDOCK_*` ; ensembles `JSON_COLUMNS` et `BOOL_COLUMNS` vides, complétés par les domaines |
| `migrations/001_users.sql` | `migrations/003_users.sql`, `007_session_key.sql` | Adapter | Rôles `admin` et `user` ; pas de table des campagnes |

Les lignes suivantes sont ajoutées par le jalon J1 (comptes, sessions, limitation des tentatives, OAuth, MCP).
