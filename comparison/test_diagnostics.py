"""Compare pool health, sandbox permissions and generated agent guidance."""

from contextlib import closing
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import subprocess
import tempfile
import unittest

from compare import CINCH, REFERENCE, environment, invoke, require, seed
from pool_case import PoolCase
from test_tables import terminal


def capture(cli, root):
    root.mkdir()
    seed(root)
    pool = root / "pool #?"
    room = pool / "repo-0"
    database = pool / ".repo-pool-bend/pool.db"
    marker = room / ".git/repo-pool-bend.db"
    remote = root / "server.git"
    session = ["--session", "SECRET worker"]
    local = ["doctor", "--sandbox", *session]
    probe = [*local, "--probe-remote"]
    observed = {}
    secrets = ["SECRET"]

    def command(*args, code=0):
        proc = invoke(root, cli, "--pool", pool, *args)
        require(proc.returncode == code, f"{args[0]} returned {proc.returncode}, expected {code}")
        return proc

    def record(tag, *args, code=0):
        proc = command(*args, code=code)
        require(not (proc.stdout if code == 2 else proc.stderr), f"{tag} wrote to the wrong stream")
        output = proc.stderr if code == 2 else proc.stdout
        require(not any(s in output for s in secrets), f"Private data in {tag}")
        if "--sandbox" in args:
            require(str(root) not in output and "server.git" not in output, f"Path leaked in {tag}")
        text = output.replace(str(root) + "/", "$ROOT/").replace("git inn ", "git cinch ").replace(
            "The Git Inn", "The Cinch Inn")
        observed[tag] = text if args[0] == "instructions" and code == 0 else json.loads(text)

    def git(*args):
        require(not invoke(root, "git", "-C", room, *args).returncode, "Git fixture setup failed")

    record("not_found", *local, code=4)
    command("pool", "create", remote, "1")
    record("healthy", "doctor")
    record("json", "doctor", "--json")
    record("guide", "instructions")
    record("unknown", "instructions", "--repo", "bad", code=2)
    record("missing_session", "doctor", "--sandbox", code=4)
    record("access", *local)
    record("online", *probe, "--json")
    observed["summary"] = terminal(root, cli, pool, 120, {}, "doctor")
    observed["text"] = terminal(root, cli, pool, 120, {}, *local)
    for index, words in enumerate([
        ["doctor", "--session", "a"], ["doctor", "--probe-remote"], ["doctor", "--sandbox", "--sandbox"],
        ["doctor", "--repo", "server"], ["doctor", "room"], ["doctor", "--sandbox", "--session", " "],
        ["instructions", "--json"], ["instructions", "--repo", "auto"], ["instructions", "--repo", "bad/name"],
        ["instructions", "--repo"], ["instructions", "extra"],
    ]):
        record(f"usage_{index}", *words, code=2)

    for name, path in [("database", database), ("marker", marker)]:
        with closing(sqlite3.connect(path)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            record(f"busy_{name}", *probe, code=4)
            require(writer.in_transaction, "Writer transaction lost")
        record(f"retry_{name}", *probe)

    remote.rename(root / "offline")
    record("local_only", *local)
    record("offline", *probe, code=4)
    (root / "offline").rename(remote)
    git("remote", "set-url", "origin", root / "SECRET")
    record("wrong_remote", *probe, code=4)
    git("remote", "set-url", "origin", remote)
    marker.rename(root / "saved")
    record("marker", *probe, code=4)
    record("missing_marker", "doctor", code=4)
    require(not marker.exists(), "Diagnosis recreated a missing marker")
    (root / "saved").rename(marker)

    command("book", "SECRET task", *session)
    with closing(sqlite3.connect(database)) as db, db:
        secrets.append(db.execute("SELECT token FROM leases").fetchone()[0])
        db.execute("UPDATE leases SET claimed_at=1,updated_at=2")
    record("stale", "doctor", code=4)
    command("resume", *session)
    (room / "draft").write_text("unfinished\n")
    record("claimed_work", "doctor")
    command("leave", *session, code=4)
    record("blocked", "doctor", code=4)
    record("blocked_access", *local)
    require((room / "draft").read_text() == "unfinished\n", "User changes lost")
    (room / "draft").unlink()
    command("retry", *session)
    record("released", "doctor")
    command("pool", "create", remote, "--repo", "app", "--sync", "none")
    record("multi", *probe)
    record("choose", "instructions", code=2)
    record("selected", "instructions", "--repo", "app")
    room.rename(root / "removed")
    record("gone", *probe, code=4)
    record("gone_health", "doctor", code=4)
    return observed


class DiagnosticsTest(unittest.TestCase):
    def test_reference(self):
        with tempfile.TemporaryDirectory(prefix="cinch doctor ", dir="/tmp") as work:
            expected = capture(REFERENCE, Path(work) / "baseline")
            actual = capture(CINCH, Path(work) / "candidate")
            self.assertEqual(list(expected), list(actual))
            for step in expected:
                with self.subTest(step=step):
                    self.assertTrue(expected[step] == actual[step], "Public diagnostic differs")


class DoctorTest(PoolCase):
    def unhealthy(self, *args):
        # A completed diagnosis returns a report on stdout even on exit 4.
        result = invoke(self.root, CINCH, "--pool", self.pool, "doctor", *args, "--json")
        self.assertEqual(result.returncode, 4)
        self.assertFalse(result.stderr)
        return json.loads(result.stdout)

    def test_write_probes_rollback_and_never_fetch(self):
        self.run_client("pool", "set-sync", "on-book", session=None)
        self.run_client("book", "Task")
        # Give the server an extra commit. Any accidental fetch will
        # change origin/main or at least rewrite FETCH_HEAD.
        source = self.root / "seed"
        for args in [["-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                      "commit", "-qm", "New tip", "--allow-empty"],
                     ["push", "-q", str(self.root / "server.git"), "main"]]:
            self.assertEqual(invoke(self.root, "git", "-C", source, *args).returncode, 0)
        fetch_head = self.room / ".git/FETCH_HEAD"
        fetched = fetch_head.read_bytes() if fetch_head.exists() else None
        leases = self.sql("SELECT * FROM leases")
        log = self.events()
        before = self.git("show-ref")
        for key in ["CODEX_THREAD_ID", "GIT_INN_SESSION"]:
            result = self.run_client("doctor", "--sandbox", "--probe-remote", session=None, env={key: "SECRET"})
            self.assertTrue(result["healthy"])
            remote = [c["status"] for c in result["checks"] if c["capability"] == "remote"]
            self.assertEqual(remote, ["ok"])
            self.assertTrue("SECRET" not in json.dumps(result))
        self.assertTrue(self.sql("SELECT * FROM leases") == leases)
        self.assertEqual(self.events(), log)
        self.assertEqual(self.git("show-ref"), before)
        self.assertEqual(fetch_head.read_bytes() if fetch_head.exists() else None, fetched)
        for file in [self.registry, self.marker]:
            with closing(sqlite3.connect(file, timeout=0)) as writer:
                writer.execute("BEGIN IMMEDIATE")
                writer.rollback()
                self.assertEqual(writer.execute("PRAGMA integrity_check").fetchone(), ("ok",))

    def test_control_characters_disallow_guide(self):
        pool = self.root / "untrusted\u202epool"
        proc = invoke(self.root, CINCH, "--pool", pool, "pool", "create", self.root / "server.git")
        self.assertEqual(proc.returncode, 0)
        guide = invoke(self.root, CINCH, "--pool", pool, "instructions")
        self.assertEqual((guide.returncode, guide.stdout), (2, ""))
        self.assertEqual(json.loads(guide.stderr)["error"]["code"], "usage")
        self.assertNotIn("\u202e", guide.stderr)

    def test_foreign_keys(self):
        self.sql("INSERT INTO events(at,kind,checkout,reservation_id,owner,task,operation) "
                 "VALUES(1,'released','absent','id','alice','Task','release')")
        report = self.unhealthy()
        self.assertFalse(report["healthy"])
        self.assertIn("foreign_key", report["issues"])

    @unittest.skipIf(os.geteuid() == 0, "root bypasses Unix write permissions")
    def test_denied_avoids_read_only_journal_files(self):
        for file, capability in [(self.registry, "database_write"), (self.marker, "marker_write")]:
            before = set(file.parent.iterdir())
            file.chmod(0o400)
            try:
                result = self.unhealthy("--sandbox", "--session", "alice")
                states = {c["capability"]: c["status"] for c in result["checks"]}
                self.assertEqual(states[capability], "denied")
                self.assertEqual(set(file.parent.iterdir()), before)
            finally:
                file.chmod(0o600)
            self.assertTrue(self.run_client("doctor", "--sandbox")["healthy"])

    def test_foreign_registry_is_never_opened(self):
        sentinel = self.meta / "cinch-preview"
        sentinel.unlink()
        self.sql("PRAGMA user_version=1")
        before = self.registry.read_bytes()
        result = self.unhealthy("--sandbox", "--session", "alice")
        self.assertFalse(result["healthy"])
        self.assertTrue(self.registry.read_bytes() == before)

    def test_guide_quotes_paths_and_omits_identity(self):
        pool = self.root / "agent's $(echo hello) \x60\x60 end'"
        proc = invoke(self.root, CINCH, "--pool", pool, "pool", "create", self.root / "server.git")
        self.assertEqual(proc.returncode, 0)
        proc = subprocess.run([CINCH, "--pool", pool, "instructions"], cwd=self.root, timeout=10,
                              env=environment(self.root) | {"CODEX_THREAD_ID": "SECRET"},
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(len(proc.stdout.splitlines()), 7)
        self.assertTrue("SECRET" not in proc.stdout and "git inn " not in proc.stdout)
        commands = re.findall(r"(?<!\x60)(\x60{3,})(git cinch .+?)\1(?!\x60)", proc.stdout)
        self.assertEqual(len(commands), 5)
        for verb, (_, text) in zip(["book", "room", "resume", "leave", "retry"], commands):
            self.assertEqual(shlex.split(text)[:5], ["git", "cinch", "--pool", str(pool), verb])


if __name__ == "__main__":
    unittest.main()
