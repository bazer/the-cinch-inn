"""Exercise actual terminal decisions in separate disposable pools."""

import os
import pty
import select
import shutil
import subprocess
import time
import unittest

from compare import REFERENCE, environment
from pool_case import PoolCase


class Prompt:
    def __init__(self, case, *args):
        self.master, self.slave = pty.openpty()
        case.addCleanup(self.close)
        self.output = b""
        self.process = subprocess.Popen(
            [case.client, "--pool", case.pool, "maintenance", "remove", *args],
            cwd=case.root, env=environment(case.root),
            stdin=self.slave, stdout=self.slave, stderr=self.slave)

    def close(self):
        if hasattr(self, "process") and self.process.poll() is None:
            self.process.kill()
            self.process.wait(timeout=5)
        os.close(self.master)
        os.close(self.slave)

    def read(self, timeout):
        if not select.select([self.master], [], [], timeout)[0]:
            return False
        self.output += os.read(self.master, 8192)
        return True

    def expect(self, marker):
        deadline = time.monotonic() + 12
        while marker.encode() not in self.output:
            if time.monotonic() > deadline or (not self.read(.1) and self.process.poll() is not None):
                raise AssertionError(f"Missing prompt {marker!r}, exit {self.process.poll()}")

    def send(self, line):
        os.write(self.master, line.encode() + b"\n")

    def finish(self, code=0):
        status = self.process.wait(timeout=20)
        while self.read(0):
            pass
        if status != code:
            raise AssertionError(f"Unexpected exit {status}")
        return self.output.decode().replace("\r\n", "\n")


class ApprovalTest(PoolCase):
    def setUp(self):
        super().setUp()
        self.run_client("pool", "set-sync", "on-book", session=None)
        self.tip = self.git("rev-parse", "main")
        self.git("branch", "feature/one")
        self.git("branch", "two")

    def selection(self):
        term = Prompt(self)
        term.expect("Select branches by number (Enter to cancel) > ")
        term.expect("feature/one")
        term.expect("two")
        term.expect(self.tip[:7])
        return term

    def named(self):
        term = Prompt(self, "repo-0", "feature/one")
        term.expect("Remove this local branch and its reflog? [y/N] ")
        term.expect(f"repo-0  feature/one  {self.tip}")
        return term

    def test_empty_invalid_or_duplicate_selections_cancel(self):
        for line in ["", "1 1", "1 99", "01", "1 x"]:
            with self.subTest(line=line):
                term = self.selection()
                term.send(line)
                self.assertIn("No eligible branches selected. Cancelled.", term.finish())
                self.assertEqual(self.git("rev-parse", "feature/one"), self.tip)

    def test_named_cancellation_and_confirmation(self):
        term = self.named()
        term.send("")
        self.assertIn("Cancelled.", term.finish())
        self.assertEqual(self.git("rev-parse", "feature/one"), self.tip)
        term = self.named()
        term.send("y")
        self.assertIn("Removed feature/one from repo-0.", term.finish())
        self.assertEqual(self.git("branch", "--list", "feature/one"), "")
        self.assertEqual(self.git("rev-parse", "two"), self.tip)

    def test_multiple_numbers_preserve_requested_order(self):
        term = self.selection()
        term.send("2  1")
        term.expect("Remove these local branches and their reflogs? [y/N] ")
        term.expect(f"repo-0  two  {self.tip}")
        term.expect(f"repo-0  feature/one  {self.tip}")
        term.send("yes")
        output = term.finish()
        self.assertIn("Removed two from repo-0.\nRemoved feature/one from repo-0.", output)
        self.assertEqual(self.git("branch", "--list", "two", "feature/one"), "")

    def test_reservation_while_deciding_skips_item(self):
        term = self.named()
        self.run_client("book", "Concurrent booking")
        term.send("Y")
        self.assertIn("Skipped feature/one from repo-0 (reserved).", term.finish())
        self.assertEqual(self.git("rev-parse", "feature/one"), self.tip)

    def test_booking_during_selection_protects_only_its_room(self):
        self.run_client("pool", "expand", "to", "2", session=None)
        other = self.pool / "repo-1"
        self.git("-C", str(other), "branch", "feature/one")
        term = self.selection()
        term.expect("repo-1")
        booked = self.run_client("book", "Concurrent booking")
        self.assertEqual(booked["checkout"], "repo-0")
        term.send("1 3")
        term.expect("Remove these local branches and their reflogs?")
        term.expect(f"repo-0  feature/one  {self.tip}")
        term.expect(f"repo-1  feature/one  {self.tip}")
        term.send("y")
        output = term.finish()
        self.assertIn("Skipped feature/one from repo-0 (reserved).", output)
        self.assertIn("Removed feature/one from repo-1.", output)
        self.assertEqual(self.git("rev-parse", "feature/one"), self.tip)
        self.assertEqual(self.git("-C", str(other), "branch", "--list", "feature/one"), "")
        self.assertEqual(self.run_client("room")["checkout"], "repo-0")

    def test_moved_tip_while_deciding_skips_item(self):
        term = self.selection()
        self.git("switch", "-q", "feature/one")
        self.git("-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                 "commit", "-qm", "Late commit", "--allow-empty")
        moved = self.git("rev-parse", "HEAD")
        self.git("switch", "-q", "main")
        term.send("1")
        term.expect("Remove this local branch and its reflog?")
        term.expect(f"repo-0  feature/one  {self.tip}")
        term.send("y")
        self.assertIn("Skipped feature/one from repo-0 (tip_changed).", term.finish())
        self.assertEqual(self.git("rev-parse", "feature/one"), moved)

    def test_changed_tracking_snapshot_skips_same_tip(self):
        term = self.named()
        self.git("switch", "-qc", "later")
        self.git("-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                 "commit", "-qm", "New tracking snapshot", "--allow-empty")
        self.git("switch", "-q", "main")
        self.git("update-ref", "refs/remotes/origin/main", "later")
        term.send("y")
        self.assertIn("Skipped feature/one from repo-0 (comparison_changed).", term.finish())
        self.assertEqual(self.git("rev-parse", "feature/one"), self.tip)

    def test_redirected_json_and_incomplete_approval_cannot_remove(self):
        self.run_client("maintenance", "remove", "repo-0", "feature/one", session=None, code=2, error="usage")
        term = Prompt(self, "repo-0", "feature/one", "--json")
        self.assertIn('"usage"', term.finish(2))
        term = self.named()
        os.write(term.master, b"y\x04\x04")
        self.assertIn("Cancelled.", term.finish())
        self.assertEqual(self.git("rev-parse", "feature/one"), self.tip)


class ReviewBindingTest(PoolCase):
    def setUp(self):
        super().setUp()
        self.run_client("pool", "set-sync", "on-book", session=None)
        self.tip = self.git("rev-parse", "main")
        self.git("branch", "topic")

    def confirm(self):
        term = Prompt(self, "repo-0", "topic")
        term.expect("Remove this local branch and its reflog? [y/N] ")
        return term

    def unchanged(self, term):
        term.send("y")
        self.assertIn("Skipped topic from repo-0 (binding_changed).", term.finish())
        self.assertEqual(self.git("rev-parse", "topic"), self.tip)
        self.assertTrue((self.room / ".git/logs/refs/heads/topic").is_file())

    def test_copied_checkout_with_identical_refs_and_marker(self):
        term = self.confirm()
        original = self.pool / "original"
        self.room.rename(original)
        shutil.copytree(original, self.room)
        self.unchanged(term)
        self.assertEqual(self.git("-C", str(original), "rev-parse", "topic"), self.tip)

    def test_moved_room_at_new_registered_path(self):
        term = self.confirm()
        new = self.pool / "other"
        self.room.rename(new)
        self.sql("UPDATE checkouts SET path=? WHERE name='repo-0'", (str(new),))
        self.room = new
        self.unchanged(term)

    def test_replaced_marker_preserving_contents(self):
        term = self.confirm()
        saved = self.marker.with_suffix(".saved")
        self.marker.rename(saved)
        shutil.copy2(saved, self.marker)
        self.unchanged(term)

    def test_policy_change_while_waiting_for_approval(self):
        term = self.confirm()
        self.run_client("pool", "set-sync", "both", session=None)
        self.unchanged(term)

    def test_nul_cannot_shorten_a_selection_or_hide_a_duplicate(self):
        for text in ["1\x00bogus", "1\x000 1"]:
            term = Prompt(self)
            term.expect("Select branches by number")
            term.send(text)
            term.send("y")
            output = term.finish()
            self.assertIn("No eligible branches selected. Cancelled.", output)
            self.assertNotIn("Remove this local branch", output)
            self.assertEqual(self.git("rev-parse", "topic"), self.tip)

    def test_confirmation_must_match_the_whole_line(self):
        for text in ["y\x00other", "yes!", " y", "Yes", "y ", "y y"]:
            term = self.confirm()
            term.send(text)
            self.assertIn("Cancelled.", term.finish())
            self.assertEqual(self.git("rev-parse", "topic"), self.tip)

    def test_input_and_output_must_both_be_terminals(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        args = [self.client, "--pool", self.pool, "maintenance", "remove", "repo-0", "topic"]
        for stdin, stdout in [(None, slave), (slave, subprocess.PIPE)]:
            if stdin == slave:
                os.write(master, b"y\n")
            proc = subprocess.run(args, cwd=self.root, env=environment(self.root), stdin=stdin,
                                  stdout=stdout, stderr=subprocess.PIPE, timeout=10,
                                  input=b"y\n" if stdin is None else None)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(self.git("rev-parse", "topic"), self.tip)


class ReferenceApprovalTest(ApprovalTest):
    client = REFERENCE


if __name__ == "__main__":
    unittest.main()
