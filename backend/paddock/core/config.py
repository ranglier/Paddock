"""Configuration lue dans l'environnement (variables PADDOCK_*, secrets Docker par *_FILE).

Reprise de Maze (backend/maze/config.py) : voir PROVENANCE.md.
"""

from __future__ import annotations

import logging
import os
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from paddock import __version__

log = logging.getLogger("paddock")

DEFAULT_STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


def _secret(env: Mapping[str, str], name: str) -> str | None:
    """NAME, ou le contenu du fichier désigné par NAME_FILE (secret Docker), sans les blancs autour."""
    file_path = env.get(f"{name}_FILE")
    if file_path:
        try:
            return Path(file_path).read_text(encoding="utf-8").strip() or None
        except OSError as exc:
            raise RuntimeError(f"Impossible de lire {name}_FILE={file_path} : {exc}") from exc
    return env.get(name) or None


def _bool(env: Mapping[str, str], name: str, default: bool = False) -> bool:
    value = env.get(name)
    if value is None or not value.strip():
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "oui"}


def _int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
        if value < 1:
            raise ValueError
    except ValueError:
        log.warning("%s=%r invalide (entier au moins égal à 1) : %s par défaut", name, raw, default)
        return default
    return value


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    static_dir: Path
    secret_key: str
    cookie_secure: bool = False
    session_days: int = 30
    version: str = __version__
    # Adresse publique (https://paddock.example) : émetteur OAuth, adresse du serveur MCP, origine attendue des
    # requêtes modifiantes. À défaut, déduite de chaque requête (en-têtes du reverse proxy).
    public_url: str | None = None
    backup_keep: int = 14

    @property
    def db_path(self) -> Path:
        return self.data_dir / "paddock.db"

    @property
    def backup_dir(self) -> Path:
        return self.data_dir / "backups"


def persistent_secret_key(data_dir: Path) -> str:
    """Clé de signature des cookies de session : générée une fois, gardée dans le volume de données."""
    key_file = data_dir / ".secret_key"
    if key_file.exists():
        return key_file.read_text(encoding="utf-8").strip()
    key = secrets.token_urlsafe(48)
    fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(key)
    return key


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if environ is None else environ
    data_dir = Path(env.get("PADDOCK_DATA_DIR") or "./data").resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    static_dir = Path(env.get("PADDOCK_STATIC_DIR") or DEFAULT_STATIC_DIR).resolve()
    return Settings(
        data_dir=data_dir,
        static_dir=static_dir,
        secret_key=_secret(env, "PADDOCK_SECRET_KEY") or persistent_secret_key(data_dir),
        cookie_secure=_bool(env, "PADDOCK_COOKIE_SECURE"),
        session_days=_int(env, "PADDOCK_SESSION_DAYS", 30),
        version=env.get("PADDOCK_VERSION") or __version__,
        public_url=(env.get("PADDOCK_PUBLIC_URL") or "").strip().rstrip("/") or None,
        backup_keep=_int(env, "PADDOCK_BACKUP_KEEP", 14),
    )
