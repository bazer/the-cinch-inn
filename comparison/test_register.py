"""Register existing independent clones without replacing local work."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
from threading import Barrier
import unittest

from pool_case import PoolCase

from compare import CINCH, REFERENCE, compare, invoke, normalize, seed


def registration_trace(cli, root):
    root.mkdir()
    seed(root)
    source = root / "server.git"
    pool = root / "pool"
    trace = {}

    def git(*args):
        p = invoke(root, "git", *args)
        if p.returncode:
            raise AssertionError("Fixture setup failed")

    def step(tag, *args, status=0):
        r = invoke(root, cli, "--pool", pool, *args, "--json")
        if r.returncode != status:
            raise AssertionError(f"{tag} exited {r.returncode}, expected {status}")
        trace[tag] = {"exit": status, "stdout": json.loads(r.stdout) if r.stdout else "",
                      "stderr": json.loads(r.stderr) if r.stderr else ""}

    for name in ("work", "dirty", "other", "linked-parent", "topic", "second"):
        git("clone", "-q", "--no-local", source, name)
    git("-C", "linked-parent", "worktree", "add", "-qb", "feature", root / "linked")
    git("-C", "topic", "switch", "-qc", "experiment")
    git("init", "-q", "-b", "main", "empty")
    draft = root / "dirty/draft"
    draft.write_bytes(b"unfinished\x00work")
    new_repo = ["--repo", "web", "--sync", "none"]
    plain = ["pool", "register"]
    named = [*plain, root / "work", *new_repo, "--name", "alpha"]
    step("first_repo_missing", *plain, root / "work", "--sync", "none", status=2)
    step("first", *named)
    step("repeat", *named)
    step("conflict_name", *plain, root / "other", "--name", "alpha", status=2)
    step("conflict_path", *plain, root / "work", "--name", "replacement", status=2)
    step("conflict_repository", *plain, root / "work", "--repo", "api", "--name", "alpha",
         "--sync", "none", status=2)
    step("implicit_repo", *plain, root / "other")
    step("dirty", *plain, root / "dirty", *new_repo)
    step("topic", *plain, root / "topic", *new_repo)
    step("second", *plain, root / "second", "--repo", "db", "--sync", "none")
    step("expand_unbound", "pool", "expand", "to", "5", "--repo", "web", status=2)
    for name in ["empty", "linked", "linked-parent", "server.git"]:
        step(name, *plain, root / name, *new_repo, status=2)
    step("inventory", "pool")
    step("first_book", "book", "Task", "--session", "alice", "--repo", "web")
    step("next_clean", "book", "Other", "--session", "bob", "--repo", "web")
    step("no_eligible", "book", "Third", "--session", "carol", "--repo", "web", status=3)
    for session in ("alice", "bob"):
        step("return_" + session, "leave", "--session", session)
    if draft.read_bytes() != b"unfinished\x00work":
        raise AssertionError("Registration or selection modified untracked data")
    return normalize(trace, root, "inn" if cli == REFERENCE else "cinch")


class RegisterTest(unittest.TestCase):
    def test_registration_against_reference(self):
        with tempfile.TemporaryDirectory(prefix="cinch registration ", dir="/tmp") as work:
            expected = registration_trace(REFERENCE, Path(work) / "baseline")
            actual = registration_trace(CINCH, Path(work) / "candidate")
            compare(expected, actual)


class RegistrationRecovery(PoolCase):
    def clone(self, name):
        path = self.root / name
        result = invoke(self.root, "git", "clone", "-q", "--no-local", self.root / "server.git", path)
        self.assertEqual(result.returncode, 0)
        return path

    def register(self, path, *args, **kwargs):
        return self.run_client("pool", "register", str(path), *args, session=None, **kwargs)

    def test_registration_commits(self):
        for index, before in [(1, True), (1, False), (2, True), (2, False)]:
            with self.subTest(index=index, before=before):
                path = self.clone(f"external-{index}-{before}")
                marker = path / ".git/repo-pool-bend.db"
                draft = path / "draft"
                draft.write_text("local")
                mode = path.stat().st_mode
                self.kill_at_commit(["pool", "register", str(path)], index, before=before)
                durable = index - int(before)
                self.assertEqual(marker.exists(), index == 2)
                self.assertEqual(self.sql("SELECT name FROM checkouts WHERE path=?", (str(path),)),
                                 [(path.name,)] if durable == 2 else [])
                self.assertEqual(self.sql("SELECT count(*) FROM pending_rooms"), [(int(durable == 1),)])
                if durable == 1:
                    [(nonce,)] = self.sql("SELECT nonce FROM pending_rooms")
                    staged = marker.with_name(marker.name + ".cinch-" + nonce)
                    inode = (marker if marker.exists() else staged).stat().st_ino
                    self.register(path, "--name", "other", code=2, error="checkout_exists")
                data = self.register(path)
                self.assertEqual(data, {"name": path.name, "repository": "server", "path": str(path)})
                self.assertEqual(self.register(path), data)
                if durable == 1:
                    self.assertEqual(inode, marker.stat().st_ino)
                self.assertEqual(draft.read_text(), "local")
                self.assertEqual(path.stat().st_mode, mode)
                self.assertEqual(marker.stat().st_mode & 0o777, 0o600)
                self.assertFalse(self.sql("SELECT * FROM pending_rooms"))
                self.assertEqual(self.sql("PRAGMA integrity_check"), [("ok",)])
                self.assertEqual(self.sql("PRAGMA foreign_key_check"), [])

    def test_interrupted_first_registration(self):
        path = self.clone("new")
        self.pool = self.root / "new-pool"
        self.meta = self.pool / ".repo-pool-bend"
        self.registry = self.meta / "pool.db"
        args = ["pool", "register", str(path), "--repo", "web", "--sync", "none"]
        self.kill_at_boundary(args, {"CINCH_TEST_PUBLISH": str(self.pool)}, before=False)
        self.assertFalse(self.sql("SELECT * FROM checkouts"))
        self.assertFalse((path / ".git/repo-pool-bend.db").exists())
        self.assertEqual(self.run_client(*args, session=None)["name"], path.name)
        self.assertEqual(self.run_client("book", "Task")["path"], str(path))
        self.assertEqual(self.run_client("leave")["status"], "free")

    def test_competing_pools_do_not_share_a_clone(self):
        other = self.root / "other"
        create = invoke(self.root, CINCH, "--pool", other, "pool", "create",
                        self.root / "server.git", "1", "--sync", "none")
        self.assertEqual(create.returncode, 0)
        path = self.clone("external")
        start = Barrier(2)

        def contend(pool):
            start.wait(timeout=10)
            return invoke(self.root, CINCH, "--pool", pool, "pool", "register", path, "--json")

        with ThreadPoolExecutor(2) as workers:
            calls = list(workers.map(contend, [self.pool, other]))
        self.assertEqual(sorted(r.returncode for r in calls), [0, 3])
        with closing(sqlite3.connect(path / ".git/repo-pool-bend.db")) as db:
            [(owner, name)] = db.execute("SELECT pool_id,checkout FROM binding")
        self.assertEqual(name, "external")
        for pool, call in zip([self.pool, other], calls):
            if call.returncode:
                self.assertEqual(json.loads(call.stderr)["error"]["code"], "checkout_registered")
            with closing(sqlite3.connect(pool / ".repo-pool-bend/pool.db")) as db:
                [(identity,)] = db.execute("SELECT id FROM settings")
                self.assertEqual(identity == owner, call.returncode == 0)
                self.assertEqual(db.execute("SELECT path FROM checkouts WHERE name='external'").fetchall(),
                                 [] if call.returncode else [(str(path),)])
                self.assertFalse(db.execute("SELECT * FROM pending_rooms").fetchall())
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])

    def test_reject_unsafe_paths_and_foreign_markers(self):
        self.register(self.room)
        self.register(self.room / ".git", code=2, error="usage")
        hidden = self.clone(self.meta / "staging")
        self.register(hidden, code=2, error="usage")
        self.assertFalse((hidden / ".git/repo-pool-bend.db").exists())
        shared = self.root / "shared"
        result = invoke(self.root, "git", "clone", "-q", "--shared", self.root / "server.git", shared)
        self.assertEqual(result.returncode, 0)
        self.register(shared, code=2, error="usage")
        self.assertFalse((shared / ".git/repo-pool-bend.db").exists())
        path = self.clone("external")
        marker = path / ".git/repo-pool-bend.db"
        path.chmod(0o777)
        self.register(path, code=2, error="usage")
        path.chmod(0o755)
        self.assertFalse(marker.exists())
        marker.symlink_to(self.marker)
        snapshot = self.marker.read_bytes()
        self.register(path, code=3, error="checkout_registered")
        self.assertTrue(marker.is_symlink())
        self.assertEqual(snapshot, self.marker.read_bytes())
        self.assertEqual(self.sql("SELECT name FROM checkouts"), [("repo-0",)])

    def test_source_and_marker_checks(self):
        path = self.clone("outside")
        marker = path / ".git/repo-pool-bend.db"
        remote = ["-C", path, "remote", "set-url", "origin"]
        invoke(self.root, "git", *remote, "https://user:SECRET@example.invalid/server")
        error = self.register(path, code=2, error="remote_mismatch")
        self.assertNotIn("SECRET", json.dumps(error))
        self.assertFalse(marker.exists())
        invoke(self.root, "git", *remote, self.root / "server.git")
        self.register(path)
        self.assertEqual(self.run_client("book", "Task")["checkout"], "outside")
        self.assertEqual(self.run_client("leave")["status"], "free")
        marker.rename(self.root / "saved-marker")
        self.register(path, code=4, error="binding_changed")
        self.assertFalse(marker.exists())
        self.assertEqual(self.run_client("book", "Another task")["checkout"], "repo-0")
        self.assertEqual(self.run_client("leave")["status"], "free")

    def test_published_path_and_name_are_reserved_during_recovery(self):
        path = self.clone("clone")
        args = ["pool", "register", str(path), "--name", "repo-1"]
        self.kill_at_commit(args, 1, before=False)
        self.assertEqual(self.run_client("pool", "expand", "to", "2", session=None)["added"],
                         [str(self.pool / "repo-2")])
        self.assertFalse((self.pool / "repo-1").exists())
        self.assertEqual(self.run_client(*args, session=None)["name"], "repo-1")
        self.assertEqual(self.sql("SELECT count(*) FROM checkouts"), [(3,)])
        self.assertFalse(self.sql("SELECT * FROM pending_rooms"))

    def test_another_pool_wins_after_receipt_commit(self):
        path = self.clone("between")
        marker = path / ".git/repo-pool-bend.db"
        self.kill_at_commit(["pool", "register", str(path)], 1, before=False)
        self.assertFalse(marker.exists())
        [(nonce,)] = self.sql("SELECT nonce FROM pending_rooms")
        stage = marker.with_name(marker.name + ".cinch-" + nonce)
        self.assertTrue(stage.is_file())
        other = self.root / "other"
        winner = invoke(self.root, CINCH, "--pool", other, "pool", "register", path,
                        "--repo", "web", "--sync", "none")
        self.assertEqual(winner.returncode, 0)
        identity = marker.stat().st_ino
        data = marker.read_bytes()
        self.register(path, code=3, error="checkout_registered")
        self.assertFalse(self.sql("SELECT * FROM pending_rooms"))
        self.assertFalse(stage.exists())
        self.assertEqual(marker.stat().st_ino, identity)
        self.assertEqual(marker.read_bytes(), data)
        self.assertEqual(self.sql("SELECT name FROM checkouts"), [("repo-0",)])

    def test_changed_marker_after_interruption(self):
        path = self.clone("preserved")
        marker = path / ".git/repo-pool-bend.db"
        self.kill_at_commit(["pool", "register", str(path)], 2, before=True)
        original = self.root / "original"
        marker.rename(original)
        marker.write_bytes(original.read_bytes())
        marker.chmod(0o600)
        self.register(path, code=4, error="binding_changed")
        self.assertEqual(self.sql("SELECT count(*) FROM pending_rooms"), [(1,)])
        self.assertEqual(self.sql("SELECT count(*) FROM checkouts"), [(1,)])
        marker.rename(self.root / "copy")
        original.rename(marker)
        self.assertEqual(self.register(path)["name"], path.name)
        self.assertFalse(self.sql("SELECT * FROM pending_rooms"))


if __name__ == "__main__":
    unittest.main()
