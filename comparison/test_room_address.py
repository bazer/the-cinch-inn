"""Read the configured fetch URL locally. Never contact a remote server."""

import json
import unittest

from compare import REFERENCE, invoke
from pool_case import PoolCase
from test_booking_terminal import tty


class AddressTest(PoolCase):
    def setUp(self):
        super().setUp()
        self.clone = self.root / "external"
        self.git("clone", "--no-local", "-o", "upstream", self.root / "server.git", self.clone)

    def enroll(self, bound=False):
        args = [] if bound else ["--sync", "none"]
        self.run_client("pool", "register", self.clone, "--repo", "backend",
                        "--remote", "upstream", *args, session=None)
        if bound:
            self.run_client("pool", "set-sync", "none", "--repo", "backend", session=None)
        self.run_client("book", "Task", "--repo", "backend")

    def change(self, value):
        self.git("-C", self.clone, "remote", "set-url", "upstream", value)

    def check_name(self, expected):
        result = self.run_client("room", "--json")
        [(token,)] = self.sql("SELECT token FROM leases WHERE checkout='external'")
        self.assertFalse(any(value in json.dumps(result) for value in ("SECRET", "github.com", token)))
        self.assertEqual(result["repository"], expected)

    def test_local_repository_uses_only_complete_github_addresses(self):
        self.enroll()
        before = self.events()
        for url, expected in [
            ("https://github.com/Org-1/My.repo.git", "Org-1/My.repo"),
            ("http://github.com/a/.github", "a/.github"),
            ("git@github.com:org/test_repo.git", "org/test_repo"),
            ("ssh://git@github.com/org/test/", "org/test"),
            ("ssh://github.com/org/test.git/", "org/test"),
            ("git://github.com/org/project.git.git", "org/project.git"),
        ]:
            with self.subTest(expected=expected):
                self.change(url)
                self.check_name(expected)
        self.git("-C", self.clone, "remote", "remove", "upstream")
        self.check_name("backend")
        self.assertEqual(self.events(), before)

    def test_untrusted_or_oversized_address_falls_back_to_the_registered_name(self):
        self.enroll()
        for index, value in enumerate([
            "https://example.invalid/org/repo", "https://SECRET@github.com/org/repo",
            "https://github.com.evil/org/repo", "https://github.com/org/repo?SECRET",
            "https://github.com/org/repo#SECRET", "https://github.com/org/repo/SECRET",
            "https://github.com/org/..", "git@github.com:/org/repo", "https://github.com//repo",
            "https://github.com/org//repo", "https://github.com/org/repo//",
            "https://github.com/-org/repo", "https://github.com/org-/repo",
            "https://github.com/o--rg/repo", "https://github.com/o_rg/repo",
            "https://github.com/" + "o" * 40 + "/project", "https://github.com/org/" + "p" * 101,
            "https://github.com/org/" + "p" * 60000,
        ]):
            with self.subTest(case=index):
                self.change(value)
                self.check_name("backend")

    def test_binding_verification_limits_git_output_including_newline(self):
        self.change("https://github.com/org/project.git")
        self.enroll(bound=True)
        url = "https://{}@github.com/org/project.git"
        # Userinfo is private and does not change the repository identity.
        padding = "a" * (511 - len(url.format("")))
        self.change(url.format(padding))
        self.check_name("backend")
        self.change(url.format(padding + "a"))
        self.run_client("room", "--path", code=4, error="remote_changed")

    def test_control_characters_in_path_require_json(self):
        self.enroll()
        before = self.events()
        lookup = [self.client, "--pool", self.pool, "room", "--session", "alice"]
        for char in "\n\r\x1b\u0085\u061c\u200e\u200f\u2028\u2029\u202e":
            with self.subTest(control=ord(char)):
                path = self.root / ("SECRETroom" + char)
                self.clone.rename(path)
                try:
                    self.sql("UPDATE checkouts SET path=? WHERE name='external'", (str(path),))
                    result = invoke(self.root, *lookup, "--path")
                    self.assertEqual((result.returncode, result.stdout), (4, ""))
                    self.assertEqual(json.loads(result.stderr)["error"]["code"], "unsafe_path")
                    self.assertIn("--json", result.stderr)
                    self.assertNotIn("SECRET", result.stderr)
                    self.assertEqual(self.run_client("room", "--json")["path"], str(path))
                    screen = tty(self.root, lookup, 0)
                    self.assertIn("Use room --json for the exact path.", screen)
                    self.assertNotIn("SECRET", screen)
                finally:
                    path.rename(self.clone)
                    self.sql("UPDATE checkouts SET path=? WHERE name='external'", (str(self.clone),))
        self.assertEqual(self.events(), before)

    def test_branch_lookup_failure_is_distinct_from_a_detached_head(self):
        self.enroll()
        self.git("-C", self.clone, "switch", "--detach")
        self.assertIsNone(self.run_client("room")["branch"])
        self.git("-C", self.clone, "tag", "preview")
        self.git("-C", self.clone, "symbolic-ref", "HEAD", "refs/tags/preview")
        for flag in ("--json", "--path"):
            self.run_client("room", flag, code=4, error="branch_unavailable")
        head = self.clone / ".git/HEAD"
        head.rename(head.with_name("saved-head"))
        self.run_client("room", code=4, error="binding_invalid")

    def test_bound_repository_checks_the_address_even_for_path_only(self):
        self.change("https://github.com/org/project.git")
        self.enroll(bound=True)
        self.check_name("org/project")
        screen = tty(self.root, [self.client, "--pool", self.pool, "room", "--session", "alice"], 0)
        self.assertEqual(screen, f"external  org/project  main\n{self.clone}\n")
        self.change("https://user:SECRET@github.com/org/project.git")
        self.check_name("backend")
        self.change("https://user:SECRET@github.com/org/unrelated.git")
        for flag in ["--json", "--path"]:
            result = invoke(self.root, self.client, "--pool", self.pool, "room", flag, "--session", "alice")
            self.assertEqual((result.returncode, result.stdout), (4, ""))
            self.assertEqual(json.loads(result.stderr)["error"]["code"], "remote_changed")
            for value in ("SECRET", "github.com", "unrelated"):
                self.assertNotIn(value, result.stderr)


class CinchAddressTest(PoolCase):
    def test_reservation_token_inside_an_otherwise_public_address_is_private(self):
        external = self.root / "private"
        self.git("clone", "--no-local", self.root / "server.git", external)
        self.run_client("pool", "register", external, "--repo", "other", "--sync", "none", session=None)
        self.run_client("book", "Task", "--repo", "other")
        [(token,)] = self.sql("SELECT token FROM sessions")
        self.git("-C", external, "remote", "set-url", "origin", "https://github.com/org/project-" + token)
        result = self.run_client("room")
        self.assertTrue(result["repository"] == "[private]")
        self.assertFalse(token in json.dumps(result))

    def test_multiple_fetch_urls_do_not_select_a_public_name(self):
        self.run_client("book", "Task")
        self.git("remote", "set-url", "--add", "origin", "https://github.com/org/extra.git")
        result = self.run_client("room", code=4, error="remote_changed")
        self.assertNotIn("extra", json.dumps(result))


class ReferenceAddressTest(AddressTest):
    client = REFERENCE


if __name__ == "__main__":
    unittest.main()
