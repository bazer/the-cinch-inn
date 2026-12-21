"""Exercise room publication, storage constraints and interruption recovery."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
from threading import Barrier
import unittest

from compare import CINCH, REFERENCE, compare, invoke, normalize, seed
from pool_case import PoolCase
from test_create import object_files


class ExpansionTest(PoolCase):
    def expand(self, count, *opts, **kwargs):
        return self.run_client("pool", "expand", "to", str(count), *opts, session=None, **kwargs)

    def verify_storage(self, total):
        self.assertEqual(self.sql("PRAGMA integrity_check"), [("ok",)])
        self.assertEqual(self.sql("PRAGMA foreign_key_check"), [])
        self.assertFalse(self.sql("SELECT 1 FROM pending_rooms"))
        self.assertEqual(self.sql("SELECT count(*) FROM checkouts"), [(total,)])
        [(pool_id,)] = self.sql("SELECT id FROM settings")
        objects = object_files(self.root / "server.git/objects")
        for name, path in self.sql("SELECT name,path FROM checkouts"):
            directory = Path(path)
            self.assertEqual(directory, self.pool / name)
            git = directory / ".git"
            self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
            self.assertFalse((git / "objects/info/alternates").exists())
            current = object_files(git / "objects")
            self.assertTrue(current)
            self.assertFalse(current & objects)
            objects.update(current)
            with closing(sqlite3.connect(git / "repo-pool-bend.db")) as db:
                self.assertEqual(db.execute("SELECT pool_id,checkout,root FROM binding,location").fetchall(),
                                 [(pool_id, name, str(self.pool))])
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])

    def test_growth_against_reference(self):
        def scenario(cli, label):
            # Each executable gets its own fresh source, database and clones.
            root = self.root / label
            root.mkdir()
            seed(root)
            pool = root / "pool"
            trace = {}

            def step(name, *words, code=0):
                result = invoke(root, cli, "--pool", pool, "pool", *words, "--json")
                self.assertEqual(result.returncode, code, name)
                trace[name] = {"exit": code, "stdout": json.loads(result.stdout) if result.stdout else "",
                               "stderr": json.loads(result.stderr) if result.stderr else ""}

            source = root / "server.git"
            step("create", "create", source, "2", "--sync", "none", "--name", "Demo",
                 "--time-zone", "Europe/Madrid", "--remote", "upstream")
            step("expand", "expand", "to", "3")
            step("repeat", "expand", "to", "3")
            step("smaller", "expand", "to", "1")
            step("another", "create", source, "1", "--repo", "app", "--sync", "none")
            step("ambiguous", "expand", "to", "2", code=2)
            step("specific", "expand", "to", "2", "--repo", "app", "--source", source)
            step("inventory")
            (pool / "repo-0/draft").write_text("dirty")
            step("dirty", "expand", "to", "4", "--repo", "server", code=4)
            self.assertEqual((pool / "repo-0/draft").read_text(), "dirty")
            return normalize(trace, root, "inn" if cli == REFERENCE else "cinch")

        compare(scenario(REFERENCE, "reference"), scenario(CINCH, "actual"))

    def test_parallel_growth_is_idempotent(self):
        start = Barrier(2)

        def grow():
            start.wait(timeout=10)
            return self.expand(4)

        with ThreadPoolExecutor(2) as workers:
            calls = [workers.submit(grow) for _ in range(2)]
            reports = [call.result() for call in calls]
        self.assertEqual(sorted(len(report["added"]) for report in reports), [0, 3])
        self.assertEqual([report["total"] for report in reports], [4, 4])
        self.verify_storage(4)

    def test_existing_paths_are_not_adopted(self):
        foreign = self.pool / "repo-2"
        foreign.mkdir()
        (foreign / "notes").write_bytes(b"untouched")
        error = self.expand(3, code=4, error="path_conflict")["error"]
        self.assertEqual(error["details"], {"added": [str(self.pool / "repo-1")],
                                            "path": str(foreign), "total": 2})
        self.assertEqual((foreign / "notes").read_bytes(), b"untouched")
        moved = self.root / "preserved"
        foreign.rename(moved)
        foreign.symlink_to(moved)
        self.expand(3, code=4, error="path_conflict")
        self.assertTrue(foreign.is_symlink())
        foreign.unlink()
        self.assertEqual(self.expand(3)["added"], [str(foreign)])
        self.verify_storage(3)

    def test_interrupted_first_creation(self):
        for before in [True, False]:
            with self.subTest(before=before):
                self.pool = self.root / f"new-{before}"
                self.meta = self.pool / ".repo-pool-bend"
                self.registry = self.meta / "pool.db"
                args = ["pool", "create", str(self.root / "server.git"), "3", "--sync", "none"]
                self.kill_at_boundary(args, {"CINCH_TEST_PUBLISH": str(self.pool)}, before)
                self.assertEqual(self.pool.exists(), not before)
                if before:
                    [stage] = self.root.glob(self.pool.name + ".cinch-*")
                    self.assertEqual(stage.stat().st_mode & 0o777, 0o700)
                else:
                    self.verify_storage(1)
                    inode = (self.pool / "repo-0").stat().st_ino
                created = self.run_client(*args, session=None)
                self.assertEqual(len(created["added"]), 3 if before else 2)
                self.verify_storage(3)
                if before:
                    self.assertTrue(stage.is_dir())
                else:
                    self.assertEqual((self.pool / "repo-0").stat().st_ino, inode)

    def test_recover_before_and_after_publication(self):
        for target, index, before in [(2, 1, True), (3, 1, False), (4, 2, True), (5, 2, False)]:
            with self.subTest(target=target):
                self.kill_at_commit(["pool", "expand", "to", str(target)], index, before=before)
                durable = index - int(before)
                path = self.pool / f"repo-{target - 1}"
                self.assertEqual(path.exists(), index == 2)
                self.assertEqual(self.sql("SELECT count(*) FROM checkouts"),
                                 [(target - 1 + (durable == 2),)])
                self.assertEqual(self.sql("SELECT count(*) FROM pending_rooms"), [(int(durable == 1),)])
                if durable == 1:
                    [(nonce,)] = self.sql("SELECT nonce FROM pending_rooms")
                    old = path if path.exists() else self.meta / f"clone.{nonce}"
                    inode = old.stat().st_ino
                result = self.expand(target)
                if durable == 1:
                    self.assertEqual(path.stat().st_ino, inode)
                self.assertEqual(result["added"], [] if durable == 2 else [str(path)])
                self.verify_storage(target)

    def test_reject_modified_publication(self):
        self.kill_at_commit(["pool", "expand", "to", "2"], 2, before=True)
        path = self.pool / "repo-1"
        draft = path / "draft"
        draft.write_text("unsaved")
        self.expand(2, code=4, error="publication_changed")
        self.assertEqual(draft.read_text(), "unsaved")
        draft.rename(self.root / "saved")
        base = invoke(self.root, "git", "-C", path, "rev-parse", "HEAD").stdout.strip()
        result = invoke(self.root, "git", "-C", path, "-c", "user.name=Demo",
                        "-c", "user.email=demo@example.invalid", "commit", "--allow-empty",
                        "-qm", "Unpublished")
        self.assertEqual(result.returncode, 0)
        self.expand(2, code=4, error="publication_changed")
        self.assertEqual(invoke(self.root, "git", "-C", path, "rev-parse", "HEAD^").stdout.strip(), base)
        # Keep the new tip reachable on a local branch while restoring the fixture.
        for args in [("switch", "-c", "saved"), ("branch", "-f", "main", base), ("switch", "main")]:
            self.assertEqual(invoke(self.root, "git", "-C", path, *args).returncode, 0)
        original = self.root / "original"
        path.rename(original)
        shutil.copytree(original, path)
        self.expand(2, code=4, error="path_conflict")
        self.assertTrue((path / ".git").is_dir())
        path.rename(self.root / "copy")
        original.rename(path)
        marker = path / ".git/repo-pool-bend.db"
        with closing(sqlite3.connect(marker)) as db, db:
            db.execute("UPDATE publication SET nonce='changed'")
        self.expand(2, code=4, error="path_conflict")
        self.assertEqual(self.sql("SELECT count(*) FROM checkouts"), [(1,)])
        self.assertEqual(self.sql("SELECT count(*) FROM pending_rooms"), [(1,)])

    def test_nondefault_branch_and_conflicting_settings(self):
        source = self.root / "server.git"
        self.assertEqual(invoke(self.root, "git", "-C", source, "branch", "release/v1", "main").returncode, 0)
        args = ["pool", "create", str(source), "2", "--repo", "v1", "--sync", "none"]
        self.run_client(*args, "--base-branch", "release/v1", "--remote", "upstream", session=None)
        self.assertEqual(self.run_client(*args, session=None)["added"], [])
        self.run_client(*args, "--base-branch", "main", session=None, code=2, error="repo_exists")
        self.run_client(*args, "--remote", "origin", session=None, code=2, error="repo_exists")
        self.run_client(*args, "--base-branch", "bad...name", session=None, code=2, error="usage")
        for zone in ["zone.tab", "Missing/Zone", "../etc"]:
            self.run_client(*args, "--time-zone", zone, session=None, code=2, error="invalid_time_zone")
        self.run_client(*args, "--name", "replacement", session=None, code=2, error="usage")
        report = self.expand(3, "--repo", "v1")
        self.assertEqual((report["base_branch"], report["remote"]), ("release/v1", "upstream"))
        self.run_client("book", "Release", "--repo", "v1")
        self.assertEqual(self.run_client("room")["branch"], "release/v1")
        self.assertEqual(self.run_client("leave")["branch"], "release/v1")
        self.verify_storage(4)

    def test_verified_sources_only(self):
        self.git("remote", "set-url", "origin", "https://user:SECRET@example.invalid/server")
        error = self.expand(2, code=2, error="source_required")
        self.assertNotIn("SECRET", json.dumps(error))
        self.assertNotIn("SECRET", json.dumps(self.run_client("pool", session=None)))
        self.expand(2, "--source", str(self.root / "seed"), code=2, error="remote_mismatch")
        self.assertFalse((self.pool / "repo-1").exists())
        self.assertEqual(self.expand(2, "--source", str(self.root / "server.git"))["total"], 2)
        self.assertEqual(self.expand(3)["total"], 3)
        self.verify_storage(3)


if __name__ == "__main__":
    unittest.main()
