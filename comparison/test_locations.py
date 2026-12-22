"""Exercise physical pool paths outside /tmp without using an existing pool."""

import json
from pathlib import Path
import tempfile
import unittest

from compare import CINCH, invoke, seed
from test_import import clones


class LocationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="cinch location ✓ ", dir="/var/tmp")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.workspace = self.root / "projects"
        self.workspace.mkdir()
        self.pool = self.workspace / "pool #1"
        self.server = self.root / "server.git"
        seed(self.root)

    def cli(self, *args, cwd=None, code=0):
        target = ["--pool", self.pool] if cwd is None else []
        proc = invoke(cwd or self.root, CINCH, *target, *args, "--json")
        self.assertEqual(proc.returncode, code, args[0])
        self.assertFalse(proc.stdout if code else proc.stderr)
        return json.loads(proc.stderr if code else proc.stdout)

    def test_create_expand_and_fetch(self):
        self.cli("pool", "create", self.server, "--sync", "both")
        self.cli("pool", "expand", "to", "2")
        self.assertEqual(len(self.cli("status", "--fast")), 2)
        claim = self.cli("book", "work", "--session", "worker")
        room = self.pool / "repo-0"
        self.assertEqual(claim["path"], str(room))
        self.assertEqual(self.cli("room", "--session", "worker", cwd=room)["path"], str(room))
        self.assertEqual(self.cli("resume", "--session", "worker", cwd=room)["reservation_id"],
                         claim["reservation_id"])
        self.assertEqual(self.cli("leave", "--session", "worker", cwd=room)["status"], "free")
        self.assertTrue(self.cli("doctor")["healthy"])

    def test_file_url_and_alias(self):
        alias = self.root / "alias"
        alias.symlink_to(self.workspace, target_is_directory=True)
        physical = self.pool
        self.pool = alias / self.pool.name
        self.cli("pool", "create", self.server.as_uri(), "--repo", "app")
        self.assertEqual(self.cli("pool")["root"], str(physical))
        self.assertTrue(self.cli("doctor", "--sandbox", "--probe-remote", "--session", "worker")["healthy"])
        self.assertEqual(self.cli("book", "work", "--session", "worker")["path"], str(physical / "repo-0"))
        self.assertEqual(self.cli("leave", "--session", "worker")["status"], "free")

    def test_registered_external_room(self):
        external = self.root / "external"
        clone = invoke(self.root, "git", "clone", "-q", "--no-local", self.server, external)
        self.assertEqual(clone.returncode, 0)
        self.cli("pool", "register", external, "--repo", "app", "--sync", "none")
        self.assertEqual(self.cli("pool", cwd=external)["root"], str(self.pool))
        claim = self.cli("book", "work", "--session", "worker", cwd=external)
        self.assertEqual(claim["path"], str(external))
        self.assertEqual(self.cli("leave", "--session", "worker")["status"], "free")

    def test_legacy_import(self):
        old, doc = clones(self.root)
        options = ["pool", "import", doc, "--repo", "app", "--root", old]
        self.cli(*options)
        self.assertFalse(self.pool.exists())
        self.cli(*options, "--legacy-stopped")
        self.assertEqual(self.cli("pool", cwd=old / "vMaster-2")["root"], str(self.pool))
        self.assertEqual((old / "vMaster-2/draft").read_text(), "unfinished work")

    def test_untrusted_ancestor_blocks_create_and_book(self):
        child = self.workspace / "private"
        child.mkdir(mode=0o700)
        self.pool = child / "pool"
        alias = self.root / "alias"
        alias.symlink_to(child, target_is_directory=True)
        self.workspace.chmod(0o777)
        self.assertEqual(self.cli("pool", "create", self.server, code=2)["error"]["code"], "usage")
        self.assertFalse(self.pool.exists())
        self.workspace.chmod(0o700)
        self.cli("pool", "create", self.server, "--sync", "none")
        meta = self.pool / ".repo-pool-bend"
        before = {p.name: p.read_bytes() for p in meta.iterdir()}
        self.pool = alias / "pool"
        for mode in (0o775, 0o707, 0o1777):
            self.workspace.chmod(mode)
            self.assertEqual(self.cli("book", "work", "--session", "worker", code=2)["error"]["code"],
                             "pool_not_found")
            self.assertTrue({p.name: p.read_bytes() for p in meta.iterdir()} == before)
        self.workspace.chmod(0o700)
        self.assertTrue(self.cli("doctor")["healthy"])

    def test_changed_parent_keeps_reservation(self):
        self.cli("pool", "create", self.server, "--sync", "none")
        session = ["--session", "worker"]
        claim = self.cli("book", "work", *session)
        marker = self.pool / "repo-0/.git/repo-pool-bend.db"
        registry = self.pool / ".repo-pool-bend/pool.db"
        saved = (marker.read_bytes(), registry.read_bytes())
        self.workspace.chmod(0o777)
        try:
            for verb in ("room", "resume", "retry", "leave"):
                self.assertEqual(self.cli(verb, *session, code=2)["error"]["code"], "pool_not_found")
            self.assertTrue(saved == (marker.read_bytes(), registry.read_bytes()))
        finally:
            self.workspace.chmod(0o700)
        self.assertEqual(self.cli("resume", *session)["reservation_id"], claim["reservation_id"])
        self.assertEqual(self.cli("leave", *session)["status"], "free")

    def test_nested_repository_and_registry(self):
        for parent in (self.root / "seed", self.server):
            self.pool = parent / "pool"
            self.cli("pool", "create", self.server, code=2)
            self.assertFalse(self.pool.exists())
        self.pool = self.workspace / "pool"
        self.cli("pool", "create", self.server)
        self.pool = self.pool / "nested"
        self.cli("pool", "create", self.server, code=2)
        self.assertFalse(self.pool.exists())


if __name__ == "__main__":
    unittest.main()
