"""Reference lifecycle with local Git synchronization and blocked retries."""

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shlex
import sqlite3
import subprocess
import sys
import time
import tempfile
import unittest

from compare import CINCH, REFERENCE, compare, environment, invoke, normalize, require, seed
from pool_case import PoolCase


def sync_trace(cli, root, mode):
    root.mkdir()
    seed(root)
    server = root / "server.git"
    offline = root / "unavailable.git"
    pool = root / "pool"
    room = pool / "repo-0"
    database = pool / ".repo-pool-bend/pool.db"
    steps = {}
    author = ["-c", "user.name=Demo", "-c", "user.email=demo@example.invalid"]
    auth = ["--session", "worker"]

    def git(path, *args):
        r = invoke(root, "git", "-C", path, *args)
        require(not r.returncode, "Git fixture setup failed")
        return r.stdout.strip()

    def advance(message):
        path = root / "seed"
        git(path, *author, "commit", "-qm", message, "--allow-empty")
        git(path, "push", "-q", server, "main")
        return git(path, "rev-parse", "HEAD")

    def step(tag, *args, status=0):
        session = [] if args[0] == "pool" else auth
        p = invoke(root, cli, "--pool", pool, *args, *session, "--json")
        require(p.returncode == status, f"{tag} exited {p.returncode}, expected {status}")
        require(not (p.stdout if status else p.stderr), "Unexpected output stream")
        require("SECRET" not in p.stdout + p.stderr, "Remote credential leaked")
        data = json.loads(p.stdout or p.stderr)
        steps[tag] = dict(exit=status, stdout="" if status else data, stderr=data if status else "")
        return data

    opts = ["--sync", "both"] if mode == "both" else []
    step("default", "pool", "create", server, "1", *opts)
    tip = advance("Before booking")
    booking = step("claim", "book", "Task")
    require(booking["pulled_at"] == booking["updated_at"] and booking["pulled_at"], "Missing sync time")
    require(git(room, "rev-parse", "HEAD") == tip, "Booking missed the fetched tip")
    git(room, "switch", "-qc", "feature")
    git(room, *author, "commit", "-qm", "Topic work", "--allow-empty")
    work = git(room, "rev-parse", "feature")
    server.rename(offline)
    require(step("repeat", "book", "Task") == booking, "Lost reply changed the reservation")
    step("resume", "resume")
    if mode == "both":
        step("offline_return", "leave", status=4)
        require(git(room, "branch", "--show-current") == "main", "Return did not switch before fetch")
        offline.rename(server)
        tip = advance("Before retry")
        result = step("finish", "retry")
    else:
        result = step("offline_return", "leave")
        offline.rename(server)
    require(result["head"] == tip, "Wrong release head")
    require(git(room, "rev-parse", "feature") == work, "Topic commit lost")

    git(room, "branch", "--unset-upstream", "main")
    step("missing_upstream", "book", "Task", status=3)
    git(room, "branch", "-u", "origin/main", "main")
    git(room, "remote", "set-url", "origin", "https://user:SECRET@example.invalid/project")
    step("wrong_remote", "book", "Task", status=3)
    git(room, "remote", "set-url", "origin", server)
    server.rename(offline)
    blocked = step("offline_booking", "book", "Task", status=4)["error"]["details"]
    require(blocked["reason"] == "fetch_failed", "Unexpected offline failure")
    offline.rename(server)
    tip = advance("Retry offline booking")
    saved = step("recovered", "retry")
    require(saved["reservation_id"] == blocked["reservation"]["reservation_id"], "Retry changed identity")
    require(git(room, "rev-parse", "HEAD") == tip, "Retry missed the latest commit")
    git(room, "switch", "-q", "feature")
    git(room, "branch", "--unset-upstream", "main")
    step("return_upstream", "leave", status=4)
    require(git(room, "branch", "--show-current") == "feature", "Switched before checking upstream")
    git(room, "branch", "-u", "origin/main", "main")
    git(room, "remote", "set-url", "origin", "https://user:SECRET@example.invalid/project")
    step("return_remote", "retry", status=4)
    require(git(room, "branch", "--show-current") == "feature", "Switched before checking remote")
    git(room, "remote", "set-url", "origin", server)
    new = advance("Ahead of the local base")
    git(room, "fetch", "-q", "origin", "main")
    released = step("return_retry", "retry")
    require(released["head"] == (new if mode == "both" else tip), "Wrong return policy")
    step("local_work", "book", "Task")
    git(room, *author, "commit", "-qm", "Unpublished", "--allow-empty")
    before = git(room, "rev-parse", "main")
    step("base_ahead", "leave", status=4)
    require(git(room, "rev-parse", "main") == before, "Unpublished work lost")
    with closing(sqlite3.connect(database)) as db:
        events = db.execute("SELECT kind,operation,error,head FROM events ORDER BY sequence").fetchall()
        require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "Corrupt registry")
    steps["events"] = dict(exit=0, stdout=events, stderr="")
    return normalize(steps, root, "inn" if cli == REFERENCE else "cinch")


class SyncTest(unittest.TestCase):
    def test_booking_and_return(self):
        for mode in ("on-book", "both"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(prefix="cinch sync ", dir="/tmp") as work:
                expected = sync_trace(REFERENCE, Path(work) / "reference", mode)
                actual = sync_trace(CINCH, Path(work) / "candidate", mode)
                compare(expected, actual)


class SyncSafety(PoolCase):
    def setUp(self):
        super().setUp()
        self.server = self.root / "server.git"
        self.run_client("pool", "set-sync", "both", session=None)

    def advance(self, message="New tip", branch="main"):
        source = self.root / "seed"
        self.git("-C", source, "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                 "commit", "-qm", message, "--allow-empty")
        self.git("-C", source, "push", "-q", self.server, "HEAD:refs/heads/" + branch)
        return self.git("-C", source, "rev-parse", "HEAD")

    def blocked(self, reason):
        data = self.run_client("book", "Task", code=4, error="claim_blocked")["error"]["details"]
        self.assertEqual(data["reason"], reason)
        self.assertTrue(data["reservation_active"])
        self.assertIsNone(data["reservation"]["pulled_at"])
        return data["reservation"]["reservation_id"]

    def test_fetch_deadline(self):
        # Default to the real elapsed time. The fast case checks the installed
        # deadline, triggers the alarm and observes termination of upload-pack.
        alarm = os.environ.get("TEST_FETCH_ALARM") == "1"
        witness = self.root / "fetch witness"
        if alarm:
            helper = Path(__file__).resolve().with_name("alarm_upload.py")
            upload = shlex.join([sys.executable, str(helper), str(self.room), str(witness)])
        else:
            slow = self.root / "slow"
            slow.write_text("#!/bin/sh\n: > " + shlex.quote(str(witness)) + "\nexec /usr/bin/sleep 180\n")
            slow.chmod(0o700)
            upload = shlex.quote(str(slow))
        self.git("config", "remote.origin.uploadpack", upload)
        before = time.monotonic()
        result = subprocess.run([CINCH, "--pool", self.pool, "book", "Task", "--session", "alice", "--json"],
                                cwd=self.root, env=environment(self.root), capture_output=True,
                                text=True, timeout=20 if alarm else 150)
        self.assertTrue(witness.exists())
        if not alarm:
            self.assertGreaterEqual(time.monotonic() - before, 119)
        self.assertEqual((result.returncode, result.stdout), (4, ""))
        error = json.loads(result.stderr)["error"]
        self.assertEqual((error["code"], error["details"]["reason"]), ("claim_blocked", "fetch_failed"))
        self.git("config", "--unset", "remote.origin.uploadpack")
        self.assertEqual(self.run_client("retry")["reservation_id"],
                         error["details"]["reservation"]["reservation_id"])

    def test_divergence_after_fetch_keeps_the_local_base(self):
        # The local base starts at its tracking tip. A newly published
        # sibling commit invalidates the apparent fast-forward.
        path = self.root / "seed"
        first = self.advance()
        self.run_client("book", "Original")
        self.git("-C", path, "switch", "-qc", "rewrite", "HEAD^")
        self.git("-C", path, "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                 "commit", "-qm", "Different history", "--allow-empty")
        self.git("-C", path, "push", "-q", self.server, "+HEAD:refs/heads/main")
        refusal = self.run_client("leave", code=4, error="release_blocked")["error"]["details"]
        self.assertEqual(refusal["reason"], "base_ahead")
        self.assertEqual(self.git("rev-parse", "HEAD"), first)
        self.assertNotEqual(self.git("rev-parse", "origin/main"), first)
        self.run_client("book", "Other", session="bob", code=3, error="no_checkout")
        self.assertEqual(self.sql("SELECT state,operation FROM leases"), [("blocked", "release")])

    def test_git_state_and_lock_files(self):
        for name in ("config.lock", "custom.lock", "BISECT_START", "MERGE_HEAD"):
            with self.subTest(name=name):
                lock = self.room / ".git" / name
                lock.write_bytes(b"untouched")
                self.run_client("book", "Task", code=3, error="no_checkout")
                self.assertEqual(lock.read_bytes(), b"untouched")
                lock.unlink()
        self.assertEqual(self.events(), [])
        self.run_client("book", "Task")
        lock = self.room / ".git/index.lock"
        lock.touch()
        error = self.run_client("leave", code=4, error="release_blocked")["error"]
        self.assertEqual(error["details"]["reason"], "git_in_progress")
        lock.unlink()
        self.assertEqual(self.run_client("retry")["status"], "free")

    def test_only_the_requested_branch_is_fetched(self):
        old = self.git("rev-parse", "HEAD")
        new = self.advance()
        self.git("-C", self.server, "tag", "added-after-clone", "main")
        self.git("-C", self.server, "branch", "topic", "main")
        self.git("config", "--add", "remote.origin.fetch", "+refs/heads/main:refs/heads/local")
        self.git("config", "fetch.prune", "true")
        self.git("config", "remote.origin.tagOpt", "--tags")
        self.git("config", "branch.main.mergeOptions", "--squash")
        self.git("update-ref", "refs/remotes/origin/absent", old)
        fetch_head = self.room / ".git/FETCH_HEAD"
        fetch_head.write_bytes(b"previous fetch\n")
        self.run_client("book", "Task")
        self.assertEqual(self.git("rev-parse", "HEAD"), new)
        self.assertEqual(self.git("rev-parse", "origin/absent"), old)
        self.assertEqual(self.git("for-each-ref", "refs/tags", "refs/heads/local",
                                  "refs/remotes/origin/topic"), "")
        self.assertEqual(fetch_head.read_bytes(), b"previous fetch\n")

    def test_missing_remote_branch_cannot_use_a_cached_tip_or_another_room(self):
        self.run_client("pool", "expand", "to", "2", session=None)
        old = self.git("rev-parse", "HEAD")
        new = self.advance()
        self.git("fetch", "-q", "origin")
        self.git("-C", self.server, "update-ref", "-d", "refs/heads/main")
        identity = self.blocked("fetch_failed")
        self.assertEqual(self.git("rev-parse", "HEAD"), old)
        self.assertEqual(self.sql("SELECT checkout FROM leases"), [("repo-0",)])
        self.git("-C", self.server, "update-ref", "refs/heads/main", new)
        self.assertEqual(self.run_client("retry")["reservation_id"], identity)
        self.assertEqual(self.git("rev-parse", "HEAD"), new)

    def test_merge_collision_preserves_ignored_file(self):
        path = self.room / "notes"
        path.write_text("private\n")
        (self.room / ".git/info/exclude").write_text("notes\n")
        (self.root / "seed/notes").write_text("published\n")
        self.git("-C", self.root / "seed", "add", "notes")
        old = self.git("rev-parse", "HEAD")
        new = self.advance()
        identity = self.blocked("fast_forward_failed")
        self.assertEqual(self.git("rev-parse", "HEAD"), old)
        self.assertEqual(path.read_text(), "private\n")
        path.rename(self.root / "saved")
        self.assertEqual(self.run_client("retry")["reservation_id"], identity)
        self.assertEqual(self.git("rev-parse", "HEAD"), new)
        self.assertEqual(path.read_text(), "published\n")

    def test_recheck_tracking_after_merge(self):
        inspected = self.advance()
        later = self.advance("Another tip", "later")
        self.git("fetch", "-q", "origin", "later")
        hook = self.room / ".git/hooks/post-merge"
        hook.write_text(f"#!/bin/sh\ngit update-ref refs/remotes/origin/main {later}\n")
        hook.chmod(0o700)
        self.blocked("sync_incomplete")
        self.assertEqual(self.git("rev-parse", "HEAD"), inspected)
        self.assertEqual(self.git("rev-parse", "origin/main"), later)
        hook.unlink()
        self.assertEqual(self.run_client("retry")["state"], "claimed")

    def test_ambiguous_remote_or_symbolic_tracking_ref(self):
        self.git("config", "--add", "remote.origin.url", self.server)
        self.run_client("book", "Task", code=3, error="no_checkout")
        self.git("config", "--replace-all", "remote.origin.url", self.server)
        self.git("symbolic-ref", "refs/remotes/origin/main", "refs/heads/main")
        old = self.git("rev-parse", "main")
        self.advance()
        self.run_client("book", "Task", code=3, error="no_checkout")
        self.assertEqual(self.git("rev-parse", "main"), old)
        self.assertEqual(self.events(), [])

    def test_register_and_expand_nested_base(self):
        self.git("-C", self.server, "branch", "release/next", "main")
        path = self.root / "external"
        self.git("clone", "--no-local", "--origin", "mirror", "-b", "release/next", self.server, path)
        args = ["pool", "register", path, "--repo", "app", "--base-branch", "release/next", "--remote", "mirror"]
        self.git("-C", path, "branch", "--unset-upstream")
        self.run_client(*args, session=None, code=4, error="upstream_invalid")
        self.assertFalse((path / ".git/repo-pool-bend.db").exists())
        self.git("-C", path, "branch", "-u", "mirror/release/next")
        self.run_client(*args, session=None)
        report = self.run_client("pool", "expand", "to", "2", "--repo", "app", session=None)
        self.assertEqual((report["sync_mode"], report["healthy"]), ("on-book", True))
        tip = self.advance(branch="release/next")
        self.assertEqual(self.run_client("book", "Task", "--repo", "app")["path"], str(path))
        self.assertEqual(self.git("-C", path, "rev-parse", "HEAD"), tip)
        self.assertEqual(self.run_client("leave")["branch"], "release/next")

    def test_remote_identity_excludes_only_uri_credentials(self):
        for name, url, expected in [
            ("web", "https://user:SECRET@example.invalid/team/a@b?key=value#part",
             "https://example.invalid/team/a@b?key=value#part"),
            ("ssh", "git@example.invalid:project/repo.git", "git@example.invalid:project/repo.git"),
            ("file", (self.root / "offline.git").as_uri(), (self.root / "offline.git").as_uri()),
        ]:
            with self.subTest(name=name):
                room = self.root / name
                self.git("clone", "--no-local", self.server, room)
                self.git("-C", room, "remote", "set-url", "origin", url)
                result = self.run_client("pool", "register", room, "--repo", name, session=None)
                digest = hashlib.sha256(expected.encode()).hexdigest()
                self.assertEqual(self.sql("SELECT remote_identity FROM repositories WHERE name=?", (name,)),
                                 [(digest,)])
                self.assertNotIn("SECRET", json.dumps(result))
                self.assertNotIn(url.encode(), self.registry.read_bytes())
                self.git("-C", room, "remote", "set-url", "origin", expected + "extra")
                self.run_client("book", "Task", "--repo", name, session=name, code=3, error="no_checkout")
                self.git("-C", room, "remote", "set-url", "origin", url.replace("SECRET", "REPLACED"))
                err = self.run_client("book", "Task", "--repo", name, session=name, code=4, error="claim_blocked")
                self.assertEqual(err["error"]["details"]["reason"], "fetch_failed")
                self.assertNotIn("REPLACED", json.dumps(err))
                self.assertNotIn("example.invalid", json.dumps(err))

    def test_lookup_rechecks_saved_identity_even_without_fetch(self):
        self.run_client("pool", "set-sync", "none", session=None)
        self.assertIsNone(self.run_client("book", "Task")["pulled_at"])
        self.git("remote", "set-url", "origin", "https://user:SECRET@example.invalid/server")
        error = self.run_client("room", code=4, error="remote_changed")
        self.assertNotIn("SECRET", json.dumps(error))
        self.git("remote", "set-url", "origin", "../../server.git")
        self.assertEqual(self.run_client("room")["path"], str(self.room))


if __name__ == "__main__":
    unittest.main()
