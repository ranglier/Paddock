"""Page d'autorisation OAuth : la touche Entrée doit autoriser, pas refuser."""

from __future__ import annotations

import unittest

from paddock.core import oauth


class ConsentFormTest(unittest.TestCase):
    def test_enter_key_submits_allow(self) -> None:
        # Un navigateur qui valide un formulaire par la touche Entrée envoie le PREMIER bouton d'envoi du document.
        body = oauth._consent_body({"redirect_uri": "https://claude.ai/api/mcp/auth_callback"}, True)
        allow, deny = body.index('value="allow"'), body.index('value="deny"')
        self.assertLess(allow, deny, "Entrée dans le champ du mot de passe enverrait un refus")
