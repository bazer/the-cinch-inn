"""Exercise pool creation in independent roots using local, bare sources."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shlex
import sqlite3
import subprocess
import tempfile
from threading import Barrier
import unittest

from compare import CINCH, REFERENCE, compare, environment, invoke, normalize, seed


def database(path):
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True))


def schema(path):
    with database(path) as db:
        return {name: "".join(sql.split()) for name, sql in db.execute(
            "SELECT name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}


def object_files(directory):
    return {(p.stat().st_dev, p.stat().st_ino) for p in directory.rglob("*") if p.is_file()}


class CreateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="cinch's test ✓ ", dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        seed(self.root)
        self.source = self.root / "server.git"
        self.pool = self.root / "pool"
        self.meta = self.pool / ".repo-pool-bend"
        self.registry = self.meta / "pool.db"
        self.room = self.pool / "repo-0"
        self.git = self.room / ".git"
        self.marker = self.git / "repo-pool-bend.db"

    def create(self, *, target=None, source=None, cli=CINCH, options=("--json",)):
        return invoke(self.root, cli, "--pool", str(target or self.pool), "pool", "create",
                      str(source or self.source), "1", "--sync", "none", *options)

    def success(self, result):
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        return json.loads(result.stdout)

    def rejected(self, result, code=2, error="usage"):
        self.assertEqual((result.returncode, result.stdout), (code, ""))
        self.assertEqual(json.loads(result.stderr)["error"]["code"], error)

    def test_create_and_schema_against_reference(self):
        actual = self.success(self.create())
        # Keep each binary confined to its own root. Git Inn creates the
        # sessions table lazily when the first client books a room.
        ref_root = self.root / "reference"
        ref_root.mkdir()
        seed(ref_root)
        ref = ref_root / "pool"
        expected = self.success(self.create(target=ref, source=ref_root / "server.git", cli=REFERENCE))

        def trace(data, root, name):
            return normalize({"create": {"exit": 0, "stdout": data, "stderr": ""}}, root, name)

        compare(trace(expected, ref_root, "inn"), trace(actual, self.root, "cinch"))
        self.success(invoke(ref_root, REFERENCE, "--pool", str(ref),
                            "book", "Initialize sessions", "--session", "alice", "--json"))
        self.assertEqual(schema(self.registry), schema(ref / ".repo-pool-bend/pool.db"))
        self.assertEqual(schema(self.marker), schema(ref / "repo-0/.git/repo-pool-bend.db"))

    def test_private_storage_and_independent_clone(self):
        data = self.success(self.create(target="pool", source="server.git", options=()))
        self.assertEqual(shlex.split(data["next"]), [
            "git", "cinch", "--pool", str(self.pool), "book", "TASK", "--repo", "server"])
        self.assertEqual(data["root"], str(self.pool))
        self.assertEqual(data["paths"], [str(self.room)])
        for p in [self.pool, self.meta, self.room, self.git, self.registry, self.marker,
                  self.meta / "rooms.db", self.meta / "cinch-preview"]:
            self.assertFalse(p.is_symlink())
            self.assertEqual(p.stat().st_uid, os.geteuid())
            self.assertEqual(p.stat().st_mode & 0o777, 0o700 if p.is_dir() else 0o600)
        self.assertEqual((self.meta / ".gitignore").read_text(), "*\n")
        with database(self.registry) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (5,))
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone(), ("wal",))
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            [(pool_id, root, name, zone)] = db.execute("SELECT id,root,name,time_zone FROM settings")
            self.assertEqual((root, name, zone), (str(self.pool), "pool", "UTC"))
            self.assertRegex(pool_id, r"^[0-9a-f]{32}$")
            self.assertEqual((self.meta / "cinch-preview").read_text(), pool_id)
            self.assertEqual(db.execute("SELECT * FROM repositories").fetchall(), [
                ("server", "main", "origin", hashlib.sha256(bytes(self.source)).hexdigest(), "none")])
            self.assertEqual(db.execute("SELECT * FROM checkouts").fetchall(),
                             [("repo-0", "server", str(self.room))])
            for table in ["leases", "sessions", "events", "imports", "pending_rooms"]:
                self.assertEqual(db.execute("SELECT * FROM " + table).fetchall(), [])
        with database(self.marker) as db:
            self.assertEqual(db.execute("SELECT * FROM binding").fetchall(), [(1, pool_id, "repo-0")])
            self.assertEqual(db.execute("SELECT * FROM location").fetchall(), [(1, root)])
            [(nonce,)] = db.execute("SELECT nonce FROM publication")
            self.assertRegex(nonce, r"^[0-9a-f]{32}$")
            self.assertNotEqual(pool_id, nonce)
        self.assertTrue(self.git.is_dir())
        self.assertFalse((self.git / "commondir").exists())
        self.assertFalse((self.git / "objects/info/alternates").exists())
        self.assertFalse(object_files(self.source / "objects") & object_files(self.git / "objects"))
        tip = invoke(self.root, "git", "-C", str(self.source), "rev-parse", "main").stdout
        self.source.rename(self.root / "offline.git")
        head = invoke(self.root, "git", "-C", str(self.room), "rev-parse", "HEAD")
        self.assertEqual((head.returncode, head.stdout), (0, tip))
        self.assertEqual(invoke(self.root, "git", "-C", str(self.room), "fsck", "--full").returncode, 0)

    def test_refuse_existing_and_nested_pools(self):
        self.meta.mkdir(parents=True)
        self.registry.write_bytes(b"untouched")
        link = self.root / "linked"
        link.symlink_to(self.pool, target_is_directory=True)
        for target in [self.pool, link, self.pool / "nested", self.pool / ".."]:
            self.rejected(self.create(target=target))
        self.assertEqual(self.registry.read_bytes(), b"untouched")
        self.assertEqual(list(self.meta.iterdir()), [self.registry])
        self.assertEqual(list(self.pool.iterdir()), [self.meta])
        self.assertTrue(link.is_symlink())

    def test_unsafe_parent_and_unsupported_sources(self):
        unsafe = self.root / "shared"
        unsafe.mkdir()
        unsafe.chmod(0o777)
        self.rejected(self.create(target=unsafe / "pool"))
        self.assertEqual(list(unsafe.iterdir()), [])
        before = set(self.root.iterdir())
        self.rejected(self.create(source="https://user:SECRET@example.invalid/test.git"))
        for remote in ["missing.git", "seed/.git/objects"]:
            result = self.create(source=remote)
            self.rejected(result, 4, "clone_failed")
            self.assertNotIn("SECRET", result.stderr)
            self.assertEqual(set(self.root.iterdir()), before)
        self.source.rename(self.root / "bad name.git")
        self.rejected(self.create(source="bad name.git"))
        self.assertFalse(self.pool.exists())

    def test_reject_unsupported_options_before_creation(self):
        base = ["--pool", str(self.pool), "pool", "create", str(self.source)]
        for args in [base + ["0", "--sync", "none"], base + ["1001", "--sync", "none"],
                     base + ["1", "--sync", "ff-only"],
                     base + ["1", "--sync", "on-claim"], base + ["--pool", "other"]]:
            result = invoke(self.root, CINCH, *args)
            self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertEqual(list(self.root.glob("pool*")), [])

    def test_failed_clone_is_never_published(self):
        # The source exists and is bare, but the requested base does not.
        self.assertEqual(invoke(self.root, "git", "-C", str(self.source),
                                "branch", "-m", "main", "trunk").returncode, 0)
        self.rejected(self.create(), 4, "clone_failed")
        self.assertEqual(list(self.root.glob("pool*")), [])

    def test_git_dispatch_and_canonical_paths(self):
        alias = self.root / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        env = environment(self.root)
        env["PATH"] = str(CINCH.parent) + os.pathsep + env["PATH"]
        # The clone must ignore inherited Git settings and pool selectors.
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="protocol.file.allow",
                   GIT_CONFIG_VALUE_0="never", REPO_POOL=str(self.root / "unrelated"))
        result = subprocess.run(
            ["git", "cinch", "--pool", alias / 'p"ool', "pool", "create", alias / "server.git",
             "1", "--sync", "none"], env=env, cwd=self.root, capture_output=True,
            text=True, timeout=30)
        data = self.success(result)
        self.assertEqual(data["root"], str(self.root / 'p"ool'))
        self.assertFalse((self.root / "unrelated").exists())
        self.assertEqual(shlex.split(data["next"])[3], data["root"])

    def test_do_not_create_inside_a_repository(self):
        for parent in [self.source, self.root / "seed", self.root / "seed/.git"]:
            self.rejected(self.create(target=parent / "nested"))
            self.assertFalse((parent / "nested").exists())

    def test_session_constraints(self):
        self.success(self.create())
        # Exercise the actual constraints in a private in-memory snapshot.
        with database(self.registry) as source, closing(sqlite3.connect(":memory:")) as db:
            source.backup(db)
            db.execute("PRAGMA foreign_keys=ON")
            [(pool_id,)] = db.execute("SELECT id FROM settings")
            insert = "INSERT INTO sessions VALUES (?,?,?,'server','repo-0','id','alice','test')"
            args = ("alice", pool_id, str(self.pool))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(insert, args)
            db.execute("INSERT INTO leases VALUES "
                       "('repo-0','id','alice','test','task',0,0,'claiming','claim','',NULL)")
            db.execute(insert, args)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(insert, ("bob", pool_id, str(self.pool)))
            db.execute("DELETE FROM leases")
            self.assertEqual(db.execute("SELECT count(*) FROM sessions").fetchone(), (0,))

    def test_competing_creators(self):
        start = Barrier(2)

        def contender():
            start.wait(timeout=10)
            return self.create()

        with ThreadPoolExecutor(2) as workers:
            futures = [workers.submit(contender) for _ in range(2)]
            first, second = sorted((f.result() for f in futures), key=lambda r: r.returncode)
        created = self.success(first)["added"]
        # A competitor that starts after publication sees an existing pool.
        # It can return idempotently, but cannot create a second room.
        if second.returncode:
            self.rejected(second)
        else:
            created += self.success(second)["added"]
        self.assertEqual(created, [str(self.room)])
        self.assertEqual(list(self.root.glob("pool*")), [self.pool])
        with database(self.registry) as db:
            [(pool_id,)] = db.execute("SELECT id FROM settings")
        with database(self.marker) as db:
            self.assertEqual(db.execute("SELECT pool_id FROM binding").fetchall(), [(pool_id,)])


if __name__ == "__main__":
    unittest.main()
