"""Mise à jour de Paddock depuis l'administration, par le service paddock-updater de l'hôte.

Reprise de Maze (partie « Mise à jour » de backend/maze/admin.py) : voir PROVENANCE.md.

Le conteneur n'a aucun accès à Docker. Il dépose seulement sa demande (« check » ou « update ») dans le dossier de
contrôle partagé avec l'hôte (PADDOCK_CONTROL_DIR, fichier `request`) ; le service systemd paddock-updater
(deploy/paddock-updater.sh) l'exécute et publie son état dans le dossier d'état (PADDOCK_STATUS_DIR), écrit par
l'hôte seul et monté en lecture seule : `state`, `info` (CLÉ=valeur), `commits.tsv`, `update.log`, `.lock`.
Lectures bornées, fichiers ordinaires seulement (aucun lien suivi). Aucun outil du connecteur ne passe par ici :
Claude ne peut pas redémarrer le serveur.
"""

from __future__ import annotations

import fcntl
import os
import stat
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from . import auth
from .web import settings

ACTIONS = ("check", "update")
BUSY_STATES = {"checking", "updating"}
STATES = {"idle", "checking", "updating", "success", "failed", "rolledback"}
INFO_KEYS = ("current", "available", "branch", "checked_at", "check_message", "started_at", "finished_at", "message")
# Au-delà, une opération « en cours » sans verrou lisible est forcément morte (le service est limité à 30 min).
STALE_SECONDS = 40 * 60
MAX_INFO_BYTES = 64 * 1024
MAX_COMMITS_BYTES = 256 * 1024
MAX_LOG_BYTES = 256 * 1024
MAX_COMMITS = 100
LOG_LINES = 200
HELP = ("Le service de mise à jour n'est pas installé sur le serveur : marche à suivre dans docs/fr/installation.md, "
        "section « Mises à jour » (installation unique, sur l'hôte).")
INTERRUPTED = ("L'opération précédente s'est arrêtée sans pouvoir enregistrer son résultat (disque plein, redémarrage "
               "du serveur…). Consultez le journal, puis relancez.")


def _read(path: Path, limit: int, tail: bool = False) -> str:
    """Contenu d'un fichier ordinaire (jamais à travers un lien), `limit` octets au plus : le début, ou la fin."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return ""
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return ""
        if tail and info.st_size > limit:
            os.lseek(fd, info.st_size - limit, os.SEEK_SET)
        data = os.read(fd, limit)
    except OSError:
        return ""
    finally:
        os.close(fd)
    text = data.decode("utf-8", errors="replace")
    if tail and info.st_size > limit:
        text = text.partition("\n")[2]  # première ligne coupée
    return text


def _operation_alive(status: Path) -> bool:
    """Le service tient un verrou (flock sur status/.lock) pendant tout son travail. S'il est libre alors que l'état
    indique une opération en cours, le service s'est arrêté sans pouvoir l'écrire."""
    try:
        fd = os.open(status / ".lock", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        try:
            return time.time() - (status / "state").lstat().st_mtime < STALE_SECONDS
        except OSError:
            return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError:
        return True
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def read_status(control: Path | None, status: Path | None) -> dict[str, Any]:
    """État publié par le service de l'hôte ; `installed` faux tant que les deux dossiers ne sont pas montés et que
    le service n'y a rien publié."""
    if control is None or status is None or not control.is_dir() or not status.is_dir():
        return {"installed": False, "help": HELP}
    info: dict[str, str] = {}
    for line in _read(status / "info", MAX_INFO_BYTES).splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() in INFO_KEYS:
            info[key.strip()] = value.strip()
    commits = []
    for line in _read(status / "commits.tsv", MAX_COMMITS_BYTES).splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3:
            commits.append({"hash": parts[0], "date": parts[1], "subject": parts[2]})
        if len(commits) >= MAX_COMMITS:
            break
    raw_state = _read(status / "state", 64).strip()
    state = raw_state if raw_state in STATES else None
    if not state and not info:
        return {"installed": False, "help": HELP}
    message = info.get("message")
    if state in BUSY_STATES and not _operation_alive(status):
        state, message = "interrupted", INTERRUPTED
    log_lines = _read(status / "update.log", MAX_LOG_BYTES, tail=True).splitlines()
    return {
        "installed": True,
        "state": state or "idle",
        "pending": (control / "request").exists() or (control / "request").is_symlink(),
        **{key: info.get(key) for key in INFO_KEYS if key != "message"},
        "message": message,
        "check_failed": str(info.get("check_message") or "").startswith("Échec"),
        "commits": commits,
        "log": "\n".join(log_lines[-LOG_LINES:]),
    }


def write_request(control: Path, action: str, username: str) -> None:
    """Dépose la demande (action choisie dans ACTIONS) : fichier temporaire jamais suivi s'il est un lien, puis
    renommage atomique (le service voit un fichier complet)."""
    if action not in ACTIONS:
        raise ValueError(f"Action inconnue : {action}")
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    tmp = control / ".request.tmp"
    try:
        tmp.unlink()
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o664)
    try:
        os.write(fd, f"{action}\n{username}\n{stamp}\n".encode())
    finally:
        os.close(fd)
    os.replace(tmp, control / "request")


async def system_status(request: Request) -> Response:
    auth.require_admin(request)
    cfg = settings(request)
    updater = await run_in_threadpool(read_status, cfg.control_dir, cfg.status_dir)
    return JSONResponse({"version": cfg.version, "updater": updater}, headers={"Cache-Control": "no-store"})


def _request_action(action: str):
    async def handler(request: Request) -> Response:
        user = auth.require_admin(request)
        cfg = settings(request)
        current = await run_in_threadpool(read_status, cfg.control_dir, cfg.status_dir)
        if not current["installed"]:
            raise HTTPException(503, HELP)
        if current["state"] in BUSY_STATES or current["pending"]:
            raise HTTPException(409, "Une opération est déjà en cours")
        try:
            await run_in_threadpool(write_request, cfg.control_dir, action, user["username"])
        except OSError as exc:
            raise HTTPException(503, f"Dossier de contrôle non accessible en écriture : {exc.strerror or exc}") \
                from exc
        return JSONResponse({"requested": action}, status_code=202)
    return handler


routes = [
    Route("/api/admin/system", system_status),
    Route("/api/admin/system/check", _request_action("check"), methods=["POST"]),
    Route("/api/admin/system/update", _request_action("update"), methods=["POST"]),
]
