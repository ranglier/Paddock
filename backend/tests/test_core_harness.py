"""Outils des tests du socle : vrai serveur uvicorn lancé dans un fil, client HTTP minimal (urllib).

Ce module ne contient aucun test : il est importé par les fichiers test_core_*.py.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import socket
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any

import uvicorn

from paddock.core import accounts, throttle
from paddock.core.config import load_settings

ADMIN = ("admin", "admin-mot-de-passe")
CALLBACK = "https://claude.ai/api/mcp/auth_callback"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102
        return None


class Client:
    """Navigateur minimal : son propre pot à cookies. Les requêtes modifiantes portent l'en-tête Origin du serveur,
    sauf origin=None (aucun en-tête) ou une autre valeur."""

    def __init__(self, base: str):
        self.base = base
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()), _NoRedirect())

    def call(self, method: str, path: str, body: Any = None, form: dict[str, str] | None = None,
             headers: dict[str, str] | None = None, origin: str | None = "same") -> tuple[int, Any, Any]:
        headers = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        if method not in ("GET", "HEAD") and origin is not None:
            headers["Origin"] = self.base if origin == "same" else origin
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with self.opener.open(req) as resp:
                return resp.status, _decode(resp.read(), resp.headers), resp.headers
        except urllib.error.HTTPError as err:
            return err.code, _decode(err.read(), err.headers), err.headers

    def login(self, username: str, password: str) -> int:
        return self.call("POST", "/api/auth/login", {"username": username, "password": password})[0]


def _decode(payload: bytes, headers) -> Any:
    if "json" in headers.get("Content-Type", "") and payload:
        return json.loads(payload)
    return payload.decode("utf-8", "replace")


class Server:
    """Instance Paddock de test, données dans un dossier temporaire. Un administrateur existe (créé comme par
    `python -m paddock create-admin`) et self.admin est connecté en son nom."""

    def __init__(self, with_admin: bool = True):
        from paddock.app import create_app
        throttle.reset()
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        static = data / "static"
        static.mkdir()
        (static / "index.html").write_text("<!doctype html><title>Paddock</title>", encoding="utf-8")
        self.port = _free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        # Adresse publique réglée comme en production (A4) ; cookie non Secure : le serveur de test est en HTTP.
        self.cfg = load_settings({"PADDOCK_DATA_DIR": str(data / "donnees"), "PADDOCK_STATIC_DIR": str(static),
                                  "PADDOCK_PUBLIC_URL": self.base, "PADDOCK_COOKIE_SECURE": "false"})
        self.app = create_app(self.cfg)
        self.server = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        for _ in range(400):
            if self.server.started or not self.thread.is_alive():
                break
            time.sleep(0.02)
        if not self.server.started:
            self.server.should_exit = True
            raise RuntimeError("Serveur de test non démarré")
        self.admin = Client(self.base)
        if with_admin:
            accounts.create_account(self.cfg.db_path, ADMIN[0], ADMIN[1], role="admin")
            assert self.admin.login(*ADMIN) == 200

    @property
    def db_path(self) -> Path:
        return self.cfg.db_path

    def client(self) -> Client:
        return Client(self.base)

    def add_user(self, username: str, password: str, role: str = "user") -> int:
        status, out, _ = self.admin.call("POST", "/api/admin/users",
                                         {"username": username, "password": password, "role": role})
        assert status == 201, (status, out)
        return out["id"]

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(5)
        self.tmp.cleanup()


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def oauth_tokens(server: Server, client: Client, username: str, password: str) -> dict[str, Any]:
    """Parcours complet : identifiants du client OAuth du compte (créés depuis sa session), autorisation avec PKCE
    sur la page de consentement, échange du code au point de jeton. Renvoie la réponse du point de jeton."""
    status, creds, _ = client.call("POST", "/api/connector/credentials", {})
    assert status == 201, (status, creds)
    verifier, challenge = pkce_pair()
    params = {"response_type": "code", "client_id": creds["client_id"], "redirect_uri": CALLBACK,
              "state": "etat-1", "code_challenge": challenge, "code_challenge_method": "S256"}
    status, page, _ = Client(server.base).call("GET", "/oauth/authorize?" + urllib.parse.urlencode(params))
    assert status == 200, (status, page)
    browser = Client(server.base)
    status, _, headers = browser.call("POST", "/oauth/authorize",
                                      form={**params, "username": username, "password": password, "action": "allow"})
    assert status == 303, status
    query = urllib.parse.parse_qs(urllib.parse.urlparse(headers["Location"]).query)
    assert query["state"] == ["etat-1"], query
    status, tokens, _ = Client(server.base).call("POST", "/oauth/token", origin=None, form={
        "grant_type": "authorization_code", "code": query["code"][0], "redirect_uri": CALLBACK,
        "code_verifier": verifier, "client_id": creds["client_id"], "client_secret": creds["client_secret"]})
    assert status == 200, (status, tokens)
    return {**tokens, "client_id": creds["client_id"], "client_secret": creds["client_secret"]}


def mcp(server: Server, token: str, method: str, params: dict[str, Any] | None = None) -> tuple[int, Any]:
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    status, out, _ = Client(server.base).call("POST", "/mcp", body, headers={"Authorization": f"Bearer {token}"},
                                              origin=None)
    return status, out


def call_tool(server: Server, token: str, name: str, arguments: dict[str, Any] | None = None) -> tuple[bool, Any]:
    """Appel d'outil : (isError, contenu décodé du JSON quand c'en est, texte sinon)."""
    status, out = mcp(server, token, "tools/call", {"name": name, "arguments": arguments or {}})
    assert status == 200, (status, out)
    result = out["result"]
    text = result["content"][0]["text"]
    try:
        data = json.loads(text)
    except ValueError:
        data = text
    return result["isError"], data
