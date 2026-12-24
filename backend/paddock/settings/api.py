"""Routes HTTP des réglages de l'instance, réservées aux administrateurs (session ; en-tête Origin contrôlé par le
middleware pour toute requête modifiante). Aucun outil du connecteur ne les reprend : Claude ne lit ni ne change un
réglage, et ne voit jamais un secret.

- GET    /api/admin/settings                  : état des sections (veille, notification, uma.moe), sans secret ;
- PATCH  /api/admin/settings                  : {watch_enabled?, watch_interval_hours?, notify_url?,
                                                 umamoe_search_enabled?, umamoe_max_per_day?, umamoe_max_per_minute?,
                                                 event_skills_enabled?} ;
- PUT    /api/admin/settings/secrets/{name}   : {value} (umamoe_api_key, notify_token), jamais renvoyée ;
- DELETE /api/admin/settings/secrets/{name}   : efface le fichier du secret ;
- POST   /api/admin/settings/watch/check      : relevé de version immédiat (espacement minimal, Retry-After) ;
- POST   /api/admin/settings/notify/test      : notification d'essai ;
- POST   /api/admin/settings/umamoe/test      : un appel d'essai de la clé uma.moe (plafonds compris) ;
- POST   /api/admin/settings/event-skills/check : relevé des skills d'événements (GameTora), un par 24 h au plus.

Réponses 400 (valeur invalide ou hors limites), 404 (secret inconnu), 409 (fixé par la configuration du serveur),
429 (essai trop rapproché). Aucun message ne contient la valeur reçue.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import anyio.to_thread
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from paddock.core import auth, db
from paddock.core.web import loads, settings
from paddock.ref import event_skills
from paddock.settings import store
from paddock.umamoe import client as umamoe_client, cm_data as umamoe_cm_data, tools as umamoe_tools
from paddock.watch import http, notify, settings as watch_settings, versions
from paddock.watch.http import Transport

# None : watch.http.urllib_transport, résolu à chaque appel.
NOTIFY_TRANSPORT: Transport | None = None
# Essai de notification : pas deux à moins de 30 secondes.
NOTIFY_TEST_SPACING = 30.0
_notify_test_at = 0.0
_notify_lock = threading.Lock()
SECTIONS = ("watch", "notify", "umamoe", "event_skills")


def _field(values: dict[str, dict[str, Any]], key: str) -> dict[str, Any]:
    spec = store.FIELDS[key]
    out = {**values[key], "label": spec.label, "env": spec.env if values[key]["locked"] else None}
    if spec.minimum is not None:
        out.update(min=spec.minimum, max=spec.maximum)
    return out


def state(db_path: Path) -> dict[str, Any]:
    data_dir = Path(db_path).parent
    values = store.resolve(data_dir)
    now = datetime.now(timezone.utc)
    with db.transaction(db_path, write=False) as conn:
        schedule = versions.schedule_state(conn)
        version = versions.latest_version(conn)
        events = event_skills.state(conn)
    schedule.pop("task", None)
    guard = umamoe_tools.usage_guard(db_path, values)
    return {
        "sections": list(SECTIONS),
        "watch": {
            "enabled": _field(values, "watch_enabled"),
            "interval_hours": _field(values, "watch_interval_hours"),
            "status": {**schedule, "version": version and {k: version[k] for k in (
                "app_version", "resource_version", "observed_at", "last_seen_at")}},
            "source": versions.VERSION_URL,
            "manual_spacing_minutes": int(versions.MANUAL_SPACING.total_seconds() // 60),
        },
        "notify": {
            "url": _field(values, "notify_url"),
            "token": store.secret_state(data_dir, "notify_token"),
        },
        "umamoe": {
            "api_key": store.secret_state(data_dir, "umamoe_api_key"),
            "search_enabled": _field(values, "umamoe_search_enabled"),
            "max_per_day": _field(values, "umamoe_max_per_day"),
            "max_per_minute": _field(values, "umamoe_max_per_minute"),
            "max_per_hour": umamoe_client.MAX_CALLS_PER_HOUR,
            "usage": guard.usage(now),
            "status": guard.state(),
            "cm_data": umamoe_cm_data.cache_state(db_path),
        },
        "event_skills": {
            "enabled": _field(values, event_skills.SETTING),
            "status": events,
            "source": event_skills.MANIFEST_URL,
            "interval_days": event_skills.INTERVAL.days,
            "manual_spacing_hours": int(event_skills.SPACING.total_seconds() // 3600),
        },
    }


async def _offload(fn, *args, **kwargs):
    return await anyio.to_thread.run_sync(lambda: fn(*args, **kwargs))


def _errors(fn, *args) -> Any:
    try:
        return fn(*args)
    except store.SettingLocked as exc:
        raise HTTPException(409, str(exc)) from None
    except KeyError:
        raise HTTPException(404, "Réglage inconnu") from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


async def get_state(request: Request) -> Response:
    auth.require_admin(request)
    return JSONResponse(await _offload(state, settings(request).db_path), headers={"Cache-Control": "no-store"})


async def update(request: Request) -> Response:
    auth.require_admin(request)
    changes = loads(await request.body())
    if not isinstance(changes, dict) or not changes:
        raise HTTPException(400, "Objet JSON des réglages à changer attendu")
    db_path = settings(request).db_path

    def work() -> dict[str, Any]:
        _errors(store.update, db_path.parent, changes)
        if "watch_interval_hours" in changes:
            conn = db.connect(db_path)
            try:
                versions.reschedule(conn, watch_settings.load(db_path).interval_hours)
            finally:
                conn.close()
        return state(db_path)
    return JSONResponse(await _offload(work))


def _secret_value(raw: bytes) -> Any:
    data = loads(raw)
    if not isinstance(data, dict) or set(data) != {"value"}:
        raise HTTPException(400, "Objet JSON {\"value\": …} attendu")
    return data["value"]


async def put_secret(request: Request) -> Response:
    auth.require_admin(request)
    name = request.path_params["name"]
    value = _secret_value(await request.body())
    db_path = settings(request).db_path

    def work() -> dict[str, Any]:
        _errors(store.write_secret, db_path.parent, name, value)
        return state(db_path)
    return JSONResponse(await _offload(work))


async def delete_secret(request: Request) -> Response:
    auth.require_admin(request)
    name = request.path_params["name"]
    db_path = settings(request).db_path

    def work() -> dict[str, Any]:
        _errors(store.erase_secret, db_path.parent, name)
        return state(db_path)
    return JSONResponse(await _offload(work))


async def watch_check(request: Request) -> Response:
    auth.require_admin(request)
    db_path = settings(request).db_path

    def work() -> dict[str, Any]:
        result = versions.check_now(db_path, None, NOTIFY_TRANSPORT or http.urllib_transport)
        return {"check": result, **state(db_path)}
    return JSONResponse(await _offload(work))


async def event_skills_check(request: Request) -> Response:
    auth.require_admin(request)
    db_path = settings(request).db_path

    def work() -> dict[str, Any]:
        result = event_skills.check(db_path, manual=True, notify_transport=NOTIFY_TRANSPORT)
        return {"check": result, **state(db_path)}
    return JSONResponse(await _offload(work))


async def notify_test(request: Request) -> Response:
    global _notify_test_at
    auth.require_admin(request)
    with _notify_lock:
        wait = NOTIFY_TEST_SPACING - (time.monotonic() - _notify_test_at)
        if _notify_test_at and wait > 0:
            raise HTTPException(429, f"Essai déjà fait il y a moins de {int(NOTIFY_TEST_SPACING)} secondes : "
                                     f"réessayer dans {int(wait) + 1} s")
        _notify_test_at = time.monotonic()
    db_path = settings(request).db_path

    def work() -> dict[str, Any]:
        conn = db.connect(db_path)
        try:
            return notify.send_test(watch_settings.load(db_path), NOTIFY_TRANSPORT or http.urllib_transport, conn)
        finally:
            conn.close()
    return JSONResponse({"test": await _offload(work)})


async def umamoe_test(request: Request) -> Response:
    auth.require_admin(request)
    user = auth.current_user(request)
    db_path = settings(request).db_path

    def work() -> dict[str, Any]:
        key = store.read_secret(db_path.parent, "umamoe_api_key")
        if not key:
            result = {"outcome": "missing", "message": "Aucune clé uma.moe définie (ou clé mal formée).",
                      "status": None, "until": None}
        else:
            api = umamoe_client.UmamoeClient(key, umamoe_tools.TRANSPORT, umamoe_client.QUOTA,
                                             account_id=user["id"], guard=umamoe_tools.usage_guard(db_path))
            result = api.test_key()
        result["tested_at"] = http.iso(datetime.now(timezone.utc))
        return {"test": result, **state(db_path)}
    return JSONResponse(await _offload(work))


def reset_test_spacing() -> None:
    """Pour les tests : oublie le dernier essai de notification."""
    global _notify_test_at
    with _notify_lock:
        _notify_test_at = 0.0


routes = [
    Route("/api/admin/settings", get_state),
    Route("/api/admin/settings", update, methods=["PATCH"]),
    Route("/api/admin/settings/secrets/{name:str}", put_secret, methods=["PUT"]),
    Route("/api/admin/settings/secrets/{name:str}", delete_secret, methods=["DELETE"]),
    Route("/api/admin/settings/watch/check", watch_check, methods=["POST"]),
    Route("/api/admin/settings/notify/test", notify_test, methods=["POST"]),
    Route("/api/admin/settings/umamoe/test", umamoe_test, methods=["POST"]),
    Route("/api/admin/settings/event-skills/check", event_skills_check, methods=["POST"]),
]
