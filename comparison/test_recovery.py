"""Exercise the Linux CLI across actual Git, SQLite and process boundaries."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import tempfile
from threading import Barrier
import time
import unittest

from compare import CINCH, environment, invoke
from pool_case import PoolCase


CLAIM = ["claim_started", "claimed"]
RETURN = ["release_started", "released"]


class RecoveryTest(PoolCase):
    def assert_registry(self, state, events, reservation=None, owner="alice"):
        self.assertEqual(self.sql("PRAGMA integrity_check"), [("ok",)])
        self.assertEqual(self.sql("PRAGMA foreign_key_check"), [])
        self.assertEqual(self.events(), events)
        self.assertEqual(self.sql("SELECT sequence FROM events ORDER BY sequence"),
                         [(n,) for n in range(1, len(events) + 1)])
        operations = {"claim_started": "claim", "claim_resumed": "claim",
                      "release_started": "release", "released": "release", "blocked": "release"}
        self.assertEqual(self.sql("SELECT operation FROM events ORDER BY sequence"),
                         [(operations.get(event, ""),) for event in events])
        if events:
            [(saved, worker)] = self.sql("SELECT DISTINCT reservation_id,owner FROM events")
            self.assertEqual(worker, owner)
            if reservation is None:
                reservation = saved
            self.assertEqual(saved, reservation)
        if state == "free":
            self.assertFalse(self.sql("SELECT 1 FROM leases"))
            self.assertFalse(self.sql("SELECT 1 FROM sessions"))
        else:
            operation = {"claiming": "claim", "claimed": "", "releasing": "release"}[state]
            self.assertEqual(self.sql("SELECT checkout,owner,reservation_id,state,operation FROM leases"),
                             [("repo-0", owner, reservation, state, operation)])
            # Compare credentials inside SQLite to keep values out of failure logs.
            self.assertEqual(self.sql(
                "SELECT s.session FROM sessions s JOIN leases l USING(reservation_id) "
                "JOIN settings p ON s.pool_id=p.id AND s.root=p.root "
                "WHERE s.owner=l.owner AND s.token=l.token AND s.checkout=l.checkout "
                "AND s.repository='server' AND length(l.token)>0"), [(owner,)])
        return reservation

    def test_git_subcommand_demo(self):
        env = environment(self.root)
        env["PATH"] = str(CINCH.parent) + os.pathsep + env["PATH"]

        def run(*args, path=False):
            result = subprocess.run(
                ["git", "cinch", "--pool", self.pool, *args, "--session", "alice",
                 "--path" if path else "--json"], env=env, cwd=self.root, timeout=15,
                text=True, capture_output=True)
            self.assertEqual((result.returncode, result.stderr), (0, ""))
            return result.stdout if path else json.loads(result.stdout)

        first = run("book", "Fix login")
        self.assertEqual(first["state"], "claimed")
        self.assertEqual(run("book", "Fix login"), first)
        before = self.sql("SELECT updated_at FROM leases")
        self.assertEqual(run("room", path=True), str(self.room) + "\n")
        self.assertEqual(self.sql("SELECT updated_at FROM leases"), before)
        resumed = run("resume")
        self.assertEqual(resumed["reservation_id"], first["reservation_id"])
        self.assertGreater(resumed["updated_at"], first["updated_at"])
        self.assertEqual(run("leave")["status"], "free")
        self.assert_registry("free", CLAIM + ["heartbeat"] + RETURN, first["reservation_id"])

    def test_last_room_race(self):
        barrier = Barrier(2)

        def compete(who):
            barrier.wait(timeout=10)
            return invoke(self.root, CINCH, "--pool", self.pool, "book", "Fix login",
                          "--session", who, "--json")

        with ThreadPoolExecutor(2) as workers:
            calls = {who: workers.submit(compete, who) for who in ("alice", "bob")}
            results = {who: call.result() for who, call in calls.items()}
        winner, loser = sorted(results, key=lambda who: results[who].returncode)
        won, lost = results[winner], results[loser]
        self.assertEqual((won.returncode, lost.returncode), (0, 3))
        self.assertEqual((won.stderr, lost.stdout), ("", ""))
        self.assertEqual(json.loads(lost.stderr)["error"]["code"], "no_checkout")
        booking = json.loads(won.stdout)
        self.assertEqual((booking["state"], booking["owner"], booking["path"]),
                         ("claimed", winner, str(self.room)))
        self.run_client("leave", session=loser, code=3, error="no_session")
        self.run_client("book", "Other", session=winner, code=3, error="session_conflict")
        self.assertEqual(self.run_client("book", "Fix login", session=winner), booking)
        self.assert_registry("claimed", CLAIM, booking["reservation_id"], winner)
        self.assertEqual(self.run_client("leave", session=winner)["status"], "free")
        self.assert_registry("free", CLAIM + RETURN, booking["reservation_id"], winner)

    def kill_at_commit(self, args, index, *, before):
        # LD_PRELOAD splits paths at spaces and colons. The pool fixture uses
        # spaces and Unicode, so copy the test library to a private short path.
        with tempfile.TemporaryDirectory(dir="/tmp") as directory:
            hook = Path(directory) / "pause.so"
            shutil.copyfile(CINCH.with_name("pause.so"), hook)
            env = environment(self.root) | {
                "LD_PRELOAD": str(hook), "CINCH_TEST_REGISTRY": str(self.registry),
                "CINCH_TEST_COMMIT": str(index),
            }
            if before:
                env["CINCH_TEST_BEFORE"] = "1"
            words = [CINCH, "--pool", self.pool, *args, "--session", "alice", "--json"]
            with subprocess.Popen(words, cwd=self.root, env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE) as client:
                try:
                    deadline = time.monotonic() + 15
                    while time.monotonic() < deadline:
                        status = os.waitid(os.P_PID, client.pid,
                                           os.WSTOPPED | os.WEXITED | os.WNOHANG | os.WNOWAIT)
                        if status is not None:
                            self.assertEqual((status.si_code, status.si_status),
                                             (os.CLD_STOPPED, signal.SIGSTOP))
                            break
                        time.sleep(0.005)
                    else:
                        self.fail("Client did not reach the requested registry commit")
                finally:
                    client.kill()
                    out, err = client.communicate(timeout=10)
                self.assertEqual(client.returncode, -signal.SIGKILL)
                self.assertFalse(out or err, "A response escaped before the interruption")

    def book_interrupted(self, index, before):
        self.kill_at_commit(["book", "Fix login"], index, before=before)
        committed = index - int(before)
        state = ["free", "claiming", "claimed"][committed]
        reservation = self.assert_registry(state, CLAIM[:committed])
        events = CLAIM
        if committed == 2:
            self.run_client("leave", session="bob", code=3, error="no_session")
            self.run_client("book", "Other", code=3, error="session_conflict")
        if committed == 1:
            self.run_client("retry", session="bob", code=3, error="no_session")
            self.run_client("book", "Fix login", code=4, error="session_pending")
            self.assert_registry(state, ["claim_started"], reservation)
            self.assertEqual(self.run_client("retry")["reservation_id"], reservation)
            events = ["claim_started", "claim_resumed", "claimed"]
        # This is both the first request after a full rollback and the
        # exact replay after the final commit but before the original reply.
        booking = self.run_client("book", "Fix login")
        self.assertEqual((booking["state"], booking["path"]), ("claimed", str(self.room)))
        if committed:
            self.assertEqual(booking["reservation_id"], reservation)
        self.assert_registry("claimed", events, booking["reservation_id"])
        self.assertEqual(self.run_client("leave")["status"], "free")
        self.assert_registry("free", events + RETURN, booking["reservation_id"])

    def local_work(self):
        self.git("switch", "-c", "topic")
        (self.room / "feature").write_text("unpublished\n")
        self.git("add", "feature")
        self.git("-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                 "commit", "-qm", "Unpublished feature")
        (self.room / ".git/info/exclude").write_text("/notes\n")
        (self.room / "notes").write_bytes(b"ignored local data")
        return self.git("rev-parse", "HEAD")

    def check_local_work(self, tip):
        self.assertEqual(self.git("rev-parse", "refs/heads/topic"), tip)
        self.assertEqual(self.git("show", "topic:feature"), "unpublished")
        self.assertEqual((self.room / "notes").read_bytes(), b"ignored local data")
        self.assertEqual(self.git("branch", "--show-current"), "main")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def leave_interrupted(self, index, before):
        reservation = self.run_client("book", "Fix login")["reservation_id"]
        tip = self.local_work()
        self.kill_at_commit(["leave"], index, before=before)
        committed = index - int(before)
        state = ["claimed", "releasing", "free"][committed]
        self.assert_registry(state, CLAIM + RETURN[:committed], reservation)
        self.assertEqual(self.git("branch", "--show-current"), "topic" if index == 1 else "main")
        events = CLAIM
        if committed == 0:
            self.assertEqual(self.run_client("leave")["status"], "free")
        elif committed == 1:
            self.run_client("retry", session="bob", code=3, error="no_session")
            self.assert_registry(state, CLAIM + ["release_started"], reservation)
            self.assertEqual(self.run_client("retry")["status"], "free")
            events = CLAIM + ["release_started"]
        else:
            self.run_client("retry", code=3, error="no_session")
        self.assert_registry("free", events + RETURN, reservation)
        self.check_local_work(tip)

    def test_book_before_pending(self):
        self.book_interrupted(1, True)

    def test_book_after_pending(self):
        self.book_interrupted(1, False)

    def test_book_before_result(self):
        self.book_interrupted(2, True)

    def test_book_after_result(self):
        self.book_interrupted(2, False)

    def test_leave_before_pending(self):
        self.leave_interrupted(1, True)

    def test_leave_after_pending(self):
        self.leave_interrupted(1, False)

    def test_leave_before_result(self):
        self.leave_interrupted(2, True)

    def test_leave_after_result(self):
        self.leave_interrupted(2, False)

    def test_interrupted_dirty_return_preserves_work(self):
        reservation = self.run_client("book", "Fix login")["reservation_id"]
        tip = self.local_work()
        tracked = self.room / "feature"
        untracked = self.room / "draft"
        tracked.write_text("staged\n")
        self.git("add", "feature")
        tracked.write_text("unstaged\n")
        untracked.write_bytes(b"unsaved\x00data")
        self.kill_at_commit(["leave"], 2, before=True)
        started = CLAIM + ["release_started"]
        self.assert_registry("releasing", started, reservation)
        blocked = self.run_client("retry", code=4, error="release_blocked")
        self.assertEqual(blocked["error"]["details"]["reason"], "dirty_checkout")
        self.assertEqual(self.git("rev-parse", "HEAD"), tip)
        self.assertEqual(self.git("show", ":feature"), "staged")
        self.assertEqual(tracked.read_text(), "unstaged\n")
        self.assertEqual(untracked.read_bytes(), b"unsaved\x00data")
        self.assertEqual(self.sql("SELECT state,operation,error FROM leases"),
                         [("blocked", "release", "dirty_checkout")])
        self.assertEqual(self.sql("SELECT reservation_id FROM sessions"), [(reservation,)])
        self.git("add", "feature", "draft")
        self.git("-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                 "commit", "-qm", "Save changes before retry")
        saved = self.git("rev-parse", "HEAD")
        self.assertEqual(self.run_client("retry")["status"], "free")
        self.assert_registry("free", started + ["release_started", "blocked"] + RETURN, reservation)
        self.assertEqual(self.git("rev-parse", "topic"), saved)
        self.assertEqual(self.git("rev-parse", "topic^"), tip)
        self.assertEqual(self.git("show", "topic:feature"), "unstaged")

    def test_return_never_overwrites_ignored_work(self):
        reservation = self.run_client("book", "Fix login")["reservation_id"]
        commit = ["-c", "user.name=Demo", "-c", "user.email=demo@example.invalid", "commit", "-qm"]
        target = self.room / "collision"
        target.write_bytes(b"base")
        self.git("add", "collision")
        self.git(*commit, "Local base work")
        base = self.git("rev-parse", "HEAD")
        self.git("switch", "-c", "topic")
        self.git("rm", "collision")
        self.git(*commit, "Remove file from topic")
        tip = self.git("rev-parse", "HEAD")
        (self.room / ".git/info/exclude").write_text("/collision\n")
        target.write_bytes(b"ignored local work")
        self.assertEqual(self.git("status", "--porcelain"), "")
        blocked = self.run_client("leave", code=4, error="release_blocked")
        self.assertEqual(blocked["error"]["details"]["reason"], "switch_failed")
        self.assertEqual(target.read_bytes(), b"ignored local work")
        self.assertEqual(self.git("branch", "--show-current"), "topic")
        target.rename(self.root / "saved")
        self.assertEqual(self.run_client("retry")["head"], base)
        self.assertEqual(self.git("rev-parse", "topic"), tip)
        self.assertEqual(target.read_bytes(), b"base")
        self.assert_registry("free", CLAIM + ["release_started", "blocked"] + RETURN, reservation)

    def test_git_outlives_client(self):
        reservation = self.run_client("book", "Fix login")["reservation_id"]
        tip = self.local_work()
        git_dir = self.room / ".git"
        hook = git_dir / "hooks/post-checkout"
        hook.write_text("""#!/usr/bin/python3
from pathlib import Path
import time
Path(".git/entered").touch()
deadline = time.monotonic() + 30
while not Path(".git/continue").exists():
    if time.monotonic() > deadline:
        raise SystemExit(1)
    time.sleep(0.01)
""")
        hook.chmod(0o700)
        words = [CINCH, "--pool", self.pool, "leave", "--session", "alice", "--json"]
        with subprocess.Popen(words, cwd=self.root, env=environment(self.root),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as client:
            try:
                deadline = time.monotonic() + 10
                while not (git_dir / "entered").exists():
                    self.assertIsNone(client.poll(), "Client exited before the hook ran")
                    self.assertLess(time.monotonic(), deadline, "Git never entered the hook")
                    time.sleep(0.005)
                client.kill()
                self.assertEqual(client.wait(timeout=5), -signal.SIGKILL)
                # The dead client has released SQLite. Only the live Git
                # child should prevent another process from starting work.
                with closing(sqlite3.connect(self.marker, timeout=0)) as gate:
                    gate.execute("BEGIN IMMEDIATE")
                with self.marker.open("rb") as marker:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.run_client("retry", code=3, error="busy")
                self.assert_registry("releasing", CLAIM + ["release_started"], reservation)
            finally:
                (git_dir / "continue").touch()
                if client.poll() is None:
                    client.kill()
                client.communicate(timeout=10)
                self.wait_for_git_exit()
        self.assertEqual(self.run_client("retry")["status"], "free")
        self.assert_registry("free", CLAIM + ["release_started"] + RETURN, reservation)
        self.check_local_work(tip)

    def wait_for_git_exit(self):
        deadline = time.monotonic() + 10
        with self.marker.open("rb") as marker:
            while True:
                try:
                    fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return
                except BlockingIOError:
                    self.assertLess(time.monotonic(), deadline, "Git retained the marker lock")
                    time.sleep(0.01)


if __name__ == "__main__":
    unittest.main()
