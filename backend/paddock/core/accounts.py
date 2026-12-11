"""Comptes : connexion, déconnexion, mot de passe, administration des comptes (API JSON).

Repris de Maze (routes d'authentification de backend/maze/api.py, comptes de backend/maze/admin.py) : voir
PROVENANCE.md. Différences voulues : aucune route de création du premier compte (commande create-admin), deux rôles
(admin, user), pas de droits par campagne ; un compte désactivé, supprimé ou dont le mot de passe change perd ses
sessions et ses jetons du connecteur.
"""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from . import auth, db, throttle
from .web import in_tx, parse, path_id, threaded, tx

USERNAME_PATTERN = r"^[A-Za-z0-9._-]{2,40}$"
PASSWORD_MIN, PASSWORD_MAX = 8, 200
USER_FIELDS = "id, username, display_name, role, active, created_at, last_login_at"
# Pause après un mot de passe refusé (les tests la mettent à 0).
FAIL_PAUSE = 1.0

Username = Annotated[str, Field(pattern=USERNAME_PATTERN)]
Password = Annotated[str, Field(min_length=PASSWORD_MIN, max_length=PASSWORD_MAX)]
Short = Annotated[str, Field(max_length=200)]
Role = Literal["admin", "user"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Login(BaseModel):
    username: Annotated[str, Field(max_length=100)]
    password: Annotated[str, Field(max_length=500)]


class PasswordChange(BaseModel):
    current_password: Annotated[str, Field(max_length=500)]
    new_password: Password


class UserCreate(_Strict):
    username: Username
    display_name: Short = ""
    role: Role = "user"
    password: Password


class UserUpdate(_Strict):
    display_name: Short | None = None
    role: Role | None = None
    active: bool | None = None
    password: Password | None = None


class AccountExists(ValueError):
    pass


# Effets d'une perte d'accès (compte désactivé, supprimé, mot de passe changé) sur les autres briques : le connecteur
# y inscrit la révocation de ses jetons (connector.py). Fonctions (conn, user_id) appelées dans la transaction.
ACCESS_LOST_HOOKS: list[Any] = []


def access_lost(conn: sqlite3.Connection, user_id: int) -> None:
    for hook in ACCESS_LOST_HOOKS:
        hook(conn, user_id)


def create_account(db_path: Path, username: str, password: str, role: str = "user", display_name: str = "") -> int:
    """Crée un compte (commande create-admin, administration). AccountExists si l'identifiant est pris, ValueError si
    l'identifiant, le mot de passe ou le rôle sont invalides."""
    data = UserCreate.model_validate({"username": username, "password": password, "role": role,
                                      "display_name": display_name})
    password_hash = auth.hash_password(data.password)
    with db.transaction(db_path) as conn:
        return _insert_user(conn, data, password_hash)


def _insert_user(conn: sqlite3.Connection, data: UserCreate, password_hash: str) -> int:
    if conn.execute("SELECT 1 FROM users WHERE username = ?", (data.username,)).fetchone():
        raise AccountExists(f"L'identifiant « {data.username} » est déjà utilisé")
    return db.insert(conn, "users", {"username": data.username, "display_name": data.display_name or data.username,
                                     "password_hash": password_hash, "role": data.role})


# --- Session -------------------------------------------------------------------------------------

def _open_session(request: Request, user: dict[str, Any]) -> None:
    request.session.clear()
    request.session["uid"] = user["id"]
    request.session["epoch"] = user["session_epoch"]
    request.session["key"] = user["session_key"]
    request.session["web"] = user["web_epoch"]


async def status(request: Request) -> Response:
    cfg = request.app.state.settings
    user = await db.run_db(auth.load_session_user, cfg.db_path, request.session, write=False)
    return JSONResponse({"authenticated": user is not None, "user": auth.public_user(user) if user else None,
                         "version": cfg.version})


async def me(request: Request) -> Response:
    return JSONResponse(auth.public_user(auth.current_user(request)))


async def check_password(request: Request, username: str, password: str) -> dict[str, Any] | None:
    """Vérifie un identifiant et un mot de passe, limitation des tentatives comprise (connexion, autorisation OAuth).
    Renvoie le compte actif, ou None ; throttle.Refused levée en HTTPException 429."""
    client = request.client.host if request.client else "?"
    refused = await throttle.admit(client, username)
    if refused:
        raise HTTPException(429, refused.message, headers=refused.headers)
    user = await in_tx(request, lambda conn: db.row_to_dict(conn.execute(
        "SELECT * FROM users WHERE username = ? AND active = 1", (username.strip(),)).fetchone()), write=False)
    if user is None:
        await run_in_threadpool(auth.verify_dummy, password)
        ok = False
    else:
        ok = await run_in_threadpool(auth.verify_password, password, user["password_hash"])
    if not ok:
        await asyncio.sleep(FAIL_PAUSE)
        return None
    throttle.succeeded(client, username)

    def logged_in(conn: sqlite3.Connection) -> None:
        conn.execute("UPDATE users SET last_login_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = ?",
                     (user["id"],))
        throttle.remember(conn, user["id"], client)
    await in_tx(request, logged_in, write=True)
    return user


async def login(request: Request) -> Response:
    data = await parse(request, Login)
    user = await check_password(request, data.username, data.password)
    if user is None:
        raise HTTPException(401, "Identifiant ou mot de passe incorrect")
    _open_session(request, user)
    return JSONResponse({"authenticated": True, "user": auth.public_user(user)})


async def logout(request: Request) -> Response:
    """Ferme toutes les sessions de l'interface du compte (web_epoch, migration 011), sur tous les appareils. Les
    jetons du connecteur Claude et le jeton d'envoi restent valables : ils se révoquent à part (page Connecteur,
    jeton d'envoi) ; un changement de mot de passe coupe tout."""
    cfg = request.app.state.settings
    user = await db.run_db(auth.load_session_user, cfg.db_path, request.session, write=False)
    request.session.clear()
    if user is not None:
        await in_tx(request, lambda conn: conn.execute(
            "UPDATE users SET web_epoch = web_epoch + 1 WHERE id = ?", (user["id"],)), write=True)
    return JSONResponse({"authenticated": False})


async def change_password(request: Request) -> Response:
    """Limité comme la connexion (throttle, revue de sécurité B6) : une session volée ne permet pas d'essayer des
    mots de passe actuels à volonté."""
    user = auth.current_user(request)
    data = await parse(request, PasswordChange)
    client = request.client.host if request.client else "?"
    refused = await throttle.admit(client, user["username"])
    if refused:
        raise HTTPException(429, refused.message, headers=refused.headers)
    if not await run_in_threadpool(auth.verify_password, data.current_password, user["password_hash"]):
        await asyncio.sleep(FAIL_PAUSE)
        raise HTTPException(400, "Mot de passe actuel incorrect")
    throttle.succeeded(client, user["username"])
    password_hash = await run_in_threadpool(auth.hash_password, data.new_password)

    def change(conn: sqlite3.Connection) -> dict[str, Any]:
        conn.execute("UPDATE users SET password_hash = ?, session_epoch = session_epoch + 1 WHERE id = ?",
                     (password_hash, user["id"]))
        access_lost(conn, user["id"])
        return db.row_to_dict(conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone())
    _open_session(request, await in_tx(request, change))   # cette session reste ouverte, les autres sont fermées
    return JSONResponse({"changed": True})


# --- Administration des comptes ---------------------------------------------------------------------

def _user_out(conn: sqlite3.Connection, user_id: int) -> dict[str, Any]:
    row = db.row_to_dict(conn.execute(f"SELECT {USER_FIELDS} FROM users WHERE id = ?", (user_id,)).fetchone())
    if row is None:
        raise HTTPException(404, "Compte introuvable")
    row["active"] = bool(row["active"])
    return row


def _active_admins(conn: sqlite3.Connection, excluding: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM users WHERE role = 'admin' AND active = 1 AND id <> ?",
                        (excluding,)).fetchone()[0]


@threaded
def list_users(request: Request) -> Response:
    auth.require_admin(request)
    with tx(request) as conn:
        rows = db.rows_to_dicts(conn.execute(f"SELECT {USER_FIELDS} FROM users ORDER BY username COLLATE NOCASE"))
    for row in rows:
        row["active"] = bool(row["active"])
    return JSONResponse(rows)


async def create_user(request: Request) -> Response:
    auth.require_admin(request)
    data = await parse(request, UserCreate)
    password_hash = await run_in_threadpool(auth.hash_password, data.password)

    def work(conn: sqlite3.Connection) -> dict[str, Any]:
        try:
            uid = _insert_user(conn, data, password_hash)
        except AccountExists as exc:
            raise HTTPException(409, str(exc)) from None
        return _user_out(conn, uid)
    return JSONResponse(await in_tx(request, work), status_code=201)


async def update_user(request: Request) -> Response:
    me_ = auth.require_admin(request)
    uid = path_id(request)
    data = await parse(request, UserUpdate)
    values = data.model_dump(exclude_unset=True, exclude={"password"})
    if data.password:
        values["password_hash"] = await run_in_threadpool(auth.hash_password, data.password)

    def work(conn: sqlite3.Connection) -> dict[str, Any]:
        target = _user_out(conn, uid)
        loses_admin = target["role"] == "admin" and target["active"] and (
            values.get("role", "admin") != "admin" or values.get("active", True) is False)
        if uid == me_["id"] and loses_admin:
            raise HTTPException(400, "Vous ne pouvez pas retirer vos propres droits d'administrateur")
        if loses_admin and _active_admins(conn, uid) == 0:
            raise HTTPException(400, "Il doit rester au moins un administrateur actif")
        assignments = [f"{k} = ?" for k in values]
        params = [int(v) if isinstance(v, bool) else v for v in values.values()]
        cut = "password_hash" in values or values.get("active") is False
        if cut:
            assignments.append("session_epoch = session_epoch + 1")   # sessions et jetons du compte invalidés
        if assignments:
            conn.execute(f"UPDATE users SET {', '.join(assignments)} WHERE id = ?", [*params, uid])
        if cut:
            access_lost(conn, uid)
        return _user_out(conn, uid)
    return JSONResponse(await in_tx(request, work))


@threaded
def delete_user(request: Request) -> Response:
    me_ = auth.require_admin(request)
    uid = path_id(request)
    with tx(request) as conn:
        target = _user_out(conn, uid)
        if uid == me_["id"]:
            raise HTTPException(400, "Vous ne pouvez pas supprimer votre propre compte")
        if target["role"] == "admin" and _active_admins(conn, uid) == 0:
            raise HTTPException(400, "Il doit rester au moins un administrateur actif")
        access_lost(conn, uid)
        conn.execute("DELETE FROM users WHERE id = ?", (uid,))   # données du compte : ON DELETE CASCADE
    throttle.forget_account(target["username"])
    return Response(status_code=204)


PUBLIC_PATHS = {"/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/logout"}

routes = [
    Route("/api/auth/status", status),
    Route("/api/auth/login", login, methods=["POST"]),
    Route("/api/auth/logout", logout, methods=["POST"]),
    Route("/api/auth/me", me),
    Route("/api/auth/password", change_password, methods=["POST"]),
    Route("/api/admin/users", list_users),
    Route("/api/admin/users", create_user, methods=["POST"]),
    Route("/api/admin/users/{id:int}", update_user, methods=["PATCH"]),
    Route("/api/admin/users/{id:int}", delete_user, methods=["DELETE"]),
]
