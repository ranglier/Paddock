"""Taille maximale des corps de requête. Reprise de Maze (backend/maze/limits.py, audit M19) : voir PROVENANCE.md.

Le middleware coupe à la lecture : un corps annoncé trop gros (Content-Length) est refusé avant d'être lu, un corps
envoyé par morceaux est compté au fil de la lecture et refusé dès qu'il dépasse ; réponse 413.
Limites : routes ajoutées par les domaines (ROUTE_LIMITS, par exemple un import de fichier), /mcp (4 Mio), routes
publiques /api/auth/* et /oauth/* (64 Kio), toute autre route (2 Mio).
"""

from __future__ import annotations

import re

from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

KIB = 1024
MIB = 1024 * KIB
JSON_LIMIT = 2 * MIB
PUBLIC_LIMIT = 64 * KIB
MCP_LIMIT = 4 * MIB

# Limites propres à des routes : (expression complète du chemin, taille en octets). Un domaine qui reçoit un gros
# corps (import de fichier) y ajoute sa route.
ROUTE_LIMITS: list[tuple[re.Pattern[str], int]] = []


def limit_for(path: str) -> int:
    for pattern, size in ROUTE_LIMITS:
        if pattern.fullmatch(path):
            return size
    if path == "/mcp":
        return MCP_LIMIT
    if path.startswith(("/api/auth/", "/oauth/")):
        return PUBLIC_LIMIT
    return JSON_LIMIT


def _readable(size: int) -> str:
    return f"{size // MIB} Mo" if size >= MIB else f"{size // KIB} Ko"


class BodyTooLarge(HTTPException):
    def __init__(self, limit: int):
        super().__init__(413, f"Requête trop volumineuse (max {_readable(limit)})")


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = limit_for(scope["path"])
        for name, value in scope["headers"]:
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    declared = 0
                if declared > limit:
                    response = JSONResponse({"detail": BodyTooLarge(limit).detail}, status_code=413,
                                            headers={"Connection": "close"})
                    await response(scope, receive, send)
                    return
        received = 0

        async def limited() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise BodyTooLarge(limit)
            return message

        await self.app(scope, limited, send)
