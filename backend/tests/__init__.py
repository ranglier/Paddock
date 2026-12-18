"""Garde-fou réseau de la suite de tests : aucun test ne doit joindre un hôte réel (uma.moe, Google Docs, service
de notification). Toute résolution de nom hors de la boucle locale est refusée (OSError, donc aucun paquet ne part)
et notée dans NETWORK_ATTEMPTS ; tests/test_zz_network_guard.py, lancé en dernier, échoue s'il y en a eu."""

from __future__ import annotations

import os
import socket
import urllib.request

NETWORK_ATTEMPTS: list[str] = []
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "0.0.0.0", "", None}
_real_getaddrinfo = socket.getaddrinfo


def _guarded_getaddrinfo(host, *args, **kwargs):
    name = host.decode() if isinstance(host, bytes) else host
    if name not in LOCAL_HOSTS:
        NETWORK_ATTEMPTS.append(str(name))
        raise OSError(f"Garde-fou des tests : appel réseau réel refusé ({name})")
    return _real_getaddrinfo(host, *args, **kwargs)


if socket.getaddrinfo is not _guarded_getaddrinfo:
    socket.getaddrinfo = _guarded_getaddrinfo
    # Un mandataire HTTP (variables *_proxy) recevrait la requête par la boucle locale et joindrait l'hôte à notre
    # place, hors de ce garde-fou : aucun mandataire pendant les tests.
    for _name in [k for k in os.environ if k.lower() in ("http_proxy", "https_proxy", "all_proxy")]:
        del os.environ[_name]
    urllib.request.getproxies = lambda: {}
