"""Sauvegarde de la base (commande `python -m paddock backup`).

Inspirée de Maze (backend/maze/backup.py) : voir PROVENANCE.md. Paddock n'a pas d'images : l'archive est une copie
SQLite cohérente (API de sauvegarde de SQLite, possible pendant que le serveur tourne), écrite sous un nom provisoire
puis renommée, et seules les `keep` plus récentes sont gardées. Restauration : à la main, serveur arrêté (voir
docs/fr/installation.md).
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .config import Settings

PREFIX = "paddock-"


def _new_path(target_dir: Path) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = target_dir / f"{PREFIX}{stamp}.db"
    n = 2
    while path.exists() or path.with_suffix(".part").exists():
        path = target_dir / f"{PREFIX}{stamp}-{n}.db"
        n += 1
    return path


def backup(cfg: Settings, keep: int | None = None) -> Path:
    """Nouvelle copie de la base dans <données>/backups, puis rotation (keep : défaut PADDOCK_BACKUP_KEEP)."""
    target_dir = cfg.backup_dir
    target_dir.mkdir(mode=0o700, exist_ok=True)
    target_dir.chmod(0o700)
    archive = _new_path(target_dir)
    partial = archive.with_suffix(".part")
    try:
        # Archive lisible du seul compte du serveur, quel que soit l'umask (revue de sécurité, B6).
        os.close(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        src = sqlite3.connect(cfg.db_path)
        dst = sqlite3.connect(partial)
        try:
            with dst:
                src.backup(dst)
        finally:
            src.close()
            dst.close()
        with partial.open("rb") as handle:
            os.fsync(handle.fileno())
        os.replace(partial, archive)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    rotate(target_dir, cfg.backup_keep if keep is None else keep)
    return archive


def rotate(target_dir: Path, keep: int) -> None:
    """Garde les `keep` sauvegardes les plus récentes (0 : toutes)."""
    if keep <= 0:
        return
    archives = sorted(target_dir.glob(f"{PREFIX}*.db"), key=lambda p: (p.stat().st_mtime, p.name))
    for old in archives[:-keep]:
        old.unlink(missing_ok=True)
