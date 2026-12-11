"""Middlewares de sécurité : authentification par session (accès refusé par défaut), contrôle de l'origine des
requêtes modifiantes (protection CSRF), en-têtes de sécurité.

Repris de Maze (AuthMiddleware et SecurityHeadersMiddleware de backend/maze/app.py) ; contrôle de l'origine ajouté
pour Paddock (cadrage, section 8). Voir PROVENANCE.md.
"""

from __future__ import annotations

import logging
import sqlite3
from urllib.parse import urlsplit

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from . import auth, db

log = logging.getLogger("paddock")

SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def has_bearer(scope: Scope) -> bool:
    """La requête porte un en-tête Authorization: Bearer (qu'un autre site ne peut pas poser sans CORS)."""
    return any(k == b"authorization" and v[:7].lower() == b"bearer " for k, v in scope["headers"])


class AuthMiddleware:
    """Charge le compte de la session. Toute route sous /api/ exige une session, sauf public_paths : une route
    oubliée est fermée, pas ouverte. /mcp et /oauth/* ont leur propre authentification (jeton, mot de passe).
    bearer_paths : routes qui acceptent aussi un jeton propre (jeton d'envoi du roster) ; une requête qui y porte un
    en-tête Authorization: Bearer est laissée à la route, qui l'authentifie par ce jeton seul (session ignorée)."""

    def __init__(self, app: ASGIApp, db_path, public_paths: set[str], bearer_paths: set[str] | None = None):
        self.app = app
        self.db_path = db_path
        self.public_paths = frozenset(public_paths)
        self.bearer_paths = frozenset(bearer_paths or ())

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (scope["type"] == "http" and scope["path"].startswith("/api/") and scope["path"] not in self.public_paths
                and not (scope["path"] in self.bearer_paths and has_bearer(scope))):
            try:
                user = auth.load_session_user(self.db_path, scope.get("session", {}))
            except sqlite3.OperationalError as exc:
                if not db.is_busy(exc):
                    raise
                await JSONResponse({"detail": db.BUSY_MESSAGE}, status_code=503,
                                   headers={"Retry-After": "2"})(scope, receive, send)
                return
            if user is None:
                await JSONResponse({"detail": "Authentification requise"}, status_code=401)(scope, receive, send)
                return
            scope.setdefault("state", {})["user"] = user
        await self.app(scope, receive, send)


def _origin_of(url: str) -> str | None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}".lower()


def request_origin(scope: Scope) -> str:
    """Origine sous laquelle le serveur est joint (schéma vu par uvicorn, en-têtes du proxy compris, et Host)."""
    host = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"host"), "")
    return f"{scope.get('scheme', 'http')}://{host}".lower()


class OriginCheckMiddleware:
    """Protection CSRF : une requête modifiante (POST, PUT, PATCH, DELETE) doit venir de l'interface de Paddock, ce
    que prouve l'en-tête Origin (ou, à défaut, Referer), qu'un autre site ne peut pas poser. Sans l'un ni l'autre :
    refus. Origine attendue : PADDOCK_PUBLIC_URL si elle est réglée, sinon celle de la requête elle-même.
    Exemptées : les routes authentifiées sans cookie (exempt_paths : /mcp par jeton Bearer, /oauth/token par le
    secret du client), appelées par des serveurs qui n'envoient pas d'Origin ; bearer_paths quand la requête porte
    un jeton Bearer (script d'envoi du roster) : elle est alors authentifiée par ce jeton seul, jamais par le cookie."""

    def __init__(self, app: ASGIApp, public_url: str | None, exempt_paths: set[str],
                 bearer_paths: set[str] | None = None):
        self.app = app
        self.public_origin = _origin_of(public_url) if public_url else None
        self.exempt = frozenset(exempt_paths)
        self.bearer_paths = frozenset(bearer_paths or ())

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (scope["type"] == "http" and scope["method"] not in SAFE_METHODS and scope["path"] not in self.exempt
                and not (scope["path"] in self.bearer_paths and has_bearer(scope))):
            headers = {k: v.decode("latin-1") for k, v in scope["headers"] if k in (b"origin", b"referer")}
            source = headers.get(b"origin")
            origin = _origin_of(source) if source else None
            if source is None and b"referer" in headers:
                origin = _origin_of(headers[b"referer"])
            expected = self.public_origin or request_origin(scope)
            if origin is None or origin != expected:
                detail = (f"Origine de la requête refusée : ouvrir Paddock par son adresse, {expected} "
                          "(PADDOCK_PUBLIC_URL)")
                await JSONResponse({"detail": detail}, status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


class ProxyCheckMiddleware:
    """Repris de Maze (ProxyCheckMiddleware de backend/maze/app.py ; revue de sécurité, B4). FORWARDED_ALLOW_IPS qui
    ne contient pas l'adresse du reverse proxy : une requête annoncée en HTTPS par un proxy dont uvicorn n'a pas cru
    les en-têtes arrive en http. Tous les clients ont alors l'adresse du proxy (limitation des tentatives commune).
    Signalé une fois dans le journal ; app.state.untrusted_proxy garde l'adresse."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("scheme") == "http":
            state = scope["app"].state
            if getattr(state, "untrusted_proxy", None) is None:
                for name, value in scope["headers"]:
                    if name == b"x-forwarded-proto" and value.strip().lower() == b"https":
                        peer = scope["client"][0] if scope.get("client") else "?"
                        state.untrusted_proxy = peer
                        log.warning("Requête HTTPS relayée par %s, absent de FORWARDED_ALLOW_IPS : ajoutez "
                                    "FORWARDED_ALLOW_IPS=%s dans .env (docs/fr/installation.md)", peer, peer)
                        break
        await self.app(scope, receive, send)


class SecurityHeadersMiddleware:
    HEADERS = [
        (b"x-content-type-options", b"nosniff"),
        (b"x-frame-options", b"DENY"),
        (b"referrer-policy", b"same-origin"),
        (b"content-security-policy",
         b"default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
         b"object-src 'none'; frame-ancestors 'none'; base-uri 'self'"),
    ]

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                present = {k.lower() for k, _ in headers}
                # Un en-tête posé par la route (Referrer-Policy plus strict de la page de dépôt) n'est pas doublé.
                headers.extend((k, v) for k, v in self.HEADERS if k not in present)
            await send(message)

        await self.app(scope, receive, send_with_headers)
