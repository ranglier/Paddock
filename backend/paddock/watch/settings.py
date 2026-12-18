"""Réglages de la veille : environnement du serveur (from_env), ou réglages de l'administration avec priorité de
l'environnement (load, paddock.settings.store)."""

from __future__ import annotations

import logging
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("paddock.watch")

DEFAULT_INTERVAL_HOURS = 24.0
# Plancher codé en dur : jamais plus d'un relevé de version par heure, quel que soit le réglage.
MIN_INTERVAL_HOURS = 1.0
DEFAULT_JITTER_MINUTES = 10.0
TRUE_VALUES = {"1", "true", "yes", "on", "oui", "vrai"}


def effective_interval(hours: float | None) -> float:
    if hours is None or not math.isfinite(hours):
        return DEFAULT_INTERVAL_HOURS
    return max(MIN_INTERVAL_HOURS, hours)


@dataclass(frozen=True)
class WatchSettings:
    """enabled : PADDOCK_WATCH_ENABLED (faux par défaut). interval_hours : PADDOCK_WATCH_INTERVAL_HOURS (24 ;
    plancher 1). jitter_minutes : décalage aléatoire ajouté à chaque échéance. notify_url : PADDOCK_NOTIFY_URL
    (vide : aucune notification). notify_token_file : PADDOCK_NOTIFY_TOKEN_FILE (jeton facultatif)."""

    enabled: bool = False
    interval_hours: float = DEFAULT_INTERVAL_HOURS
    jitter_minutes: float = DEFAULT_JITTER_MINUTES
    notify_url: str = ""
    notify_token_file: str = ""
    # Origine de « enabled » : env (configuration du serveur), admin (Administration > Réglages) ou default.
    source: str = "default"

    def __post_init__(self) -> None:
        object.__setattr__(self, "interval_hours", effective_interval(self.interval_hours))
        object.__setattr__(self, "jitter_minutes", min(60.0, max(0.0, self.jitter_minutes)))

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> WatchSettings:
        env = os.environ if env is None else env
        raw = env.get("PADDOCK_WATCH_INTERVAL_HOURS", "").strip()
        interval = DEFAULT_INTERVAL_HOURS
        if raw:
            try:
                interval = float(raw)
            except ValueError:
                log.warning("PADDOCK_WATCH_INTERVAL_HOURS=%r invalide : %s h par défaut", raw, DEFAULT_INTERVAL_HOURS)
        return cls(
            enabled=env.get("PADDOCK_WATCH_ENABLED", "").strip().lower() in TRUE_VALUES,
            interval_hours=interval,
            notify_url=env.get("PADDOCK_NOTIFY_URL", "").strip(),
            notify_token_file=env.get("PADDOCK_NOTIFY_TOKEN_FILE", "").strip(),
        )


def load(db_path: Path, env: Mapping[str, str] | None = None) -> WatchSettings:
    """Réglages effectifs, relus à chaque appel (aucun redémarrage) : la configuration du serveur prime, sinon
    Administration > Réglages. Le jeton de notification est désigné par le chemin de son fichier."""
    from paddock.settings import store
    data_dir = Path(db_path).parent
    values = store.resolve(data_dir, env)
    return WatchSettings(
        enabled=bool(values["watch_enabled"]["value"]),
        interval_hours=float(values["watch_interval_hours"]["value"]),
        notify_url=values["notify_url"]["value"],
        notify_token_file=store.secret_file(data_dir, "notify_token", env),
        source=values["watch_enabled"]["source"],
    )


def load_for(conn, env: Mapping[str, str] | None = None) -> WatchSettings:
    """load() pour le dossier de données d'une connexion à la base."""
    from paddock.settings import store
    return load(store.data_dir_of(conn) / "paddock.db", env)
