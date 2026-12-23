"""Compare help, usage validation and the no-pool command paths."""

import json
from pathlib import Path
import re
import tempfile
import unittest

from compare import CINCH, REFERENCE, invoke


TOPICS = ["book", "room", "resume", "leave", "retry", "status", "history", "doctor",
          "pool", "pool create", "pool expand", "pool register", "pool import", "pool set-sync",
          "maintenance", "maintenance remove", "instructions"]


class HelpTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="cinch-help-", dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def call(self, cli, *args, code=0):
        proc = invoke(self.root, cli, *args)
        self.assertEqual(proc.returncode, code, args)
        self.assertEqual(proc.stdout if code else proc.stderr, "")
        text = proc.stderr if code else proc.stdout
        self.assertNotIn("SECRET", text)
        self.assertFalse(list(self.root.iterdir()))
        return text.replace("git inn ", "git cinch ") if cli == REFERENCE else text

    def test_command_catalog(self):
        index = self.call(CINCH, "help", "commands")
        self.assertEqual(index, self.call(REFERENCE, "help", "commands"))
        self.assertNotIn("git inn", index)
        summary = self.call(CINCH, "help")
        self.assertLessEqual(len(summary.splitlines()), 24)
        self.assertLessEqual(max(map(len, summary.splitlines())), 80)
        for args in [[], ["-h"], ["--help"], ["--pool", "missing"], ["help", "--help"]]:
            self.assertEqual(self.call(CINCH, *args), summary)
        self.assertIn("private pools", summary)
        self.assertIn("git cinch help pool create", self.call(CINCH, "help", "help"))

    def test_each_page_and_context(self):
        def signature(text):
            return text.splitlines()[0], re.findall(r"^  (--[a-z-]+(?: [A-Z_]+)?) ", text, re.M)

        for topic in TOPICS:
            with self.subTest(topic=topic):
                words = topic.split()
                page = self.call(CINCH, "help", *words)
                self.assertEqual(signature(page), signature(self.call(REFERENCE, "help", *words)))
                self.assertIn("git cinch " + topic, page)
                self.assertNotIn("git inn", page)
                for args in [[*words, "-h"], ["--help", *words, "SECRET"],
                             ["--pool", "missing", *words, "-h", "--json"]]:
                    # The second word after pool or maintenance names a subcommand.
                    if topic in ("pool", "maintenance") and "SECRET" in args:
                        continue
                    self.assertEqual(page, self.call(CINCH, *args))
        self.assertIn("repeat the same task with the same session", self.call(CINCH, "help", "book"))
        self.assertIn("verify ownership before running git cinch resume", self.call(CINCH, "help", "room"))
        self.assertIn("retry with the original session", self.call(CINCH, "help", "retry"))
        self.assertIn("A stale heartbeat never releases a room.", self.call(CINCH, "status", "-h"))
        self.assertIn("Subcommands", self.call(CINCH, "pool", "-h"))
        self.assertIn("maintenance remove ROOM REF TIP", self.call(CINCH, "help", "maintenance", "remove"))

    def test_invalid_commands_take_precedence_over_a_broken_marker(self):
        cases = [
            ["doctor", "--session", "SECRET"], ["room", "--path", "--json"],
            ["book", "SECRET"], ["room"], ["status", "bad/name", "--watch"],
            ["history", "bad/name"], ["history", "--before", "0"],
            ["status", "--table", "--json"], ["status", "--width", "12"],
            ["pool", "import", "test"], ["pool", "register", "missing"],
            ["pool", "create", "local", "00001"], ["pool", "expand", "to", "1001"],
            ["pool", "expand", "to", "1", "--source", "seed#SECRET"],
            ["pool", "expand", "to", "2", "--source", "https://SECRET@example.invalid/test"],
            ["maintenance", "remove", "--apply"], ["maintenance", "remove", "--json"],
            ["maintenance", "remove", "bad/name", "branch"],
        ]
        for cli in [REFERENCE, CINCH]:
            cwd = self.root / cli.name
            self.assertEqual(invoke(self.root, "git", "init", "-q", "-b", "main", cwd).returncode, 0)
            marker = cwd / ".git/repo-pool-bend.db"
            marker.write_bytes(b"broken marker")
            marker.chmod(0o600)
            before = marker.stat().st_ctime_ns
            messages = []
            for args in cases:
                with self.subTest(cli=cli.name, args=args):
                    result = invoke(cwd, cli, *args)
                    self.assertEqual((result.returncode, result.stdout), (2, ""))
                    self.assertNotIn("SECRET", result.stderr)
                    problem = json.loads(result.stderr)["error"]
                    self.assertEqual(problem["code"], "usage")
                    message = problem["message"].replace("git inn ", "git cinch ")
                    if "--source" in args:
                        # Cinch disables HTTP helpers, so it omits that suggestion.
                        warning = "Supply a source without credentials, query or fragment."
                        hint = " Use a Git credential helper." if cli == REFERENCE else ""
                        self.assertEqual(message, warning + hint)
                        message = warning
                    messages.append(message)
            self.assertEqual(marker.read_bytes(), b"broken marker")
            self.assertEqual(marker.stat().st_ctime_ns, before)
            self.assertEqual(list(marker.parent.glob(marker.name + "*")), [marker])
            if cli == REFERENCE:
                expected = messages
            else:
                self.assertEqual(messages, expected)

    def test_usage_precedence_and_suggestions(self):
        for args in [
            ["boook"], ["boko"], ["boak"], ["bok"], ["help", "boook"], ["help", "SECRET"],
            ["pool", "creat"], ["pool", "SECRET"], ["maintenance", "remov"],
            ["unknown", "--help"], ["--json"], ["--version", "extra"], ["--version", "-h"],
            ["--pool", "missing", "--version"], ["help", "book", "--json"], ["room", "--path", "-h"],
            ["book"], ["book", "  "], ["book", "task", "extra"], ["book", "--owner", "SECRET"],
            ["book", "SECRET", "--session", "-h"], ["book", "SECRET", "--token=SECRET"],
            ["pool", "set-sync", "ff-only"], ["pool", "expand", "to"], ["pool", "register"],
            ["pool", "create", "SECRET", "--sync", "invalid"], ["pool", "import", "test"],
            ["status", "bad/name"], ["history", "a", "b"], ["doctor", "--session", "SECRET"],
            ["room", "list"], ["room", "--path", "--json"], ["instructions", "--json"],
            ["--json", "book", "SECRET", "--json"], ["book", "SECRET", "--repo", "auto"],
        ]:
            with self.subTest(args=args):
                expected = json.loads(self.call(REFERENCE, *args, code=2))
                self.assertEqual(json.loads(self.call(CINCH, *args, code=2)), expected)


if __name__ == "__main__":
    unittest.main()
