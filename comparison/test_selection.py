"""Ordered selection and session routing across independent clones."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import signal
import sqlite3
from threading import Barrier
import unittest

from compare import CINCH, invoke
from pool_case import PoolCase


class SelectionTest(PoolCase):
    def create(self, repo, count):
        return self.run_client("pool", "create", str(self.root / "server.git"), str(count),
                               "--repo", repo, "--sync", "none", session=None)

    def test_order_and_inventory(self):
        created = self.create("server", 12)
        names = sorted(f"repo-{i}" for i in range(12))
        self.assertEqual(created["total"], 12)
        self.assertEqual(set(created["added"]), {str(self.pool / n) for n in names[1:]})
        info = self.run_client("pool", "--json", session=None)
        [repository] = info["repositories"]
        self.assertEqual(repository["name"], "server")
        self.assertEqual(repository["rooms"], [{"name": n, "path": str(self.pool / n)} for n in names])
        for number, name in enumerate(names[:5]):
            booking = self.run_client("book", "Task", session=f"worker{number}")
            self.assertEqual(booking["checkout"], name)
        self.assertEqual(self.create("server", 3)["added"], [])
        self.assertEqual(self.run_client("pool", "--json", session=None), info)
        for number in reversed(range(5)):
            self.assertEqual(self.run_client("leave", session=f"worker{number}")["status"], "free")

    def test_existing_booking_precedes_repository_selection(self):
        first = self.run_client("book", "Task")
        self.assertEqual(self.create("app", 2)["added"],
                         [str(self.pool / "repo-1"), str(self.pool / "repo-2")])
        self.assertEqual(self.run_client("book", "Task"), first)
        self.run_client("book", "Task", "--repo", "app", code=3, error="session_conflict")
        self.run_client("book", "Task", "--repo", "missing", code=3, error="session_conflict")
        self.run_client("book", "Task", "--repo", "missing", session="bob", code=2, error="repo_not_found")
        missing = self.run_client("book", "Task", session="bob", code=2, error="repo_required")
        self.assertIn("app, server", missing["error"]["message"])
        second = self.run_client("book", "Task", "--repo", "app", session="bob")
        self.assertEqual(second["checkout"], "repo-1")
        self.assertEqual(self.run_client("room", session="bob")["repository"], "app")
        self.assertEqual(self.run_client("resume", session="bob")["reservation_id"], second["reservation_id"])
        self.assertEqual(self.run_client("leave", session="bob")["path"], second["path"])
        self.assertEqual(self.run_client("room")["path"], first["path"])
        self.assertEqual(self.run_client("leave")["status"], "free")

    def test_skip_at_first_unusable_room(self):
        self.create("server", 4)
        (self.room / "notes").write_bytes(b"unsaved")
        marker = self.pool / "repo-1/.git/repo-pool-bend.db"
        (self.pool / "repo-2").rename(self.root / "moved")
        with closing(sqlite3.connect(marker)) as gate:
            gate.execute("BEGIN IMMEDIATE")
            self.assertEqual(self.run_client("book", "Task")["checkout"], "repo-3")
            self.run_client("book", "Task", session="bob", code=3, error="no_checkout")
        self.assertEqual(self.run_client("book", "Task", session="bob")["checkout"], "repo-1")
        self.assertEqual((self.room / "notes").read_bytes(), b"unsaved")
        self.assertEqual(self.events(), ["claim_started", "claimed"] * 2)
        self.assertEqual(self.run_client("leave")["status"], "free")
        self.assertEqual(self.run_client("leave", session="bob")["status"], "free")

    def test_orphaned_lease_prevents_second_booking(self):
        self.create("server", 2)
        self.run_client("book", "First")
        self.sql("DELETE FROM sessions")
        self.run_client("book", "Second", code=3, error="session_changed")
        self.assertEqual(self.events(), ["claim_started", "claimed"])
        self.assertEqual(self.sql("SELECT checkout,task FROM leases"), [("repo-0", "First")])

    def test_racing_one_session_across_repositories(self):
        self.create("app", 2)
        barrier = Barrier(2)

        def compete(repo):
            barrier.wait(timeout=10)
            return invoke(self.root, CINCH, "--pool", self.pool, "book", "Shared",
                          "--session", "alice", "--repo", repo, "--json")

        with ThreadPoolExecutor(2) as workers:
            calls = list(workers.map(compete, ["server", "app"]))
        won, lost = sorted(calls, key=lambda r: r.returncode)
        self.assertEqual((won.returncode, lost.returncode), (0, 3))
        self.assertEqual(json.loads(lost.stderr)["error"]["code"], "session_conflict")
        self.assertEqual(self.run_client("book", "Shared"), json.loads(won.stdout))
        self.assertEqual(self.sql("SELECT count(*) FROM leases"), [(1,)])
        self.assertEqual(self.events(), ["claim_started", "claimed"])
        self.assertEqual(self.run_client("leave")["status"], "free")

    def pause_identity_reads(self, count):
        return self.paused_client(["book", "Shared"], {
            "CINCH_TEST_REGISTRY": str(self.registry),
            "CINCH_TEST_STATEMENT": "PRAGMA user_version",
            "CINCH_TEST_COMMIT": str(count),
            "CINCH_TEST_REPEAT": "1",
        }, before=True)

    def test_booking_during_repeated_wal_changes(self):
        self.create("server", 3)
        # Keep the WAL open. Change it during each of four consecutive
        # identity checks, then let the waiting worker read a stable pool.
        with closing(sqlite3.connect(self.registry)) as reader:
            reader.execute("SELECT id FROM settings").fetchall()
            with self.pause_identity_reads(4) as worker:
                for number in range(3):
                    self.run_client("book", "Shared", session=f"worker{number}")
                    worker.send_signal(signal.SIGCONT)
                    self.wait_for_pause(worker)
                self.run_client("resume", session="worker0")
                worker.send_signal(signal.SIGCONT)
                out, err = worker.communicate(timeout=10)
        self.assertEqual((worker.returncode, out, json.loads(err)["error"]["code"]),
                         (3, b"", "no_checkout"))
        self.assertEqual(self.events(), ["claim_started", "claimed"] * 3 + ["heartbeat"])
        self.assertEqual(self.sql("SELECT count(*) FROM sessions"), [(3,)])
        self.assertEqual(self.sql("PRAGMA integrity_check"), [("ok",)])

    def test_continuous_wal_changes_are_busy_without_a_reservation(self):
        with closing(sqlite3.connect(self.registry, isolation_level=None)) as writer:
            writer.execute("SELECT id FROM settings").fetchall()
            with self.pause_identity_reads(64) as worker:
                for attempt in range(64):
                    if attempt:
                        self.wait_for_pause(worker)
                    writer.execute("UPDATE settings SET name=?", (f"pool{attempt}",))
                    worker.send_signal(signal.SIGCONT)
                out, err = worker.communicate(timeout=10)
        self.assertEqual((worker.returncode, out, json.loads(err)["error"]["code"]),
                         (3, b"", "busy"))
        self.assertEqual(self.events(), [])
        self.assertEqual(self.sql("SELECT count(*) FROM sessions"), [(0,)])
        self.assertEqual(self.sql("SELECT count(*) FROM leases"), [(0,)])
        self.assertEqual(self.run_client("book", "Shared")["state"], "claimed")

    def test_competing_sessions_fill_only_available_rooms(self):
        self.create("server", 3)
        barrier = Barrier(8)

        def compete(number):
            barrier.wait(timeout=10)
            return invoke(self.root, CINCH, "--pool", self.pool, "book", "Shared",
                          "--session", f"worker{number}", "--json")

        with ThreadPoolExecutor(8) as workers:
            calls = list(workers.map(compete, range(8)))
        self.assertEqual(sorted(r.returncode for r in calls), [0] * 3 + [3] * 5,
                         [json.loads(r.stderr)["error"]["code"] for r in calls if r.returncode])
        winners = [json.loads(r.stdout) for r in calls if r.returncode == 0]
        self.assertEqual({r["checkout"] for r in winners}, {"repo-0", "repo-1", "repo-2"})
        for result in calls:
            if result.returncode:
                self.assertEqual(json.loads(result.stderr)["error"]["code"], "no_checkout")
        self.assertEqual(self.sql("SELECT count(*) FROM sessions"), [(3,)])
        for winner in winners:
            self.assertEqual(self.run_client("book", "Shared", session=winner["owner"]), winner)
            self.assertEqual(self.run_client("leave", session=winner["owner"])["status"], "free")
        self.assertEqual(self.sql("PRAGMA integrity_check"), [("ok",)])
        self.assertEqual(self.sql("PRAGMA foreign_key_check"), [])


if __name__ == "__main__":
    unittest.main()
