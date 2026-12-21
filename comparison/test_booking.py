"""Stage 3B checks against independent disposable Git clones and SQLite files."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import fcntl
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from threading import Barrier
import unittest

from compare import CINCH, environment, invoke, seed


class BookingTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="cinch #? ✓ ", dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        seed(self.root)
        self.pool = self.root / "pool"
        self.meta = self.pool / ".repo-pool-bend"
        self.registry = self.meta / "pool.db"
        self.room = self.pool / "repo-0"
        self.marker = self.room / ".git/repo-pool-bend.db"
        self.run_client("pool", "create", str(self.root / "server.git"), "1", "--sync", "none",
                        session=None)

    def run_client(self, *args, session="alice", env=None, code=0, error=None):
        words = [CINCH, "--pool", str(self.pool), *args]
        if session is not None:
            words += ["--session", session]
        result = subprocess.run(words, cwd=self.root, env=environment(self.root) | (env or {}),
                                capture_output=True, timeout=15, text=True)
        self.assertEqual(result.returncode, code, f"{args[0]} returned {result.returncode}")
        self.assertEqual(result.stdout if code else result.stderr, "")
        data = json.loads(result.stderr if code else result.stdout)
        if error:
            self.assertEqual(data["error"]["code"], error)
        return data

    def sql(self, sql, args=()):
        with closing(sqlite3.connect(self.registry)) as db, db:
            return db.execute(sql, args).fetchall()

    def events(self):
        return [row[0] for row in self.sql("SELECT kind FROM events ORDER BY sequence")]

    def git(self, *args):
        result = invoke(self.root, "git", "-C", str(self.room), *args)
        self.assertEqual(result.returncode, 0)
        return result.stdout.strip()

    def test_session_precedence_lookup_and_heartbeat(self):
        env = {"CODEX_THREAD_ID": "thread", "GIT_INN_SESSION": "fallback"}
        self.run_client("book", "work", session=None, code=2, error="usage")
        first = self.run_client("book", "work", "--repo", "server", env=env)
        self.assertEqual(first["owner"], "alice")
        self.run_client("room", session=None, env=env, code=3, error="no_session")
        self.assertEqual(self.run_client("room")["branch"], "main")
        self.assertEqual(self.run_client("book", "work"), first)
        self.assertEqual(self.events(), ["claim_started", "claimed"])
        self.assertGreater(self.run_client("resume")["updated_at"], first["updated_at"])
        self.run_client("retry", code=3, error="nothing_pending")
        self.run_client("leave")
        self.assertEqual(self.events(), ["claim_started", "claimed", "heartbeat",
                                        "release_started", "released"])
        second = self.run_client("book", "other", session=None, env=env)
        self.assertEqual(second["owner"], "thread")
        self.run_client("leave", env=env, session=None)
        third = self.run_client("book", "last", session=None, env={"GIT_INN_SESSION": "fallback"})
        self.assertEqual(third["owner"], "fallback")

    def test_two_calls_one_session(self):
        start = Barrier(2)

        def contend():
            start.wait(timeout=10)
            return self.run_client("book", "same task")

        with ThreadPoolExecutor(2) as workers:
            futures = [workers.submit(contend) for _ in range(2)]
            first, second = [f.result() for f in futures]
        self.assertEqual(first, second)
        self.assertEqual(self.events(), ["claim_started", "claimed"])
        self.assertEqual(self.sql("SELECT count(*) FROM sessions"), [(1,)])
        self.assertEqual(self.sql("SELECT count(*) FROM leases"), [(1,)])
        self.run_client("book", "different", code=3, error="session_conflict")

    def test_first_and_second_transaction_rollback(self):
        def abort_on(event):
            self.sql("CREATE TRIGGER stop BEFORE INSERT ON events WHEN NEW.kind='" + event +
                     "' BEGIN SELECT RAISE(ABORT,'test'); END")

        abort_on("claim_started")
        self.run_client("book", "task", code=1, error="storage_error")
        for table in ["leases", "sessions", "events"]:
            self.assertEqual(self.sql("SELECT count(*) FROM " + table), [(0,)])
        self.sql("DROP TRIGGER stop")
        abort_on("claimed")
        self.run_client("book", "task", code=1, error="storage_error")
        [(reservation,)] = self.sql("SELECT reservation_id FROM sessions")
        self.assertEqual(self.sql("SELECT state FROM leases"), [("claiming",)])
        self.assertEqual(self.events(), ["claim_started"])
        self.run_client("room", code=4, error="session_pending")
        self.sql("DROP TRIGGER stop")
        dirty = self.room / "dirty"
        dirty.write_text("unsaved")
        result = self.run_client("retry", code=4, error="not_ready")
        self.assertEqual(result["error"]["details"]["reason"], "dirty_checkout")
        self.assertEqual(self.events(), ["claim_started"])
        dirty.unlink()
        self.assertEqual(self.run_client("retry")["reservation_id"], reservation)
        self.assertEqual(self.events(), ["claim_started", "claim_resumed", "claimed"])
        abort_on("released")
        self.run_client("leave", code=1, error="storage_error")
        self.assertEqual(self.sql("SELECT state FROM leases"), [("releasing",)])
        self.assertEqual(self.sql("SELECT reservation_id FROM sessions"), [(reservation,)])
        self.sql("DROP TRIGGER stop")
        self.assertEqual(self.run_client("retry")["status"], "free")
        self.assertFalse(self.sql("SELECT 1 FROM sessions"))
        self.assertFalse(self.sql("SELECT 1 FROM leases"))
        self.assertEqual(self.sql("PRAGMA integrity_check"), [("ok",)])

    def test_do_not_retry_while_child_holds_lock(self):
        self.run_client("book", "task")
        dirty = self.room / "dirty"
        dirty.write_text("data")
        self.run_client("leave", code=4, error="release_blocked")
        dirty.unlink()
        before = self.events()
        with self.marker.open("rb") as marker:
            fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.run_client("retry", code=3, error="busy")
        self.assertEqual(self.events(), before)
        self.assertEqual(self.run_client("retry")["status"], "free")

    def test_late_git_result_cannot_release_another_booking(self):
        self.run_client("book", "task")
        self.git("switch", "-c", "task")
        hook = self.room / ".git/hooks/post-checkout"
        hook.write_text("""#!/usr/bin/python3
import fcntl
from pathlib import Path
import sqlite3

# Observe all three lock boundaries from inside the Git mutation.
marker = Path(".git/repo-pool-bend.db")
gate = sqlite3.connect(marker, timeout=0)
try:
    gate.execute("BEGIN IMMEDIATE")
except sqlite3.OperationalError as error:
    assert error.sqlite_errorcode == sqlite3.SQLITE_BUSY
else:
    raise AssertionError("marker writer not held")
gate.close()
with marker.open("rb") as file:
    try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        pass
    else:
        raise AssertionError("Git does not hold flock")
with sqlite3.connect("../.repo-pool-bend/pool.db", timeout=0) as db:
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("BEGIN IMMEDIATE")
    assert db.execute("SELECT state FROM leases").fetchall() == [("releasing",)]
    # Only the ID changes in the credentials. The caller still has a
    # matching live slot, so completion has to compare its original ID.
    db.execute("PRAGMA defer_foreign_keys=ON")
    db.execute("UPDATE leases SET reservation_id='new',task='next',claimed_at=10,updated_at=11")
    db.execute("UPDATE sessions SET reservation_id='new'")
""")
        hook.chmod(0o700)
        self.run_client("leave", code=3, error="session_changed")
        self.assertEqual(self.events(), ["claim_started", "claimed", "release_started"])
        self.assertEqual(self.sql("SELECT owner,reservation_id,state,updated_at FROM leases"),
                         [("alice", "new", "releasing", 11)])
        self.assertEqual(self.sql("SELECT session,reservation_id FROM sessions"), [("alice", "new")])
        self.assertEqual(self.sql("PRAGMA foreign_key_check"), [])

    def test_return_preserves_local_branch_and_commit(self):
        self.run_client("book", "task")
        self.git("switch", "-c", "task")
        self.git("-c", "user.name=Alice", "-c", "user.email=alice@example.invalid",
                 "commit", "-qm", "unpublished", "--allow-empty")
        tip = self.git("rev-parse", "HEAD")
        self.assertEqual(self.run_client("room")["branch"], "task")
        self.assertEqual(self.run_client("leave")["branch"], "main")
        self.assertEqual(self.git("rev-parse", "task"), tip)

    def test_invalid_binding_and_old_heartbeat(self):
        self.run_client("book", "task")
        self.sql("UPDATE leases SET updated_at=0")
        self.run_client("book", "task", session="bob", code=3, error="no_checkout")
        self.sql("UPDATE sessions SET token='invalid'")
        for args in [("book", "task"), ("room",), ("leave",), ("resume",), ("retry",)]:
            self.run_client(*args, code=3, error="session_changed")
        self.assertEqual(self.events(), ["claim_started", "claimed"])
        self.assertEqual(self.sql("SELECT owner,state FROM leases"), [("alice", "claimed")])

    def test_unsafe_registry_not_opened_for_writes(self):
        for version in [1, 6]:
            self.sql(f"PRAGMA user_version={version}")
            before = {p.name: p.read_bytes() for p in self.meta.iterdir()}
            self.run_client("book", "work", code=2, error="pool_not_found")
            self.assertEqual({p.name: p.read_bytes() for p in self.meta.iterdir()}, before)
        self.sql("PRAGMA user_version=5")
        self.meta.chmod(0o755)
        self.run_client("book", "work", code=2, error="pool_not_found")
        self.meta.chmod(0o700)
        (self.meta / "cinch-preview").unlink()
        self.run_client("book", "work", code=2, error="pool_not_found")
        self.assertFalse(self.events())

    def test_read_only_lookup_and_locked_marker(self):
        with closing(sqlite3.connect(self.marker)) as gate:
            gate.execute("BEGIN IMMEDIATE")
            self.run_client("book", "work", code=3, error="no_checkout")
        self.assertFalse(self.events())
        self.run_client("book", "work")
        with closing(sqlite3.connect(self.registry)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            self.assertEqual(self.run_client("room")["branch"], "main")
        self.assertEqual(self.events(), ["claim_started", "claimed"])

    def test_protect_private_text_in_git_observations(self):
        self.run_client("book", "work")
        [(token,)] = self.sql("SELECT token FROM sessions")
        self.git("switch", "-c", "branch-" + token)
        self.assertTrue(self.run_client("room")["branch"] == "[private]")
        self.assertTrue(self.run_client("resume")["branch"] == "[private]")
        (self.room / token).write_text("private")
        reply = self.run_client("leave", code=4, error="release_blocked")
        self.assertFalse(token in json.dumps(reply))

    def test_reject_ambiguous_options(self):
        duplicate = self.run_client("book", "work", "--session", "bob", code=2, error="usage")
        self.assertEqual(duplicate["error"]["message"], "Duplicate option.")
        mixed = self.run_client("room", "--path", "--json", code=2, error="usage")
        self.assertEqual(mixed["error"]["message"], "Choose either --path or --json.")
        self.assertFalse(self.events())

    def test_marker_change_and_symlink(self):
        self.run_client("book", "work")
        original = self.marker.with_suffix(".original")
        self.marker.rename(original)
        self.marker.symlink_to(original)
        self.run_client("leave", code=4, error="unavailable")
        self.marker.unlink()
        original.rename(self.marker)
        with closing(sqlite3.connect(self.marker)) as db, db:
            db.execute("UPDATE binding SET pool_id='foreign'")
        self.run_client("room", code=4, error="binding_invalid")
        self.run_client("book", "job", session="bob", code=3, error="no_checkout")
        self.run_client("resume", code=4, error="unavailable")
        self.assertEqual(self.events(), ["claim_started", "claimed"])


if __name__ == "__main__":
    unittest.main()
