"""Dernier module de la suite (ordre alphabétique) : aucun test n'a tenté de joindre un hôte réel."""

from __future__ import annotations

import socket
import unittest

import tests
from paddock.watch import http


class NetworkGuardTest(unittest.TestCase):
    def test_guard_installed(self):
        self.assertIs(socket.getaddrinfo, tests._guarded_getaddrinfo)
        before = len(tests.NETWORK_ATTEMPTS)
        # Nom réservé (.invalid) : refusé par le garde-fou avant toute résolution, sans mandataire.
        with self.assertRaises(http.TransportError):
            http.urllib_transport("GET", "https://paddock-garde.invalid/", {}, None, 1.0)
        self.assertEqual(tests.NETWORK_ATTEMPTS[before:], ["paddock-garde.invalid"])
        del tests.NETWORK_ATTEMPTS[before:]

    def test_no_real_network_call_during_suite(self):
        self.assertEqual(tests.NETWORK_ATTEMPTS, [], "appel réseau réel tenté par un test : faux transport manquant")
