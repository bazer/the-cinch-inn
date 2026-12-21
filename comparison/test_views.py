"""Compare public registry views in independent preview pools."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from compare import CINCH, REFERENCE, compare, invoke, normalize, require, seed
from pool_case import PoolCase
from test_import import clones


def trace(cli, root):
    root.mkdir()
    seed(root)
    pool = root / "pool"
    db = pool / ".repo-pool-bend/pool.db"
    steps = {}
    secrets = ["SECRET", "secret metadata", "original", "event-1", "OTHER"]

    def step(tag, *args, code=0):
        proc = invoke(root, cli, "--pool", pool, *args)
        require(proc.returncode == code, f"{tag} exited {proc.returncode}, expected {code}")
        require(not (proc.stdout if code else proc.stderr), f"{tag} used the wrong stream")
        output = proc.stderr if code else proc.stdout
        require(not any(secret in output for secret in secrets), "Private field in response")
        data = json.loads(output)
        steps[tag] = dict(exit=code, stdout="" if code else data, stderr=data if code else "")
        return data

    step("create", "pool", "create", root / "server.git", "2", "--sync", "none")
    step("more", "pool", "create", root / "server.git", "--repo", "app")
    step("empty", "history")
    initial = step("inventory", "status", "--fast", "--json")
    require(all(row["status"] == "unreserved" and row["lease"] is None and
                row["git"] == {"readiness": "unchecked"} for row in initial), "Misleading fast status")
    alice = ["--session", "alice"]
    bob = ["--session", "bob's session"]
    step("first", "book", "Task ✓", "--repo", "server", *alice)
    step("heartbeat", "resume", *alice)
    step("second", "book", "A different task", "--repo", "app", *bob)
    with closing(sqlite3.connect(db)) as conn:
        secrets.extend(row[0] for row in conn.execute("SELECT token FROM leases"))
        conn.execute("UPDATE leases SET claimed_at=1,updated_at=2 WHERE owner='alice'")
        conn.commit()
    occupied = step("occupied", "status", "--fast", "--details")
    require([row["stale"] for row in occupied] == [True, False, False], "Incorrect lease ages")
    step("one", "status", "--fast", "repo-2", "--repo", "app", "--stale-minutes", "90")
    step("subset", "status", "--repo", "server", "--fast")
    step("second_return", "leave", *bob)
    dirty = pool / "repo-0/file"
    dirty.write_text("unfinished\n")
    step("blocked", "leave", *alice, code=4)
    step("retained", "status", "repo-0", "--fast")
    dirty.unlink()
    step("retry", "retry", *alice)
    step("completed", "history", "--json")
    step("starts", "history", "--details")
    step("beats", "history", "--include-heartbeats")
    step("room", "history", "--details", "repo-0", "--limit", "0", "--include-heartbeats")
    step("owner", "history", "--owner", bob[-1])
    step("literal", "history", "--owner", "x' OR 1=1 --")
    step("subset_log", "history", "--repo", "server", "--owner", "alice", "--limit", "2")
    step("missing", "history", "other")
    step("wrong_repo", "history", "repo-0", "--repo", "app")

    old, source = clones(root)
    step("import", "pool", "import", source, "--root", old, "--repo", "archive",
         "--sync", "none", "--legacy-stopped")
    legacy = step("legacy", "history", "--repo", "archive", "--details")
    require(len(legacy) == 4 and all(e["id"] == "legacy-" + str(e["sequence"]) for e in legacy),
            "Legacy identity leaked or missing")
    step("unavailable", "status", "--repo", "archive", "--fast")

    # Real SQLite sequence numbers can exceed both 32 bits and the
    # integers that round-trip exactly through a floating-point number.
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.executemany("INSERT INTO events(sequence,at,kind,checkout,reservation_id,owner,task,operation) "
                         "VALUES(?,1,'released','repo-1','demo','alice','paging','release')",
                         [(2**63 - 1 - n,) for n in range(35)])
    page = step("page", "history")
    require(len(page) == 30 and page[0]["sequence"] == 2**63 - 1, "Default page size or order")
    next_page = step("older", "history", "--before", "00" + str(page[-1]["sequence"]))
    require(next_page[0]["sequence"] == page[-1]["sequence"] - 1, "Cursor skipped or duplicated an event")
    step("maximum", "history", "--before", str(2**63 - 1), "--limit", "00001")
    step("all", "history", "--limit", "0", "--details", "--include-heartbeats")

    for index, words in enumerate([
        ["history", "--before", "0"], ["history", "--before", str(2**63)],
        ["history", "--before", "1.5"], ["history", "--limit", "-1"],
        ["history", "--limit", str(2**32)], ["history", "--fast"],
        ["history", "--repo", "ghost"], ["history", "bad/name"],
        ["history", "--owner", "   "], ["history", "--owner"],
        ["history", "--details", "--details"], ["history", "a", "b"],
        ["status", "--fast", "ghost"], ["status", "--fast", "--repo", "ghost"],
        ["status", "--fast", "--repo", "app", "repo-0"], ["status", "--fast", "--stale-minutes", "0"],
        ["status", "--fast", "--stale-minutes", "x"], ["status", "--fast", "--limit", "1"],
        ["history", "--table", "--json"], ["status", "--fast", "--interval", "2"],
        ["history", "--watch"], ["history", "--color", "invalid"], ["history", "--width", "20"],
    ]):
        step(f"invalid_{index}", *words, code=2)

    return normalize(steps, root, "inn" if cli == REFERENCE else "cinch")


class ViewTest(unittest.TestCase):
    def test_views_against_reference(self):
        with tempfile.TemporaryDirectory(prefix="cinch views ", dir="/tmp") as work:
            expected = trace(REFERENCE, Path(work) / "baseline")
            actual = trace(CINCH, Path(work) / "candidate")
            compare(expected, actual)


def inspection(cli, root):
    root.mkdir()
    seed(root)
    pool = root / "pool"
    room = pool / "repo-0"
    database = pool / ".repo-pool-bend/pool.db"
    marker = room / ".git/repo-pool-bend.db"
    steps = {}
    author = ["-c", "user.name=Demo", "-c", "user.email=demo@example.invalid"]
    session = ["--session", "alice"]

    def git(*args):
        p = invoke(root, "git", "-C", room, *args)
        require(not p.returncode, "Git fixture setup failed")

    def command(*args):
        result = invoke(root, cli, "--pool", pool, *args)
        require(not result.returncode, f"{args[0]} failed during fixture setup")

    def view(tag, *args, code=0):
        proc = invoke(root, cli, "--pool", pool, "status", *args, "--json")
        require(proc.returncode == code, f"{tag} returned {proc.returncode}")
        require(not (proc.stdout if code else proc.stderr), "Unexpected output stream")
        require("SECRET" not in proc.stdout + proc.stderr, "Remote credential leaked")
        data = json.loads(proc.stderr if code else proc.stdout)
        steps[tag] = dict(exit=code, stdout="" if code else data, stderr=data if code else "")
        return data

    command("pool", "create", root / "server.git", "2", "--sync", "none")
    view("local")
    command("pool", "set-sync", "both")
    view("tracked")
    view("one", "repo-1", "--repo", "server")
    view("unknown", "--repo", "ghost", code=2)
    view("wrong_repo", "repo-0", "--repo", "ghost", code=2)
    command("book", "Task", *session)
    view("booked")
    git("switch", "-qc", "feature")
    view("topic")
    files = [room / "draft", room / "file ✓"]
    for path in files:
        path.write_text("unsaved\n")
    view("dirty")
    view("details", "--details")
    view("single", "repo-0")
    for path in files:
        require(path.read_text() == "unsaved\n", "Status changed work")
        path.unlink()
    with closing(sqlite3.connect(database)) as conn:
        conn.execute("UPDATE leases SET claimed_at=1,updated_at=2")
        conn.commit()
        view("stale", "--stale-minutes", "15")
        conn.execute("CREATE TEMP TABLE saved AS SELECT * FROM sessions")
        conn.execute("DELETE FROM sessions")
        conn.commit()
        view("missing_session")
        conn.execute("INSERT INTO sessions SELECT * FROM saved")
        conn.commit()
    command("resume", *session)
    command("leave", *session)
    git("switch", "-q", "--detach")
    view("detached")
    git("switch", "-q", "main")
    git("branch", "--unset-upstream", "main")
    view("upstream")
    git("branch", "-u", "origin/main", "main")
    git("remote", "set-url", "origin", "https://user:SECRET@example.invalid/project")
    view("changed")
    git("remote", "set-url", "origin", root / "server.git")
    lock = room / ".git/index.lock"
    lock.touch()
    view("lock")
    lock.unlink()
    git(*author, "commit", "-qm", "Unpublished", "--allow-empty")
    view("ahead")
    marker.rename(root / "absent")
    view("missing_marker")
    (root / "absent").rename(marker)
    with closing(sqlite3.connect(marker)) as gate, gate:
        gate.execute("UPDATE binding SET checkout='wrong'")
    view("wrong_marker")
    room.rename(root / "gone")
    view("gone")
    return normalize(steps, root, "inn" if cli == REFERENCE else "cinch")


class InspectTest(unittest.TestCase):
    def test_git_status_against_reference(self):
        with tempfile.TemporaryDirectory(prefix="cinch status ", dir="/tmp") as work:
            expected = inspection(REFERENCE, Path(work) / "baseline")
            actual = inspection(CINCH, Path(work) / "candidate")
            compare(expected, actual)


class SnapshotTest(PoolCase):
    def test_fast_skips_checkout_and_git(self):
        self.room.rename(self.root / "moved")
        status = self.run_client("status", "--fast", session=None)
        self.assertEqual(status[0]["status"], "unreserved")
        self.assertEqual(status[0]["git"], {"readiness": "unchecked"})
        self.assertFalse(self.room.exists())
        self.assertEqual(self.events(), [])

    def test_views_reject_a_foreign_database_before_sqlite_opens(self):
        root = self.root / "other"
        meta = root / ".repo-pool-bend"
        meta.mkdir(parents=True, mode=0o700)
        db = meta / "pool.db"
        db.write_bytes(b"untouched")
        for args in [("status",), ("status", "--fast"), ("history", "--details")]:
            result = invoke(self.root, CINCH, "--pool", root, *args)
            self.assertEqual((result.returncode, result.stdout), (2, ""))
            self.assertEqual(json.loads(result.stderr)["error"]["code"], "pool_not_found")
        self.assertEqual(list(meta.iterdir()), [db])
        self.assertEqual(db.read_bytes(), b"untouched")

    def test_views_keep_session_credentials_private(self):
        self.run_client("book", "Task")
        [(token,)] = self.sql("SELECT token FROM leases")
        self.sql("UPDATE leases SET task='sensitive '||token,error=token")
        self.sql("UPDATE events SET task=(SELECT token FROM leases),error=(SELECT token FROM leases)")
        (self.room / token).touch()
        self.git("switch", "-qc", token)
        for args in [("status", "--fast"), ("status", "--details"), ("history", "--details")]:
            data = self.run_client(*args, session=None)
            self.assertTrue(token not in json.dumps(data), "Private credential appeared in a view")
        view = self.run_client("status", "--details", session=None)[0]
        self.assertEqual(view["git"]["branch"], "[private]")
        self.assertIsNone(view["git"]["changes"])
        self.assertEqual(view["lease"]["task"], "[private]")

    def test_views_ignore_an_uncommitted_return(self):
        held = self.run_client("book", "Task")
        with closing(sqlite3.connect(self.registry, timeout=0)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("DELETE FROM leases")
            writer.execute("DELETE FROM events")
            status = self.run_client("status", "--fast", session=None)
            events = self.run_client("history", "--details", session=None)
        self.assertEqual(status[0]["lease"], held)
        self.assertEqual([e["event"] for e in events], ["claimed", "claim_started"])
        self.assertEqual(self.run_client("book", "Task"), held)
        self.assertEqual(self.events(), ["claim_started", "claimed"])


if __name__ == "__main__":
    unittest.main()
