"""Exercise client handoff only on independent disposable Linux pools."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import fcntl
import json
import os
import signal
import sqlite3
from threading import Barrier
import unittest

from compare import REFERENCE, CINCH, invoke
from pool_case import PoolCase
from test_fetch_race import FetchCases
from test_schema import legacy


class HandoffTest(PoolCase):
    def setUp(self):
        old = os.umask(0o077)
        self.addCleanup(os.umask, old)
        super().setUp()

    def health_check(self):
        with closing(sqlite3.connect(self.marker.as_uri() + "?mode=ro", uri=True)) as marker:
            self.assertEqual(marker.execute("SELECT pool_id,checkout FROM binding").fetchall(),
                             [(self.sql("SELECT id FROM settings")[0][0], "repo-0")])
            self.assertEqual(marker.execute("SELECT root FROM location").fetchall(), [(str(self.pool),)])
        self.assertEqual(self.sql("SELECT sequence FROM events ORDER BY sequence"),
                         [(i + 1,) for i in range(len(self.events()))])
        for db in [*self.meta.glob("*.db"), self.marker]:
            with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
                self.assertEqual(conn.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                self.assertFalse(conn.execute("PRAGMA foreign_key_check").fetchall())

    def switch(self, first, second):
        self.client = first
        claim = self.run_client("book", "handoff")
        self.health_check()
        [(token,)] = self.sql("SELECT token FROM sessions")

        def same_binding():
            rows = self.sql("SELECT s.reservation_id,s.token FROM sessions s "
                            "JOIN leases l ON l.reservation_id=s.reservation_id AND l.token=s.token")
            self.assertTrue(rows == [(claim["reservation_id"], token)], "Lost reservation or token")
            self.health_check()

        self.client = second
        self.assertEqual(self.run_client("room")["path"], claim["path"])
        self.assertEqual(self.run_client("resume")["reservation_id"], claim["reservation_id"])
        self.run_client("book", "competing", session="other", code=3, error="no_checkout")
        same_binding()
        dirty = self.room / "private"
        dirty.write_text("local edits")
        result = self.run_client("leave", code=4, error="release_blocked")
        self.assertFalse(token in json.dumps(result))
        same_binding()
        self.client = first
        self.run_client("retry", code=4, error="release_blocked")
        self.assertEqual(dirty.read_text(), "local edits")
        same_binding()
        dirty.unlink()
        self.client = second
        self.assertEqual(self.run_client("retry")["status"], "free")
        self.assertFalse(self.sql("SELECT 1 FROM leases UNION SELECT 1 FROM sessions"))
        self.health_check()
        self.assertEqual(self.events(), ["claim_started", "claimed", "heartbeat", "release_started",
                                         "blocked", "release_started", "blocked",
                                         "release_started", "released"])

    def test_from_cinch(self):
        self.switch(CINCH, REFERENCE)

    def test_from_inn(self):
        self.switch(REFERENCE, CINCH)

    def damaged_binding(self, first, second):
        self.client = first
        claim = self.run_client("book", "handoff")
        self.client = second
        [(pool_id,)] = self.sql("SELECT id FROM settings")
        [(token,)] = self.sql("SELECT token FROM sessions")

        def set_marker(value):
            with closing(sqlite3.connect(self.marker)) as db, db:
                db.execute("UPDATE binding SET pool_id=?", (value,))

        def expect_original():
            self.assertEqual(self.events(), ["claim_started", "claimed"])
            live = self.sql("SELECT reservation_id,token FROM leases")
            self.assertTrue(live == [(claim["reservation_id"], token)], "booking changed")
            self.assertEqual(self.sql("PRAGMA integrity_check"), [("ok",)])

        set_marker("0" * 32)
        self.run_client("room", code=4, error="binding_invalid")
        for verb in ["resume", "retry", "leave"]:
            self.run_client(verb, code=4, error="unavailable")
        expect_original()
        set_marker(pool_id)
        self.sql("UPDATE sessions SET token='invalid'")
        for verb in ["room", "resume", "retry", "leave"]:
            self.run_client(verb, code=3, error="session_changed")
        expect_original()
        self.sql("UPDATE sessions SET token=?", (token,))
        self.assertEqual(self.run_client("leave")["status"], "free")
        self.assertEqual(self.events(), ["claim_started", "claimed", "release_started", "released"])
        self.health_check()

    def test_verify_inn_booking(self):
        self.damaged_binding(REFERENCE, CINCH)

    def test_verify_cinch_booking(self):
        self.damaged_binding(CINCH, REFERENCE)

    def contend(self, same_session):
        start = Barrier(2)

        def book(cli, owner):
            start.wait(timeout=10)
            return invoke(self.root, cli, "--pool", self.pool, "book", "race", "--session", owner)

        clients = {CINCH: "alice", REFERENCE: "alice" if same_session else "bob"}
        with ThreadPoolExecutor(2) as workers:
            calls = {cli: workers.submit(book, cli, who) for cli, who in clients.items()}
            replies = {cli: call.result() for cli, call in calls.items()}
        first, second = sorted(clients, key=lambda cli: replies[cli].returncode)
        won, other = replies[first], replies[second]
        self.assertEqual(won.returncode, 0)
        self.assertFalse(won.stderr)
        lease = json.loads(won.stdout)
        self.assertEqual((lease["owner"], lease["path"]), (clients[first], str(self.room)))
        self.client = second
        if same_session:
            self.assertEqual(other.returncode, 0)
            self.assertFalse(other.stderr)
            self.assertTrue(json.loads(other.stdout) == lease)
        else:
            self.assertEqual(other.returncode, 3)
            self.assertFalse(other.stdout)
            self.assertEqual(json.loads(other.stderr)["error"]["code"], "no_checkout")
            self.run_client("leave", session=clients[second], code=3, error="no_session")
        self.assertEqual(self.events(), ["claim_started", "claimed"])
        self.assertEqual(self.sql("SELECT reservation_id FROM sessions"), [(lease["reservation_id"],)])
        self.assertTrue(self.run_client("book", "race", session=clients[first]) == lease)
        self.assertEqual(self.run_client("leave", session=clients[first])["status"], "free")
        self.assertEqual(self.events(), ["claim_started", "claimed", "release_started", "released"])
        self.health_check()

    def test_last_room(self):
        self.contend(False)

    def test_same_session(self):
        self.contend(True)

    def stop_fetch(self, first, second, returning):
        self.client = first
        self.run_client("pool", "set-sync", "both", session=None)
        events = []
        args = ["book", "handoff"]
        if returning:
            self.run_client("book", "handoff")
            self.git("switch", "-qc", "local")
            events = ["claim_started", "claimed"]
            args = ["leave"]
        events.append("release_started" if returning else "claim_started")
        with FetchCases.fetching(self, *args) as client:
            # Both clients lock the same marker for the duration of Git
            # while leaving the registry writer available. Only booking
            # takes the session writer in Git Inn 0.8.0.
            with closing(sqlite3.connect(self.registry, timeout=0)) as writer:
                writer.execute("BEGIN IMMEDIATE")
            gates = [self.marker]
            if not returning or first == CINCH:
                [session] = self.meta.glob("session-*.db")
                gates.append(session)
            for path in gates:
                with closing(sqlite3.connect(path, timeout=0)) as gate:
                    with self.assertRaises(sqlite3.OperationalError) as error:
                        gate.execute("BEGIN IMMEDIATE")
                    self.assertEqual(error.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
            client.kill()
            self.assertEqual(client.wait(timeout=5), -signal.SIGKILL)
            with closing(sqlite3.connect(self.marker, timeout=0)) as gate:
                gate.execute("BEGIN IMMEDIATE")
            with self.marker.open("rb") as marker:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.client = second
            [(reservation,)] = self.sql("SELECT reservation_id FROM sessions")
            self.run_client("retry", code=3, error="busy")
            self.run_client("book", "Other", session="bob", code=3, error="no_checkout")
            self.assertEqual(self.events(), events)
        self.health_check()
        if returning:
            self.assertEqual(self.run_client("retry")["status"], "free")
            self.git("rev-parse", "--verify", "refs/heads/local")
        else:
            self.assertEqual(self.run_client("retry")["reservation_id"], reservation)
            events.extend(["claim_resumed", "claimed"])
            self.run_client("leave")
        self.assertEqual(self.events(), events + ["release_started", "released"])
        self.assertEqual(self.sql("SELECT DISTINCT reservation_id FROM events"), [(reservation,)])
        self.assertFalse(self.sql("SELECT 1 FROM leases UNION SELECT 1 FROM sessions"))
        self.health_check()

    def test_stop_cinch_claim(self):
        self.stop_fetch(CINCH, REFERENCE, False)

    def test_stop_inn_claim(self):
        self.stop_fetch(REFERENCE, CINCH, False)

    def test_stop_cinch_return(self):
        self.stop_fetch(CINCH, REFERENCE, True)

    def test_stop_inn_return(self):
        self.stop_fetch(REFERENCE, CINCH, True)


class InnPoolTest(HandoffTest):
    client = REFERENCE

    def setUp(self):
        super().setUp()
        self.assertFalse((self.meta / "cinch-preview").exists())

    def assert_refused(self):
        def files():
            return {p.name: (p.stat().st_ctime_ns, p.read_bytes())
                    for p in self.meta.iterdir() if p.is_file()}

        self.client = CINCH
        prior = files()
        self.run_client("status", session=None, code=2, error="pool_not_found")
        self.run_client("book", "new", code=2, error="pool_not_found")
        self.assertTrue(files() == prior, "Changed metadata for an unrecognized registry")

    def test_require_private_gate_and_registry(self):
        for entry in (self.meta / "rooms.db", self.registry):
            with self.subTest(file=entry.name):
                entry.chmod(0o644)
                self.assert_refused()
                entry.chmod(0o600)
        self.run_client("status", session=None)
        self.assertFalse((self.meta / "cinch-preview").exists())
        self.health_check()

    def test_verify_root_and_identity(self):
        [(pool_id,)] = self.sql("SELECT id FROM settings")
        for bad in ("", "b" * 31, "C" * 32, "z" * 32, b"a" * 32, "a" * 32 + "\0"):
            self.sql("UPDATE settings SET id=?", (bad,))
            self.assert_refused()
        self.sql("UPDATE settings SET id=?,root=?", (pool_id, str(self.root)))
        self.assert_refused()

    def test_reject_custom_definitions(self):
        self.sql("CREATE TRIGGER unwanted AFTER INSERT ON events BEGIN DELETE FROM events; END")
        self.assert_refused()
        self.sql("DROP TRIGGER unwanted")
        self.sql("ALTER TABLE events ADD COLUMN other TEXT")
        self.assert_refused()

    def test_no_automatic_upgrade(self):
        self.run_client("book", "original")
        legacy(self.registry, 4, True)
        self.assert_refused()
        self.assertEqual(self.sql("PRAGMA user_version"), [(4,)])
        self.assertEqual(self.events(), ["claim_started", "claimed"])

    def test_verify_identity_in_committed_wal(self):
        with closing(sqlite3.connect(self.registry)) as db:
            db.execute("PRAGMA wal_autocheckpoint=0")
            db.execute("UPDATE settings SET id='invalid'")
            db.commit()
            self.assertTrue((self.meta / "pool.db-wal").is_file())
            self.assert_refused()

    def test_nonprivate_session_gate_preserves_booking(self):
        old = os.umask(0o022)
        try:
            claim = self.run_client("book", "original")
        finally:
            os.umask(old)
        [gate] = self.meta.glob("session-*.db")
        self.assertEqual(gate.stat().st_mode & 0o777, 0o644)
        self.client = CINCH
        self.run_client("leave", code=4, error="unavailable")
        self.assertEqual(gate.stat().st_mode & 0o777, 0o644)
        self.assertEqual(self.events(), ["claim_started", "claimed"])
        self.assertEqual(self.sql("SELECT reservation_id FROM leases"), [(claim["reservation_id"],)])
        self.client = REFERENCE
        self.assertEqual(self.run_client("leave")["status"], "free")
        self.health_check()


if __name__ == "__main__":
    unittest.main()
