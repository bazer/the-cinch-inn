"""Exercise the compiled boundary probes in isolated temporary directories."""

import fcntl
import os
from pathlib import Path
import selectors
import signal
import sqlite3
import subprocess
import tempfile
import unittest

PROBE = Path(__file__).resolve().parents[1] / "bin/probe"


class PlatformTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="cinch probe ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = {"HOME": tmp.name, "PATH": os.defpath, "LANG": "C.UTF-8"}

    def probe(self, *args, code=0):
        proc = subprocess.run([PROBE, *args], env=self.env, cwd=self.root,
                              capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, code, proc.stderr)
        self.assertEqual(proc.stderr, b"")
        return proc.stdout

    def test_child_arguments(self):
        args = ["a b", "", "rum №2", "--", "-q", "$(touch unexpected)", "'quoted'"]
        self.assertEqual(self.probe("argv", *args), ("\n".join(args) + "\n").encode())
        self.assertFalse((self.root / "unexpected").exists())

    def test_transactions(self):
        self.probe("sqlite")
        self.probe("sqlite", code=1)
        db = sqlite3.connect(self.root / "probe.db")
        self.addCleanup(db.close)
        self.assertEqual(db.execute("PRAGMA journal_mode").fetchone(), ("wal",))
        self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
        self.assertEqual(db.execute("SELECT n FROM log").fetchall(), [(2,)])

    def test_lock(self):
        with (self.root / "marker").open("xb") as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            self.probe("lock", code=3)
        self.probe("lock")

    def test_interrupt(self):
        with subprocess.Popen([PROBE, "signal"], env=self.env, cwd=self.root,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(proc.stdout, selectors.EVENT_READ)
                    self.assertTrue(selector.select(timeout=5), "probe did not start")
                    self.assertEqual(proc.stdout.readline(), b"ready\n")
                proc.send_signal(signal.SIGINT)
                out, err = proc.communicate(timeout=5)
                self.assertEqual((proc.returncode, out, err), (130, b"", b""))
            finally:
                if proc.poll() is None:
                    proc.kill()


if __name__ == "__main__":
    unittest.main()
