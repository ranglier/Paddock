"""deploy/update.sh, deploy/paddock-updater.sh et deploy/install-updater.sh exécutés pour de vrai, dans un dépôt git
jetable (origine locale), avec des commandes docker, sudo et systemctl simulées (ni Docker ni systemd requis).

Repris de Maze (backend/tests/test_deploy.py, commit 15efcb8) et adapté : voir core/PROVENANCE.md. Couvre la
sauvegarde « -maj » avant redémarrage, la version en service, le retour arrière automatique (base restaurée si la
nouvelle version l'a migrée), les codes de sortie 0/1/3/4/5, les dossiers control/ et status/ à sens unique et
l'attaque par lien symbolique, l'installation des unités systemd.

Lancer : cd backend && python -m unittest -q tests.test_deploy
"""

from __future__ import annotations

import fcntl
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ARCHIVE = "/data/backups/paddock-20261212-101500-maj.db"
SCRIPTS = ("update.sh", "paddock-updater.sh", "install-updater.sh")
MOUNTS = ("    environment:\n      PADDOCK_CONTROL_DIR: /control\n      PADDOCK_STATUS_DIR: /status\n"
          "    volumes:\n      - paddock-data:/data\n      - ./control:/control\n      - ./status:/status:ro\n")

# docker simulé. Phase du conteneur dans $FAKE/phase : old (ancienne version en service), new (nouvelle version
# démarrée), down (arrêté), back (version précédente relancée). Réponses réglées par variables d'environnement.
DOCKER = r"""#!/usr/bin/env bash
printf '%s\n' "$*" | head -n1 >> "$CALLS"
phase=$(cat "$FAKE/phase" 2>/dev/null || echo old)
healthy() {
    case "$phase" in
        old) [ "${OLD_HEALTHY:-1}" = 1 ] ;;
        new) [ "${NEW_HEALTHY:-1}" = 1 ] \
             && [ "$(cat "$FAKE/migration-checks" 2>/dev/null || echo 0)" -ge "${MIGRATING_CHECKS:-0}" ] ;;
        back) [ "${BACK_HEALTHY:-1}" = 1 ] ;;
        *) return 1 ;;
    esac
}
case "$*" in
    "info "*) echo "$PWD" ;;
    "compose exec -T paddock python -c import urllib"*) healthy || exit 1 ;;
    "compose exec -T paddock printenv PADDOCK_VERSION")
        healthy || exit 1
        case "$phase" in old) echo "${RUNNING_VERSION:-dev}" ;; *) echo "${NEW_VERSION:-dev}" ;; esac ;;
    "compose exec -T paddock python -c import os, sqlite3"*) echo "${SCHEMA_BEFORE:-12}" ;;
    "compose exec -T paddock sh -c test -e "*".migration-en-cours"*)
        [ "$phase" = new ] || exit 1
        n=$(cat "$FAKE/migration-checks" 2>/dev/null || echo 0)
        [ "$n" -lt "${MIGRATING_CHECKS:-0}" ] || exit 1
        echo $((n + 1)) > "$FAKE/migration-checks" ;;
    "compose ps -a -q paddock") echo "cid-$phase" ;;
    "inspect -f {{.State.Status}} {{.RestartCount}} cid-new") echo "${NEW_STATE:-running 0}" ;;
    "inspect -f {{.State.Status}} {{.RestartCount}} "*) echo "running 0" ;;
    "compose exec -T paddock python -m paddock backup --help")
        if [ "${NEW_BACKUP:-1}" = 1 ]; then echo "usage: python -m paddock backup [-h] [--keep KEEP] [--suffix SUFFIX]"
        else echo "usage: python -m paddock backup [-h] [--keep KEEP]"; fi ;;
    "compose exec -T paddock python -m paddock backup"*)
        [ "${BACKUP_FAIL:-0}" = 1 ] && { echo "Sauvegarde impossible : disque plein" >&2; exit 1; }
        echo "/data/backups/paddock-20261212-101500-maj.db" ;;
    "compose ps -q paddock") [ "$phase" = old ] && echo cid-ancien ;;
    "inspect -f {{.Image}} cid-ancien") echo sha256:ancienne ;;
    "compose build --pull") [ "${BUILD_FAIL:-0}" = 1 ] && { echo "build : erreur" >&2; exit 1; } ;;
    "compose up -d --remove-orphans")
        [ -d status ] && stat -c '%u' status > "$FAKE/status-at-up"
        [ -d control ] && echo ok > "$FAKE/control-at-up"
        echo new > "$FAKE/phase"
        [ "${UP_FAIL:-0}" = 1 ] && exit 1 ;;
    "compose stop paddock") echo down > "$FAKE/phase" ;;
    "compose run --rm --no-deps -T --name "*" paddock python -c import os, sqlite3"*)
        [ "${SCHEMA_AFTER_FAIL:-0}" = 1 ] && { echo "sqlite3.DatabaseError: file is not a database" >&2; exit 1; }
        echo "${SCHEMA_AFTER:-12}" ;;
    "compose run --rm --no-deps -T --name "*" --entrypoint sh paddock -c "*)
        printf '%s\n' "$@" > "$FAKE/restore-args"
        [ "${RESTORE_FAIL:-0}" = 1 ] && exit 1
        echo "État précédent gardé dans /data/backups/paddock-20261212-101700-avant-restauration.db" ;;
    "compose up -d --no-build --force-recreate --remove-orphans") echo back > "$FAKE/phase" ;;
    "compose logs"*) echo "(journaux du conteneur)" ;;
esac
exit 0
"""

INSTALL_NO_GROUP = r"""#!/usr/bin/env bash
for a in "$@"; do [ "$a" = "-g" ] && { echo "install: changement de groupe refusé" >&2; exit 1; }; done
exec "$REAL_INSTALL" "$@"
"""

# sudo et systemctl simulés : sudo exécute la commande telle quelle (journalisée), systemctl la journalise.
SUDO = '#!/usr/bin/env bash\nprintf "sudo %s\\n" "$*" >> "$CALLS"\nexec "$@"\n'
SYSTEMCTL = '#!/usr/bin/env bash\nprintf "systemctl %s\\n" "$*" >> "$CALLS"\n'

GIT_ENV = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "t@example.org", "GIT_COMMITTER_NAME": "Test",
           "GIT_COMMITTER_EMAIL": "t@example.org", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, env={**os.environ, **GIT_ENV}, check=True,
                          capture_output=True, text=True).stdout.strip()


class DeployRepo:
    """Dépôt de production jetable : clone d'une origine locale ; `publish` ajoute un commit à l'origine. Le
    docker-compose.yml de production est une copie locale (non suivie) de l'exemple, avec les montages."""

    def __init__(self, tmp: Path):
        self.origin = tmp / "origin.git"
        self.work = tmp / "auteur"
        self.repo = tmp / "paddock"
        git(tmp, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(tmp, "clone", "-q", str(self.origin), str(self.work))
        deploy = self.work / "deploy"
        (deploy / "systemd").mkdir(parents=True)
        for name in SCRIPTS:
            shutil.copy(REPO / "deploy" / name, deploy / name)
            (deploy / name).chmod(0o755)
        for unit in (REPO / "deploy" / "systemd").iterdir():
            shutil.copy(unit, deploy / "systemd" / unit.name)
        (self.work / "status").mkdir()
        shutil.copy(REPO / "status" / ".gitignore", self.work / "status" / ".gitignore")
        shutil.copy(REPO / ".gitignore", self.work / ".gitignore")
        self.commit("Version en service")
        git(tmp, "clone", "-q", str(self.origin), str(self.repo))
        (self.repo / "docker-compose.yml").write_text("services:\n  paddock:\n" + MOUNTS)

    def commit(self, message: str) -> str:
        git(self.work, "add", "-A")
        git(self.work, "commit", "-q", "--allow-empty", "-m", message)
        git(self.work, "push", "-q", "origin", "HEAD:main")
        return git(self.work, "rev-parse", "--short", "HEAD")

    def publish(self, message: str = "Nouvelle version", branch: str = "main") -> str:
        (self.work / "CHANGELOG").write_text(message)
        git(self.work, "add", "-A")
        git(self.work, "commit", "-q", "-m", message)
        git(self.work, "push", "-q", "origin", f"HEAD:{branch}")
        return git(self.work, "rev-parse", "--short", "HEAD")

    def head(self) -> str:
        return git(self.repo, "rev-parse", "--short", "HEAD")


class DeployTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.tool("docker", DOCKER)
        self.fake = self.tmp / "fake"
        self.fake.mkdir()
        self.calls = self.tmp / "calls.log"

    def tool(self, name: str, content: str) -> None:
        (self.bin / name).write_text(content)
        (self.bin / name).chmod(0o755)

    def env(self, **extra) -> dict[str, str]:
        # Lancés sous systemd, les tests hériteraient d'INVOCATION_ID : update.sh se croirait lancé par le service.
        inherited = {k: v for k, v in os.environ.items()
                     if k not in ("INVOCATION_ID", "UPDATE_BUDGET", "PADDOCK_BRANCH")}
        return {**inherited, **GIT_ENV, "PATH": f"{self.bin}:{os.environ['PATH']}", "CALLS": str(self.calls),
                "FAKE": str(self.fake), "MIN_FREE_MB": "0", "HEALTH_INTERVAL": "0", "HEALTH_TIMEOUT": "0",
                "SYSTEMD_DIR": str(self.tmp / "systemd"), **extra}

    def calls_of(self) -> list[str]:
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def phase(self) -> str:
        return (self.fake / "phase").read_text().strip() if (self.fake / "phase").exists() else "old"

    def reset_fake(self) -> None:
        for name in ("phase", "migration-checks", "status-at-up", "control-at-up", "restore-args"):
            (self.fake / name).unlink(missing_ok=True)
        self.calls.unlink(missing_ok=True)


class UpdateScriptTest(DeployTestCase):
    def setUp(self):
        super().setUp()
        self.d = DeployRepo(self.tmp)
        self.old = self.d.head()

    def run_update(self, *args: str, **env) -> subprocess.CompletedProcess:
        env = {"RUNNING_VERSION": self.old, **env}
        return subprocess.run(["bash", str(self.d.repo / "deploy" / "update.sh"), *args], cwd=self.d.repo,
                              env=self.env(**env), capture_output=True, text=True, timeout=120)

    def test_backup_before_update(self):
        """Sauvegarde « -maj » à rotation séparée si le Paddock en service la connaît, sinon sauvegarde ordinaire."""
        out = self.run_update(FORCE="1")
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        self.assertIn("compose exec -T paddock python -m paddock backup --suffix maj", self.calls_of())
        self.reset_fake()
        out = self.run_update(FORCE="1", NEW_BACKUP="0")
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        self.assertIn("compose exec -T paddock python -m paddock backup", self.calls_of())
        self.assertFalse([c for c in self.calls_of() if "--suffix maj" in c])

    def test_control_dir_group(self):
        """control/ recréé avec le groupe du conteneur (PADDOCK_GID, 1000 par défaut), pas celui de l'utilisateur."""
        gid = 4243 if os.geteuid() == 0 else os.getgid()
        out = self.run_update(FORCE="1", PADDOCK_GID=str(gid))
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        control = self.d.repo / "control"
        self.assertEqual((control.stat().st_gid, control.stat().st_mode & 0o7777), (gid, 0o2775))
        self.assertTrue((self.fake / "control-at-up").exists())
        control.rmdir()
        self.reset_fake()
        self.tool("install", INSTALL_NO_GROUP)
        out = self.run_update(FORCE="1", PADDOCK_GID="4242", REAL_INSTALL=shutil.which("install"))
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        self.assertTrue(control.is_dir())
        self.assertIn("sudo chgrp 4242", out.stderr)

    def test_default_group_matches_dockerfile(self):
        script = (REPO / "deploy" / "update.sh").read_text()
        self.assertIn('install -d -m 2775 -g "$gid" control', script)
        self.assertIn('gid="${PADDOCK_GID:-1000}"', script)
        self.assertIn("--gid 1000", (REPO / "Dockerfile").read_text())

    def test_existing_control_with_wrong_group(self):
        control = self.d.repo / "control"
        control.mkdir()
        expected = os.getgid() + 4300
        out = self.run_update(FORCE="1", PADDOCK_GID=str(expected))
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        self.assertIn(f"sudo chgrp {expected} {control}", out.stderr)
        self.reset_fake()
        out = self.run_update(FORCE="1", PADDOCK_GID=str(os.getgid()))
        self.assertNotIn("chgrp", out.stderr)

    def test_update_to_new_version(self):
        new = self.d.publish()
        out = self.run_update()
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        self.assertEqual(self.d.head(), new)
        calls = self.calls_of()
        backup = "compose exec -T paddock python -m paddock backup --suffix maj"
        self.assertLess(calls.index("image tag sha256:ancienne paddock:previous"), calls.index("compose build --pull"))
        self.assertLess(calls.index("compose build --pull"), calls.index(backup))
        self.assertLess(calls.index(backup), calls.index("compose up -d --remove-orphans"))
        self.assertIn(f"Paddock est opérationnel (version {new})", out.stdout)

    def test_version_passed_to_build(self):
        """La version embarquée (PADDOCK_VERSION, argument de construction du compose) est le commit construit."""
        script = (REPO / "deploy" / "update.sh").read_text()
        self.assertIn("PADDOCK_VERSION=$(git rev-parse --short HEAD)", script)
        compose = (REPO / "docker-compose.example.yml").read_text()
        self.assertIn("PADDOCK_VERSION: ${PADDOCK_VERSION:-dev}", compose)
        self.assertIn("image: paddock:latest", compose)
        self.assertIn("ARG PADDOCK_VERSION", (REPO / "Dockerfile").read_text())

    def test_example_compose_mounts(self):
        compose = (REPO / "docker-compose.example.yml").read_text()
        for line in ("- ./control:/control", "- ./status:/status:ro", "PADDOCK_CONTROL_DIR: /control",
                     "PADDOCK_STATUS_DIR: /status"):
            self.assertIn(line, compose)
        self.assertNotIn("docker.sock", compose)

    def test_up_to_date_compares_running_version(self):
        out = self.run_update()
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        self.assertIn("Déjà à jour", out.stdout)
        self.assertNotIn("compose build --pull", self.calls_of())
        new = self.d.publish()
        git(self.d.repo, "pull", "-q", "--ff-only")
        self.calls.unlink()
        out = self.run_update()
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        self.assertIn(f"mais la version en service est {self.old}", out.stdout)
        self.assertIn("compose build --pull", self.calls_of())
        self.assertEqual(self.d.head(), new)

    def test_failure_before_restart_restores_code(self):
        new = self.d.publish()
        for failure in ("BUILD_FAIL", "BACKUP_FAIL"):
            with self.subTest(failure):
                self.calls.unlink(missing_ok=True)
                out = self.run_update(**{failure: "1"})
                self.assertEqual(out.returncode, 1, out.stderr + out.stdout)
                self.assertIn(f"la version en service ({self.old}) est inchangée", out.stderr)
                self.assertEqual(self.d.head(), self.old)
                self.assertNotIn("compose up -d --remove-orphans", self.calls_of())
                self.assertEqual(self.phase(), "old")
        out = self.run_update()
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        self.assertEqual(self.d.head(), new)

    def test_local_change_conflicting_with_update(self):
        (self.d.work / "README.md").write_text("a\n")
        self.d.commit("readme")
        git(self.d.repo, "pull", "-q", "--ff-only")
        base = self.d.head()
        (self.d.work / "README.md").write_text("b\n")
        self.d.publish()
        (self.d.repo / "README.md").write_text("local\n")
        out = self.run_update(RUNNING_VERSION=base)
        self.assertEqual(out.returncode, 1, out.stderr + out.stdout)
        self.assertEqual(self.d.head(), base)
        self.assertEqual((self.d.repo / "README.md").read_text(), "local\n")
        self.assertNotIn("compose build --pull", self.calls_of())

    def test_missing_compose_file(self):
        (self.d.repo / "docker-compose.yml").unlink()
        out = self.run_update(FORCE="1")
        self.assertEqual(out.returncode, 1, out.stderr + out.stdout)
        self.assertIn("docker-compose.example.yml", out.stderr)
        self.assertEqual(self.calls_of(), [])

    def test_compose_without_mounts_warns(self):
        (self.d.repo / "docker-compose.yml").write_text("services:\n  paddock:\n    image: paddock:latest\n")
        out = self.run_update(FORCE="1")
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        self.assertIn("./status:/status:ro", out.stderr)

    def test_branch(self):
        """Branche suivie : argument, sinon PADDOCK_BRANCH, sinon main ; nom invalide refusé."""
        new = self.d.publish("Essai", branch="essai")
        out = self.run_update(PADDOCK_BRANCH="essai")
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        self.assertEqual(self.d.head(), new)
        out = self.run_update("--upload-pack=x")
        self.assertEqual(out.returncode, 1, out.stderr + out.stdout)
        self.assertIn("Branche invalide", out.stderr)

    def old_branch(self, name: str = "ancienne") -> str:
        """Publie une version, l'installe, puis crée à l'origine une branche restée à la version d'avant."""
        new = self.d.publish()
        git(self.d.repo, "pull", "-q", "--ff-only")
        git(self.d.work, "push", "-q", "origin", f"{self.old}:refs/heads/{name}")
        return new

    def test_branch_without_installed_version_refused(self):
        """Une branche qui ne contient pas le code installé ferait reculer Paddock : refus avant tout changement
        (ni changement de branche, ni construction)."""
        new = self.old_branch()
        out = self.run_update("ancienne", RUNNING_VERSION=new)
        self.assertEqual(out.returncode, 1, out.stderr + out.stdout)
        self.assertIn("ne contient pas la version installée", out.stderr)
        self.assertIn("PADDOCK_BRANCH", out.stderr)
        self.assertEqual(self.d.head(), new)
        self.assertEqual(git(self.d.repo, "rev-parse", "--abbrev-ref", "HEAD"), "main")
        self.assertEqual(git(self.d.repo, "rev-parse", "--short", "main"), new)
        self.assertNotIn("compose build --pull", self.calls_of())

    def test_unknown_branch_refused(self):
        out = self.run_update("absente")
        self.assertEqual(out.returncode, 1, out.stderr + out.stdout)
        self.assertIn("n'existe pas à l'origine", out.stderr)
        self.assertEqual(git(self.d.repo, "rev-parse", "--abbrev-ref", "HEAD"), "main")

    def test_rollback_when_new_version_does_not_answer(self):
        self.d.publish()
        out = self.run_update(NEW_HEALTHY="0")
        self.assertEqual(out.returncode, 3, out.stderr + out.stdout)
        calls = self.calls_of()
        tail = calls[calls.index("compose up -d --remove-orphans"):]
        self.assertEqual([c for c in tail if not c.startswith(("compose exec", "compose logs", "compose run",
                                                               "compose ps", "inspect"))],
                         ["compose up -d --remove-orphans", "compose stop paddock",
                          "image tag paddock:previous paddock:latest",
                          "compose up -d --no-build --force-recreate --remove-orphans"])
        self.assertFalse((self.fake / "restore-args").exists())
        self.assertEqual(self.d.head(), self.old)
        self.assertEqual(self.phase(), "back")
        self.assertIn(f"Version précédente ({self.old}) de nouveau en service", out.stdout)
        self.assertIn("Base non migrée", out.stdout)

    def test_rollback_restores_backup_when_database_was_migrated(self):
        self.d.publish()
        out = self.run_update(UP_FAIL="1", SCHEMA_AFTER="13")
        self.assertEqual(out.returncode, 3, out.stderr + out.stdout)
        calls = self.calls_of()
        restore = [c for c in calls if "--entrypoint sh paddock" in c]
        self.assertEqual(len(restore), 1)
        self.assertLess(calls.index("compose stop paddock"), calls.index(restore[0]))
        self.assertLess(calls.index(restore[0]),
                        calls.index("compose up -d --no-build --force-recreate --remove-orphans"))
        args = (self.fake / "restore-args").read_text().splitlines()
        self.assertEqual(args[-1], ARCHIVE)
        self.assertIn("schéma 12 > 13", out.stdout)
        self.assertEqual(self.d.head(), self.old)

    def test_restore_script(self):
        """Restauration du retour arrière, exécutée pour de vrai par sh sur un dossier de données factice : base
        actuelle gardée en « -avant-restauration », archive remise en place, WAL retiré ; archive hors de
        backups/ refusée."""
        script = subprocess.run(["bash", "-c", f"source <(sed -n '/^RESTORE_SH=/,/^'\"'\"'$/p' "
                                               f"{REPO / 'deploy' / 'update.sh'}); printf '%s' \"$RESTORE_SH\""],
                                capture_output=True, text=True, check=True).stdout
        data = self.tmp / "data"
        (data / "backups").mkdir(parents=True)
        (data / "paddock.db").write_text("migrée")
        (data / "paddock.db-wal").write_text("wal")
        archive = data / "backups" / "paddock-20261212-101500-maj.db"
        archive.write_text("sauvegarde")
        env = {**os.environ, "PADDOCK_DATA_DIR": str(data)}
        out = subprocess.run(["sh", "-c", script, "restore", str(archive)], env=env, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual((data / "paddock.db").read_text(), "sauvegarde")
        self.assertFalse((data / "paddock.db-wal").exists())
        kept = sorted(p.name for p in (data / "backups").glob("*avant-restauration*"))
        self.assertEqual(len(kept), 2, kept)
        self.assertTrue(any(n.endswith(".db-wal") for n in kept))
        for bad in (str(data / "paddock.db"), "/etc/passwd", str(data / "backups" / "../paddock.db")):
            out = subprocess.run(["sh", "-c", script, "restore", bad], env=env, capture_output=True, text=True)
            self.assertNotEqual(out.returncode, 0, bad)
        self.assertEqual((data / "paddock.db").read_text(), "sauvegarde")

    def test_restore_failure_leaves_paddock_stopped(self):
        new = self.d.publish()
        out = self.run_update(NEW_HEALTHY="0", SCHEMA_AFTER="13", RESTORE_FAIL="1")
        self.assertEqual(out.returncode, 5, out.stderr + out.stdout)
        self.assertEqual(self.phase(), "down")
        self.assertNotIn("compose up -d --no-build --force-recreate --remove-orphans", self.calls_of())
        self.assertIn("ÉCHEC, INTERVENTION REQUISE : Paddock est laissé ARRÊTÉ", out.stderr)
        self.assertIn(ARCHIVE, out.stderr)
        full = git(self.d.repo, "rev-parse", new)
        self.assertIn(f"git reset --keep {full} && PADDOCK_VERSION={new} docker compose up -d --build", out.stderr)
        self.assertIn("docker compose run --rm --no-deps -T --entrypoint ls paddock -l /data/backups", out.stderr)
        self.assertEqual(self.d.head(), self.old)

    def test_unreadable_schema_leaves_paddock_stopped(self):
        self.d.publish()
        out = self.run_update(NEW_HEALTHY="0", SCHEMA_AFTER_FAIL="1")
        self.assertEqual(out.returncode, 5, out.stderr + out.stdout)
        self.assertEqual(self.phase(), "down")
        self.assertFalse((self.fake / "restore-args").exists())
        self.assertIn("Version de la base illisible après la mise à jour (avant : schéma 12)", out.stderr)

    def test_migrated_without_backup_leaves_paddock_stopped(self):
        """Base migrée et aucune sauvegarde « -maj » (sortie de la sauvegarde inattendue) : arrêt, code 5."""
        self.d.publish()
        self.tool("docker", DOCKER.replace('echo "/data/backups/paddock-20261212-101500-maj.db" ;;',
                                           'echo "rien" ;;'))
        out = self.run_update(NEW_HEALTHY="0", SCHEMA_AFTER="13")
        self.assertEqual(out.returncode, 5, out.stderr + out.stdout)
        self.assertIn("aucune sauvegarde d'avant mise à jour", out.stderr)

    def test_restart_loop_fails_at_once(self):
        self.d.publish()
        start = time.monotonic()
        out = self.run_update(NEW_HEALTHY="0", NEW_STATE="restarting 3", HEALTH_TIMEOUT="600")
        self.assertEqual(out.returncode, 3, out.stderr + out.stdout)
        self.assertLess(time.monotonic() - start, 30)
        self.assertIn("redémarre en boucle (état : restarting 3)", out.stderr)

    def test_migration_time_not_counted(self):
        self.d.publish()
        out = self.run_update(MIGRATING_CHECKS="8", HEALTH_TIMEOUT="1", HEALTH_INTERVAL="0.3")
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        self.assertIn("Migration de la base en cours", out.stdout)
        self.reset_fake()
        git(self.d.repo, "reset", "-q", "--hard", self.old)
        out = self.run_update(MIGRATING_CHECKS="1000", MIGRATION_TIMEOUT="1", HEALTH_TIMEOUT="1",
                              HEALTH_INTERVAL="0.2")
        self.assertEqual(out.returncode, 3, out.stderr + out.stdout)
        self.assertIn("Migration de la base toujours en cours après 1 s", out.stderr)

    def test_migration_wait_keeps_time_for_rollback_under_systemd(self):
        self.tool("systemctl", '#!/bin/sh\n[ "$*" = "show -P TimeoutStartUSec paddock-updater.service" ] '
                               '&& echo "10min 1s"\n')
        self.tool("systemd-analyze", '#!/bin/sh\n[ "$*" = "timespan 10min 1s" ] && '
                                     'printf "Original: 10min 1s\\n      us: 601000000\\n"\n')
        self.d.publish()
        out = self.run_update(INVOCATION_ID="abc", MIGRATING_CHECKS="1000", HEALTH_TIMEOUT="1",
                              HEALTH_INTERVAL="0.2")
        self.assertEqual(out.returncode, 3, out.stderr + out.stdout)
        self.assertIn("le reste des 601 s accordés par systemd (TimeoutStartSec) est gardé pour le retour arrière",
                      out.stderr)

    def test_health_timeout_default(self):
        script = (REPO / "deploy" / "update.sh").read_text()
        self.assertIn('timeout="${HEALTH_TIMEOUT:-180}"', script)
        self.assertIn("http://127.0.0.1:8000/api/health", script)
        self.assertIn("EXPOSE 8000", (REPO / "Dockerfile").read_text())

    def test_rollback_failures(self):
        self.d.publish()
        cases = [({"NEW_HEALTHY": "0", "BACK_HEALTHY": "0"}, "ne répond pas non plus"),
                 ({"NEW_HEALTHY": "0", "OLD_HEALTHY": "0"}, "pas de retour automatique possible")]
        for env, message in cases:
            with self.subTest(message):
                self.reset_fake()
                git(self.d.repo, "reset", "-q", "--hard", self.old)
                out = self.run_update(**env)
                self.assertEqual(out.returncode, 4, out.stderr + out.stdout)
                self.assertIn(message, out.stderr)

    def test_concurrent_updates_refused(self):
        self.d.publish()
        with (self.d.repo / ".git" / "paddock-update.lock").open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            out = self.run_update()
        self.assertEqual(out.returncode, 1, out.stderr + out.stdout)
        self.assertIn("Une autre mise à jour est déjà en cours", out.stderr)
        self.assertEqual(self.calls_of(), [])
        self.assertEqual(self.d.head(), self.old)
        self.assertEqual(self.run_update().returncode, 0)

    def test_status_dir(self):
        out = self.run_update(FORCE="1")
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        self.assertEqual((self.fake / "status-at-up").read_text().strip(), str(os.getuid()))
        shutil.rmtree(self.d.repo / "status")
        self.reset_fake()
        self.assertEqual(self.run_update(FORCE="1").returncode, 0)
        self.assertEqual((self.fake / "status-at-up").read_text().strip(), str(os.getuid()))

    def test_installed_units_differ(self):
        """Unités installées différentes de celles du dépôt (rendues pour ce dossier) : signalé, non bloquant."""
        units = self.tmp / "systemd"
        units.mkdir()
        (units / "paddock-updater.service").write_text("[Service]\nExecStart=/ancien\n")
        out = self.run_update(FORCE="1")
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        self.assertIn("deploy/install-updater.sh", out.stderr)


STUB_UPDATE = """#!/usr/bin/env bash
echo "update.sh simulé ($*)"
exit "${STUB_CODE:-0}"
"""


class UpdaterScriptTest(DeployTestCase):
    """deploy/paddock-updater.sh : demandes lues dans control/ sans suivre de lien, état publié dans status/."""

    def setUp(self):
        super().setUp()
        self.d = DeployRepo(self.tmp)
        self.repo = self.d.repo
        (self.repo / "deploy" / "update.sh").write_text(STUB_UPDATE)
        self.control = self.repo / "control"
        self.control.mkdir(mode=0o2775)
        self.status = self.repo / "status"

    def run_updater(self, **env) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(self.repo / "deploy" / "paddock-updater.sh")], cwd=self.repo,
                              env=self.env(**env), capture_output=True, text=True, timeout=60)

    def info(self) -> dict[str, str]:
        out = {}
        for line in (self.status / "info").read_text().splitlines():
            key, _, value = line.partition("=")
            out[key] = value
        return out

    def request(self, action: str, who: str = "admin") -> None:
        (self.control / "request").write_text(f"{action}\n{who}\n2026-12-12T10:00:00Z\n")

    def test_symlink_attack_from_container(self):
        """Le conteneur pose des liens dans control/ vers des fichiers de l'hôte : le service n'écrit jamais dans
        control/, n'y suit aucun lien, et une demande qui est un lien est refusée sans lire ni effacer sa cible."""
        update_sh = self.repo / "deploy" / "update.sh"
        original = update_sh.read_text()
        secret = self.tmp / "secret-hote.txt"
        secret.write_text("update\nclé privée de l'hôte\n")
        for name in ("info", "info.tmp", "state.tmp", "commits.tsv.tmp", ".request.tmp"):
            (self.control / name).symlink_to("../deploy/update.sh")
        (self.control / ".lock").symlink_to(secret)
        (self.control / "request").symlink_to(secret)
        before = sorted(p.name for p in self.control.iterdir())
        out = self.run_updater()
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        self.assertEqual(update_sh.read_text(), original)
        self.assertEqual(secret.read_text(), "update\nclé privée de l'hôte\n")
        self.assertFalse((self.control / "request").exists() or (self.control / "request").is_symlink())
        self.assertFalse((self.status / "update.log").exists())
        self.assertIn("pas un fichier ordinaire", self.info()["message"])
        self.assertEqual(sorted(p.name for p in self.control.iterdir()), [n for n in before if n != "request"])
        self.request("check")
        out = self.run_updater()
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        self.assertEqual((self.status / "state").read_text().strip(), "idle")
        self.assertEqual(self.info()["check_message"], "Paddock est à jour.")
        self.assertEqual(update_sh.read_text(), original)

    def test_status_symlink_refused(self):
        shutil.rmtree(self.status)
        self.status.symlink_to(self.control)
        out = self.run_updater()
        self.assertEqual(out.returncode, 1)
        self.assertEqual(list(self.control.iterdir()), [])

    def test_request_not_a_regular_file(self):
        for kind in ("dossier", "fifo"):
            with self.subTest(kind):
                inbox = self.control / "request"
                if kind == "dossier":
                    inbox.mkdir()
                    (inbox / "x").write_text("update\n")
                else:
                    os.mkfifo(inbox)
                out = self.run_updater()
                self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
                self.assertFalse(inbox.exists())
                self.assertIn("pas un fichier ordinaire", self.info()["message"])
                self.assertFalse((self.status / "update.log").exists())

    def test_update_outcomes(self):
        cases = [("0", "success", "Mise à jour terminée"),
                 ("1", "failed", "la version précédente est toujours en service"),
                 ("3", "rolledback", "retour automatique à la version précédente"),
                 ("4", "failed", "Intervention nécessaire"),
                 ("5", "failed", "Échec, intervention requise")]
        for code, state, message in cases:
            with self.subTest(code):
                self.request("update")
                out = self.run_updater(STUB_CODE=code)
                self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
                self.assertEqual((self.status / "state").read_text().strip(), state)
                self.assertIn(message, self.info()["message"])
                self.assertIn(f"Résultat ({state}) : {self.info()['message']}", out.stdout)
                self.assertIn("update.sh simulé (main)", (self.status / "update.log").read_text())
                self.assertEqual(list(self.control.iterdir()), [])
        self.request("check")
        self.run_updater()
        self.assertEqual((self.status / "state").read_text().strip(), "failed")

    def test_branch_from_environment(self):
        self.d.publish("Essai", branch="essai")
        self.request("update")
        self.run_updater(PADDOCK_BRANCH="essai")
        self.assertIn("update.sh simulé (essai)", (self.status / "update.log").read_text())
        self.assertEqual(self.info()["branch"], "essai")

    def test_check_branch_without_installed_version(self):
        """La vérification ne dit pas « à jour » quand la branche suivie ne contient pas le code installé."""
        self.d.publish()
        git(self.repo, "pull", "-q", "--ff-only")
        git(self.d.work, "push", "-q", "origin", f"{git(self.d.work, 'rev-parse', 'HEAD~1')}:refs/heads/ancienne")
        self.run_updater(PADDOCK_BRANCH="ancienne")
        message = self.info()["check_message"]
        self.assertTrue(message.startswith("Échec de la vérification"), message)
        self.assertIn("ne contient pas la version installée", message)
        self.run_updater(PADDOCK_BRANCH="absente")
        self.assertIn("n'existe pas à l'origine", self.info()["check_message"])

    def test_check_lists_commits(self):
        new = self.d.publish("Préparations : niveaux")
        self.run_updater()        # sans demande : vérification (timer)
        self.assertEqual(self.info()["available"], new)
        self.assertEqual(self.info()["check_message"], "1 modification(s) disponible(s).")
        line = (self.status / "commits.tsv").read_text().splitlines()[0].split("\t")
        self.assertEqual((line[0], line[2]), (new, "Préparations : niveaux"))
        self.assertFalse((self.status / "update.log").exists())

    def test_unknown_request(self):
        self.request("$(touch PWNED)", "x" * 500)
        self.run_updater()
        self.assertEqual(self.info()["message"], "Demande inconnue ignorée.")
        self.assertFalse((self.repo / "PWNED").exists())
        self.assertFalse((self.status / "update.log").exists())

    def test_requester_name_filtered(self):
        self.request("update", "nom\x1b[31m" + "y" * 200)
        self.run_updater()
        started = [line for line in (self.status / "info").read_text().splitlines() if line.startswith("message=")]
        self.assertTrue(started)
        self.assertNotIn("\x1b", (self.status / "info").read_text())

    def test_status_readable_by_server(self):
        """Ce que publie le service est lu tel quel par core/updater.py (contrat des fichiers de status/)."""
        from paddock.core.updater import read_status
        self.d.publish()
        self.request("update")
        self.run_updater(STUB_CODE="3")
        up = read_status(self.control, self.status)
        self.assertTrue(up["installed"])
        self.assertEqual(up["state"], "rolledback")
        self.assertIn("update.sh simulé", up["log"])
        self.assertEqual(len(up["commits"]), 1)


class InstallScriptTest(DeployTestCase):
    """deploy/install-updater.sh : unités rendues pour le dossier et le propriétaire du dépôt, installées par sudo."""

    def setUp(self):
        super().setUp()
        self.d = DeployRepo(self.tmp)
        self.repo = self.d.repo
        self.tool("sudo", SUDO)
        self.tool("systemctl", SYSTEMCTL)
        self.units = self.tmp / "systemd"
        self.units.mkdir()

    def run_install(self, *args: str, **env) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(self.repo / "deploy" / "install-updater.sh"), *args], cwd=self.tmp,
                              env=self.env(**env), capture_output=True, text=True, timeout=60)

    def test_generic_units(self):
        """Unités du dépôt génériques : chemin d'exemple /opt/paddock, aucun nom d'hôte."""
        for unit in (REPO / "deploy" / "systemd").iterdir():
            text = unit.read_text()
            self.assertTrue(unit.name.startswith("paddock-updater."), unit.name)
            self.assertNotIn("maze", text.lower())
        service = (REPO / "deploy" / "systemd" / "paddock-updater.service").read_text()
        self.assertIn("ExecStart=/opt/paddock/deploy/paddock-updater.sh", service)
        self.assertIn("TimeoutStartSec=30min", service)

    def test_install(self):
        out = self.run_install(PADDOCK_GID=str(os.getgid()))
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        service = (self.units / "paddock-updater.service").read_text()
        self.assertIn(f"WorkingDirectory={self.repo}", service)
        self.assertIn(f"ExecStart={self.repo}/deploy/paddock-updater.sh", service)
        user = subprocess.run(["id", "-un"], capture_output=True, text=True).stdout.strip()
        self.assertIn(f"User={user}", service)
        self.assertIn(f"PathExists={self.repo}/control/request", (self.units / "paddock-updater.path").read_text())
        calls = self.calls_of()
        self.assertIn("systemctl daemon-reload", calls)
        self.assertIn("systemctl enable --now paddock-updater.path paddock-updater.timer", calls)
        self.assertIn("systemctl start paddock-updater.service", calls)
        self.assertTrue((self.repo / "control").is_dir())
        self.assertEqual((self.repo / "control").stat().st_mode & 0o7777, 0o2775)
        self.assertIn("docker compose up -d", out.stdout)
        # Vérification : identiques, puis modifiées.
        self.assertEqual(self.run_install("--check").returncode, 0)
        (self.units / "paddock-updater.timer").write_text("autre\n")
        out = self.run_install("--check")
        self.assertEqual(out.returncode, 1)
        self.assertIn("deploy/install-updater.sh", out.stderr)

    def test_existing_control_fixed(self):
        """control/ créé par Docker au premier démarrage (autre propriétaire ou groupe) : remis en état par sudo."""
        (self.repo / "control").mkdir()
        gid = os.getgid() + 4300
        root = os.geteuid() == 0
        if not root:
            # Sans les droits root (intégration continue), le faux sudo ne peut pas changer le groupe : il note
            # l'appel sans l'exécuter, et seul l'appel est vérifié.
            self.tool("sudo", SUDO.replace('exec "$@"', '[ "$1" = chown ] || exec "$@"'))
        out = self.run_install(PADDOCK_GID=str(gid))
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        user = subprocess.run(["id", "-un"], capture_output=True, text=True).stdout.strip()
        self.assertIn(f"sudo chown {user}:{gid} control", self.calls_of())
        if root:
            self.assertEqual((self.repo / "control").stat().st_gid, gid)

    def test_check_not_installed(self):
        self.assertEqual(self.run_install("--check").returncode, 2)

    def test_compose_without_mounts(self):
        (self.repo / "docker-compose.yml").write_text("services:\n  paddock:\n    image: paddock:latest\n")
        out = self.run_install(PADDOCK_GID=str(os.getgid()))
        self.assertEqual(out.returncode, 1, out.stderr + out.stdout)
        self.assertIn("./status:/status:ro", out.stderr)
        self.assertIn("PADDOCK_CONTROL_DIR: /control", out.stderr)
        self.assertFalse([c for c in self.calls_of() if c.startswith("systemctl")])
        self.assertEqual(list(self.units.iterdir()), [])

    def test_compose_missing(self):
        (self.repo / "docker-compose.yml").unlink()
        out = self.run_install()
        self.assertEqual(out.returncode, 1)
        self.assertIn("docker-compose.example.yml", out.stderr)


if __name__ == "__main__":
    unittest.main()
