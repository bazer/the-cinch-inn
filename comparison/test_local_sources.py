"""Qualify local Git transports using an independent workspace for each client."""

from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from compare import CINCH, REFERENCE, invoke, seed


class LocalSourceTest(unittest.TestCase):
    client = CINCH

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="cinch local ✓ ", dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        seed(self.root)
        self.pool = self.root / "pool"
        self.server = self.root / "server.git"
        self.work = self.root / "seed"
        self.room = self.pool / "repo-0"
        self.registry = self.pool / ".repo-pool-bend/pool.db"

    def command(self, *args, status=0):
        session = [] if args[0] == "pool" else ["--session", "worker"]
        result = invoke(self.root, self.client, "--pool", self.pool, *args, *session, "--json")
        self.assertEqual(result.returncode, status, args[0])
        diagnostic = status and args[0] != "doctor"
        self.assertEqual(result.stdout if diagnostic else result.stderr, "")
        for value in ["SECRET", "file://"]:
            self.assertNotIn(value, result.stdout + result.stderr)
        return json.loads(result.stdout or result.stderr)

    def git(self, path, *args):
        result = invoke(self.root, "git", "-C", path, *args)
        self.assertEqual(result.returncode, 0)
        return result.stdout.strip()

    def advance(self):
        self.git(self.work, "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                 "commit", "-qm", "Second", "--allow-empty")
        self.git(self.work, "push", "-q", self.server, "main")
        return self.git(self.work, "rev-parse", "HEAD")

    def lifecycle(self, source, expected):
        self.command("pool", "create", source, "--repo", "backend", "--sync", "both")
        digest = hashlib.sha256(expected.encode()).hexdigest()
        with closing(sqlite3.connect(self.registry)) as db:
            self.assertEqual(db.execute("SELECT remote_identity FROM repositories").fetchall(), [(digest,)])
        self.assertEqual(self.git(self.room, "remote", "get-url", "origin"), expected)
        self.command("pool", "expand", "to", "2")
        self.command("pool", "expand", "to", "3", "--source", source)
        for index in range(3):
            room = self.pool / f"repo-{index}"
            self.assertEqual(self.git(room, "remote", "get-url", "origin"), expected)
        result = self.command("doctor", "--sandbox", "--probe-remote")
        remote = [c["status"] for c in result["checks"] if c["capability"] == "remote"]
        self.assertEqual(remote, ["ok"] * 3)
        tip = self.advance()
        self.assertEqual(self.command("book", "Work")["state"], "claimed")
        self.assertEqual(self.git(self.room, "rev-parse", "HEAD"), tip)
        self.assertEqual(self.command("room")["repository"], "backend")
        self.assertEqual(self.command("leave")["status"], "free")

    def test_file_uri_with_encoded_spaces_and_unicode(self):
        self.lifecycle(self.server.as_uri(), self.server.as_uri())

    def test_file_uri_with_localhost(self):
        source = self.server.as_uri().replace("file:///", "file://localhost/")
        self.lifecycle(source, source)

    def test_file_uri_with_escaped_delimiters(self):
        self.server = self.server.rename(self.root / "server @#?+%.git")
        self.lifecycle(self.server.as_uri(), self.server.as_uri())

    def test_explicit_and_saved_sources_use_the_same_url(self):
        alias = self.server.as_uri().replace("file:///", "file://localhost/")
        self.command("pool", "create", self.server.as_uri(), "--sync", "none")
        issue = self.command("pool", "expand", "to", "2", "--source", alias, status=2)
        self.assertEqual(issue["error"]["code"], "remote_mismatch")
        self.assertFalse((self.pool / "repo-1").exists())
        self.command("pool", "expand", "to", "2")
        self.assertEqual(self.git(self.pool / "repo-1", "remote", "get-url", "origin"), self.server.as_uri())

    def test_working_directory_changes_are_not_copied(self):
        (self.work / "private.txt").write_text("private work")
        self.command("pool", "create", self.work.as_uri(), "--sync", "none")
        self.assertFalse((self.room / "private.txt").exists())
        self.assertTrue((self.work / "private.txt").is_file())
        self.assertEqual(self.git(self.room, "rev-parse", "HEAD"), self.git(self.work, "rev-parse", "HEAD"))

    def test_checkout_as_source(self):
        self.lifecycle("seed", str(self.work))

    def offline_expansion(self, source):
        self.command("pool", "create", source, "--repo", "app")
        offline = self.server.rename(self.root / "offline.git")
        # A retry at the current total does not need to clone.
        self.command("pool", "create", source, "--repo", "app")
        add = ("pool", "create", source, "--repo", "second")
        expand = ("pool", "expand", "to", "2", "--repo", "app")
        for words in [add, expand, (*expand, "--source", source)]:
            error = self.command(*words, status=4)["error"]
            self.assertEqual(error["code"], "clone_failed")
            self.assertEqual(error["details"]["path"], str(self.pool / "repo-1"))
            self.assertFalse((self.pool / "repo-1").exists())
        repos = self.command("pool")["repositories"]
        self.assertEqual([(r["name"], len(r["rooms"])) for r in repos], [("app", 1), ("second", 0)])
        offline.rename(self.server)
        self.command(*add)
        self.command(*expand, "--source", source)
        for name in ("repo-0", "repo-1", "repo-2"):
            self.assertEqual(self.git(self.pool / name, "remote", "get-url", "origin"), source)

    def test_expansion_recovers_after_file_url_returns(self):
        self.offline_expansion(self.server.as_uri())

    def test_expansion_recovers_after_local_path_returns(self):
        self.offline_expansion(str(self.server))

    def test_offline_file_url_keeps_the_lease_and_retries_the_fetch(self):
        self.command("pool", "create", self.server.as_uri())
        offline = self.server.rename(self.root / "offline.git")
        report = self.command("doctor", "--sandbox", "--probe-remote", status=4)
        self.assertFalse(report["healthy"])
        error = self.command("book", "Task", status=4)["error"]
        self.assertEqual(error["code"], "claim_blocked")
        self.assertEqual(error["details"]["reason"], "fetch_failed")
        offline.rename(self.server)
        tip = self.advance()
        lease = self.command("retry")
        self.assertEqual(lease["reservation_id"], error["details"]["reservation"]["reservation_id"])
        self.assertEqual(self.git(self.room, "rev-parse", "HEAD"), tip)
        self.assertEqual(self.command("leave")["status"], "free")

    def test_file_uri_cannot_be_substituted_for_a_path(self):
        self.command("pool", "create", self.server)
        issue = self.command("pool", "expand", "to", "2", "--source", self.server.as_uri(), status=2)
        self.assertEqual(issue["error"]["code"], "remote_mismatch")
        self.assertFalse((self.pool / "repo-1").exists())


class ReferenceLocalSourceTest(LocalSourceTest):
    client = REFERENCE


class PreviewLocalSourceTest(unittest.TestCase):
    def test_bound_file_url_cannot_be_redirected_by_a_new_symlink(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as name:
            root = Path(name)
            seed(root)
            url = root / "server.git"
            pool = root / "pool"
            result = invoke(root, CINCH, "--pool", pool, "pool", "create", url.as_uri())
            self.assertEqual(result.returncode, 0)
            moved = url.rename(root / "moved.git")
            url.symlink_to(moved)
            result = invoke(root, CINCH, "--pool", pool, "book", "Task", "--session", "worker")
            self.assertEqual((result.returncode, result.stdout), (4, ""))
            self.assertEqual(json.loads(result.stderr)["error"]["details"]["reason"], "fetch_failed")
            result = invoke(root, CINCH, "--pool", pool, "pool", "expand", "to", "2")
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stderr)["error"]["code"], "source_required")
            self.assertFalse((pool / "repo-1").exists())
            url.unlink()
            moved.rename(url)
            result = invoke(root, CINCH, "--pool", pool, "retry", "--session", "worker")
            self.assertEqual(result.returncode, 0)

    def test_invalid_urls_do_not_add_bindings_to_an_existing_pool(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as name:
            root = Path(name)
            seed(root)
            pool = root / "pool"
            server = root / "server.git"
            args = [CINCH, "--pool", pool, "pool", "create"]
            self.assertEqual(invoke(root, *args, server).returncode, 0)
            for leaf in ["%zz", "\x1b", "\u0085", "\u202e"]:
                with self.subTest(suffix=ord(leaf[-1])):
                    # A directory really exists here. A missing source would also
                    # fail the clone, but might leave an unwanted registration.
                    target = server.rename(root / ("SECRET" + leaf))
                    try:
                        url = target.as_uri().replace("%25zz", "%zz")
                        result = invoke(root, *args, url, "--repo", "bad")
                        self.assertEqual((result.returncode, result.stdout), (4, ""))
                        self.assertNotIn("SECRET", result.stderr)
                        report = invoke(root, CINCH, "--pool", pool, "pool", "--json")
                        self.assertEqual([r["name"] for r in json.loads(report.stdout)["repositories"]], ["server"])
                        self.assertFalse((pool / "repo-1").exists())
                    finally:
                        target.rename(server)

    def test_refuse_nonlocal_or_ambiguous_file_url(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as name:
            root = Path(name)
            seed(root)
            url = (root / "server.git").as_uri()
            alias = root / "alias.git"
            alias.symlink_to(root / "server.git")
            pool = root / "pool"
            for bad in [url.replace("file://", "file://other.invalid"), url + "%00SECRET",
                        url + "%0aSECRET", url + "%zz", alias.as_uri(), "file:///tmp/../etc",
                        "file:///etc", "file://localhost/etc"]:
                result = invoke(root, CINCH, "--pool", pool, "pool", "create", bad, "--repo", "backend")
                self.assertEqual((result.returncode, result.stdout), (4, ""))
                self.assertEqual(json.loads(result.stderr)["error"]["code"], "clone_failed")
                self.assertNotIn("SECRET", result.stderr)
                self.assertNotIn(bad, result.stderr)
                self.assertFalse(pool.exists())


if __name__ == "__main__":
    unittest.main()
