"""Legacy Python pool import with independent source trees for each CLI."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import pty
import select
import signal
import sqlite3
import subprocess
import tempfile
import unittest

from compare import CINCH, REFERENCE, compare, environment, invoke, normalize, seed
from pool_case import PoolCase


STAMP = "2025-01-02T03:04:05.123+01:00"
LEASE = dict(task="private task", owner="private owner", state="claimed",
             claimed_at=STAMP, updated_at=STAMP, token="SECRET")
EVENT = dict(repo="vMaster-2", id="event-1", at=STAMP, owner="private owner",
             task="private task", event="claimed", reservation_id="SECRET", extra="original")


def document():
    return dict(version=1, leases={}, extra="secret metadata", history=[
        EVENT, dict(EVENT, id="event-2", event="released", operation="release"),
        dict(EVENT, id="event-3", repo="missing"), dict(EVENT, id="event-4", reservation_id="OTHER")])


def clones(root):
    old = root / "legacy pool"
    old.mkdir()
    for name in ("vMaster-2", "vMaster-10", "unused"):
        if invoke(root, "git", "clone", "-q", "--no-local", root / "server.git", old / name).returncode:
            raise AssertionError("Could not clone disposable source")
    (old / "vMaster-2" / "draft").write_text("unfinished work")
    (old / "vMaster-file").write_text("ignored")
    doc = old / "repo-pool.json"
    doc.write_text(json.dumps(document()))
    return old, doc


def snapshot(folder):
    return {p.relative_to(folder): (p.read_bytes(), p.stat().st_mtime_ns, p.stat().st_ctime_ns)
            for p in folder.rglob("*") if p.is_file()}


def trace(cli, root, mode):
    root.mkdir()
    seed(root)
    old, doc = clones(root)
    pool = root / "pool"
    registry = pool / ".repo-pool-bend/pool.db"
    opts = ["--root", old, "--repo", "app"]
    if mode:
        opts += ["--sync", mode]
    command = ["pool", "import", doc, *opts]
    replies = {}

    def step(tag, *args, status=0):
        before = snapshot(root) if cli == CINCH and "import" in args and "--legacy-stopped" not in args else None
        r = invoke(root, cli, "--pool", pool, *args, "--json")
        if r.returncode != status or (r.stdout if status else r.stderr):
            raise AssertionError(f"{tag} exited {r.returncode}, expected {status} with one output stream")
        if any(value in r.stdout + r.stderr for value in ("SECRET", "OTHER", "private ", "secret metadata")):
            raise AssertionError("Private import data in response")
        if before is not None and before != snapshot(root):
            raise AssertionError(f"{tag} changed a file")
        replies[tag] = dict(exit=status, stdout=json.loads(r.stdout) if r.stdout else "",
                            stderr=json.loads(r.stderr) if r.stderr else "")
        return replies[tag]["stdout"]

    step("missing_flags", "pool", "import", doc, status=2)
    step("explicit_dry", *command, "--dry-run", status=2)
    step("flags_first", "pool", "import", *opts, doc)
    original = doc.read_bytes()
    for tag, bad in [
        ("empty", b""), ("invalid_json", b"{"), ("duplicate", b'{"version":1,"leases":{},"leases":{}}'),
        ("binary", original + b"\x00"), ("unknown_version", dict(version=2, leases={})),
        ("bad_history", dict(version=1, leases={}, history=[42])),
        ("bad_time", dict(version=1, leases={}, history=[dict(EVENT, at="2025-02-31T12:05:00Z")])),
        ("duplicate_event", dict(version=1, leases={}, history=[EVENT, EVENT])),
        ("bad_name", dict(version=1, leases={}, history=[dict(EVENT, repo="../escape")])),
        ("missing_time", dict(version=1, leases={"desk": dict(LEASE, updated_at=None)})),
        ("invalid_state", dict(version=1, leases={"desk": dict(LEASE, state="blocked")})),
        ("duplicate_token", dict(version=1, leases={"desk": LEASE, "other": LEASE})),
    ]:
        doc.write_bytes(bad if isinstance(bad, bytes) else json.dumps(bad).encode())
        step(tag, *command, "--legacy-stopped", status=2)
    doc.write_text(json.dumps(dict(version=1, leases={
        "desk": LEASE, "vMaster-10": dict(LEASE, state="blocked", operation="release", token="OTHER")})))
    step("active", *command)
    step("unsafe_cutover", *command, "--legacy-stopped", status=2)
    doc.write_bytes(original)
    preview = step("preview", *command)
    if pool.exists() or any(old.rglob("repo-pool-bend.db*")):
        raise AssertionError("Preview or rejected input left a pool or a marker")
    if preview["sha256"] != hashlib.sha256(original).hexdigest():
        raise AssertionError("Wrong content digest")
    if step("apply", *command, "--legacy-stopped") != dict(preview, dry_run=False):
        raise AssertionError("Preview does not describe the committed import")
    step("repeat_preview", *command)
    step("repeat_apply", *command, "--legacy-stopped")
    step("other_repo", "pool", "import", doc, "--repo", "another", "--root", old, status=2)
    step("inventory", "pool")
    step("different_base", *command, "--base-branch", "feature", status=2)
    if doc.read_bytes() != original or (old / "vMaster-2" / "draft").read_text() != "unfinished work":
        raise AssertionError("Import changed the source")
    doc.write_bytes(original + b"\n")
    step("changed_file", *command, status=2)
    with closing(sqlite3.connect(registry)) as db:
        history = db.execute("SELECT source_id,at,kind,checkout,reservation_id,owner,task,operation,source_json "
                             "FROM events ORDER BY sequence").fetchall()
        if len(history) != 4 or len({entry[4] for entry in history}) != 3 or history[0][4] != history[1][4]:
            raise AssertionError("Broken identity or event count")
        for entry, event in zip(history, document()["history"]):
            key, stamp, kind, name, rid, owner, task, operation, source = entry
            if len(rid) != 32 or rid in ("SECRET", "OTHER") or json.loads(source) != event:
                raise AssertionError("Lost source fields or unsafe public ID")
            if (key, stamp, kind, name, owner, task, operation) != (
                    event["id"], 1735783445123, event["event"], event["repo"],
                    event["owner"], event["task"], event.get("operation", "")):
                raise AssertionError("History order or event projection changed")
        [(count, leases, events, metadata)] = db.execute("SELECT checkouts,leases,events,metadata FROM imports")
        if (count, leases, events, json.loads(metadata)) != (3, 0, 4, {"version": 1, "extra": "secret metadata"}):
            raise AssertionError("Wrong receipt")
        [(policy, digest)] = db.execute("SELECT sync_mode,remote_identity FROM repositories")
        expected = "" if mode == "none" else hashlib.sha256(str(root / "server.git").encode()).hexdigest()
        if (policy, digest) != ({"none": "none", "both": "both"}.get(mode, "on-claim"), expected):
            raise AssertionError("Wrong source binding")
    return normalize(replies, root, "inn" if cli == REFERENCE else "cinch")


def terminal_trace(cli, root):
    root.mkdir()
    seed(root)
    old, doc = clones(root)
    pool = root / "pool"
    cmd = [cli, "--pool", pool, "pool", "import", doc, "--repo", "app", "--root", old,
           "--remote", "upstream", "--base-branch", "trunk", "--sync", "both"]
    for room in (old / "vMaster-2", old / "vMaster-10"):
        for args in [("remote", "rename", "origin", "upstream"), ("branch", "trunk")]:
            if invoke(root, "git", "-C", room, *args).returncode:
                raise AssertionError("Could not configure source")

    def read_terminal(*args):
        master, slave = pty.openpty()
        try:
            r = subprocess.run([*cmd, *args], cwd=root, env=environment(root), stdout=slave,
                               stderr=subprocess.PIPE, timeout=15)
            if r.returncode or r.stderr or not select.select([master], [], [], 2)[0]:
                raise AssertionError("Terminal import failed")
            output = os.read(master, 4096).decode().replace("\r\n", "\n")
        finally:
            os.close(slave)
            os.close(master)
        if any(value in output for value in ("SECRET", "private ", "\x1b")):
            raise AssertionError("Private fields or escape sequence in terminal output")
        return output

    doc.write_text(json.dumps(dict(version=1, leases={"desk": dict(LEASE, task="private \x1b[31m")})))
    active = read_terminal()
    doc.write_text(json.dumps(dict(version=1, leases={})))
    replies = [active, read_terminal(), json.loads(read_terminal("--json")),
               read_terminal("--legacy-stopped"), read_terminal("--legacy-stopped")]
    with closing(sqlite3.connect(pool / ".repo-pool-bend/pool.db")) as db:
        if db.execute("SELECT base_branch,remote,sync_mode FROM repositories").fetchall() != [
                ("trunk", "upstream", "both")]:
            raise AssertionError("Lost settings")
    if invoke(root, "git", "-C", old / "vMaster-2", "branch", "--show-current").stdout != "main\n":
        raise AssertionError("Import changed the checked out branch")
    return replies


class ImportComparisonTest(unittest.TestCase):
    def test_terminal_and_custom_settings(self):
        with tempfile.TemporaryDirectory(prefix="cinch terminal ", dir="/tmp") as work:
            expected = terminal_trace(REFERENCE, Path(work) / "reference")
            actual = terminal_trace(CINCH, Path(work) / "candidate")
            self.assertEqual(expected, actual)

    def test_reference(self):
        for mode in ("none", "", "both"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(prefix="cinch import ", dir="/tmp") as work:
                expected = trace(REFERENCE, Path(work) / "reference", mode)
                actual = trace(CINCH, Path(work) / "candidate", mode)
                compare(expected, actual)


class ImportRecoveryTest(PoolCase):
    def setUp(self):
        super().setUp()
        self.old, self.doc = clones(self.root)
        self.preview = ["pool", "import", str(self.doc), "--root", str(self.old), "--repo", "app", "--sync", "none"]
        self.apply = [*self.preview, "--legacy-stopped"]
        self.first = self.old / "vMaster-10"
        self.last = self.old / "vMaster-2"
        self.first_gate = self.first / ".git/repo-pool-bend.db"
        self.last_gate = self.last / ".git/repo-pool-bend.db"

    def run_import(self, args=None, **kwargs):
        return self.run_client(*(self.apply if args is None else args), session=None, **kwargs)

    def verify_import(self):
        self.assertEqual(self.sql("SELECT count(*) FROM imports"), [(1,)])
        self.assertEqual(self.sql("SELECT count(*) FROM checkouts WHERE repository='app'"), [(3,)])
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE source_id IS NOT NULL"), [(4,)])
        self.assertEqual(self.sql("PRAGMA integrity_check"), [("ok",)])
        self.assertEqual(self.sql("PRAGMA foreign_key_check"), [])
        self.assertTrue(self.first_gate.exists() and self.last_gate.exists())
        self.assertEqual(self.first_gate.stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.last / "draft").read_text(), "unfinished work")
        self.assertFalse((self.old / "missing").exists())

    def test_interrupted_publication_rolls_back_registry_and_matches_original(self):
        self.kill_at_boundary(self.apply, {"CINCH_TEST_PUBLISH": str(self.first_gate)}, before=False)
        self.assertTrue(self.first_gate.exists())
        self.assertFalse(self.last_gate.exists())
        self.assertEqual(self.sql("SELECT name FROM repositories"), [("server",)])
        self.assertFalse(self.events())
        self.assertFalse(self.sql("SELECT * FROM imports"))
        original = self.doc.read_bytes()
        self.doc.write_bytes(original + b"\n")
        self.run_import(code=3, error="checkout_registered")
        self.doc.write_bytes(original)
        self.run_import([*self.apply, "--base-branch", "other"], code=3, error="checkout_registered")
        self.assertFalse(self.run_import()["already_imported"])
        self.verify_import()
        booking = self.run_client("book", "Imported", "--repo", "app")
        self.assertEqual(booking["path"], str(self.first))
        self.assertEqual(self.run_client("leave")["status"], "free")

    def test_before_commit_and_after_lost_reply_with_wal_preview(self):
        self.kill_at_commit(self.apply, 1, before=True)
        self.assertTrue(self.first_gate.exists() and self.last_gate.exists())
        self.assertFalse(self.events())
        self.assertFalse(self.sql("SELECT * FROM imports"))
        self.kill_at_commit(self.apply, 1, before=False)
        self.assertTrue(Path(str(self.registry) + "-wal").exists())
        before = snapshot(self.root)
        self.assertTrue(self.run_import(self.preview)["already_imported"])
        self.assertTrue(before == snapshot(self.root), "Preview changed recovered files")
        self.assertTrue(self.run_import()["already_imported"])
        self.verify_import()

    def test_interruption_after_creating_empty_pool_can_resume(self):
        self.pool = self.root / "new pool"
        self.meta = self.pool / ".repo-pool-bend"
        self.registry = self.meta / "pool.db"
        self.kill_at_boundary(self.apply, {"CINCH_TEST_PUBLISH": str(self.pool)}, before=False)
        self.assertTrue(self.registry.is_file())
        self.assertFalse(self.first_gate.exists())
        self.assertFalse(self.sql("SELECT * FROM imports"))
        self.assertFalse(self.run_import()["already_imported"])
        self.verify_import()

    def test_concurrent_registry_write_invalidates_the_import_snapshot(self):
        boundary = {"CINCH_TEST_REGISTRY": str(self.registry), "CINCH_TEST_COMMIT": "1",
                    "CINCH_TEST_STATEMENT": "SELECT name FROM candidates ORDER BY name"}
        with self.paused_client(self.apply, boundary, True) as client:
            booking = self.run_client("book", "Unrelated")
            self.assertEqual(booking["checkout"], "repo-0")
            client.send_signal(signal.SIGCONT)
            out, err = client.communicate(timeout=10)
        self.assertEqual(client.returncode, 1)
        self.assertEqual(json.loads(err)["error"]["code"], "sqlite_error")
        self.assertFalse(out)
        self.assertFalse(self.first_gate.exists())
        self.assertFalse(self.sql("SELECT * FROM imports"))
        self.assertFalse(self.run_import()["already_imported"])
        self.verify_import()
        self.assertEqual(self.run_client("leave")["status"], "free")

    def test_digest_and_events_use_the_same_source_bytes(self):
        boundary = {"CINCH_TEST_REGISTRY": str(self.registry), "CINCH_TEST_COMMIT": "1",
                    "CINCH_TEST_STATEMENT": "BEGIN"}
        original = self.doc.read_bytes()
        with self.paused_client(self.apply, boundary, True) as client:
            self.doc.write_text(json.dumps(dict(version=1, leases={})))
            client.send_signal(signal.SIGCONT)
            out, err = client.communicate(timeout=10)
        self.assertEqual(client.returncode, 0)
        self.assertFalse(err)
        self.assertEqual(json.loads(out)["sha256"], hashlib.sha256(original).hexdigest())
        self.verify_import()
        self.run_import(code=2, error="import_not_empty")

    def test_racing_imports_publish_once(self):
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(lambda _: self.run_import(), range(2)))
        self.assertEqual(sorted(r["already_imported"] for r in results), [False, True])
        self.verify_import()

    def test_foreign_marker_and_mismatched_paths(self):
        self.run_client("pool", "register", str(self.last), "--repo", "server", session=None)
        before = snapshot(self.old)
        self.run_import(code=2, error="import_conflict")
        self.assertTrue(before == snapshot(self.old))
        other = self.root / "other"
        r = invoke(self.root, CINCH, "--pool", other, *self.apply)
        self.assertEqual(r.returncode, 3)
        self.assertEqual(json.loads(r.stderr)["error"]["code"], "checkout_registered")
        self.assertFalse(other.exists())
        self.assertTrue(before == snapshot(self.old))

    def test_other_pool_manager_marker_blocks_import_and_registration(self):
        marker = self.last / ".git/repo-pool.owner.json"
        marker.write_bytes(b"other manager")
        self.run_import(self.preview, code=2, error="usage")
        self.run_import(code=2, error="usage")
        self.run_client("pool", "register", str(self.last), "--repo", "server", session=None,
                        code=2, error="usage")
        self.assertEqual(marker.read_bytes(), b"other manager")
        self.assertFalse(self.first_gate.exists() or self.last_gate.exists())

    def test_symlinks_and_shared_clones_are_refused(self):
        link = self.root / "redirect"
        link.symlink_to(self.old)
        self.run_import([*self.preview[:4], str(link) + "/", *self.preview[5:]], code=2, error="usage")
        alias = self.old / "vMaster-link"
        alias.symlink_to(self.room)
        self.run_import(code=2, error="usage")
        alias.unlink()
        self.first_gate.symlink_to(self.marker)
        self.run_import(code=2, error="usage")
        self.first_gate.unlink()
        alt = self.last / ".git/objects/info/alternates"
        alt.write_text(str(self.room / ".git/objects") + "\n")
        self.run_import(code=2, error="usage")
        self.assertFalse(self.first_gate.exists())
        self.assertFalse(self.events())

    def test_refuse_different_or_missing_sources_when_sync_enabled(self):
        cmd = [*self.preview[:-1], "on-book"]
        self.assertTrue(self.run_import(cmd)["dry_run"])
        for url, error in [(self.root / "seed", "remote_mismatch"),
                           ("https://user:SECRET@example.invalid/project", "remote_mismatch")]:
            self.assertEqual(invoke(self.root, "git", "-C", self.last, "remote", "set-url", "origin", url).returncode, 0)
            r = invoke(self.root, CINCH, "--pool", self.pool, *cmd, "--legacy-stopped")
            self.assertEqual(r.returncode, 2)
            self.assertNotIn("SECRET", r.stderr + r.stdout)
            self.assertEqual(json.loads(r.stderr)["error"]["code"], error)
        self.assertEqual(invoke(self.root, "git", "-C", self.last, "remote", "remove", "origin").returncode, 0)
        self.run_import(cmd, code=2, error="remote_missing")
        self.assertFalse(self.first_gate.exists())
        self.assertFalse(self.events())

    def test_corrupt_source_or_ignored_history_write_cannot_publish(self):
        original = self.doc.read_bytes()
        for bad in [b"\xff", br'{"version":1,"leases":{},"meta":"a\u0000b"}']:
            self.doc.write_bytes(bad)
            self.run_import(code=2, error="invalid_import")
        for token in ("\v", "z" * 131072):
            self.doc.write_text(json.dumps(dict(version=1, leases={"desk": dict(LEASE, token=token)})))
            self.run_import(self.preview, code=2, error="invalid_import")
        self.doc.write_bytes(original)
        for changes in ["BEFORE INSERT ON events BEGIN SELECT RAISE(IGNORE); END",
                        "BEFORE INSERT ON events BEGIN SELECT RAISE(ABORT,'fail'); END",
                        "AFTER INSERT ON imports BEGIN DELETE FROM imports; END"]:
            self.sql("CREATE TRIGGER skip " + changes)
            self.run_import(code=1, error="sqlite_error")
            self.sql("DROP TRIGGER skip")
        self.assertFalse(self.sql("SELECT * FROM imports"))
        self.assertFalse(self.first_gate.exists())
        self.assertFalse(self.events())

    def test_first_clones_supply_the_binding_for_an_empty_repository(self):
        empty = self.root / "vacant"
        empty.mkdir()
        doc = empty / "empty.json"
        doc.write_text(json.dumps(dict(version=1, leases={})))
        result = self.run_import(["pool", "import", doc, "--root", empty, "--repo", "app", "--legacy-stopped"])
        self.assertEqual(result["checkouts"], 0)
        self.assertEqual(self.sql("SELECT remote_identity,sync_mode FROM repositories WHERE name='app'"),
                         [("", "on-claim")])
        self.assertFalse(self.run_import([*self.preview[:-2], "--legacy-stopped"])["already_imported"])
        digest = hashlib.sha256(str(self.root / "server.git").encode()).hexdigest()
        self.assertEqual(self.sql("SELECT remote_identity FROM repositories WHERE name='app'"), [(digest,)])

    def test_existing_booking_or_pending_setup_prevents_import(self):
        command = [*self.preview[:6], "server", "--legacy-stopped"]
        self.sql("INSERT INTO pending_rooms VALUES('new','app','pending','unused','unused')")
        self.run_import(code=3, error="busy")
        self.sql("DELETE FROM pending_rooms")
        self.run_client("book", "Current")
        self.run_import(command, code=2, error="import_not_empty")
        self.assertEqual(self.run_client("leave")["status"], "free")
        self.run_import(command, code=2, error="import_not_empty")
        self.assertFalse(self.last_gate.exists())

    def test_clone_swapped_during_marker_publication_preserves_both(self):
        boundary = {"CINCH_TEST_PUBLISH": str(self.first_gate)}
        moved = self.root / "moved"
        with self.paused_client(self.apply, boundary, True) as client:
            self.first.rename(moved)
            self.assertEqual(invoke(self.root, "git", "clone", "-q", "--no-local",
                                    self.root / "server.git", self.first).returncode, 0)
            client.send_signal(signal.SIGCONT)
            out, _ = client.communicate(timeout=10)
            self.assertNotEqual(client.returncode, 0)
            self.assertFalse(out)
        self.assertFalse(self.first_gate.exists())
        self.assertTrue((moved / ".git").is_dir())
        self.assertFalse(self.events())
        self.assertFalse(self.sql("SELECT * FROM imports"))


if __name__ == "__main__":
    unittest.main()
