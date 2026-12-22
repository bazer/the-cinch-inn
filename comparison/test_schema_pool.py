"""Check when pool management upgrades an older registry and what is retained."""

from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest

from compare import CINCH, REFERENCE, invoke, seed
from pool_case import PoolCase
from test_approval import Prompt
from test_schema import legacy, snapshot


class PoolUpgradeTest(unittest.TestCase):
    client = CINCH

    def exercise(self, root, version):
        seed(root)
        pool = root / "pool"
        db = pool / ".repo-pool-bend/pool.db"
        source = root / "server.git"

        def run(*words, code=0, error=None):
            p = invoke(root, self.client, "--pool", pool, *words, "--json")
            self.assertEqual(p.returncode, code, words[:2])
            self.assertFalse(p.stdout if code else p.stderr)
            reply = json.loads(p.stdout or p.stderr)
            if error:
                self.assertEqual(reply["error"]["code"], error)
            return reply

        run("pool", "create", source, "--sync", "none")
        run("book", "setup", "--session", "worker")
        run("leave", "--session", "worker")
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("INSERT INTO repositories(name,base_branch) VALUES('empty','main')")
            conn.execute("DROP TABLE IF EXISTS pending_rooms")
        expected = legacy(db, version, False)
        prior = snapshot(db)
        backup = root / "offline"
        shutil.copytree(pool, backup, symlinks=True)

        def restore():
            # No client is running. Restore the complete offline copy at its original path.
            shutil.rmtree(pool)
            shutil.copytree(backup, pool, symlinks=True)
            self.assertTrue(snapshot(db) == prior)

        def preserved():
            current = snapshot(db)
            self.assertEqual(current[0], 5)
            for name in ("leases", "events", "settings"):
                self.assertTrue(current[2][name] == expected[2][name], name)
            return current[2]

        selection = ["--repo", "server"]
        external = root / "extra"
        self.assertEqual(invoke(root, "git", "clone", "-q", "--no-local", source, external).returncode, 0)
        register = ["pool", "register", external, *selection, "--sync", "none"]
        run("pool", "register", external, *selection, "--sync", "none", "--name", "repo-0",
            code=2, error="checkout_exists")
        run("pool", "expand", "to", "2", "--repo", "absent", code=2, error="repo_not_found")
        run("pool", "set-sync", "none", *selection)
        policy = ["pool", "set-sync", "on-book", *selection]
        if version == 1:
            run(*policy, "--dry-run", code=2, error="source_unbound")
            run(*policy, code=2, error="source_unbound")
            run("maintenance", *selection, code=2, error="schema_version")
        else:
            run(*policy, "--dry-run")
            run("maintenance", *selection)
        self.assertTrue(snapshot(db) == prior, "preview, no-op or rejection migrated the registry")

        folder = root / "old"
        folder.mkdir()
        doc = root / "input.json"
        load = ["pool", "import", doc, "--repo", "empty", "--root", folder]
        doc.write_text('{"version":1,"leases":{"bad":{}}}')
        for flags in [[], ["--legacy-stopped"]]:
            run(*load, *flags, code=2, error="invalid_import")
            self.assertTrue(snapshot(db) == prior)
        doc.write_text('{"version":1,"leases":{},"history":[]}')
        preview = run(*load)
        self.assertTrue(snapshot(db) == prior)
        self.assertEqual(run(*load, "--legacy-stopped"), dict(preview, dry_run=False))
        self.assertEqual(len(preserved()["imports"]), 1)

        if version > 1:
            restore()
            self.assertTrue(run(*policy)["changed"])
            self.assertIn("on-claim", next(row for row in preserved()["repositories"] if row[0] == "server"))

        restore()
        run("pool", "expand", "to", "1", *selection)
        self.assertNotIn("pending_rooms", preserved())
        restore()
        if version == 1:
            run("pool", "expand", "to", "2", *selection, code=2, error="source_unbound")
            self.assertEqual(len(preserved()["checkouts"]), 1)
        else:
            run("pool", "expand", "to", "2", *selection)
            self.assertEqual(len(preserved()["checkouts"]), 2)
        restore()
        run("pool", "create", source, "--repo", "extra", "--sync", "none")
        self.assertEqual(len(preserved()["checkouts"]), 2)
        restore()
        run(*register)
        tables = preserved()
        self.assertEqual(len(tables["checkouts"]), 2)
        self.assertFalse(tables.get("pending_rooms"))

    def test_pool_commands(self):
        for version in range(1, 6):
            with self.subTest(version=version), tempfile.TemporaryDirectory(dir="/tmp") as name:
                self.exercise(Path(name), version)


class ReferencePoolUpgradeTest(PoolUpgradeTest):
    client = REFERENCE


class UpgradeCommitTest(PoolCase):
    def interrupted(self, words, version):
        self.sql("DROP TABLE pending_rooms")
        expected = legacy(self.registry, version, False)
        prior = snapshot(self.registry)
        self.kill_at_commit(words, 1, before=True)
        self.assertTrue(snapshot(self.registry) == prior, "Uncommitted operation changed the old schema")
        self.kill_at_commit(words, 1, before=False)
        current = snapshot(self.registry)
        self.assertEqual(current[0], 5)
        for name in ("leases", "events", "settings"):
            self.assertTrue(current[2][name] == expected[2][name], name)
        return current[2]

    def test_policy_and_upgrade_share_one_commit(self):
        words = ["pool", "set-sync", "on-book"]
        tables = self.interrupted(words, 2)
        self.assertEqual(tables["repositories"][0][-1], "on-claim")
        self.assertFalse(self.run_client(*words, session=None)["changed"])
        self.assertTrue(snapshot(self.registry)[2] == tables)

    def test_import_and_upgrade_share_one_commit(self):
        folder = self.root / "old"
        folder.mkdir()
        doc = folder / "input.json"
        doc.write_text('{"version":1,"leases":{}}')
        words = ["pool", "import", doc, "--repo", "archive", "--root", folder, "--legacy-stopped"]
        tables = self.interrupted(words, 1)
        self.assertEqual(len(tables["imports"]), 1)
        self.assertTrue(self.run_client(*words, session=None)["already_imported"])
        self.assertTrue(snapshot(self.registry)[2] == tables)

    def test_registration_receipt_and_upgrade_share_one_commit(self):
        clone = self.root / "external"
        source = self.root / "server.git"
        self.assertEqual(invoke(self.root, "git", "clone", "-q", "--no-local", source, clone).returncode, 0)
        words = ["pool", "register", clone, "--sync", "none"]
        tables = self.interrupted(words, 3)
        self.assertEqual(len(tables["checkouts"]), 1)
        self.assertEqual(len(tables["pending_rooms"]), 1)
        self.assertEqual(tables["pending_rooms"][0][0], "external")
        self.assertEqual(self.run_client(*words, session=None)["name"], "external")
        after = snapshot(self.registry)[2]
        self.assertFalse(after["pending_rooms"])
        self.assertEqual(len(after["checkouts"]), 2)


class MaintenanceSchemaTest(PoolCase):
    def setUp(self):
        super().setUp()
        self.run_client("pool", "set-sync", "both", session=None)
        self.run_client("book", "setup")
        self.run_client("leave")
        self.git("branch", "reviewed")
        self.tip = self.git("rev-parse", "HEAD")
        self.remove = ("maintenance", "remove", "repo-0", "refs/heads/reviewed", self.tip)

    def test_require_tracking_metadata(self):
        legacy(self.registry, 1, False)
        before = snapshot(self.registry)
        for flag in ["--dry-run", "--apply"]:
            self.run_client(*self.remove, flag, session=None, code=2, error="usage")
            self.assertTrue(snapshot(self.registry) == before)
            self.assertEqual(self.git("rev-parse", "reviewed"), self.tip)

    def test_review_and_confirmation_keep_the_original_schema(self):
        backup = self.root / "backup"
        shutil.copytree(self.pool, backup, symlinks=True)
        for version in range(2, 6):
            with self.subTest(version=version):
                if version > 2:
                    shutil.rmtree(self.pool)
                    shutil.copytree(backup, self.pool, symlinks=True)
                legacy(self.registry, version, True)
                before = snapshot(self.registry)
                review = self.run_client(*self.remove, "--dry-run", session=None)
                self.assertEqual(review["planned"][0]["tip"], self.tip)
                self.assertEqual(self.git("rev-parse", "reviewed"), self.tip)
                self.assertTrue(snapshot(self.registry) == before)
                self.git("branch", "interactive")
                term = Prompt(self, "repo-0", "interactive")
                term.expect(f"repo-0  interactive  {self.tip}")
                term.expect("Remove this local branch and its reflog? [y/N] ")
                term.send("yes")
                self.assertIn("Removed interactive from repo-0.", term.finish())
                self.assertEqual(self.git("branch", "--list", "interactive"), "")
                self.assertTrue(snapshot(self.registry) == before)
                result = self.run_client(*self.remove, "--apply", session=None)
                self.assertEqual(result["removed"][0]["tip"], self.tip)
                self.assertEqual(self.git("branch", "--list", "reviewed"), "")
                self.assertTrue(snapshot(self.registry) == before)


class ReferenceMaintenanceSchemaTest(MaintenanceSchemaTest):
    client = REFERENCE


if __name__ == "__main__":
    unittest.main()
