"""A fresh local bare source and private, single-room pool per process test."""

from contextlib import closing, contextmanager
import json
import os
import shutil
import signal
import time
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest

from compare import CINCH, environment, invoke, seed


class PoolCase(unittest.TestCase):
    client = CINCH

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="cinch ✓ ", dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        seed(self.root)
        self.pool = self.root / "pool #?"
        self.meta = self.pool / ".repo-pool-bend"
        self.registry = self.meta / "pool.db"
        self.room = self.pool / "repo-0"
        self.marker = self.room / ".git/repo-pool-bend.db"
        self.run_client("pool", "create", str(self.root / "server.git"), "1", "--sync", "none",
                        session=None)

    def run_client(self, *args, session="alice", env=None, code=0, error=None):
        words = [self.client, "--pool", str(self.pool), *args]
        if session is not None:
            words += ["--session", session]
        result = subprocess.run(words, cwd=self.root, env=environment(self.root) | (env or {}),
                                capture_output=True, timeout=15, text=True)
        self.assertEqual(result.returncode, code, f"{args[0]} returned {result.returncode}")
        self.assertEqual(result.stdout if code else result.stderr, "")
        data = json.loads(result.stderr if code else result.stdout)
        if error:
            self.assertEqual(data["error"]["code"], error)
        return data

    def kill_at_commit(self, args, index, *, before):
        # LD_PRELOAD splits paths at spaces and colons. The pool fixture uses
        # spaces and Unicode, so copy the test library to a private short path.
        self.kill_at_boundary(args, {"CINCH_TEST_REGISTRY": str(self.registry),
                                     "CINCH_TEST_COMMIT": str(index)}, before)

    def kill_at_boundary(self, args, boundary, before):
        with self.paused_client(args, boundary, before) as client:
            client.kill()
            out, err = client.communicate(timeout=10)
            self.assertEqual(client.returncode, -signal.SIGKILL)
            self.assertFalse(out or err, "A response escaped before the interruption")

    @contextmanager
    def paused_client(self, args, boundary, before, *, discover_from=None):
        with tempfile.TemporaryDirectory(dir="/tmp") as directory:
            hook = Path(directory) / "pause.so"
            shutil.copyfile(CINCH.with_name("pause.so"), hook)
            env = environment(self.root) | {"LD_PRELOAD": str(hook)} | boundary
            if before:
                env["CINCH_TEST_BEFORE"] = "1"
            session = [] if args[0] in ("pool", "maintenance") else ["--session", "alice"]
            target = [] if discover_from is not None else ["--pool", self.pool]
            words = [self.client, *target, *args, *session, "--json"]
            with subprocess.Popen(words, cwd=discover_from or self.root, env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE) as client:
                try:
                    deadline = time.monotonic() + 15
                    while time.monotonic() < deadline:
                        status = os.waitid(os.P_PID, client.pid,
                                           os.WSTOPPED | os.WEXITED | os.WNOHANG | os.WNOWAIT)
                        if status is not None:
                            self.assertEqual((status.si_code, status.si_status),
                                             (os.CLD_STOPPED, signal.SIGSTOP))
                            break
                        time.sleep(0.005)
                    else:
                        self.fail("Client did not reach the requested publication or commit")
                    yield client
                finally:
                    if client.poll() is None:
                        client.kill()
                        client.communicate(timeout=10)

    def sql(self, sql, args=()):
        with closing(sqlite3.connect(self.registry)) as db, db:
            return db.execute(sql, args).fetchall()

    def events(self):
        return [row[0] for row in self.sql("SELECT kind FROM events ORDER BY sequence")]

    def git(self, *args):
        result = invoke(self.root, "git", "-C", str(self.room), *args)
        self.assertEqual(result.returncode, 0)
        return result.stdout.strip()
