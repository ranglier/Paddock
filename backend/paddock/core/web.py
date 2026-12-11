"""Outils des routes HTTP : transactions, exécution hors de la boucle, lecture et validation des corps JSON.

Repris de Maze (utilitaires de backend/maze/api.py) : voir PROVENANCE.md.
"""

from __future__ import annotations

import functools
import json
import sqlite3
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response

from . import db
from .config import Settings

M = TypeVar("M", bound=BaseModel)
READ_METHODS = ("GET", "HEAD", "OPTIONS")


class RequestValidationError(Exception):
    """Corps de requête refusé par le modèle Pydantic : réponse 422 (app.validation_error)."""

    def __init__(self, errors: list[dict[str, Any]]):
        self.errors = errors


def settings(request: Request) -> Settings:
    return request.app.state.settings


def tx(request: Request, write: bool | None = None):
    """Transaction sur la base : lecture seule pour GET et HEAD, écriture (BEGIN IMMEDIATE) sinon."""
    if write is None:
        write = request.method not in READ_METHODS
    return db.transaction(settings(request).db_path, write=write)


def threaded(handler: Callable[[Request], Response]) -> Callable[[Request], Awaitable[Response]]:
    """Route exécutée dans un fil réservé à SQLite (db.run_db) : le corps est lu d'abord, dans la boucle (limites de
    taille comprises), puis tout le traitement se fait hors de la boucle (parse_body au lieu de parse)."""
    @functools.wraps(handler)
    async def endpoint(request: Request) -> Response:
        write = request.method not in READ_METHODS
        if write:
            request.state.body = await request.body()
        return await db.run_db(handler, request, write=write)
    return endpoint


async def in_tx(request: Request, work: Callable[[sqlite3.Connection], Any], write: bool | None = None) -> Any:
    """work(conn) dans une transaction, dans un fil de travail : pour les routes qui restent dans la boucle."""
    if write is None:
        write = request.method not in READ_METHODS

    def run() -> Any:
        with tx(request, write) as conn:
            return work(conn)
    return await db.run_db(run, write=write)


def _validate(model: type[M], payload: Any) -> M:
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        # Sans la valeur reçue : un champ volumineux n'est pas renvoyé tel quel.
        raise RequestValidationError(exc.errors(include_url=False, include_context=False, include_input=False)) from exc


def _no_constant(name: str) -> Any:
    raise ValueError(f"{name} n'est pas du JSON valide")


def loads(body: bytes | str) -> Any:
    """JSON d'un corps de requête ; 400 s'il est invalide (y compris NaN, Infinity, imbrication excessive)."""
    try:
        return json.loads(body or b"{}", parse_constant=_no_constant)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise HTTPException(400, "Corps de requête JSON invalide") from None


async def parse(request: Request, model: type[M]) -> M:
    return _validate(model, loads(await request.body()))


def parse_body(request: Request, model: type[M]) -> M:
    """parse pour une route threaded : corps déjà lu, décodé dans le fil de travail."""
    return _validate(model, loads(request.state.body))


def path_id(request: Request, name: str = "id") -> int:
    return int(request.path_params[name])
