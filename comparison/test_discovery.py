"""Exercise each discovery route in private, client-specific pools."""

from contextlib import closing
import json
import shutil
import signal
import sqlite3
import subprocess
import unittest

from compare import REFERENCE, environment, invoke
from pool_case import PoolCase


class DiscoveryTest(PoolCase):
    def command(self, cwd, *args, env=None, code=0, error=None):
        proc = subprocess.run([self.client, *args], cwd=cwd,
                              env=environment(self.root) | (env or {}),
                              capture_output=True, timeout=15, text=True)
        self.assertEqual(proc.returncode, code, f"{args} returned {proc.returncode}")
        self.assertEqual(proc.stdout if error else proc.stderr, "")
        data = json.loads(proc.stderr if error else proc.stdout)
        if error:
            self.assertEqual(data["error"]["code"], error)
        return data

    def test_explicit_and_environment_precedence(self):
        missing = {"REPO_POOL": str(self.root / "absent")}
        for args in [["--pool", self.pool, "pool"], ["pool", "--pool", self.pool],
                     ["--json", "--pool", "..", "pool"]]:
            self.assertEqual(self.command(self.room, *args, env=missing)["root"], str(self.pool))
        self.assertEqual(self.command(self.root, "pool", env={"REPO_POOL": self.pool.name})["root"],
                         str(self.pool))
        self.command(self.room, "pool", env={"REPO_POOL": "."}, code=2, error="pool_not_found")
        self.command(self.room, "pool", "--pool", ".", env={"REPO_POOL": str(self.pool)},
                     code=2, error="pool_not_found")
        for args in [["--pool", "", "pool"], ["pool", "--pool=."],
                     ["--pool", self.pool, "pool", "--pool", self.pool]]:
            self.command(self.pool, *args, code=2, error="usage")

    def test_walk_physical_parents(self):
        below = self.room / "nested" / "directory"
        below.mkdir(parents=True)
        alias = self.root / "alias"
        alias.symlink_to(below)
        for cwd in [self.pool, self.room, below, alias]:
            self.assertEqual(self.command(cwd, "pool", env={"REPO_POOL": ""})["root"], str(self.pool))
            self.assertEqual(len(self.command(cwd, "--fast", "status")), 1)
            self.assertTrue(self.command(cwd, "doctor")["healthy"])

    def test_booking_with_global_options_and_implicit_pool(self):
        env = {"CODEX_THREAD_ID": "alice", "GIT_INN_SESSION": "bob"}
        claim = self.command(self.pool, "--repo", "server", "--session", "alice", "book", "Task")
        self.assertEqual(self.command(self.room, "room", env=env)["path"], claim["path"])
        active = self.command(self.room, "resume", env=env)
        self.assertEqual(active["reservation_id"], claim["reservation_id"])
        self.assertEqual(self.command(self.room, "leave", env=env)["status"], "free")

    def test_create_defaults_to_source_name(self):
        source = self.root / "server.git"
        self.command(self.root, "pool", "create", source, "--repo", "chosen", "--sync", "none")
        pool = self.root / "server"
        self.assertEqual(self.command(pool, "pool")["repositories"][0]["name"], "chosen")
        self.command(self.root, "pool", "create", source, env={"REPO_POOL": "other"})
        self.assertEqual(self.command(self.root / "other", "pool")["root"], str(self.root / "other"))

    def test_create_never_derives_paths_from_private_urls(self):
        before = set(self.root.iterdir())
        for source in ["https://user:SECRET@example.invalid", "https://example.invalid/repo?auth=SECRET",
                       "https://example.invalid/repo#SECRET", "https://example.invalid/?access=abc/SECRET"]:
            for args in [[], ["--pool", self.root / "other"]]:
                result = self.command(self.root, *args, "pool", "create", source, "--sync", "none",
                                      code=2, error="usage")
                self.assertNotIn("SECRET", json.dumps(result))
        self.assertEqual(set(self.root.iterdir()), before)

    def test_missing_path_and_pool_are_distinct(self):
        before = set(self.root.iterdir())
        for words in [("book", "Task"), ("room",), ("resume",), ("leave",), ("retry",),
                      ("pool",), ("pool", "expand", "to", "4"), ("pool", "set-sync", "none"),
                      ("history",), ("status",), ("maintenance",), ("doctor",), ("instructions",)]:
            with self.subTest(command=words):
                caller = {"CODEX_THREAD_ID": "worker"}
                for args, env in [(("--pool", "absent"), caller), ((), caller | {"REPO_POOL": "absent"})]:
                    problem = self.command(self.pool, *args, *words, env=env, code=2, error="usage")
                    self.assertEqual(problem["error"]["message"], "Path does not exist.")
                for args, hint in [((), "help pool create"), (("--pool", "."), "pool create SOURCE")]:
                    problem = self.command(self.root, *args, *words, env=caller, code=2,
                                           error="pool_not_found")
                    tool = "inn" if self.client == REFERENCE else "cinch"
                    self.assertIn(f"git {tool} {hint}", problem["error"]["message"])
        result = self.command(self.root, "--pool", "absent", "doctor", "--sandbox", code=4)
        self.assertFalse(result["healthy"])
        self.assertEqual(set(self.root.iterdir()), before)
        self.assertFalse((self.pool / "absent").exists())

    def test_no_pool(self):
        before = set(self.root.iterdir())
        for verb in ("pool", "status", "doctor", "instructions"):
            self.command(self.root, verb, code=2, error="pool_not_found")
        self.command(self.root, "room", code=2, error="usage")
        result = self.command(self.root, "doctor", "--sandbox", "--session", "alice", code=4)
        self.assertFalse(result["healthy"])
        self.assertEqual(set(self.root.iterdir()), before)

    def clone(self):
        path = self.root / "clone π"
        p = invoke(self.root, "git", "clone", "-q", "--no-local", self.root / "server.git", path)
        self.assertEqual(p.returncode, 0)
        return path

    def test_register_needs_explicit_destination_for_new_pool(self):
        clone = self.clone()
        # The default name contains a space. Validate it before resolving a missing pool.
        self.command(self.root, "pool", "register", clone, "--repo", "server", "--sync", "none",
                     env={"REPO_POOL": "absent"}, code=2, error="usage")
        self.command(self.root, "pool", "register", clone, "--repo", "server", "--name", "external",
                     "--sync", "none", env={"REPO_POOL": "absent"}, code=2, error="pool_not_found")
        self.assertFalse((self.root / "absent").exists())
        self.assertFalse((clone / ".git/repo-pool-bend.db").exists())

    def register(self):
        clone = self.clone()
        self.run_client("pool", "register", clone, "--repo", "server", "--name", "external",
                        "--sync", "none", session=None)
        return clone

    def test_external_marker_and_copy(self):
        clone = self.register()
        nested = clone / "nested"
        nested.mkdir()
        alias = self.root / "alias"
        alias.symlink_to(nested)
        self.assertEqual(self.command(alias, "pool")["root"], str(self.pool))
        self.assertEqual(len(self.command(nested, "status", "--fast")), 2)
        before = self.events()
        copy = shutil.copytree(clone, self.root / "copied")
        self.command(copy, "status", code=2, error="binding_invalid")
        self.assertEqual(self.events(), before)

    def test_external_marker_mismatch(self):
        clone = self.register()
        marker = clone / ".git/repo-pool-bend.db"
        before = self.events()
        with closing(sqlite3.connect(marker)) as db, db:
            db.execute("UPDATE binding SET pool_id=?", ("0" * 32,))
        self.command(clone, "book", "Task", "--session", "alice", code=2, error="binding_invalid")
        self.assertEqual(self.events(), before)

    def test_committed_marker_change_in_wal(self):
        clone = self.register()
        marker = clone / ".git/repo-pool-bend.db"
        before = self.events()
        with closing(sqlite3.connect(marker)) as db:
            self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
            db.execute("PRAGMA wal_autocheckpoint=0")
            db.execute("UPDATE binding SET pool_id=?", ("0" * 32,))
            db.commit()
            self.assertGreater(marker.with_name(marker.name + "-wal").stat().st_size, 0)
            self.command(clone, "book", "Task", "--session", "alice", code=2, error="binding_invalid")
            self.assertEqual(self.events(), before)

    def test_missing_location(self):
        clone = self.register()
        with closing(sqlite3.connect(clone / ".git/repo-pool-bend.db")) as db, db:
            db.execute("DROP TABLE location")
        self.command(clone, "pool", code=2, error="pool_location_missing")

    def test_symlinked_marker(self):
        clone = self.register()
        marker = clone / ".git/repo-pool-bend.db"
        relocated = marker.rename(self.root / "marker")
        marker.symlink_to(relocated)
        self.command(clone, "pool", code=2, error="binding_invalid")


class ReferenceDiscoveryTest(DiscoveryTest):
    client = REFERENCE


class PreviewDiscoveryTest(PoolCase):
    def external(self):
        clone = self.root / "external"
        result = invoke(self.root, "git", "clone", "-q", "--no-local", self.root / "server.git", clone)
        self.assertEqual(result.returncode, 0)
        self.run_client("pool", "register", clone, "--repo", "server", "--sync", "none", session=None)
        return clone

    def refused(self, path):
        before = self.events()
        result = invoke(path, self.client, "book", "Task", "--session", "alice")
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertEqual(json.loads(result.stderr)["error"]["code"], "binding_invalid")
        self.assertEqual(self.events(), before)
        self.assertEqual(self.sql("SELECT * FROM leases"), [])

    def test_worktree_setting_cannot_borrow_another_checkout(self):
        clone = self.external()
        copy = shutil.copytree(clone, self.root / "copy")
        result = invoke(copy, "git", "config", "core.worktree", clone)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(invoke(copy, "git", "rev-parse", "--show-toplevel").stdout.strip(), str(clone))
        self.refused(copy)

    def test_discovery_never_recovers_a_marker_journal(self):
        clone = self.external()
        journal = clone / ".git/repo-pool-bend.db-journal"
        journal.write_bytes(b"unfinished transaction")
        journal.chmod(0o600)
        stamp = journal.stat().st_ctime_ns
        self.refused(clone)
        self.assertEqual(journal.read_bytes(), b"unfinished transaction")
        self.assertEqual(journal.stat().st_ctime_ns, stamp)

    def test_changed_marker_after_lookup_stops_booking(self):
        clone = self.external()
        marker = clone / ".git/repo-pool-bend.db"
        query = "SELECT root,pool_id,checkout FROM location JOIN binding USING(singleton) WHERE singleton=1"
        pause = {"CINCH_TEST_REGISTRY": str(marker), "CINCH_TEST_STATEMENT": query, "CINCH_TEST_COMMIT": "2"}
        before = self.events()
        with self.paused_client(["book", "Task"], pause, before=False, discover_from=clone) as client:
            # Even a byte-identical copy changes the observed marker identity.
            backup = marker.rename(marker.with_suffix(".saved"))
            shutil.copy2(backup, marker)
            client.send_signal(signal.SIGCONT)
            out, err = client.communicate(timeout=10)
        self.assertEqual((client.returncode, out), (2, b""))
        self.assertEqual(json.loads(err)["error"]["code"], "binding_invalid")
        self.assertEqual(self.events(), before)
        self.assertEqual(self.sql("SELECT * FROM leases"), [])

    def test_do_not_skip_unfamiliar_inner_registry(self):
        inner = self.pool / "inner"
        meta = inner / ".repo-pool-bend"
        meta.mkdir(parents=True)
        registry = meta / "pool.db"
        registry.write_bytes(b"foreign")
        before = self.events()
        result = invoke(inner, self.client, "book", "Task", "--session", "alice")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stderr)["error"]["code"], "pool_not_found")
        self.assertEqual(self.events(), before)
        self.assertEqual(registry.read_bytes(), b"foreign")


if __name__ == "__main__":
    unittest.main()
