"""A fresh local bare source and private, single-room pool per process test."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest

from compare import CINCH, environment, invoke, seed


class PoolCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="cinch #? ✓ ", dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        seed(self.root)
        self.pool = self.root / "pool"
        self.meta = self.pool / ".repo-pool-bend"
        self.registry = self.meta / "pool.db"
        self.room = self.pool / "repo-0"
        self.marker = self.room / ".git/repo-pool-bend.db"
        self.run_client("pool", "create", str(self.root / "server.git"), "1", "--sync", "none",
                        session=None)

    def run_client(self, *args, session="alice", env=None, code=0, error=None):
        words = [CINCH, "--pool", str(self.pool), *args]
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

    def sql(self, sql, args=()):
        with closing(sqlite3.connect(self.registry)) as db, db:
            return db.execute(sql, args).fetchall()

    def events(self):
        return [row[0] for row in self.sql("SELECT kind FROM events ORDER BY sequence")]

    def git(self, *args):
        result = invoke(self.root, "git", "-C", str(self.room), *args)
        self.assertEqual(result.returncode, 0)
        return result.stdout.strip()
