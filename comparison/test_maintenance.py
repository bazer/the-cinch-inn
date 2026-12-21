"""Independent local maintenance previews with the pinned and candidate clients."""

import json
import os
import signal
import subprocess
import unittest

from compare import REFERENCE, environment
from pool_case import PoolCase
from test_tables import terminal


class MaintenanceTest(PoolCase):
    def setUp(self):
        super().setUp()
        self.run_client("pool", "set-sync", "on-book", session=None)

    def preview(self, *args, **kwargs):
        return self.run_client("maintenance", *args, session=None, **kwargs)

    def room_report(self):
        return self.preview()["rooms"][0]

    def snapshot(self):
        return {p.relative_to(self.pool): (p.read_bytes(), p.stat().st_ino, p.stat().st_mtime_ns)
                for p in self.pool.rglob("*") if p.is_file()}

    def protected(self, reason):
        self.assertEqual(self.room_report()["git"], {
            "reason": reason, "comparison_ref": None, "base_tip": None,
            "upstream": None, "upstream_tip": None, "branches": [],
        })

    def test_preview_is_read_only_and_compares_local_base(self):
        self.git("branch", "feature/merged")
        self.git("switch", "-qc", "unmerged")
        self.git("-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                 "commit", "-qm", "Private", "--allow-empty")
        self.git("switch", "-qc", "working")
        tip = self.git("rev-parse", "main")
        private = self.git("rev-parse", "HEAD")
        self.git("symbolic-ref", "refs/heads/alias", "refs/heads/feature/merged")
        before = self.snapshot()
        preview = self.preview()
        self.assertEqual(preview, self.preview("--repo", "server", "--json"))
        self.assertEqual(preview["locks"], {
            "scope": "pool", "total": 0, "old": 0, "threshold_minutes": 60,
            "next": "Keep persistent session locks. Age cannot establish inactivity.",
        })
        (room,) = preview["rooms"]
        self.assertEqual(room["git"], {
            "reason": "verified", "comparison_ref": "refs/heads/main", "base_tip": tip,
            "upstream": "refs/remotes/origin/main", "upstream_tip": tip,
            "branches": [{"ref": "refs/heads/" + name, "tip": oid, "reason": reason,
                          "candidate": reason == "fully_merged"} for name, oid, reason in [
                ("alias", tip, "symbolic"), ("feature/merged", tip, "fully_merged"),
                ("main", tip, "base"), ("unmerged", private, "unmerged"),
                ("working", private, "checked_out")]],
        })
        screen = terminal(self.root, self.client, self.pool, 100, {}, "maintenance")
        self.assertIn("Read-only maintenance preview\nPool session locks (60+ minutes / total) 0/0", screen)
        self.assertIn(f"server/repo-0  unreserved  verified refs/heads/main {tip}", screen)
        self.assertIn(f"refs/heads/feature/merged {tip} fully_merged", screen)
        self.assertTrue(before == self.snapshot(), "Preview modified the pool")

    def test_options_empty_repo_and_local_only(self):
        self.sql("INSERT INTO repositories(name,base_branch) VALUES('empty','main')")
        self.assertEqual(self.preview("--repo", "empty")["rooms"], [])
        self.preview("--repo", "missing", code=2, error="repo_not_found")
        for args in [("clean",), ("--apply",), ("--repo", "auto"), ("--session", "alice")]:
            self.preview(*args, code=2, error="usage")
        self.run_client("pool", "set-sync", "none", "--repo", "server", session=None)
        self.protected("upstream_unverified")

    def test_reserved_and_blocked_rooms_preserve_private_data(self):
        self.run_client("book", "SECRET-task", session="SECRET-worker")
        self.sql("UPDATE leases SET updated_at=1")
        for lock in self.meta.glob("session-*.db"):
            os.utime(lock, (1, 1))
        (self.room / "SECRET-work").write_text("Unsaved")
        before = self.snapshot()
        doc = self.preview()
        self.assertTrue(before == self.snapshot(), "Preview modified the reserved room")
        self.assertEqual((doc["locks"]["total"], doc["locks"]["old"]), (1, 1))
        room = doc["rooms"][0]
        self.assertTrue(room["stale"])
        self.assertEqual(room["state"], "claimed")
        self.assertEqual(room["git"]["reason"], "reserved")
        self.assertEqual(room["updated_at"], "1970-01-01T00:00:00.001Z")
        token = self.sql("SELECT token FROM leases")[0][0]
        screen = terminal(self.root, self.client, self.pool, 90, {}, "maintenance")
        for secret in ["SECRET", token, str(self.root)]:
            self.assertTrue(secret not in json.dumps(doc) + screen, "Private maintenance output")
        self.run_client("leave", session="SECRET-worker", code=4, error="release_blocked")
        self.protected("reserved")
        self.assertEqual(self.room_report()["operation"], "release")

    def test_unsafe_names_locks_helpers_and_incomplete_history(self):
        for name in ["unsafe-\ufffd", "bidi-\u202e", "zero-\u200b", "control-\u009b"]:
            self.git("branch", name)
            self.protected("unavailable_or_changed")
            self.git("branch", "-D", name)
        lock = self.room / ".git/refs/heads/nested/topic.lock"
        lock.parent.mkdir()
        lock.touch()
        self.protected("unavailable_or_changed")
        self.assertTrue(lock.exists())
        lock.unlink()
        sentinel = self.root / "ran"
        script = self.root / "monitor"
        script.write_text('#!/bin/sh\ntouch "' + str(sentinel) + '"\n')
        script.chmod(0o755)
        self.git("config", "core.fsmonitor", f"'{script}'")
        self.protected("unavailable_or_changed")
        self.assertFalse(sentinel.exists())
        self.git("config", "--unset", "core.fsmonitor")
        self.git("config", "filter.test.clean", "cat")
        self.protected("unavailable_or_changed")
        self.git("config", "--unset", "filter.test.clean")
        (self.room / ".git/shallow").write_text(self.git("rev-parse", "HEAD") + "\n")
        self.protected("unavailable_or_changed")

    def test_prepared_transaction_and_ambiguous_names(self):
        target = "refs/heads/nested/merged"
        self.git("branch", "nested/merged")
        transaction = ["git", "-C", self.room, "update-ref", "--stdin"]
        with subprocess.Popen(transaction, cwd=self.root, env=environment(self.root),
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as writer:
            try:
                writer.stdin.write(f"start\ndelete {target}\nprepare\n")
                writer.stdin.flush()
                self.assertEqual(writer.stdout.readline(), "start: ok\n")
                self.assertEqual(writer.stdout.readline(), "prepare: ok\n")
                before = self.snapshot()
                # Git versions differ in whether they also lock packed-refs.
                top = (self.room / ".git/packed-refs.lock").exists()
                self.protected("git_in_progress" if top else "unavailable_or_changed")
                self.assertTrue(before == self.snapshot(), "Preview changed a prepared transaction")
            finally:
                writer.communicate("abort\n", timeout=10)
        self.assertEqual(writer.returncode, 0)
        self.assertTrue(self.room_report()["git"]["branches"][-1]["candidate"])
        # An invalid UTF-8 ref must never be confused with a valid name.
        self.git("branch", b"alias-\xff")
        self.git("branch", "alias-\ufffd")
        self.protected("unavailable_or_changed")

    def test_checked_out_merged_tip_and_orphan_binding(self):
        self.git("switch", "-qc", "current")
        branches = self.room_report()["git"]["branches"]
        self.assertEqual([(b["reason"], b["candidate"]) for b in branches],
                         [("checked_out", False), ("base", False)])
        self.git("switch", "-q", "main")
        self.run_client("book", "Task")
        # Simulate a damaged registry with a private binding but no lease.
        self.sql("DELETE FROM leases")
        before = self.snapshot()
        self.protected("binding_without_lease")
        self.assertTrue(before == self.snapshot(), "Preview repaired a private binding")

    def test_dirty_changed_and_unpublished_bases(self):
        path = self.room / "untracked"
        path.touch()
        self.protected("dirty_checkout")
        path.unlink()
        self.git("remote", "set-url", "origin", "https://SECRET@example.invalid/path")
        self.protected("remote_changed")
        self.git("remote", "set-url", "origin", str(self.root / "server.git"))
        self.git("config", "branch.main.merge", "refs/heads/other")
        self.protected("upstream_invalid")
        self.git("config", "branch.main.merge", "refs/heads/main")
        self.git("-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                 "commit", "-qm", "Private", "--allow-empty")
        self.protected("base_ahead")
        self.room.rename(self.root / "unavailable")
        self.protected("unavailable_or_changed")


class ChangingRegistryTest(PoolCase):
    def test_uncheckpointed_claim_is_visible_without_recovery(self):
        self.kill_at_commit(["book", "Interrupted"], 1, before=False)
        # A normal connection could recover or checkpoint the registry.
        def files():
            return {p.name: (p.read_bytes(), p.stat().st_mtime_ns, p.stat().st_ctime_ns)
                    for p in self.meta.glob("pool.db*")}

        before = files()
        self.assertIn("pool.db-wal", before)
        room, = self.run_client("maintenance", session=None)["rooms"]
        self.assertEqual((room["state"], room["operation"]), ("claiming", "claim"))
        self.assertEqual((room["git"]["reason"], room["git"]["branches"]), ("reserved", []))
        self.assertTrue(before == files(), "Preview recovered or modified the registry")
        self.assertEqual(self.run_client("retry")["state"], "claimed")

    def test_marker_sidecars_suppress_branch_comparison(self):
        self.run_client("pool", "set-sync", "on-book", session=None)
        self.git("branch", "topic")
        for suffix in ("-journal", "-wal"):
            file = self.marker.with_name(self.marker.name + suffix)
            file.write_bytes(b"unfinished transaction")
            file.chmod(0o600)
            before = file.stat().st_ctime_ns
            room, = self.run_client("maintenance", session=None)["rooms"]
            self.assertEqual(room["git"]["reason"], "unavailable_or_changed")
            self.assertEqual(room["git"]["branches"], [])
            self.assertEqual(file.read_bytes(), b"unfinished transaction")
            self.assertEqual(file.stat().st_ctime_ns, before)
            file.unlink()

    def test_completed_booking_invalidates_entire_preview(self):
        stop = {"CINCH_TEST_REGISTRY": str(self.registry), "CINCH_TEST_COMMIT": "1"}
        with self.paused_client(["maintenance"], stop, before=True) as reader:
            self.run_client("book", "Concurrent booking")
            self.run_client("leave")
            reader.send_signal(signal.SIGCONT)
            out, err = reader.communicate(timeout=10)
        self.assertEqual(reader.returncode, 3)
        self.assertEqual(out, b"")
        self.assertEqual(json.loads(err)["error"]["code"], "pool_changed")


class ReferenceMaintenanceTest(MaintenanceTest):
    client = REFERENCE


if __name__ == "__main__":
    unittest.main()
