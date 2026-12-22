"""Verify both installation paths in a private prefix beside Git Inn."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "comparison"))
from compare import REFERENCE, environment, seed

DIST = ROOT / "build/release"
ASSET = DIST / "git-cinch-v0.1.0-linux-x86_64"


def snapshot(prefix):
    return {f.name: (hashlib.sha256(f.read_bytes()).hexdigest(), f.stat().st_mode)
            for f in (prefix / "bin").iterdir()}


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="cinch release ", dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.prefix = self.root / "install here"
        self.path = self.prefix / "bin"
        self.path.mkdir(parents=True)
        self.executable = self.path / "git-cinch"
        self.env = environment(self.root) | {"GIT_EXEC_PATH": str(self.path)}
        for name in ("git-inn", "git-inn.bin", "libsqlite3.so.0"):
            shutil.copy2(REFERENCE.with_name(name), self.path / name)
        (self.path / "cinch").write_text("existing compiler placeholder")
        self.config = self.root / ".gitconfig"
        self.config.write_text("[alias]\n  co = checkout\n")
        self.original = snapshot(self.prefix)

    def cli(self, name, *args):
        env = self.env | {"PATH": str(self.path) + os.pathsep + os.defpath}
        result = subprocess.run(["/usr/bin/git", name, *args], cwd=self.root, env=env,
                                check=True, capture_output=True, timeout=30, text=True)
        self.assertEqual(result.stderr, "")
        return result.stdout

    def make(self, target, *options, ok=True):
        result = subprocess.run(["make", target, *options], cwd=ROOT, env=self.env,
                                timeout=30, text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr)

    def check_original(self):
        self.assertEqual(snapshot(self.prefix), self.original)
        self.assertEqual(self.config.read_text(), "[alias]\n  co = checkout\n")
        self.assertEqual(self.cli("inn", "--version"), "git-inn 0.8.0\n")

    def test_release(self):
        self.assertEqual({p.name for p in DIST.iterdir()}, {ASSET.name, "NOTICES.txt", "SHA256SUMS"})
        sums = (DIST / "SHA256SUMS").read_text().splitlines()
        self.assertEqual([line.split()[1] for line in sums], [ASSET.name, "NOTICES.txt"])
        subprocess.run(["sha256sum", "--strict", "-c", "SHA256SUMS"], cwd=DIST, check=True)
        notices = (DIST / "NOTICES.txt").read_text()
        for marker in ("MIT License", "LLVM Exceptions", "Copyright 2009 The Go Authors."):
            self.assertIn(marker, notices)
        self.assertEqual(ASSET.read_bytes(), (ROOT / "bin/git-cinch").read_bytes())
        self.check_original()
        seed(self.root)

        def command(name, *args):
            return json.loads(self.cli(name, "--pool", self.root / name, *args, "--json"))

        def worker(name, *args):
            return command(name, *args, "--session", "worker")

        command("inn", "pool", "create", self.root / "server.git", "--sync", "none")
        existing = worker("inn", "book", "Existing")
        subprocess.run(["install", "-m755", ASSET, self.executable], check=True)
        self.assertEqual(self.cli("cinch", "--version"), "git-cinch 0.1.0\n")
        command("cinch", "pool", "create", self.root / "server.git", "--sync", "none")
        self.assertTrue(command("cinch", "doctor")["healthy"])
        claim = worker("cinch", "book", "Trial")
        self.assertEqual(claim["state"], "claimed")
        self.assertNotEqual(claim["path"], existing["path"])
        self.assertEqual(worker("cinch", "resume")["reservation_id"], claim["reservation_id"])
        self.assertEqual(worker("cinch", "leave")["status"], "free")
        self.assertEqual(worker("inn", "room")["path"], existing["path"])
        self.executable.unlink()
        self.check_original()
        self.assertEqual(worker("inn", "resume")["reservation_id"], existing["reservation_id"])
        self.assertEqual(worker("inn", "leave")["status"], "free")

    def test_source_install_and_uninstall(self):
        prefix = f"PREFIX={self.prefix}"
        self.make("install", prefix)
        self.assertEqual(self.cli("cinch", "--version"), "git-cinch 0.1.0\n")
        self.make("uninstall", prefix)
        self.check_original()
        self.executable.write_text("other build")
        self.make("uninstall", prefix, ok=False)
        self.assertEqual(self.executable.read_text(), "other build")
        self.make("uninstall", "PREFIX=", ok=False)

    def test_wrong_version(self):
        self.make("package", "TAG=v9.9.9", ok=False)
        self.assertFalse((DIST / "git-cinch-v9.9.9-linux-x86_64").exists())


if __name__ == "__main__":
    os.umask(0o077)
    unittest.main()
