"""Réglages de l'instance modifiables dans l'administration : veille, notification, uma.moe, skills
d'événements.

Stockage (hors de la base, dans le dossier de données) :
- <données>/settings/instance.json : valeurs ordinaires (aucun secret), fichier 0600, écrit par renommage atomique ;
- <données>/settings/<nom> : un fichier par secret (clé uma.moe, jeton de notification), 0600, dossier 0700,
  écrit par renommage atomique, effacé par suppression du fichier.

Pourquoi hors de la base : la sauvegarde (core/backup.py) ne copie que la base ; un secret qui n'y entre jamais ne
quitte donc pas la machine avec elle, et son effacement est réel (SQLite garderait l'ancienne valeur dans ses pages
libres ou son journal). Conséquence : après une restauration sur une autre machine, les réglages et les secrets
sont à recopier (dossier settings/) ou à ressaisir.

Priorité : une variable d'environnement (ou un secret Docker *_FILE) prime sur le réglage de l'administration, qui
est alors « fixé par la configuration du serveur ». Exception de compatibilité : une variable égale à la valeur par
défaut (PADDOCK_WATCH_ENABLED=false, PADDOCK_WATCH_INTERVAL_HOURS=24, que l'ancien exemple compose passait
toujours) ne fixe rien.

Aucune fonction de ce module ne journalise ni ne renvoie la valeur d'un secret, sauf read_secret, réservée au code
qui l'envoie au service concerné.
"""

from __future__ import annotations

import json
import logging
import math
import os
import secrets as _random
import sqlite3
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

log = logging.getLogger("paddock.settings")

DIRNAME = "settings"
VALUES_FILE = "instance.json"
URL_MAX = 2048
TRUE_VALUES = {"1", "true", "yes", "on", "oui", "vrai"}
FALSE_VALUES = {"0", "false", "no", "off", "non", "faux"}
_LOCK = threading.Lock()


class SettingLocked(ValueError):
    """Réglage fixé par la configuration du serveur (variable d'environnement ou secret Docker)."""


@dataclass(frozen=True)
class Field:
    key: str
    kind: str            # bool, int, hours, url
    default: Any
    label: str
    minimum: float | None = None
    maximum: float | None = None
    env: str | None = None


FIELDS: dict[str, Field] = {f.key: f for f in (
    Field("watch_enabled", "bool", False, "Veille de la version du jeu", env="PADDOCK_WATCH_ENABLED"),
    # Plancher codé en dur : jamais plus d'un relevé automatique par heure.
    Field("watch_interval_hours", "hours", 24, "Intervalle de la veille (heures)", 1, 720,
          env="PADDOCK_WATCH_INTERVAL_HOURS"),
    Field("notify_url", "url", "", "Adresse de notification", env="PADDOCK_NOTIFY_URL"),
    Field("umamoe_search_enabled", "bool", True, "Recherche de parents sur uma.moe"),
    # Maxima codés en dur, très en dessous des seuils du mode leurre de uma.moe (environ 10 000 recherches et
    # 40 000 requêtes par 24 h, d'après son code public du 17 décembre 2026, non vérifié par un appel).
    Field("umamoe_max_per_day", "int", 30, "Plafond d'appels uma.moe par 24 h", 1, 100),
    Field("umamoe_max_per_minute", "int", 2, "Plafond d'appels uma.moe par minute", 1, 5),
    # Coupé par défaut, comme la veille : aucun appel automatique à un tiers sans décision d'un administrateur.
    Field("event_skills_enabled", "bool", False, "Relevé hebdomadaire des skills d'événements (GameTora)"),
)}


@dataclass(frozen=True)
class Secret:
    name: str
    label: str
    max_len: int
    env_file: str
    env_value: str | None = None


SECRETS: dict[str, Secret] = {s.name: s for s in (
    Secret("umamoe_api_key", "Clé d'API uma.moe", 256, "PADDOCK_UMAMOE_API_KEY_FILE", "PADDOCK_UMAMOE_API_KEY"),
    Secret("notify_token", "Jeton de notification", 512, "PADDOCK_NOTIFY_TOKEN_FILE"),
)}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _env(env: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if env is None else env


def data_dir_of(conn: sqlite3.Connection) -> Path:
    """Dossier de données d'une connexion à la base principale."""
    for row in conn.execute("PRAGMA database_list").fetchall():
        if row[1] == "main" and row[2]:
            return Path(row[2]).parent
    raise ValueError("Base sans fichier : dossier de données inconnu")


def folder(data_dir: Path) -> Path:
    return Path(data_dir) / DIRNAME


def _ensure_folder(data_dir: Path) -> Path:
    path = folder(data_dir)
    path.mkdir(mode=0o700, exist_ok=True)
    path.chmod(0o700)
    return path


def _write_atomic(path: Path, data: bytes) -> None:
    """Fichier 0600 écrit sous un nom provisoire du même dossier, synchronisé, puis renommé."""
    tmp = path.with_name(f".{path.name}.{_random.token_hex(6)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    _sync_dir(path.parent)


def _sync_dir(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


# Valeurs ordinaires ---------------------------------------------------------------------------------------------

def _load(data_dir: Path) -> dict[str, Any]:
    path = folder(data_dir) / VALUES_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"values": {}, "updated_at": {}}
    except (OSError, ValueError):
        log.warning("Réglages illisibles (%s) : valeurs par défaut", VALUES_FILE)
        return {"values": {}, "updated_at": {}}
    if not isinstance(raw, dict):
        return {"values": {}, "updated_at": {}}
    values = raw.get("values") if isinstance(raw.get("values"), dict) else {}
    stamps = raw.get("updated_at") if isinstance(raw.get("updated_at"), dict) else {}
    return {"values": values, "updated_at": stamps}


def _check(field: Field, value: Any) -> Any:
    """Valeur validée, ou ValueError (message sans la valeur reçue)."""
    if field.kind == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"{field.label} : vrai ou faux attendu")
        return value
    if field.kind in ("int", "hours"):
        ok_types = (int,) if field.kind == "int" else (int, float)
        if isinstance(value, bool) or not isinstance(value, ok_types) or not math.isfinite(value):
            raise ValueError(f"{field.label} : nombre{' entier' if field.kind == 'int' else ''} attendu")
        if not field.minimum <= value <= field.maximum:
            raise ValueError(f"{field.label} : entre {_num(field.minimum)} et {_num(field.maximum)}")
        return int(value) if float(value).is_integer() else float(value)
    if field.kind == "url":
        if not isinstance(value, str):
            raise ValueError(f"{field.label} : texte attendu")
        text = value.strip()
        if not text:
            return ""
        check_url(text)
        return text
    raise AssertionError(field.kind)


def _num(value: float | None) -> str:
    return str(int(value)) if value is not None and float(value).is_integer() else str(value)


def check_url(text: str) -> None:
    """Adresse de notification : http ou https, hôte, sans identifiants ni blanc."""
    if len(text) > URL_MAX or any(c.isspace() for c in text) or not text.isprintable():
        raise ValueError("Adresse de notification invalide")
    try:
        parts = urlsplit(text)
    except ValueError:
        raise ValueError("Adresse de notification invalide") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("Adresse de notification : http:// ou https:// suivi d'un hôte")
    if parts.username is not None or parts.password is not None:
        raise ValueError("Adresse de notification : pas d'identifiants dans l'adresse (utiliser le jeton)")


def _from_env(field: Field, raw: str) -> Any:
    """Valeur d'une variable d'environnement ; None si elle ne fixe rien (vide, invalide ou égale au défaut)."""
    text = raw.strip()
    if not text:
        return None
    if field.kind == "bool":
        if text.lower() in TRUE_VALUES:
            value: Any = True
        elif text.lower() in FALSE_VALUES:
            value = False
        else:
            log.warning("%s=%r invalide : ignorée", field.env, text)
            return None
    elif field.kind == "hours":
        try:
            value = float(text)
        except ValueError:
            log.warning("%s=%r invalide : ignorée", field.env, text)
            return None
        if not math.isfinite(value):
            return None
        value = min(field.maximum, max(field.minimum, value))
        value = int(value) if value.is_integer() else value
    elif field.kind == "url":
        value = text
    else:
        return None
    return None if value == field.default else value


def resolve(data_dir: Path, env: Mapping[str, str] | None = None) -> dict[str, dict[str, Any]]:
    """Valeur effective de chaque réglage : {"value", "source": env | admin | default, "locked", "updated_at"}."""
    env = _env(env)
    stored = _load(data_dir)
    out: dict[str, dict[str, Any]] = {}
    for key, field in FIELDS.items():
        fixed = _from_env(field, env.get(field.env, "")) if field.env else None
        if fixed is not None:
            out[key] = {"value": fixed, "source": "env", "locked": True, "updated_at": None}
            continue
        if key in stored["values"]:
            try:
                value = _check(field, stored["values"][key])
            except ValueError:
                log.warning("Réglage %s invalide dans %s : valeur par défaut", key, VALUES_FILE)
            else:
                out[key] = {"value": value, "source": "admin", "locked": False,
                            "updated_at": stored["updated_at"].get(key)}
                continue
        out[key] = {"value": field.default, "source": "default", "locked": False, "updated_at": None}
    return out


def value(data_dir: Path, key: str, env: Mapping[str, str] | None = None) -> Any:
    return resolve(data_dir, env)[key]["value"]


def update(data_dir: Path, changes: Mapping[str, Any], env: Mapping[str, str] | None = None) -> None:
    """Enregistre des réglages : ValueError (inconnu, invalide, hors limites), SettingLocked (fixé par la
    configuration du serveur). Rien n'est écrit si un seul est refusé. Une adresse vide revient au défaut."""
    env = _env(env)
    checked: dict[str, Any] = {}
    for key, raw in changes.items():
        field = FIELDS.get(key)
        if field is None:
            raise ValueError(f"Réglage inconnu : {key}")
        if field.env and _from_env(field, env.get(field.env, "")) is not None:
            raise SettingLocked(f"{field.label} : fixé par la configuration du serveur ({field.env})")
        checked[key] = _check(field, raw)
    if not checked:
        return
    with _LOCK:
        stored = _load(data_dir)
        stamp = _now()
        for key, val in checked.items():
            if val == "" and FIELDS[key].kind == "url":
                stored["values"].pop(key, None)
                stored["updated_at"].pop(key, None)
            else:
                stored["values"][key] = val
                stored["updated_at"][key] = stamp
        path = _ensure_folder(data_dir) / VALUES_FILE
        _write_atomic(path, json.dumps(stored, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8"))


# Secrets --------------------------------------------------------------------------------------------------------

def _secret(name: str) -> Secret:
    try:
        return SECRETS[name]
    except KeyError:
        raise KeyError(f"Secret inconnu : {name}") from None


def secret_path(data_dir: Path, name: str) -> Path:
    return folder(data_dir) / _secret(name).name


def _env_source(spec: Secret, env: Mapping[str, str]) -> str | None:
    if env.get(spec.env_file, "").strip():
        return spec.env_file
    if spec.env_value and env.get(spec.env_value, "").strip():
        return spec.env_value
    return None


def valid_secret(text: str, max_len: int) -> bool:
    return 0 < len(text) <= max_len and text.isascii() and text.isprintable() and not any(c.isspace() for c in text)


def _read_file(path: Path, max_len: int) -> str | None:
    try:
        text = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text if valid_secret(text, max_len) else None


def read_secret(data_dir: Path, name: str, env: Mapping[str, str] | None = None) -> str | None:
    """Valeur du secret (configuration du serveur d'abord, puis administration), ou None. À n'utiliser que pour
    l'envoyer au service concerné : jamais dans une réponse, un journal ou un message."""
    env = _env(env)
    spec = _secret(name)
    source = _env_source(spec, env)
    if source == spec.env_file:
        return _read_file(Path(env[spec.env_file].strip()), spec.max_len)
    if source:
        text = env[source].strip()
        return text if valid_secret(text, spec.max_len) else None
    return _read_file(secret_path(data_dir, name), spec.max_len)


def secret_file(data_dir: Path, name: str, env: Mapping[str, str] | None = None) -> str:
    """Chemin du fichier qui porte le secret (secret Docker, sinon fichier de l'administration), ou « »."""
    env = _env(env)
    spec = _secret(name)
    if env.get(spec.env_file, "").strip():
        return env[spec.env_file].strip()
    path = secret_path(data_dir, name)
    return str(path) if path.is_file() else ""


def secret_state(data_dir: Path, name: str, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """État d'un secret, sans sa valeur : {"defined", "source": env | admin | None, "locked", "set_at", "env"}."""
    env = _env(env)
    spec = _secret(name)
    source = _env_source(spec, env)
    if source:
        return {"defined": read_secret(data_dir, name, env) is not None, "source": "env", "locked": True,
                "set_at": None, "env": source, "label": spec.label}
    path = secret_path(data_dir, name)
    defined = _read_file(path, spec.max_len) is not None
    set_at = None
    if defined:
        set_at = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"defined": defined, "source": "admin" if defined else None, "locked": False, "set_at": set_at,
            "env": None, "label": spec.label}


def write_secret(data_dir: Path, name: str, raw: Any, env: Mapping[str, str] | None = None) -> None:
    """Enregistre un secret (remplace l'ancien). ValueError si mal formé (message sans la valeur), SettingLocked si
    la configuration du serveur le fournit."""
    env = _env(env)
    spec = _secret(name)
    if _env_source(spec, env):
        raise SettingLocked(f"{spec.label} : fixé par la configuration du serveur ({_env_source(spec, env)})")
    text = raw.strip() if isinstance(raw, str) else ""
    if not valid_secret(text, spec.max_len):
        raise ValueError(f"{spec.label} mal formé(e) : caractères ASCII visibles, sans espace, "
                         f"{spec.max_len} au plus")
    with _LOCK:
        _write_atomic(_ensure_folder(data_dir) / spec.name, text.encode("ascii"))
    log.info("%s enregistré(e) dans l'administration", spec.label)


def erase_secret(data_dir: Path, name: str, env: Mapping[str, str] | None = None) -> bool:
    """Supprime le fichier du secret ; True s'il existait."""
    env = _env(env)
    spec = _secret(name)
    if _env_source(spec, env):
        raise SettingLocked(f"{spec.label} : fixé par la configuration du serveur ({_env_source(spec, env)})")
    path = secret_path(data_dir, name)
    with _LOCK:
        try:
            path.unlink()
        except FileNotFoundError:
            return False
        _sync_dir(path.parent)
    log.info("%s effacé(e)", spec.label)
    return True
