"""Réception d'un envoi de fichiers d'export, quelle que soit la voie (script de synchronisation, page de dépôt).

Fonctions pures sur une connexion : la route HTTP (contrat dans docs/fr/roster.md) lit le multipart, authentifie
le jeton d'envoi, ouvre la transaction et appelle receive_upload. master.mdb n'est pas traité ici : il est signalé
dans not_handled, à transmettre au référentiel.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from paddock.roster import importer, parser

MASTER_FILE = "master.mdb"
# Taille maximale d'un fichier JSON d'export (l'export réel le plus gros fait moins de 2 Mio).
MAX_JSON_BYTES = 32 * 1024 * 1024


def _split(files: dict[str, bytes]) -> tuple[parser.ParsedExport, list[str]]:
    exports = {name: content for name, content in files.items() if name != MASTER_FILE}
    for name, content in exports.items():
        if len(content) > MAX_JSON_BYTES:
            raise parser.ParseError(f"{name} : fichier trop gros (plus de {MAX_JSON_BYTES // (1024 * 1024)} Mio)")
    return parser.parse_files(exports), [MASTER_FILE] if MASTER_FILE in files else []


def preview_upload(conn: sqlite3.Connection, account_id: int, files: dict[str, bytes]) -> dict[str, Any]:
    """Résumé des différences d'un envoi, sans rien écrire (page de dépôt, avant confirmation)."""
    parsed, not_handled = _split(files)
    return {**importer.preview(conn, account_id, parsed), "not_handled": not_handled}


def receive_upload(conn: sqlite3.Connection, account_id: int, files: dict[str, bytes],
                   origin: str) -> dict[str, Any]:
    """Lit et applique un envoi (nom de fichier -> contenu). origin : "sync" ou "manual". Lève parser.ParseError
    si un fichier est mal formé (rien n'est écrit) et ValueError si l'origine est inconnue."""
    if origin not in importer.ORIGINS:
        raise ValueError(f"Origine d'import inconnue : {origin!r} (attendu : sync ou manual)")
    parsed, not_handled = _split(files)
    return {**importer.apply(conn, account_id, parsed, origin), "not_handled": not_handled}
