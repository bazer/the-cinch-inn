"""Only independent, disposable clones are used for branch removal tests."""

from contextlib import closing
import fcntl
import json
import signal
import sqlite3
import time
import unittest

from compare import REFERENCE
from pool_case import PoolCase


class RemovalTest(PoolCase):
    def setUp(self):
        super().setUp()
        self.run_client("pool", "set-sync", "on-book", session=None)
        self.git("branch", "topic/merged")
        self.tip = self.git("rev-parse", "main")
        self.ref = "refs/heads/topic/merged"
        self.item = ("repo-0", self.ref, self.tip)

    def remove(self, *args, **kwargs):
        return self.run_client("maintenance", "remove", *args, session=None, **kwargs)

    def skip(self, reason):
        result = self.remove(*self.item, "--apply")
        self.assertEqual(result["removed"], [])
        self.assertEqual(result["failed"], [])
        self.assertEqual(result["skipped"][0]["reason"], reason)
        self.assertEqual(self.git("rev-parse", self.ref), self.tip)

    def test_validate_whole_request_before_acting(self):
        for args in [(), self.item, ("--apply",), ("--dry-run", "--apply", *self.item),
                     ("--apply", *self.item, "extra"), ("--apply", *self.item, *self.item),
                     ("--apply", *self.item, "repo-1", self.ref, self.tip[:9]),
                     ("--apply", *self.item, "repo-1", self.ref, "F"*40),
                     ("--apply", *self.item, "repo-1", "refs/remotes/origin/main", self.tip),
                     ("--apply", *self.item, "repo-1", "refs/heads/x..y", self.tip),
                     ("--apply", *self.item, "repo-1", "refs/heads/x\u202e", self.tip),
                     ("--apply", *self.item, "repo-1", "refs/heads/x\ncommit", self.tip)]:
            with self.subTest(args=args):
                self.remove(*args, code=2, error="usage")
                self.assertEqual(self.git("rev-parse", self.ref), self.tip)

    def test_preview_packed_deletion_and_repeat(self):
        self.git("config", "branch.topic/merged.description", "keep configuration")
        hooks = self.room / ".git/hooks"
        hooks.mkdir(exist_ok=True)
        hook = hooks / "reference-transaction"
        sentinel = self.root / "ran"
        hook.write_text(f'#!/bin/sh\ntouch "{sentinel}"\nexit 1\n')
        hook.chmod(0o755)
        self.git("-c", "core.hooksPath=/dev/null", "pack-refs", "--all")
        log = self.room / ".git/logs" / self.ref
        self.assertTrue(log.is_file())
        def snapshot():
            return {p.relative_to(self.pool): (p.read_bytes(), p.stat().st_mtime_ns)
                    for p in self.pool.rglob("*") if p.is_file()}
        before = snapshot()
        self.assertEqual(self.remove(*self.item, "--dry-run"), {
            "planned": [{"checkout": "repo-0", "ref": self.ref, "tip": self.tip, "reason": "planned"}],
            "removed": [], "failed": [], "skipped": [],
        })
        self.assertTrue(before == snapshot(), "Dry run changed files")
        report = self.remove("--apply", *self.item, "repo-0", "refs/heads/main", self.tip,
                             "unknown", self.ref, self.tip)
        self.assertEqual(report["removed"], [
            {"checkout": "repo-0", "ref": self.ref, "tip": self.tip, "reason": "removed"}])
        self.assertEqual([item["reason"] for item in report["skipped"]], ["base", "checkout_not_found"])
        self.assertFalse(sentinel.exists())
        self.assertFalse(log.exists())
        self.assertEqual(self.git("branch", "--list", "topic/merged"), "")
        self.assertEqual(self.git("config", "--get", "branch.topic/merged.description"), "keep configuration")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.tip)
        self.assertEqual(self.remove("--apply", *self.item)["skipped"][0]["reason"], "missing")

    def test_aliases_and_current_branch_stay_protected(self):
        for name in ["ORIG_HEAD", "REVIEW", "refs/heads/alias", "refs/tags/alias"]:
            with self.subTest(name=name):
                self.git("symbolic-ref", name, self.ref)
                self.skip("symbolic")
                self.git("symbolic-ref", "--delete", name)
        self.git("switch", "-q", "topic/merged")
        self.skip("checked_out")
        self.git("switch", "-q", "main")
        self.git("remote", "set-url", "origin", "https://SECRET@example.invalid/path")
        self.skip("remote_changed")

    def test_busy_reserved_and_changed_rooms_stay_protected(self):
        with closing(sqlite3.connect(self.marker)) as db:
            db.execute("BEGIN IMMEDIATE")
            self.skip("busy")
        with self.marker.open("rb") as file:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.skip("busy")
        self.run_client("book", "Do not touch")
        self.sql("UPDATE leases SET updated_at=1")
        self.skip("reserved")
        self.run_client("leave")
        dirty = self.room / "untracked"
        dirty.write_text("Unsaved work")
        self.skip("dirty_checkout")
        self.assertEqual(dirty.read_text(), "Unsaved work")
        dirty.unlink()
        self.git("switch", "-q", "topic/merged")
        self.git("-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                 "commit", "-qm", "Private", "--allow-empty")
        self.git("switch", "-q", "main")
        self.assertEqual(self.remove("--apply", *self.item)["skipped"][0]["reason"], "tip_changed")
        self.tip = self.git("rev-parse", self.ref)
        self.item = ("repo-0", self.ref, self.tip)
        self.skip("unmerged")


class TransactionTest(PoolCase):
    def setUp(self):
        super().setUp()
        self.run_client("pool", "set-sync", "on-book", session=None)
        self.git("branch", "topic")
        self.tip = self.git("rev-parse", "main")
        self.ref = "refs/heads/topic"
        self.args = ["maintenance", "remove", "--apply", "repo-0", self.ref, self.tip]
        # Pause at the first step of the version check before Git prepare.
        # The first PRAGMA yielded one row followed by SQLITE_DONE.
        self.boundary = {"CINCH_TEST_REGISTRY": str(self.registry),
                         "CINCH_TEST_STATEMENT": "PRAGMA data_version", "CINCH_TEST_COMMIT": "3"}

    def complete(self, client, code):
        client.send_signal(signal.SIGCONT)
        out, err = client.communicate(timeout=25)
        self.assertEqual((client.returncode, err), (code, b""))
        return json.loads(out)

    def test_interrupted_markers_are_never_recovered_by_removal(self):
        for suffix in ("-journal", "-wal"):
            file = self.marker.with_name(self.marker.name + suffix)
            file.write_bytes(b"unfinished transaction")
            file.chmod(0o600)
            before = file.stat().st_ctime_ns
            for flag in ("--dry-run", "--apply"):
                report = self.run_client("maintenance", "remove", flag, "repo-0", self.ref,
                                         self.tip, session=None)
                self.assertEqual([item["reason"] for item in report["skipped"]], ["unavailable"],
                                 f"{flag} must skip a marker with {suffix}")
                self.assertFalse(report["planned"] or report["removed"] or report["failed"])
                self.assertEqual(file.read_bytes(), b"unfinished transaction")
                self.assertEqual(file.stat().st_ctime_ns, before)
                self.assertEqual(self.git("rev-parse", self.ref), self.tip)
            file.unlink()

    def test_registry_change_after_git_prepare_aborts_removal(self):
        # The third data_version query runs after update-ref has prepared.
        stop = self.boundary | {"CINCH_TEST_COMMIT": "5"}
        with self.paused_client(self.args, stop, before=True) as client:
            self.assertTrue((self.room / ".git/refs/heads/topic.lock").exists())
            self.sql("UPDATE settings SET time_zone='Europe/Stockholm'")
            report = self.complete(client, 4)
        self.assertEqual(report["failed"][0]["reason"], "failed")
        self.assertFalse(report["removed"])
        self.assertEqual(self.git("rev-parse", self.ref), self.tip)

    def test_interrupted_prepared_transaction_preserves_branch(self):
        stop = self.boundary | {"CINCH_TEST_COMMIT": "5"}
        lock = self.room / ".git/refs/heads/topic.lock"
        with self.paused_client(self.args, stop, before=True) as client:
            self.assertTrue(lock.exists())
            client.kill()
            self.assertEqual(client.communicate(timeout=10), (b"", b""))
            self.assertEqual(client.returncode, -signal.SIGKILL)
        # Let the Git supervisor observe the closed pipe and roll back.
        deadline = time.monotonic() + 18
        while lock.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertFalse(lock.exists())
        self.assertEqual(self.git("rev-parse", self.ref), self.tip)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.tip)
        self.assertTrue((self.room / ".git/logs" / self.ref).is_file())
        self.assertEqual(self.sql("PRAGMA integrity_check"), [("ok",)])

    def test_late_symbolic_alias_is_not_left_dangling(self):
        with self.paused_client(self.args, self.boundary, before=True) as client:
            self.git("symbolic-ref", "ORIG_HEAD", self.ref)
            report = self.complete(client, 4)
        self.assertEqual(report["failed"][0]["reason"], "failed")
        self.assertEqual(self.git("rev-parse", "ORIG_HEAD"), self.tip)
        self.assertEqual(self.git("rev-parse", self.ref), self.tip)

    def test_linked_worktree_prevents_removal(self):
        path = self.root / "linked"
        self.git("worktree", "add", "-q", str(path), "topic")
        report = self.run_client(*self.args, session=None)
        self.assertEqual(report["skipped"][0]["reason"], "unavailable")
        self.assertEqual(self.git("rev-parse", self.ref), self.tip)
        self.assertEqual(self.git("-C", str(path), "rev-parse", "HEAD"), self.tip)

    def test_gate_excludes_booking_and_changes_invalidate_item(self):
        with self.paused_client(self.args, self.boundary, before=True) as client:
            with closing(sqlite3.connect(self.marker, timeout=0)) as gate:
                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                    gate.execute("BEGIN IMMEDIATE")
            self.run_client("book", "Concurrent", code=3, error="no_checkout")
            self.sql("UPDATE settings SET time_zone='Europe/Stockholm'")
            report = self.complete(client, 0)
        self.assertEqual(report["skipped"][0]["reason"], "pool_changed")
        self.assertEqual(self.git("rev-parse", self.ref), self.tip)

    def test_same_tip_switch_after_review_aborts_prepared_transaction(self):
        self.git("branch", "another")
        with self.paused_client(self.args, self.boundary, before=True) as client:
            self.git("switch", "-q", "another")
            report = self.complete(client, 4)
        self.assertEqual(report["failed"][0]["reason"], "failed")
        self.assertEqual(self.git("rev-parse", self.ref), self.tip)
        self.assertEqual(self.git("branch", "--show-current"), "another")
        self.assertEqual(self.run_client(*self.args, session=None)["removed"][0]["reason"], "removed")

    def test_selected_tip_moved_after_review(self):
        with self.paused_client(self.args, self.boundary, before=True) as client:
            self.git("switch", "-q", "topic")
            self.git("-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                     "commit", "-qm", "Late commit", "--allow-empty")
            moved = self.git("rev-parse", "HEAD")
            self.git("switch", "-q", "main")
            report = self.complete(client, 4)
        self.assertEqual(report["failed"][0]["reason"], "failed")
        self.assertEqual(self.git("rev-parse", self.ref), moved)


class ReferenceRemovalTest(RemovalTest):
    client = REFERENCE


if __name__ == "__main__":
    unittest.main()
