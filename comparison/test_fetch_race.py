"""Hold real Git fetches at a barrier and observe the concurrent CLI."""

from contextlib import closing, contextmanager
import fcntl
import json
import shlex
import signal
import sqlite3
import subprocess
import time
import unittest

from compare import CINCH, REFERENCE, environment
from pool_case import PoolCase


class FetchCases:
    def setUp(self):
        super().setUp()
        self.run_client("pool", "set-sync", "both", session=None)
        self.server = self.root / "server.git"

    def advance(self):
        seed = self.root / "seed"
        self.git("-C", seed, "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                 "commit", "-qm", "Published while waiting", "--allow-empty")
        self.git("-C", seed, "push", "-q", self.server, "main")
        return self.git("-C", seed, "rev-parse", "HEAD")

    @contextmanager
    def fetching(self, *args):
        # Block the upload service of repo-0 only. The registry writer
        # and all other rooms must remain available until we let it run.
        guard = self.root / "upload"
        entered = self.root / "entered"
        proceed = self.root / "continue"
        guard.write_text("""#!/usr/bin/python3
import os
from pathlib import Path
import sys
import time

root = Path(__file__).parent
deadline = time.monotonic() + 45
(root / "entered").touch()
while not (root / "continue").exists():
    if time.monotonic() > deadline:
        raise SystemExit(1)
    time.sleep(0.01)
os.execv("/usr/bin/git", ["git", "upload-pack", *sys.argv[1:]])
""")
        guard.chmod(0o700)
        self.git("config", "remote.origin.uploadpack", shlex.quote(str(guard)))
        words = [self.client, "--pool", self.pool, *args, "--session", "alice", "--json"]
        with subprocess.Popen(words, cwd=self.root, env=environment(self.root),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as client:
            try:
                deadline = time.monotonic() + 15
                while not entered.exists():
                    self.assertIsNone(client.poll(), "Client exited before entering fetch")
                    self.assertLess(time.monotonic(), deadline, "Git never entered upload-pack")
                    time.sleep(0.01)
                yield client
            finally:
                proceed.touch()
                client.communicate(timeout=15)
                deadline = time.monotonic() + 10
                with self.marker.open("rb") as marker:
                    while True:
                        try:
                            fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            break
                        except BlockingIOError:
                            self.assertLess(time.monotonic(), deadline, "Surviving Git retained the lock")
                            time.sleep(0.01)
                self.git("config", "--unset", "remote.origin.uploadpack")

    def complete(self, client, code=0):
        self.assertIsNone(client.poll())
        (self.root / "continue").touch()
        out, err = client.communicate(timeout=15)
        self.assertEqual(client.returncode, code)
        self.assertFalse(out if code else err)
        return json.loads(err if code else out)

    def verify_free(self):
        self.assertEqual(self.sql("SELECT 1 FROM leases"), [])
        self.assertEqual(self.sql("SELECT 1 FROM sessions"), [])
        self.assertEqual(self.sql("PRAGMA integrity_check"), [("ok",)])
        self.assertEqual(self.sql("PRAGMA foreign_key_check"), [])

    def blocked_policy(self):
        for options in [("--dry-run",), ()]:
            self.run_client("pool", "set-sync", "none", *options, session=None, code=3, error="repo_busy")
        self.assertEqual(self.sql("SELECT sync_mode FROM repositories"), [("both",)])

    def other_room(self, client, state):
        with closing(sqlite3.connect(self.registry, timeout=0)) as writer:
            writer.execute("BEGIN IMMEDIATE")
        with closing(sqlite3.connect(self.marker, timeout=0)) as marker:
            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                marker.execute("BEGIN IMMEDIATE")
        self.blocked_policy()
        booking = self.run_client("book", "Other", session="bob")
        self.assertEqual(booking["checkout"], "repo-1")
        self.assertEqual(self.sql("SELECT checkout,owner,state FROM leases ORDER BY checkout"),
                         [("repo-0", "alice", state), ("repo-1", "bob", "claimed")])
        self.assertEqual(self.run_client("leave", session="bob")["status"], "free")
        self.assertIsNone(client.poll())
        self.run_client("room", code=4, error="session_pending")

    def test_slow_claim_and_another_round_trip(self):
        self.run_client("pool", "expand", "to", "2", session=None)
        with self.fetching("book", "First") as client:
            self.other_room(client, "claiming")
            tip = self.advance()
            saved = self.complete(client)
        self.assertEqual(saved["checkout"], "repo-0")
        self.assertEqual(self.git("rev-parse", "main"), tip)
        self.assertEqual(self.events(), ["claim_started", "claim_started", "claimed",
                                         "release_started", "released", "claimed"])
        self.assertEqual(self.run_client("book", "First"), saved)
        self.run_client("leave")
        self.verify_free()

    def test_slow_return_and_another_round_trip(self):
        self.run_client("pool", "expand", "to", "2", session=None)
        self.run_client("book", "First")
        self.git("switch", "-qc", "feature")
        with self.fetching("leave") as client:
            self.assertEqual(self.git("branch", "--show-current"), "main")
            self.other_room(client, "releasing")
            tip = self.advance()
            result = self.complete(client)
        self.assertEqual(result["head"], tip)
        self.assertEqual(self.events(), ["claim_started", "claimed", "release_started", "claim_started",
                                         "claimed", "release_started", "released", "released"])
        self.verify_free()
        self.assertTrue(self.run_client("pool", "set-sync", "none", session=None)["changed"])

    def test_old_heartbeat_never_transfers_ownership(self):
        saved = self.run_client("book", "First")
        # Bracket the one-hour cutoff without sleeping or depending on the
        # exact instant at which a child process reads the clock.
        now = time.time_ns() // 1_000_000
        self.sql("UPDATE leases SET claimed_at=1,updated_at=?,pulled_at=2", (now - 59 * 60_000,))
        self.assertEqual(self.run_client("room")["checkout"], "repo-0")
        self.sql("UPDATE leases SET updated_at=?", (now - 61 * 60_000,))
        before = self.sql("SELECT * FROM leases")
        self.run_client("book", "Take over", session="bob", code=3, error="no_checkout")
        for verb in ["resume", "leave", "retry"]:
            self.run_client(verb, session="bob", code=3, error="no_session")
        for fmt in ["--path", "--json"]:
            stale = self.run_client("room", fmt, code=3, error="session_stale")
            name = "inn" if self.client == REFERENCE else "cinch"
            self.assertEqual(stale["error"]["message"],
                             f"Stale heartbeat. Verify ownership and run git {name} resume.")
        self.assertTrue(self.sql("SELECT * FROM leases") == before, "Lookup or contention changed the lease")
        self.assertEqual(self.events(), ["claim_started", "claimed"])
        self.blocked_policy()
        self.assertEqual(self.run_client("resume")["reservation_id"], saved["reservation_id"])
        self.assertEqual(self.sql("SELECT claimed_at,updated_at>=?,pulled_at FROM leases", (now,)), [(1, 1, 2)])
        self.assertEqual(self.run_client("room")["checkout"], "repo-0")
        self.run_client("leave")
        self.verify_free()


class ReferenceFetchTest(FetchCases, PoolCase):
    client = REFERENCE


class CinchFetchTest(FetchCases, PoolCase):
    client = CINCH

    def test_dead_client_keeps_reservation_during_fetch(self):
        tip = self.advance()
        with self.fetching("book", "First") as client:
            client.kill()
            self.assertEqual(client.wait(timeout=5), -signal.SIGKILL)
            with closing(sqlite3.connect(self.marker, timeout=0)) as gate:
                gate.execute("BEGIN IMMEDIATE")
            with self.marker.open("rb") as marker:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.sql("UPDATE leases SET claimed_at=1,updated_at=2")
            [(identity,)] = self.sql("SELECT reservation_id FROM sessions")
            self.run_client("retry", code=3, error="busy")
            self.run_client("book", "Other", session="bob", code=3, error="no_checkout")
            self.blocked_policy()
            self.assertEqual(self.events(), ["claim_started"])
        self.assertEqual(self.run_client("retry")["reservation_id"], identity)
        self.assertEqual(self.git("rev-parse", "HEAD"), tip)
        self.assertEqual(self.events(), ["claim_started", "claim_resumed", "claimed"])
        self.run_client("leave")
        self.verify_free()

    def test_configuration_replaced_during_fetch_prevents_merge(self):
        # Simulate a non-cooperating writer bypassing pool set-sync.
        original = self.git("rev-parse", "HEAD")
        new = self.advance()
        with self.fetching("book", "First") as client:
            self.sql("UPDATE repositories SET sync_mode='none'")
            error = self.complete(client, code=4)["error"]
        self.assertEqual(error["code"], "unavailable")
        self.assertEqual(self.git("rev-parse", "origin/main"), new)
        self.assertEqual(self.git("rev-parse", "HEAD"), original)
        self.assertEqual(self.sql("SELECT state,operation FROM leases"), [("claiming", "claim")])
        self.assertEqual(self.events(), ["claim_started"])
        self.sql("UPDATE repositories SET sync_mode='both'")
        self.assertEqual(self.run_client("retry")["state"], "claimed")
        self.assertEqual(self.git("rev-parse", "HEAD"), new)
        self.run_client("leave")
        self.verify_free()


if __name__ == "__main__":
    unittest.main()
