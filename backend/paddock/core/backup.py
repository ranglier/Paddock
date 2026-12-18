"""Sauvegarde de la base (commande `python -m paddock backup`).

Inspirée de Maze (backend/maze/backup.py) : voir PROVENANCE.md. Le cache des illustrations (<données>/art/,
docs/fr/images.md) n'est volontairement pas sauvegardé : il se reconstruit depuis la source. L'archive est une copie
SQLite cohérente (API de sauvegarde de SQLite, possible pendant que le serveur tourne), écrite sous un nom provisoire
puis renommée, et seules les `keep` plus récentes sont gardées. Restauration : à la main, serveur arrêté (voir
docs/fr/installation.md).
"""

from __future__ import annotations

import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .config import Settings

PREFIX = "paddock-"
# Sauvegardes à suffixe (« -maj » : faite par deploy/update.sh avant un redémarrage) : rotation à part, SUFFIX_KEEP
# gardées. Les copies « -avant-restauration » du retour arrière automatique ne sont jamais supprimées ici.
SUFFIX_KEEP = 3
SUFFIX_PATTERN = re.compile(r"[a-z][a-z0-9]{0,15}")
_STAMP = r"\d{8}-\d{6}(?:-\d+)?"


def _new_path(target_dir: Path, suffix: str = "") -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    tail = f"-{suffix}" if suffix else ""
    path = target_dir / f"{PREFIX}{stamp}{tail}.db"
    n = 2
    while path.exists() or path.with_suffix(".part").exists():
        path = target_dir / f"{PREFIX}{stamp}-{n}{tail}.db"
        n += 1
    return path


def backup(cfg: Settings, keep: int | None = None, suffix: str | None = None) -> Path:
    """Nouvelle copie de la base dans <données>/backups, puis rotation (keep : défaut PADDOCK_BACKUP_KEEP, ou
    SUFFIX_KEEP pour une sauvegarde à suffixe, comptée à part)."""
    if suffix is not None and not SUFFIX_PATTERN.fullmatch(suffix):
        raise ValueError("Suffixe invalide : lettres minuscules et chiffres, 16 caractères au plus")
    target_dir = cfg.backup_dir
    target_dir.mkdir(mode=0o700, exist_ok=True)
    target_dir.chmod(0o700)
    archive = _new_path(target_dir, suffix or "")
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
    default_keep = SUFFIX_KEEP if suffix else cfg.backup_keep
    rotate(target_dir, default_keep if keep is None else keep, suffix or "")
    return archive


def rotate(target_dir: Path, keep: int, suffix: str = "") -> None:
    """Garde les `keep` sauvegardes les plus récentes de même nature (sans suffixe, ou avec ce suffixe ; 0 : toutes)."""
    if keep <= 0:
        return
    tail = f"-{re.escape(suffix)}" if suffix else ""
    pattern = re.compile(rf"{re.escape(PREFIX)}{_STAMP}{tail}\.db")
    archives = sorted((p for p in target_dir.glob(f"{PREFIX}*.db") if pattern.fullmatch(p.name)),
                      key=lambda p: (p.stat().st_mtime, p.name))
    for old in archives[:-keep]:
        old.unlink(missing_ok=True)
