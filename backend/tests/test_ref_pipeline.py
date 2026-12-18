"""Chaîne d'import du référentiel (ref/pipeline.py) : sérialisation entre processus (intégration C9)."""

from __future__ import annotations

import subprocess
import sys
import threading
import time

from paddock.ref import pipeline
from tests.support import DbTestCase
from tests.test_ref_fixtures import write_master

HOLD = """
import fcntl, sys, time
handle = open(sys.argv[1], "a+")
fcntl.flock(handle, fcntl.LOCK_EX)
print("pris", flush=True)
time.sleep(float(sys.argv[2]))
"""


class InterProcessLockTest(DbTestCase):
    def test_import_waits_for_another_process(self) -> None:
        source = write_master(self.data_dir / "recu.mdb")
        lock = pipeline.lock_path(self.data_dir)
        holder = subprocess.Popen([sys.executable, "-I", "-c", HOLD, str(lock), "1.0"], stdout=subprocess.PIPE,
                                  text=True)
        self.addCleanup(holder.wait)
        self.assertEqual(holder.stdout.readline().strip(), "pris")
        started = time.monotonic()
        done: list[float] = []

        def run() -> None:
            pipeline.install_master(self.db_path, self.data_dir, source, notify_transport=lambda *a: None)
            done.append(time.monotonic() - started)
        worker = threading.Thread(target=run)
        worker.start()
        worker.join(10)
        holder.stdout.close()
        self.assertTrue(done)
        self.assertGreaterEqual(done[0], 0.7)
        self.assertTrue((self.data_dir / "reference" / "master.mdb").is_file())

    def test_lock_file_inside_data_dir(self) -> None:
        self.assertEqual(pipeline.lock_path(self.data_dir).parent, self.data_dir / "reference")
