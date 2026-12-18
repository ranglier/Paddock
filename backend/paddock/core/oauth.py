"""Serveur d'autorisation OAuth 2.1 du connecteur Claude (spécification d'autorisation MCP), avec PKCE (S256).

Repris de Maze (backend/maze/oauth.py) : voir PROVENANCE.md. Parcours : claude.ai découvre les adresses
(/.well-known/…) et ouvre /oauth/authorize dans le navigateur ; le joueur saisit le mot de passe du compte Paddock
propriétaire du client OAuth et autorise ; claude.ai reçoit un code à usage unique, qu'il échange (avec le secret du
client et la preuve PKCE) contre un jeton d'accès sur /oauth/token. Le compte servi est celui qui a autorisé.
Différence avec Maze : tout compte actif peut autoriser, pour lui-même seulement (client du compte).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import secrets
import sqlite3
import time
from typing import Any
from urllib.parse import unquote_plus, urlencode, urlparse

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from . import accounts, connector
from .web import in_tx

CODE_SECONDS = 300
MAX_PENDING_CODES = 100
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
_codes = connector.PENDING_CODES


async def not_found(request: Request) -> Response:
    return JSONResponse({"detail": "Introuvable"}, status_code=404)


async def authorization_server(request: Request) -> Response:
    base = connector.public_base(request)
    return JSONResponse({
        "issuer": base,
        "authorization_endpoint": f"{base}/oauth/authorize",
        "token_endpoint": f"{base}/oauth/token",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["client_secret_post", "client_secret_basic"],
        "scopes_supported": [connector.SCOPE],
        "authorization_response_iss_parameter_supported": True,
        "service_documentation": f"{base}/#/claude",
    })


async def protected_resource(request: Request) -> Response:
    base = connector.public_base(request)
    return JSONResponse({"resource": f"{base}/mcp", "authorization_servers": [base],
                         "bearer_methods_supported": ["header"], "scopes_supported": [connector.SCOPE],
                         "resource_name": "Paddock"})


# --- Page d'autorisation -------------------------------------------------------------------------

PAGE = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>Autoriser Claude | Paddock</title>
<style>
:root {{ color-scheme: dark; }}
body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; background: #0E1411; color: #EAF1EC;
  font: 16px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; padding: 16px; box-sizing: border-box; }}
main {{ width: 100%; max-width: 420px; background: #18211C; border: 1px solid #2A362F; border-radius: 14px;
  padding: 24px; box-sizing: border-box; }}
h1 {{ font-size: 22px; margin: 0 0 8px; }}
p {{ margin: 0 0 14px; color: #A3B5A9; }}
.note {{ border: 1px solid #F3C063; color: #F3C063; border-radius: 8px; padding: 10px 12px; }}
.error {{ border: 1px solid #F49A8C; color: #F49A8C; border-radius: 8px; padding: 10px 12px; }}
label {{ display: block; font-size: 14px; color: #A3B5A9; margin: 12px 0 4px; }}
input {{ width: 100%; box-sizing: border-box; padding: 12px; border-radius: 8px; border: 1px solid #2A362F;
  background: #0E1411; color: #EAF1EC; font: inherit; }}
/* Autoriser est le premier bouton du document (c'est lui qu'envoie la touche Entrée) ; l'ordre inversé le
   garde à droite à l'écran. */
.actions {{ display: flex; flex-direction: row-reverse; justify-content: flex-end; gap: 10px; margin-top: 20px; }}
button {{ flex: 1; min-height: 44px; border-radius: 8px; border: 1px solid #2A362F; background: #18211C;
  color: #EAF1EC; font: inherit; }}
button[value=allow] {{ background: #6FD79A; border-color: #6FD79A; color: #0E1411; font-weight: 600; }}
</style></head><body><main>{body}</main></body></html>"""


def _page(body: str, status: int = 200, headers: dict[str, str] | None = None) -> HTMLResponse:
    return HTMLResponse(PAGE.format(body=body), status_code=status, headers={**NO_STORE, **(headers or {})})


def _error_page(message: str) -> HTMLResponse:
    return _page(f"<h1>Autorisation impossible</h1><p class=\"error\">{html.escape(message)}</p>", 400)


def _redirect(uri: str, params: dict[str, str]) -> RedirectResponse:
    sep = "&" if "?" in uri else "?"
    return RedirectResponse(f"{uri}{sep}{urlencode({k: v for k, v in params.items() if v})}", status_code=303)


REQUEST_FIELDS = ("client_id", "redirect_uri", "state", "code_challenge", "code_challenge_method", "scope", "resource")


def _check_request(request: Request, conn: sqlite3.Connection,
                   params: dict[str, str]) -> tuple[Response | None, dict[str, Any] | None]:
    """Vérifie une demande d'autorisation : (réponse d'erreur, None) ou (None, client). Client ou adresse de retour
    invalides : page d'erreur, jamais de redirection vers une adresse douteuse."""
    client = connector.find_client(conn, params.get("client_id", ""))
    if client is None:
        return _error_page("Client inconnu. Vérifiez l'identifiant client saisi dans claude.ai "
                           "(Paddock > Connecteur Claude)."), None
    redirect_uri = params.get("redirect_uri", "")
    if not connector.redirect_allowed(redirect_uri):
        return _error_page("Adresse de retour non autorisée."), None
    state = params.get("state", "")
    if params.get("response_type", "code") != "code":
        return _redirect(redirect_uri, {"error": "unsupported_response_type", "state": state}), None
    if not params.get("code_challenge") or params.get("code_challenge_method") != "S256":
        return _redirect(redirect_uri, {"error": "invalid_request", "state": state,
                                        "error_description": "PKCE (S256) obligatoire"}), None
    resource = params.get("resource", "").rstrip("/")
    base = connector.public_base(request)
    if resource and resource not in (base, f"{base}/mcp"):
        return _redirect(redirect_uri, {"error": "invalid_target", "state": state}), None
    return None, client


def _consent_body(params: dict[str, str], enabled: bool, error: str = "", username: str = "") -> str:
    target = urlparse(params.get("redirect_uri", ""))
    destination = "Claude Code sur cet ordinateur" if target.scheme == "http" else (target.hostname or "")
    paused = "" if enabled else ("<p class=\"note\">Le connecteur est coupé sur cette instance : Claude ne pourra rien "
                                 "lire avant qu'un administrateur ne l'active.</p>")
    hidden = "".join(f"<input type=\"hidden\" name=\"{k}\" value=\"{html.escape(params.get(k, ''))}\">"
                     for k in REQUEST_FIELDS)
    err = f"<p class=\"error\">{html.escape(error)}</p>" if error else ""
    return f"""<h1>Autoriser Claude</h1>
<p>Claude demande à lire et modifier vos données Paddock en votre nom. Il ne verra que les données de votre compte.</p>
{paused}<p>Retour après autorisation : <strong>{html.escape(destination)}</strong></p>{err}
<form method="post" action="/oauth/authorize">{hidden}
<label for="u">Identifiant</label>
<input id="u" type="text" name="username" autocomplete="username" autocapitalize="none" required
 value="{html.escape(username)}">
<label for="p">Mot de passe</label>
<input id="p" type="password" name="password" autocomplete="current-password" required>
<div class="actions"><button type="submit" name="action" value="allow">Autoriser</button>
<button type="submit" name="action" value="deny" formnovalidate>Refuser</button></div>
</form>"""


async def authorize(request: Request) -> Response:
    if request.method == "GET":
        params = {k: v[:2000] for k, v in request.query_params.items()}
    else:
        form = await request.form(max_files=0, max_fields=20)
        params = {k: str(form.get(k, ""))[:2000] for k in (*REQUEST_FIELDS, "username", "password", "action")}

    def check(conn: sqlite3.Connection):
        failure, client = _check_request(request, conn, params)
        return failure, client, connector.is_enabled(conn)
    failure, client, enabled = await in_tx(request, check, write=False)
    if failure:
        return failure
    if request.method == "GET":
        return _page(_consent_body(params, enabled))
    if params["action"] != "allow":
        return _redirect(params["redirect_uri"], {"error": "access_denied", "state": params["state"]})

    try:
        user = await accounts.check_password(request, params["username"], params["password"])
    except HTTPException as exc:   # trop d'essais (429)
        return _page(_consent_body(params, enabled, str(exc.detail), params["username"]), exc.status_code,
                     exc.headers)
    if user is None:
        return _page(_consent_body(params, enabled, "Identifiant ou mot de passe incorrect.", params["username"]), 401)
    if user["id"] != client["account_id"]:
        return _page(_consent_body(params, enabled, "Ce client OAuth appartient à un autre compte : saisissez dans "
                                   "claude.ai l'identifiant client affiché par votre propre compte Paddock.",
                                   params["username"]), 403)

    code = secrets.token_urlsafe(32)
    for key in [k for k, v in _codes.items() if v["expires"] < time.time()]:
        _codes.pop(key, None)
    if len(_codes) >= MAX_PENDING_CODES:
        _codes.pop(next(iter(_codes)))
    _codes[connector.digest(code)] = {
        "account_id": user["id"], "session_key": user["session_key"], "client_row": client["id"],
        "redirect_uri": params["redirect_uri"], "challenge": params["code_challenge"],
        "expires": time.time() + CODE_SECONDS,
    }
    return _redirect(params["redirect_uri"], {"code": code, "state": params["state"],
                                              "iss": connector.public_base(request)})


# --- Point de jeton ----------------------------------------------------------------------------

def _token_error(error: str, description: str, status: int = 400) -> JSONResponse:
    headers = dict(NO_STORE)
    if error == "invalid_client":
        headers["WWW-Authenticate"] = 'Basic realm="Paddock"'
    return JSONResponse({"error": error, "error_description": description}, status_code=status, headers=headers)


def _client_credentials(request: Request, form) -> tuple[str, str]:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("basic "):
        try:
            client_id, _, secret = base64.b64decode(header[6:].strip()).decode().partition(":")
            return unquote_plus(client_id), unquote_plus(secret)
        except (ValueError, UnicodeDecodeError):
            return "", ""
    return str(form.get("client_id", "")), str(form.get("client_secret", ""))


def _pkce_ok(verifier: str, challenge: str) -> bool:
    if not 43 <= len(verifier) <= 128:
        return False
    computed = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return hmac.compare_digest(computed, challenge)


async def token(request: Request) -> Response:
    form = await request.form(max_files=0, max_fields=20)
    client_id, secret = _client_credentials(request, form)
    client = await in_tx(request, lambda conn: connector.find_client(conn, client_id, secret), write=False) \
        if secret else None
    if client is None:
        return _token_error("invalid_client", "Identifiant ou secret du client incorrect", 401)
    grant = str(form.get("grant_type", ""))

    if grant == "authorization_code":
        pending = _codes.pop(connector.digest(str(form.get("code", ""))), None)
        if (pending is None or pending["expires"] < time.time() or pending["client_row"] != client["id"]
                or pending["redirect_uri"] != str(form.get("redirect_uri", ""))):
            return _token_error("invalid_grant", "Code d'autorisation invalide ou expiré")
        if not _pkce_ok(str(form.get("code_verifier", "")), pending["challenge"]):
            return _token_error("invalid_grant", "Preuve PKCE incorrecte")

        def issue(conn: sqlite3.Connection) -> dict[str, Any] | None:
            user = connector.valid_account(conn, pending["account_id"], pending["session_key"])
            if user is None or connector.find_client(conn, client_id) is None:
                return None
            return connector.issue_tokens(conn, user, client["id"])
        tokens = await in_tx(request, issue, write=True)
        if tokens is None:
            return _token_error("invalid_grant", "Ce compte n'est plus actif ou a changé de mot de passe")
        return JSONResponse(tokens, headers=NO_STORE)

    if grant == "refresh_token":
        refresh = str(form.get("refresh_token", ""))
        tokens = await in_tx(request, lambda conn: connector.refresh_tokens(conn, refresh, client["id"]), write=True)
        if tokens is None:
            return _token_error("invalid_grant", "Jeton de rafraîchissement invalide ou révoqué")
        return JSONResponse(tokens, headers=NO_STORE)

    return _token_error("unsupported_grant_type", "Type d'autorisation non pris en charge")


routes = [
    Route("/.well-known/oauth-authorization-server", authorization_server),
    Route("/.well-known/oauth-authorization-server/mcp", authorization_server),
    Route("/.well-known/oauth-protected-resource", protected_resource),
    Route("/.well-known/oauth-protected-resource/mcp", protected_resource),
    Route("/oauth/authorize", authorize, methods=["GET", "POST"]),
    Route("/oauth/token", token, methods=["POST"]),
    # Le reste de ces espaces : 404 JSON, et non la page de l'interface, que des clients OAuth prendraient pour du JSON.
    Route("/.well-known/{path:path}", not_found, methods=["GET", "POST"]),
    Route("/oauth/{path:path}", not_found, methods=["GET", "POST"]),
]
