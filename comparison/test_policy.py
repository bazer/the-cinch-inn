"""Compare sync policy changes in independent disposable repositories."""

from contextlib import closing
import json
from pathlib import Path
import signal
import sqlite3
import tempfile
import unittest

from pool_case import PoolCase
from compare import CINCH, REFERENCE, compare, invoke, normalize, seed


def policy_trace(cli, root):
    root.mkdir()
    seed(root)
    source = root / "server.git"
    pool = root / "pool"
    registry = pool / ".repo-pool-bend/pool.db"
    first, second = pool / "repo-0", pool / "repo-1"
    trace = {}

    def git(room, *args):
        r = invoke(root, "git", "-C", room, *args)
        if r.returncode:
            raise AssertionError("Fixture setup failed")

    def snapshot():
        return {p.relative_to(pool): (p.read_bytes(), p.stat().st_mtime_ns)
                for p in pool.rglob("*") if p.is_file()}

    def step(tag, *args, status=0):
        # Closing any descriptor of a POSIX-locked file in this parent can
        # release its SQLite locks, so avoid snapshotting live gate fixtures.
        before = snapshot() if "--dry-run" in args and tag not in ("busy_gate", "pending") else None
        r = invoke(root, cli, "--pool", pool, *args, "--json")
        if r.returncode != status:
            raise AssertionError(f"{tag} exited {r.returncode}, expected {status}")
        if "SECRET" in r.stdout + r.stderr:
            raise AssertionError("Credential-bearing URL in public output")
        if before is not None and snapshot() != before:
            raise AssertionError(f"{tag} modified pool or Git files")
        trace[tag] = {"exit": status, "stdout": json.loads(r.stdout) if r.stdout else "",
                      "stderr": json.loads(r.stderr) if r.stderr else ""}

    def policy(tag, mode, *args, status=0):
        step(tag, "pool", "set-sync", mode, *args, status=status)

    step("create", "pool", "create", source, "2", "--sync", "none")
    policy("preview", "on-book", "--dry-run")
    step("flags_first", "pool", "set-sync", "--repo", "server", "--dry-run", "both")
    policy("bad_policy", "on-claim", status=2)
    policy("duplicate", "both", "--dry-run", "--dry-run", status=2)
    policy("no_op", "none", "--dry-run")
    with closing(sqlite3.connect(first / ".git/repo-pool-bend.db")) as gate:
        gate.execute("BEGIN IMMEDIATE")
        policy("busy_gate", "both", "--dry-run", status=3)
    with closing(sqlite3.connect(registry)) as db:
        db.execute("INSERT INTO pending_rooms VALUES('new','server','test','test','test')")
        db.commit()
        policy("pending", "both", "--dry-run", status=3)
        db.execute("DELETE FROM pending_rooms")
        for tag, clause in [
            ("ignore", "BEFORE UPDATE OF sync_mode ON repositories BEGIN SELECT RAISE(IGNORE); END"),
            ("alter", "AFTER UPDATE OF sync_mode ON repositories BEGIN UPDATE repositories SET sync_mode='none'; END"),
        ]:
            db.execute("CREATE TRIGGER blocked " + clause)
            db.commit()
            policy(tag, "both", status=1)
            if db.execute("SELECT sync_mode FROM repositories").fetchone() != ("none",):
                raise AssertionError("Unverified policy escaped transaction")
            db.execute("DROP TRIGGER blocked")
        db.execute("UPDATE repositories SET sync_mode='ff-only'")
        db.commit()
        policy("legacy", "both")
        policy("clear", "none")
    step("hold", "book", "Task", "--session", "alice")
    policy("busy", "both", "--dry-run", status=3)
    policy("unchanged", "none")
    step("free", "leave", "--session", "alice")
    draft = first / "draft"
    draft.write_bytes(b"unfinished")
    policy("dirty", "both", "--dry-run")
    git(first, "switch", "-qc", "local")
    policy("topic", "both", "--dry-run")
    git(second, "branch", "--unset-upstream", "main")
    policy("upstream", "both", "--dry-run", status=4)
    git(second, "branch", "-u", "origin/main", "main")
    git(second, "remote", "set-url", "origin", "https://user:SECRET@example.invalid/server")
    policy("different_source", "both", "--dry-run", status=4)
    git(second, "remote", "set-url", "origin", str(source))
    for mode, storage in [("both", "both"), ("on-book", "on-claim")]:
        policy("apply_" + mode, mode)
        with closing(sqlite3.connect(registry)) as db:
            if db.execute("SELECT sync_mode FROM repositories").fetchall() != [(storage,)]:
                raise AssertionError(f"Incorrect persisted policy for {mode}")
        step("inventory_" + mode, "pool")
    second.rename(root / "moved")
    policy("unavailable", "none", "--dry-run", status=4)
    policy("invalid_apply", "none", status=4)
    (root / "moved").rename(second)
    policy("disable", "none")
    # Detached maintenance can remove .git/objects/maintenance.lock during
    # the dry-run snapshot. Disable it for this fixture commit only.
    git(second, "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
        "-c", "maintenance.auto=false", "commit", "-qm", "Unpublished local work", "--allow-empty")
    policy("unpublished", "both", "--dry-run", status=4)
    if draft.read_bytes() != b"unfinished":
        raise AssertionError("Policy change modified local work")
    return normalize(trace, root, "inn" if cli == REFERENCE else "cinch")


class PolicyTest(unittest.TestCase):
    def test_policies_against_reference(self):
        with tempfile.TemporaryDirectory(prefix="cinch policy ", dir="/tmp") as work:
            expected = policy_trace(REFERENCE, Path(work) / "baseline")
            actual = policy_trace(CINCH, Path(work) / "candidate")
            compare(expected, actual)


class PolicyConcurrencyTest(PoolCase):
    def pause_change(self):
        return self.paused_client(
            ["pool", "set-sync", "both", "--repo", "server"],
            {"CINCH_TEST_REGISTRY": str(self.registry), "CINCH_TEST_COMMIT": "1",
             "CINCH_TEST_STATEMENT": "BEGIN IMMEDIATE"}, True)

    def complete(self, client, code=0):
        client.send_signal(signal.SIGCONT)
        stdout, stderr = client.communicate(timeout=10)
        self.assertEqual(client.returncode, code)
        self.assertFalse(stdout if code else stderr)
        return json.loads(stderr if code else stdout)

    def test_validate_under_all_room_gates_without_blocking_other_repos(self):
        self.run_client("pool", "expand", "to", "3", session=None)
        self.run_client("pool", "create", str(self.root / "server.git"), "1", "--repo", "app",
                        "--sync", "none", session=None)
        with self.pause_change() as client:
            # The pool writer is still available, but all three markers
            # of the selected repository must now be held.
            for index in range(3):
                marker = self.pool / f"repo-{index}/.git/repo-pool-bend.db"
                with closing(sqlite3.connect(marker, timeout=0)) as gate:
                    with self.assertRaises(sqlite3.OperationalError):
                        gate.execute("BEGIN IMMEDIATE")
            self.run_client("book", "First", "--repo", "server", code=3, error="no_checkout")
            other = self.run_client("book", "First", "--repo", "app")
            self.assertEqual(other["checkout"], "repo-3")
            self.assertTrue(self.complete(client)["changed"])
        self.assertEqual(self.run_client("leave")["status"], "free")
        self.assertEqual(self.sql("SELECT name,sync_mode FROM repositories ORDER BY name"),
                         [("app", "none"), ("server", "both")])

    def test_concurrent_expansion_invalidates_inspection(self):
        with self.pause_change() as client:
            report = self.run_client("pool", "expand", "to", "2", session=None)
            self.assertEqual(report["total"], 2)
            result = self.complete(client, code=3)
            self.assertEqual(result["error"]["code"], "repo_changed")
        self.assertEqual(self.sql("SELECT sync_mode FROM repositories"), [("none",)])
        self.assertTrue(self.run_client("pool", "set-sync", "both", session=None)["changed"])

    def test_dry_run_discards_results_if_registry_was_replaced_or_changed(self):
        args = ["pool", "set-sync", "both", "--dry-run"]
        pause = {"CINCH_TEST_REGISTRY": str(self.registry), "CINCH_TEST_COMMIT": "1",
                 "CINCH_TEST_STATEMENT": "BEGIN"}
        with self.paused_client(args, pause, True) as client:
            self.sql("UPDATE repositories SET remote='new-origin'")
            result = self.complete(client, code=3)
            self.assertEqual(result["error"]["code"], "repo_changed")
        self.assertEqual(self.sql("SELECT remote,sync_mode FROM repositories"), [("new-origin", "none")])

    def test_aborted_policy_transaction_and_lost_reply(self):
        args = ["pool", "set-sync", "on-book"]
        self.kill_at_commit(args, 1, before=True)
        self.assertEqual(self.sql("SELECT sync_mode FROM repositories"), [("none",)])
        self.kill_at_commit(args, 1, before=False)
        # Opening a normal SQLite connection here would checkpoint the WAL
        # and mask accidental writes by the preview.
        def snapshot():
            return {p.name: (p.read_bytes(), p.stat().st_mtime_ns, p.stat().st_ctime_ns)
                    for p in self.meta.glob("pool.db*")}
        before = snapshot()
        self.assertIn("pool.db-wal", before)
        preview = self.run_client("pool", "set-sync", "none", "--dry-run", session=None)
        self.assertEqual(preview["old_sync"], "on-book")
        self.assertFalse(preview["changed"])
        self.assertTrue(before == snapshot(), "Preview modified the recovered registry")
        self.assertEqual(self.sql("SELECT sync_mode FROM repositories"), [("on-claim",)])
        self.assertFalse(self.run_client(*args, session=None)["changed"])
        self.assertEqual(self.sql("PRAGMA integrity_check"), [("ok",)])
        self.assertFalse(self.events())

    def test_preview_preserves_interrupted_marker_journal(self):
        journal = Path(str(self.marker) + "-journal")
        journal.write_bytes(b"unfinished marker transaction")
        journal.chmod(0o600)
        before = journal.stat().st_ctime_ns
        self.run_client("pool", "set-sync", "both", "--dry-run", session=None,
                        code=4, error="unavailable")
        self.assertEqual(journal.read_bytes(), b"unfinished marker transaction")
        self.assertEqual(journal.stat().st_ctime_ns, before)
        self.assertEqual(self.sql("SELECT sync_mode FROM repositories"), [("none",)])

    def test_unbound_repo_and_invalid_policies(self):
        path = self.root / "another"
        self.assertEqual(invoke(self.root, "git", "clone", "-q", "--no-local",
                                self.root / "server.git", path).returncode, 0)
        self.run_client("pool", "register", str(path), "--repo", "another",
                        "--sync", "none", session=None)
        self.run_client("pool", "set-sync", "both", session=None, code=2, error="repo_required")
        self.run_client("pool", "set-sync", "both", "--repo", "another", "--dry-run",
                        session=None, code=2, error="source_unbound")
        for args in [("ff-only",), ("on-claim",), ("on-book", "3"), ("none", "--dry-run", "--dry-run"),
                     ("both", "--name", "unexpected"), ("none", "--repo", "another", "--repo", "server")]:
            self.run_client("pool", "set-sync", *args, session=None, code=2, error="usage")
        self.assertEqual(self.sql("SELECT DISTINCT sync_mode FROM repositories"), [("none",)])

    def test_symbolic_tracking_ref_is_not_a_valid_target(self):
        self.git("symbolic-ref", "refs/remotes/origin/main", "refs/heads/main")
        self.run_client("pool", "set-sync", "both", session=None, code=4, error="upstream_invalid")
        self.assertEqual(self.sql("SELECT sync_mode FROM repositories"), [("none",)])


if __name__ == "__main__":
    unittest.main()
