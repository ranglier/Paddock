"""Jeton d'envoi du roster (migration 009) : un par compte, pour le script de synchronisation.

Distinct des jetons OAuth du connecteur et de la session : il ne vaut que pour POST /api/roster/preview et
POST /api/roster/upload (roster/api.py). Empreinte SHA-256 seulement ; le jeton n'est montré qu'à sa création.
Révoqué par le compte, par toute perte d'accès (mot de passe changé, compte désactivé ou supprimé).
"""

from __future__ import annotations

import secrets
import sqlite3
from typing import Any

from paddock.core import accounts, db
from paddock.core.connector import digest

PREFIX = "pdk_up_"


def create(conn: sqlite3.Connection, account_id: int) -> str:
    """Nouveau jeton du compte (remplace l'ancien) ; seule son empreinte est gardée."""
    token = PREFIX + secrets.token_urlsafe(32)
    conn.execute("INSERT INTO roster_upload_tokens (account_id, token_hash) VALUES (?, ?) "
                 "ON CONFLICT (account_id) DO UPDATE SET token_hash = excluded.token_hash, "
                 "created_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now'), last_used_at = NULL",
                 (account_id, digest(token)))
    return token


def revoke(conn: sqlite3.Connection, account_id: int) -> bool:
    return conn.execute("DELETE FROM roster_upload_tokens WHERE account_id = ?", (account_id,)).rowcount > 0


def state(conn: sqlite3.Connection, account_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT created_at, last_used_at FROM roster_upload_tokens WHERE account_id = ?",
                       (account_id,)).fetchone()
    if row is None:
        return {"exists": False}
    return {"exists": True, "created_at": row["created_at"], "last_used_at": row["last_used_at"]}


def authenticate(conn: sqlite3.Connection, token: str) -> dict[str, Any] | None:
    """Compte actif auquel appartient ce jeton d'envoi, ou None."""
    if not token.startswith(PREFIX):
        return None
    return db.row_to_dict(conn.execute(
        "SELECT u.* FROM roster_upload_tokens t JOIN users u ON u.id = t.account_id "
        "WHERE t.token_hash = ? AND u.active = 1", (digest(token),)).fetchone())


def touch(conn: sqlite3.Connection, account_id: int) -> None:
    conn.execute("UPDATE roster_upload_tokens SET last_used_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') "
                 "WHERE account_id = ?", (account_id,))


accounts.ACCESS_LOST_HOOKS.append(revoke)
