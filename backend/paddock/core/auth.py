"""Mots de passe (scrypt), utilisateur de la session, contrôle des rôles.

Repris de Maze (backend/maze/auth.py) : voir PROVENANCE.md. Pas de droits par campagne : un compte ne voit que ses
propres données, l'administrateur gère les comptes sans voir leurs données.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from pathlib import Path
from typing import Any

from starlette.exceptions import HTTPException
from starlette.requests import Request

from . import db

# scrypt : N=2^15, r=8, p=1 (environ 32 Mo de mémoire par vérification).
_N, _R, _P = 2**15, 8, 1
_MAXMEM = 64 * 1024 * 1024
ROLES = ("admin", "user")


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=_MAXMEM, dklen=32)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, digest = stored.split("$")
        if algo != "scrypt":
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r),
                                p=int(p), maxmem=_MAXMEM, dklen=len(expected))
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


# Empreinte factice : même coût de calcul quand l'identifiant n'existe pas.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def verify_dummy(password: str) -> None:
    verify_password(password, _DUMMY_HASH)


PUBLIC_USER_FIELDS = ("id", "username", "display_name", "role")


def public_user(user: dict[str, Any]) -> dict[str, Any]:
    return {k: user[k] for k in PUBLIC_USER_FIELDS}


def load_session_user(db_path: Path, session: dict[str, Any]) -> dict[str, Any] | None:
    """Compte actif de la session, si son époque, son époque d'interface (déconnexion) et sa clé de session n'ont pas
    changé depuis la connexion."""
    user_id = session.get("uid")
    if not user_id:
        return None
    # Appelée dans la boucle d'événements à chaque requête : lecture courte (WAL), 503 « réessayez » au pire.
    conn = db.connect(db_path, db.LOOP_TIMEOUT)
    try:
        user = db.row_to_dict(conn.execute("SELECT * FROM users WHERE id = ? AND active = 1", (user_id,)).fetchone())
    finally:
        conn.close()
    if user is None or user["session_epoch"] != session.get("epoch"):
        return None
    if user["web_epoch"] != session.get("web", 0):   # « Se déconnecter » a fermé les sessions du compte
        return None
    if not user["session_key"] or not hmac.compare_digest(user["session_key"], str(session.get("key", ""))):
        return None
    return user


def current_user(request: Request) -> dict[str, Any]:
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(401, "Authentification requise")
    return user


def require_admin(request: Request) -> dict[str, Any]:
    user = current_user(request)
    if user["role"] != "admin":
        raise HTTPException(403, "Réservé aux administrateurs")
    return user
