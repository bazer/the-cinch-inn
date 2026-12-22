"""Rehearse Linux registry upgrades on offline copies of independent fixtures."""
from contextlib import closing
import json
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from pool_case import PoolCase
from test_import import clones
from compare import CINCH, REFERENCE, environment, invoke, seed


def snapshot(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise AssertionError("Corrupt registry")
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise AssertionError("Broken foreign key")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        schema = tuple((name, sql) for name, sql in db.execute(
            "SELECT name,sql FROM sqlite_schema WHERE sql IS NOT NULL ORDER BY type,name"))
        # Keep identifiers and token values inside the comparison. Never
        # report rows containing credentials on a mismatch.
        values = {name: db.execute("SELECT * FROM " + name + " ORDER BY rowid").fetchall()
                  for (name,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        return version, schema, values


def legacy(path, version, session):
    """Build the older layout in a temporary pool whose owner is offline."""
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        if not session:
            db.execute("DROP TABLE sessions")
        if version == 1:
            db.execute("UPDATE repositories SET remote_identity=''")
            # Schema 1 did not record event tips.
            db.execute("UPDATE events SET head=''")
        elif version < 5 and session:
            db.execute("UPDATE repositories SET sync_mode='ff-only'")
    expected = snapshot(path)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        if version < 4:
            db.execute("ALTER TABLE settings DROP COLUMN time_zone")
        if version < 3:
            db.execute("DROP TABLE imports")
            db.execute("ALTER TABLE events DROP COLUMN source_id")
            db.execute("ALTER TABLE events DROP COLUMN source_json")
        if version == 1:
            for table, columns in [("repositories", ["remote", "sync_mode", "remote_identity"]),
                                   ("leases", ["error", "pulled_at"]), ("events", ["error", "head"])]:
                for column in columns:
                    db.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
        elif version < 5:
            # The old policy column preceded remote_identity and had a
            # narrower constraint. Keep every reference to repositories.
            for name in ["remote_identity", "sync_mode"]:
                db.execute(f"ALTER TABLE repositories RENAME COLUMN {name} TO old_{name}")
            db.execute("ALTER TABLE repositories ADD COLUMN sync_mode TEXT NOT NULL DEFAULT 'none' "
                       "CHECK(sync_mode IN ('none','ff-only'))")
            db.execute("ALTER TABLE repositories ADD COLUMN remote_identity TEXT NOT NULL DEFAULT ''")
            db.execute("UPDATE repositories SET sync_mode=old_sync_mode,remote_identity=old_remote_identity")
            for name in ["remote_identity", "sync_mode"]:
                db.execute(f"ALTER TABLE repositories DROP COLUMN old_{name}")
        db.execute(f"PRAGMA user_version={version}")
    return expected


class ReferenceMigrationTest(unittest.TestCase):
    client = REFERENCE

    def exercise(self, version, session):
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="schema-") as name:
            root = Path(name)
            seed(root)
            pool = root / "pool"
            path = pool / ".repo-pool-bend/pool.db"

            def call(*args, code=0, report=False):
                p = invoke(root, self.client, "--pool", pool, *args)
                self.assertEqual(p.returncode, code, args[0])
                self.assertFalse(p.stdout if code and not report else p.stderr)
                return json.loads(p.stdout or p.stderr)

            call("pool", "create", root / "server.git", "--sync", "both" if session else "none")
            claim = call("book", "upgrade", "--session", "worker")
            call("resume", "--session", "worker")
            expected = legacy(path, version, session)
            prior = snapshot(path)
            self.assertEqual(prior[0], version)
            sandbox = call("doctor", "--sandbox", "--session", "worker")
            self.assertTrue(sandbox["healthy"])
            if session:
                self.assertEqual(call("room", "--session", "worker")["path"], claim["path"])
            else:
                self.assertEqual(call("room", "--session", "worker", code=3)["error"]["code"], "no_session")
            self.assertTrue(snapshot(path) == prior, "Lookup or sandbox probe migrated a pool")
            backup = root / "backup"
            shutil.copytree(pool, backup, symlinks=True)
            for verb in ["status", "doctor"]:
                current = snapshot(path)
                self.assertTrue(prior == current, "Backup failed to restore the complete original state")
                if verb == "status":
                    data = call(verb)
                    self.assertEqual(data[0]["status"], "claimed")
                elif session:
                    self.assertTrue(call(verb)["healthy"])
                else:
                    data = call(verb, code=4, report=True)
                    self.assertEqual(data["issues"], ["repo-0 claimed unverified_session"])
                observed = snapshot(path)
                self.assertEqual(observed[0], 5)
                self.assertEqual(expected[1], observed[1])
                for table in expected[2]:
                    self.assertTrue(observed[2][table] == expected[2][table], table)
                if session:
                    resumed = call("resume", "--session", "worker")
                    self.assertEqual(resumed["reservation_id"], claim["reservation_id"])
                    self.assertEqual(call("leave", "--session", "worker")["status"], "free")
                else:
                    self.assertEqual(call("leave", "--session", "worker", code=3)["error"]["code"], "no_session")
                    self.assertEqual(call("book", "upgrade", "--session", "worker", code=3)["error"]["code"],
                                     "session_changed")
                pool.rename(root / ("upgraded-" + verb))
                shutil.copytree(backup, pool, symlinks=True)

    def test_manual_lease(self):
        for version in range(1, 6):
            with self.subTest(version=version):
                self.exercise(version, False)

    def test_private_session(self):
        for version in (4, 5):
            with self.subTest(version=version):
                self.exercise(version, True)


class CinchMigrationTest(ReferenceMigrationTest):
    client = CINCH


class RetainedDataTest(PoolCase):
    def test_import_metadata_and_event_sources(self):
        old, doc = clones(self.root)
        self.run_client("book", "setup")
        self.run_client("leave")
        self.run_client("pool", "import", doc, "--repo", "archive", "--root", old,
                        "--sync", "none", "--legacy-stopped", session=None)
        expected = legacy(self.registry, 3, False)
        self.assertEqual(len(expected[2]["imports"]), 1)
        self.assertEqual(len(self.sql("SELECT * FROM events WHERE source_json IS NOT NULL")), 4)
        backup = snapshot(self.registry)
        # Discover the old registry from an external clone before the upgrade.
        proc = invoke(old / "vMaster-2", self.client, "history", "--repo", "archive", "--json")
        self.assertEqual(proc.returncode, 0)
        self.assertFalse(proc.stderr)
        self.assertNotIn("SECRET", proc.stdout)
        self.assertEqual(len(json.loads(proc.stdout)), 4)
        self.assertEqual(backup[0], 3)
        self.assertTrue(snapshot(self.registry) == expected, "Lost import metadata or source events")

    def test_blocked_return_and_time_zone(self):
        self.run_client("pool", "set-sync", "both", session=None)
        self.sql("UPDATE settings SET time_zone='Europe/Madrid'")
        claim = self.run_client("book", "setup")
        draft = self.room / "notes"
        draft.write_text("pending")
        self.run_client("leave", code=4, error="release_blocked")
        expected = legacy(self.registry, 4, True)
        result = invoke(self.root, self.client, "--pool", self.pool, "instructions")
        self.assertEqual(result.returncode, 0)
        self.assertTrue(snapshot(self.registry) == expected, "Lost a blocked lease or its metadata")
        self.assertEqual(self.sql("SELECT reservation_id,state,operation,error FROM leases"),
                         [(claim["reservation_id"], "blocked", "release", "dirty_checkout")])
        self.assertEqual(draft.read_text(), "pending")
        draft.unlink()
        self.assertEqual(self.run_client("retry")["status"], "free")
        self.assertEqual(self.events()[-2:], ["release_started", "released"])


class ReferenceRetainedDataTest(RetainedDataTest):
    client = REFERENCE


class InterruptedMigrationTest(PoolCase):
    def pause_upgrade(self):
        return self.paused_client(["resume"], {"CINCH_TEST_REGISTRY": str(self.registry),
                                             "CINCH_TEST_STATEMENT": "BEGIN IMMEDIATE",
                                             "CINCH_TEST_COMMIT": "1"}, before=True)

    def test_recheck_version_under_writer(self):
        claim = self.run_client("book", "upgrade")
        expected = legacy(self.registry, 4, True)
        with self.pause_upgrade() as first:
            self.run_client("status", session=None)
            self.assertTrue(snapshot(self.registry) == expected)
            first.send_signal(signal.SIGCONT)
            out, err = first.communicate(timeout=10)
        self.assertEqual(first.returncode, 0)
        self.assertFalse(err)
        self.assertEqual(json.loads(out)["path"], claim["path"])
        self.assertEqual(self.sql("SELECT reservation_id FROM sessions"), [(claim["reservation_id"],)])
        self.assertEqual(snapshot(self.registry)[:2], expected[:2])
        self.assertEqual(self.events(), ["claim_started", "claimed", "heartbeat"])

    def test_refuse_newer_registry_under_writer(self):
        self.run_client("book", "upgrade")
        legacy(self.registry, 4, True)
        with self.pause_upgrade() as first:
            self.sql("PRAGMA user_version=6")
            prior = snapshot(self.registry)
            first.send_signal(signal.SIGCONT)
            out, err = first.communicate(timeout=10)
        self.assertEqual(first.returncode, 2)
        self.assertFalse(out)
        self.assertEqual(json.loads(err)["error"]["code"], "pool_not_found")
        self.assertTrue(snapshot(self.registry) == prior)

    def interrupted(self, statement, before):
        claim = self.run_client("book", "upgrade")
        expected = legacy(self.registry, 4, True)
        prior = snapshot(self.registry)
        self.kill_at_boundary(["resume"], {"CINCH_TEST_REGISTRY": str(self.registry),
                                           "CINCH_TEST_COMMIT": "1",
                                           "CINCH_TEST_STATEMENT": statement}, before)
        applied = not before and statement == "COMMIT"
        self.assertTrue(snapshot(self.registry) == (expected if applied else prior),
                        "Interruption left a partial migration")
        self.assertEqual(self.run_client("resume")["reservation_id"], claim["reservation_id"])
        self.assertEqual(snapshot(self.registry)[0], 5)
        self.assertEqual(self.run_client("leave")["status"], "free")

    def test_interrupted_in_alter(self):
        self.interrupted("ALTER TABLE repositories DROP COLUMN previous_mode", False)

    def test_interrupted_before_commit(self):
        self.interrupted("COMMIT", True)

    def test_interrupted_after_commit(self):
        self.interrupted("COMMIT", False)

    def test_refuse_changed_default_within_quoted_literal(self):
        self.run_client("book", "upgrade")
        legacy(self.registry, 4, True)
        self.sql("ALTER TABLE settings DROP COLUMN time_zone")
        self.sql("ALTER TABLE settings ADD COLUMN time_zone TEXT NOT NULL DEFAULT 'U TC'")
        self.sql("UPDATE settings SET time_zone='UTC'")
        prior = snapshot(self.registry)
        self.run_client("status", session=None, code=2, error="pool_not_found")
        self.assertTrue(snapshot(self.registry) == prior)

    def test_refuse_an_unknown_legacy_policy_constraint(self):
        self.run_client("book", "upgrade")
        legacy(self.registry, 4, True)
        with closing(sqlite3.connect(self.registry)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("ALTER TABLE repositories DROP COLUMN sync_mode")
            db.execute("ALTER TABLE repositories DROP COLUMN remote_identity")
            db.execute("ALTER TABLE repositories ADD COLUMN sync_mode TEXT NOT NULL DEFAULT 'none'")
            db.execute("ALTER TABLE repositories ADD COLUMN remote_identity TEXT NOT NULL DEFAULT ''")
        prior = snapshot(self.registry)
        self.run_client("status", session=None, code=2, error="pool_not_found")
        self.assertTrue(snapshot(self.registry) == prior)

    def test_current_version_cannot_hide_a_legacy_layout(self):
        self.run_client("book", "upgrade")
        legacy(self.registry, 4, True)
        self.sql("PRAGMA user_version=5")
        prior = snapshot(self.registry)
        self.run_client("resume", code=2, error="pool_not_found")
        self.assertTrue(snapshot(self.registry) == prior)

    def test_refuse_newer_registry_without_checkpointing_its_wal(self):
        self.run_client("book", "upgrade")
        legacy(self.registry, 4, True)
        # Exit with committed frames still in the WAL. Opening the normal
        # connection just to read the version can checkpoint them on close.
        subprocess.run([sys.executable, "-c",
                        "import sqlite3,sys,os; db=sqlite3.connect(sys.argv[1]); "
                        "db.execute('PRAGMA wal_autocheckpoint=0'); "
                        "db.execute('PRAGMA user_version=6'); os._exit(0)", self.registry],
                       cwd=self.root, env=environment(self.root), check=True, timeout=10)

        def files():
            return {p.name: (p.stat().st_ctime_ns, p.read_bytes()) for p in self.meta.glob("pool.db*")}

        before = files()
        self.assertIn("pool.db-wal", before)
        for command, session in [("status", None), ("room", "alice"), ("resume", "alice")]:
            self.run_client(command, session=session, code=2, error="pool_not_found")
            self.assertTrue(files() == before, "Modified a registry with an unsupported version in its WAL")

    def test_refuse_trigger_on_migrated_table(self):
        self.run_client("book", "upgrade")
        legacy(self.registry, 4, True)
        self.sql("CREATE TRIGGER unwanted AFTER UPDATE ON repositories "
                 "BEGIN DELETE FROM events; END")
        prior = snapshot(self.registry)
        self.run_client("status", session=None, code=2, error="pool_not_found")
        self.assertTrue(snapshot(self.registry) == prior)

    def test_rollback_if_legacy_table_lacks_a_required_constraint(self):
        self.run_client("book", "upgrade")
        legacy(self.registry, 3, False)
        # Keep names and column order while stripping keys and constraints.
        self.sql("CREATE TABLE staging AS SELECT * FROM imports")
        with closing(sqlite3.connect(self.registry)) as db, db:
            db.execute("DROP TABLE imports")
            db.execute("ALTER TABLE staging RENAME TO imports")
        prior = snapshot(self.registry)
        self.run_client("status", session=None, code=2, error="pool_not_found")
        self.assertTrue(snapshot(self.registry) == prior)

    def test_no_publication_table_created_when_migrating_older_pool(self):
        self.run_client("book", "upgrade")
        self.sql("DROP TABLE pending_rooms")
        expected = legacy(self.registry, 3, False)
        self.run_client("status", session=None)
        self.assertTrue(snapshot(self.registry) == expected)

    def test_refuse_incompatible_optional_table(self):
        self.run_client("book", "upgrade")
        legacy(self.registry, 4, True)
        self.sql("ALTER TABLE sessions DROP COLUMN token")
        prior = snapshot(self.registry)
        self.run_client("status", session=None, code=2, error="pool_not_found")
        self.assertTrue(snapshot(self.registry) == prior)

    def test_refuse_version_or_layout_without_writes(self):
        for version in (0, 6, 1, 4):
            with self.subTest(version=version):
                self.sql(f"PRAGMA user_version={version}")
                def files():
                    return {p.name: p.read_bytes() for p in self.meta.iterdir() if p.is_file()}
                prior = files()
                self.run_client("status", session=None, code=2, error="pool_not_found")
                self.assertTrue(files() == prior, "Changed files on an unsupported layout")


if __name__ == "__main__":
    unittest.main()
