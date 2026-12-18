"""Réglages d'instance (paddock.settings.store) : valeurs, priorité de l'environnement, secrets en fichiers."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from paddock.settings import store

KEY = "cle-factice-store-0123456789"
TOKEN = "jeton-factice-notif-987654"


class StoreTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data_dir = Path(tmp.name)


class ValuesTest(StoreTestCase):
    def test_defaults(self) -> None:
        values = store.resolve(self.data_dir, env={})
        self.assertFalse(values["watch_enabled"]["value"])
        self.assertEqual(values["watch_enabled"]["source"], "default")
        self.assertFalse(values["watch_enabled"]["locked"])
        self.assertEqual(values["watch_interval_hours"]["value"], 24)
        self.assertEqual(values["notify_url"]["value"], "")
        self.assertTrue(values["umamoe_search_enabled"]["value"])
        self.assertEqual(values["umamoe_max_per_day"]["value"], store.FIELDS["umamoe_max_per_day"].default)
        self.assertFalse((self.data_dir / store.DIRNAME).exists(), "lire ne crée rien")

    def test_set_and_read_back(self) -> None:
        store.update(self.data_dir, {"watch_enabled": True, "watch_interval_hours": 12,
                                     "notify_url": "https://ntfy.example/sujet"}, env={})
        values = store.resolve(self.data_dir, env={})
        self.assertTrue(values["watch_enabled"]["value"])
        self.assertEqual(values["watch_enabled"]["source"], "admin")
        self.assertIsNotNone(values["watch_enabled"]["updated_at"])
        self.assertEqual(values["watch_interval_hours"]["value"], 12)
        self.assertEqual(values["notify_url"]["value"], "https://ntfy.example/sujet")
        path = self.data_dir / store.DIRNAME / store.VALUES_FILE
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["values"]["watch_interval_hours"], 12)
        # Valeur vide : retour au défaut.
        store.update(self.data_dir, {"notify_url": ""}, env={})
        self.assertEqual(store.resolve(self.data_dir, env={})["notify_url"]["source"], "default")

    def test_hard_limits_refused(self) -> None:
        cases = {
            "watch_interval_hours": [0, 0.5, store.FIELDS["watch_interval_hours"].maximum + 1, "12", True],
            "umamoe_max_per_day": [0, store.FIELDS["umamoe_max_per_day"].maximum + 1, 2.5],
            "umamoe_max_per_minute": [0, store.FIELDS["umamoe_max_per_minute"].maximum + 1],
            "watch_enabled": ["oui", 1],
            "notify_url": ["ftp://x.example/a", "https://u:p@ntfy.example/s", "https://ntfy.example/a b",
                           "notifications", "https://" + "a" * 3000],
        }
        for key, values in cases.items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    store.update(self.data_dir, {key: value}, env={})
        with self.assertRaises(ValueError):
            store.update(self.data_dir, {"inconnu": 1}, env={})
        self.assertEqual(store.resolve(self.data_dir, env={})["umamoe_max_per_day"]["source"], "default")

    def test_hard_maxima_are_far_below_umamoe_thresholds(self) -> None:
        """Repères lus dans le code public de uma.moe (non vérifiés) : mode leurre au-delà d'environ 10 000
        recherches par 24 h ; Paddock reste à deux ordres de grandeur en dessous."""
        self.assertLessEqual(store.FIELDS["umamoe_max_per_day"].maximum, 100)
        self.assertLessEqual(store.FIELDS["umamoe_max_per_minute"].maximum, 5)
        self.assertLessEqual(store.FIELDS["umamoe_max_per_day"].default, 30)

    def test_corrupt_file_falls_back_to_defaults(self) -> None:
        folder = self.data_dir / store.DIRNAME
        folder.mkdir()
        (folder / store.VALUES_FILE).write_text("{pas du json", encoding="utf-8")
        with self.assertLogs("paddock.settings", "WARNING"):
            values = store.resolve(self.data_dir, env={})
        self.assertEqual(values["watch_interval_hours"]["value"], 24)


class EnvironmentPriorityTest(StoreTestCase):
    def test_environment_wins_and_locks(self) -> None:
        store.update(self.data_dir, {"watch_enabled": False, "watch_interval_hours": 48,
                                     "notify_url": "https://a.example/x"}, env={})
        env = {"PADDOCK_WATCH_ENABLED": "true", "PADDOCK_WATCH_INTERVAL_HOURS": "6",
               "PADDOCK_NOTIFY_URL": "https://b.example/y"}
        values = store.resolve(self.data_dir, env=env)
        self.assertTrue(values["watch_enabled"]["value"])
        self.assertEqual(values["watch_enabled"]["source"], "env")
        self.assertTrue(values["watch_enabled"]["locked"])
        self.assertEqual(values["watch_interval_hours"]["value"], 6)
        self.assertEqual(values["notify_url"]["value"], "https://b.example/y")
        for key in ("watch_enabled", "watch_interval_hours", "notify_url"):
            with self.subTest(key=key), self.assertRaises(store.SettingLocked):
                store.update(self.data_dir, {key: values[key]["value"]}, env=env)

    def test_old_compose_defaults_do_not_lock(self) -> None:
        """L'ancien exemple compose passait toujours PADDOCK_WATCH_ENABLED=false et INTERVAL_HOURS=24 : ces valeurs,
        égales aux défauts, ne fixent rien (sinon l'écran serait bloqué sur toutes les installations existantes)."""
        env = {"PADDOCK_WATCH_ENABLED": "false", "PADDOCK_WATCH_INTERVAL_HOURS": "24", "PADDOCK_NOTIFY_URL": ""}
        store.update(self.data_dir, {"watch_enabled": True, "watch_interval_hours": 12}, env=env)
        values = store.resolve(self.data_dir, env=env)
        self.assertTrue(values["watch_enabled"]["value"])
        self.assertFalse(values["watch_enabled"]["locked"])
        self.assertEqual(values["watch_interval_hours"]["value"], 12)

    def test_environment_interval_floor(self) -> None:
        values = store.resolve(self.data_dir, env={"PADDOCK_WATCH_INTERVAL_HOURS": "0.1"})
        self.assertEqual(values["watch_interval_hours"]["value"], 1)


class SecretsTest(StoreTestCase):
    def test_write_read_state_erase(self) -> None:
        self.assertFalse(store.secret_state(self.data_dir, "umamoe_api_key", env={})["defined"])
        store.write_secret(self.data_dir, "umamoe_api_key", f"  {KEY}\n", env={})
        state = store.secret_state(self.data_dir, "umamoe_api_key", env={})
        self.assertEqual(state["defined"], True)
        self.assertEqual(state["source"], "admin")
        self.assertIsNotNone(state["set_at"])
        self.assertNotIn(KEY, json.dumps(state))
        self.assertEqual(store.read_secret(self.data_dir, "umamoe_api_key", env={}), KEY)
        path = store.secret_path(self.data_dir, "umamoe_api_key")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        # Remplacement atomique : aucun fichier provisoire laissé.
        store.write_secret(self.data_dir, "umamoe_api_key", KEY + "b", env={})
        self.assertEqual(store.read_secret(self.data_dir, "umamoe_api_key", env={}), KEY + "b")
        self.assertEqual(sorted(p.name for p in path.parent.iterdir()), [path.name])
        self.assertTrue(store.erase_secret(self.data_dir, "umamoe_api_key", env={}))
        self.assertFalse(path.exists())
        self.assertIsNone(store.read_secret(self.data_dir, "umamoe_api_key", env={}))
        self.assertFalse(store.erase_secret(self.data_dir, "umamoe_api_key", env={}))

    def test_secret_never_in_values_file(self) -> None:
        store.write_secret(self.data_dir, "notify_token", TOKEN, env={})
        store.update(self.data_dir, {"watch_enabled": True}, env={})
        content = (self.data_dir / store.DIRNAME / store.VALUES_FILE).read_text(encoding="utf-8")
        self.assertNotIn(TOKEN, content)

    def test_invalid_secret_refused_without_echo(self) -> None:
        for name, value in (("umamoe_api_key", "cle avec espace"), ("umamoe_api_key", "x" * 300),
                            ("umamoe_api_key", ""), ("notify_token", "a\nb"), ("notify_token", "   ")):
            with self.subTest(name=name), self.assertRaises(ValueError) as caught:
                store.write_secret(self.data_dir, name, value, env={})
            if value.strip():
                self.assertNotIn(value.strip(), str(caught.exception))
        self.assertFalse(store.secret_path(self.data_dir, "umamoe_api_key").exists())
        with self.assertRaises(KeyError):
            store.write_secret(self.data_dir, "autre", "x", env={})

    def test_environment_secret_wins(self) -> None:
        store.write_secret(self.data_dir, "umamoe_api_key", KEY, env={})
        env_file = self.data_dir / "cle-du-serveur"
        env_file.write_text("cle-du-serveur-123\n", encoding="utf-8")
        for env in ({"PADDOCK_UMAMOE_API_KEY_FILE": str(env_file)}, {"PADDOCK_UMAMOE_API_KEY": "cle-du-serveur-123"}):
            with self.subTest(env=list(env)):
                state = store.secret_state(self.data_dir, "umamoe_api_key", env=env)
                self.assertEqual((state["source"], state["locked"], state["defined"]), ("env", True, True))
                self.assertEqual(store.read_secret(self.data_dir, "umamoe_api_key", env=env), "cle-du-serveur-123")
                with self.assertRaises(store.SettingLocked):
                    store.write_secret(self.data_dir, "umamoe_api_key", "autre-cle", env=env)
                with self.assertRaises(store.SettingLocked):
                    store.erase_secret(self.data_dir, "umamoe_api_key", env=env)
        # Fichier de secret Docker illisible : fixé quand même par la configuration, mais absent.
        env = {"PADDOCK_UMAMOE_API_KEY_FILE": str(self.data_dir / "absent")}
        state = store.secret_state(self.data_dir, "umamoe_api_key", env=env)
        self.assertEqual((state["source"], state["defined"]), ("env", False))
        self.assertIsNone(store.read_secret(self.data_dir, "umamoe_api_key", env=env))

    def test_notify_token_file_path(self) -> None:
        self.assertEqual(store.secret_file(self.data_dir, "notify_token", env={}), "")
        store.write_secret(self.data_dir, "notify_token", TOKEN, env={})
        self.assertEqual(store.secret_file(self.data_dir, "notify_token", env={}),
                         str(store.secret_path(self.data_dir, "notify_token")))
        env = {"PADDOCK_NOTIFY_TOKEN_FILE": "/run/secrets/jeton"}
        self.assertEqual(store.secret_file(self.data_dir, "notify_token", env=env), "/run/secrets/jeton")

    def test_tight_permissions_restored(self) -> None:
        folder = self.data_dir / store.DIRNAME
        folder.mkdir(mode=0o755)
        os.chmod(folder, 0o755)
        store.write_secret(self.data_dir, "notify_token", TOKEN, env={})
        self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)


if __name__ == "__main__":
    unittest.main()
