"""Mise à jour depuis l'administration (core/updater.py) : lecture de l'état publié par le service paddock-updater
de l'hôte (dossier status/, monté en lecture seule), dépôt de la demande dans control/, routes réservées à
l'administrateur et protégées comme toute route d'écriture.
"""

from __future__ import annotations

import dataclasses
import fcntl
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from paddock.core import toolkit, updater
from paddock.core.config import load_settings
from tests.test_core_harness import Server


class UpdaterDirs(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.control = self.root / "control"
        self.status = self.root / "status"
        self.control.mkdir()
        self.status.mkdir()

    def publish(self, state: str | None = "idle", **info: str) -> None:
        if state is not None:
            (self.status / "state").write_text(state + "\n")
        (self.status / "info").write_text("".join(f"{k}={v}\n" for k, v in info.items()))


class StatusTest(UpdaterDirs):
    def test_not_installed(self) -> None:
        self.assertFalse(updater.read_status(None, None)["installed"])
        self.assertFalse(updater.read_status(self.control, None)["installed"])
        self.assertFalse(updater.read_status(self.root / "absent", self.status)["installed"])
        # Dossiers montés mais service jamais passé : rien de publié.
        self.assertFalse(updater.read_status(self.control, self.status)["installed"])

    def test_published_state(self) -> None:
        self.publish("success", current="abc1234", available="def5678", branch="main",
                     checked_at="2026-12-12T08:00:00Z", message="Mise à jour terminée (version abc1234).",
                     check_message="2 modification(s) disponible(s).", ignored="x")
        (self.status / "commits.tsv").write_text("def5678\t2026-12-11T10:00:00+01:00\tPréparations : niveaux\n"
                                                 "ligne mal formée\n"
                                                 "aaa1111\t2026-12-10T10:00:00+01:00\tTitre\tavec tabulation\n")
        (self.status / "update.log").write_text("".join(f"ligne {i}\n" for i in range(500)))
        out = updater.read_status(self.control, self.status)
        self.assertTrue(out["installed"])
        self.assertEqual(out["state"], "success")
        self.assertEqual((out["current"], out["available"], out["branch"]), ("abc1234", "def5678", "main"))
        self.assertEqual(out["message"], "Mise à jour terminée (version abc1234).")
        self.assertFalse(out["check_failed"])
        self.assertNotIn("ignored", out)
        self.assertEqual([c["hash"] for c in out["commits"]], ["def5678", "aaa1111"])
        self.assertEqual(out["commits"][1]["subject"], "Titre\tavec tabulation")
        lines = out["log"].splitlines()
        self.assertEqual(len(lines), updater.LOG_LINES)
        self.assertEqual(lines[-1], "ligne 499")
        self.assertFalse(out["pending"])

    def test_check_failed_and_pending(self) -> None:
        self.publish("idle", check_message="Échec de la vérification : réseau")
        (self.control / "request").write_text("check\nadmin\n")
        out = updater.read_status(self.control, self.status)
        self.assertTrue(out["check_failed"])
        self.assertTrue(out["pending"])

    def test_bounded_reads(self) -> None:
        """Lecture bornée : un fichier démesuré n'est lu que jusqu'à sa limite ; le journal garde sa fin."""
        self.publish("idle")
        with (self.status / "update.log").open("w") as handle:
            handle.write("début\n" + "x" * (updater.MAX_LOG_BYTES * 2) + "\nfin du journal\n")
        (self.status / "commits.tsv").write_text("a\tb\tc\n" * 100_000)
        out = updater.read_status(self.control, self.status)
        self.assertTrue(out["log"].endswith("fin du journal"))
        self.assertNotIn("début", out["log"])
        self.assertLessEqual(len(out["commits"]), updater.MAX_COMMITS)

    def test_symlinks_and_non_regular_files_ignored(self) -> None:
        secret = self.root / "secret.txt"
        secret.write_text("current=fuite\n")
        (self.status / "info").symlink_to(secret)
        (self.status / "state").write_text("idle\n")
        (self.status / "update.log").mkdir()
        out = updater.read_status(self.control, self.status)
        self.assertIsNone(out["current"])
        self.assertEqual(out["log"], "")

    def test_interrupted_when_lock_is_free(self) -> None:
        self.publish("updating", message="Mise à jour lancée par admin…")
        (self.status / ".lock").write_text("")
        out = updater.read_status(self.control, self.status)
        self.assertEqual(out["state"], "interrupted")
        self.assertIn("s'est arrêtée", out["message"])
        # Verrou tenu par le service : l'opération est en cours.
        with (self.status / ".lock").open("r") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertEqual(updater.read_status(self.control, self.status)["state"], "updating")

    def test_interrupted_without_lock_uses_age(self) -> None:
        self.publish("checking")
        self.assertEqual(updater.read_status(self.control, self.status)["state"], "checking")
        old = time.time() - updater.STALE_SECONDS - 60
        os.utime(self.status / "state", (old, old))
        self.assertEqual(updater.read_status(self.control, self.status)["state"], "interrupted")


class RequestTest(UpdaterDirs):
    def test_request_written_atomically(self) -> None:
        self.publish("idle")
        updater.write_request(self.control, "update", "admin")
        lines = (self.control / "request").read_text().splitlines()
        self.assertEqual(lines[:2], ["update", "admin"])
        self.assertEqual(list(p.name for p in self.control.iterdir()), ["request"])

    def test_unknown_action_refused(self) -> None:
        with self.assertRaises(ValueError):
            updater.write_request(self.control, "rm -rf", "admin")
        self.assertFalse((self.control / "request").exists())

    def test_temporary_symlink_not_followed(self) -> None:
        target = self.root / "cible.txt"
        target.write_text("intact\n")
        (self.control / ".request.tmp").symlink_to(target)
        updater.write_request(self.control, "check", "admin")
        self.assertEqual(target.read_text(), "intact\n")
        self.assertEqual((self.control / "request").read_text().splitlines()[0], "check")


class ConfigTest(unittest.TestCase):
    def test_dirs_from_environment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_settings({"PADDOCK_DATA_DIR": tmp})
            self.assertIsNone(cfg.control_dir)
            self.assertIsNone(cfg.status_dir)
            cfg = load_settings({"PADDOCK_DATA_DIR": tmp, "PADDOCK_CONTROL_DIR": "/control",
                                 "PADDOCK_STATUS_DIR": "/status", "PADDOCK_VERSION": "abc1234"})
            self.assertEqual((cfg.control_dir, cfg.status_dir), (Path("/control"), Path("/status")))
            self.assertEqual(cfg.version, "abc1234")


class RoutesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = Server()
        cls.user_id = cls.server.add_user("joueur", "joueur-mot-de-passe")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.control, self.status = root / "control", root / "status"
        self.control.mkdir()
        self.status.mkdir()
        self.configure(self.control, self.status)

    def configure(self, control: Path | None, status: Path | None) -> None:
        app = self.server.app
        original = app.state.settings
        app.state.settings = dataclasses.replace(original, control_dir=control, status_dir=status,
                                                 version="abc1234")
        self.addCleanup(setattr, app.state, "settings", original)

    def publish(self, state: str = "idle") -> None:
        (self.status / "state").write_text(state + "\n")
        (self.status / "info").write_text("current=abc1234\navailable=def5678\nbranch=main\n")

    def test_status_reserved_to_admin(self) -> None:
        player = self.server.client()
        self.assertEqual(player.login("joueur", "joueur-mot-de-passe"), 200)
        self.assertEqual(player.call("GET", "/api/admin/system")[0], 403)
        self.assertEqual(player.call("POST", "/api/admin/system/update", {})[0], 403)
        self.assertEqual(self.server.client().call("GET", "/api/admin/system")[0], 401)
        self.assertFalse((self.control / "request").exists())

    def test_status_not_installed(self) -> None:
        self.configure(None, None)
        status, out, _ = self.server.admin.call("GET", "/api/admin/system")
        self.assertEqual(status, 200)
        self.assertEqual(out["version"], "abc1234")
        self.assertFalse(out["updater"]["installed"])
        self.assertIn("installation.md", out["updater"]["help"])
        status, out, _ = self.server.admin.call("POST", "/api/admin/system/update", {})
        self.assertEqual(status, 503)
        self.assertIn("pas installé", out["detail"])

    def test_request_update(self) -> None:
        self.publish()
        status, out, _ = self.server.admin.call("POST", "/api/admin/system/update", {})
        self.assertEqual((status, out), (202, {"requested": "update"}))
        self.assertEqual((self.control / "request").read_text().splitlines()[:2], ["update", "admin"])
        # Une demande en attente : la suivante est refusée.
        self.assertEqual(self.server.admin.call("POST", "/api/admin/system/check", {})[0], 409)
        _, out, _ = self.server.admin.call("GET", "/api/admin/system")
        self.assertTrue(out["updater"]["pending"])
        self.assertEqual(out["updater"]["available"], "def5678")

    def test_busy_refused(self) -> None:
        self.publish("updating")
        with (self.status / ".lock").open("w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertEqual(self.server.admin.call("POST", "/api/admin/system/check", {})[0], 409)
        self.assertFalse((self.control / "request").exists())

    def test_origin_required(self) -> None:
        """Route modifiante : l'en-tête Origin de l'interface est exigé (CSRF), comme partout."""
        self.publish()
        status, _, _ = self.server.admin.call("POST", "/api/admin/system/update", {}, origin=None)
        self.assertEqual(status, 403)
        status, _, _ = self.server.admin.call("POST", "/api/admin/system/update", {},
                                              origin="https://ailleurs.example")
        self.assertEqual(status, 403)
        self.assertFalse((self.control / "request").exists())

    def test_control_not_writable(self) -> None:
        self.publish()
        refused = PermissionError(13, "Permission non accordée")
        with mock.patch.object(updater, "write_request", side_effect=refused):
            status, out, _ = self.server.admin.call("POST", "/api/admin/system/update", {})
        self.assertEqual(status, 503)
        self.assertIn("contrôle", out["detail"])


class NoConnectorToolTest(unittest.TestCase):
    def test_connector_cannot_trigger_update(self) -> None:
        """Le connecteur ne doit pas pouvoir redémarrer le serveur : aucun outil ne touche à la mise à jour."""
        from paddock.app import load_domains
        load_domains()
        for name, tool in toolkit.TOOLS.items():
            text = f"{name} {tool.description}".lower()
            self.assertNotIn("mise à jour de paddock", text)
            self.assertFalse(name.startswith(("update_server", "system", "updater")), name)
        source = Path(updater.__file__).read_text(encoding="utf-8")
        self.assertNotIn("toolkit", source)


if __name__ == "__main__":
    unittest.main()
