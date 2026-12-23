"""Common CLI checks and a positive and negative control for future stages."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from ci_tests import select, shard
from compare import (CINCH, REFERENCE, compare, invoke, lifecycle, normalize,
                     require, seed, verify_reference)


def preview(cli, command):
    with tempfile.TemporaryDirectory() as home:
        trace = {}

        def step(name, *args, code=0):
            proc = invoke(home, cli, *args)
            require(proc.returncode == code, f"{name} returned wrong exit status")
            require(not (proc.stdout if code else proc.stderr), f"{name} used wrong stream")
            trace[name] = {"exit": proc.returncode, "stdout": proc.stdout,
                           "stderr": json.loads(proc.stderr) if code else ""}
            return proc.stdout

        # Build identity and help copy differ. Check the common command surface.
        version = step("version", "--version")
        details = step("details", "--version", "--details")
        require(details.startswith(version), "details")
        for key in ["version", "details"]:
            result = trace[key]["stdout"]
            header, *fields = result.splitlines()
            require(header.startswith(f"git-{command} ") and result.endswith("\n"), key)
            require(all(line.partition(" ")[2] for line in fields), "missing build value")
            trace[key]["stdout"] = [field.split()[0] for field in fields
                                    if field.startswith("schema ")]
        for args in [("help",), ("-h",), ("help", "commands")]:
            key = " ".join(args)
            help_text = step(key, *args)
            require(f"git {command}" in help_text, "wrong executable in help")
            trace[key]["stdout"] = sorted({line.split()[0] for line in help_text.splitlines()
                                           if line.startswith(("  help ", "  --version"))})
        step("version usage", "--version", "extra", code=2)
        return normalize(trace, home, command)


class ComparisonTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        verify_reference()

    def test_shards_cover_each_case_once(self):
        cases = [f"example.Case.test_{i}" for i in range(20)] + [
            "example.Case.test_reference", "example.Case.test_commands_through_git",
            "example.Case.test_booking_and_return",
        ]
        for count in (1, 5, 6, 7, 23):
            groups = [shard(cases, i, count) for i in range(count)]
            self.assertTrue(all(groups))
            self.assertCountEqual([case for group in groups for case in group], cases)
            self.assertEqual(groups, [shard(cases[::-1], i, count) for i in range(count)])
        self.assertCountEqual([shard(cases, i, 3)[0] for i in range(3)], cases[-3:])
        # A long scenario leaves the other runner free to take several short cases.
        mixed = cases[:5] + [cases[-1]]
        self.assertEqual(shard(mixed, 0, 2), [cases[-1]])
        self.assertEqual(shard(mixed, 1, 2), cases[:5])
        reference = ["example.ReferenceTest.test_first", "other.ReferenceTest.test_second"]
        suite = cases + reference
        self.assertEqual(select(suite, None), suite)
        self.assertEqual(select(suite, "reference"), reference)
        self.assertEqual(select(suite, "client"), cases)
        for index, count in [(-1, 1), (0, 0), (1, 1), (0, 24)]:
            with self.assertRaises(ValueError):
                shard(cases, index, count)

    def test_seed_objects_are_independent(self):
        with tempfile.TemporaryDirectory() as home:
            root = Path(home)
            seed(root)
            server = root / "server.git/objects"
            self.assertFalse((server / "info/alternates").exists())
            objects = list((root / "seed/.git/objects").glob("??/*"))
            self.assertTrue(objects)
            for obj in objects:
                self.assertFalse(obj.samefile(server / obj.parent.name / obj.name))

    def test_common_commands(self):
        compare(preview(REFERENCE, "inn"), preview(CINCH, "cinch"))

    def test_lifecycle_controls(self):
        # Independent runs exercise the normalizer without claiming Cinch parity.
        expected = lifecycle(REFERENCE, "inn", history=True)
        actual = lifecycle(REFERENCE, "inn", history=True)
        compare(expected, actual)

        changed = deepcopy(actual)
        changed["resume"]["stdout"]["reservation_id"] = actual["rebook"]["stdout"]["reservation_id"]
        with self.assertRaisesRegex(AssertionError, "resume differs on stdout"):
            compare(expected, changed)

        changed = deepcopy(actual)
        changed["history"]["stdout"].reverse()
        with self.assertRaisesRegex(AssertionError, "history differs on stdout"):
            compare(expected, changed)

        changed = deepcopy(actual)
        changed["foreign"]["stderr"]["error"]["code"] = "busy"
        with self.assertRaisesRegex(AssertionError, "foreign differs on stderr"):
            compare(expected, changed)

        changed = deepcopy(actual)
        changed["blocked"]["exit"] = 0
        with self.assertRaisesRegex(AssertionError, "blocked differs on exit"):
            compare(expected, changed)

    def test_identity_across_commands(self):
        def records(first, second):
            return normalize({"book": {"reservation_id": first},
                              "repeat": {"reservation_id": second}}, "/tmp", "inn")

        self.assertEqual(records("aaa", "aaa"), records("bbb", "bbb"))
        self.assertNotEqual(records("aaa", "aaa"), records("bbb", "ccc"))
        early, late = "2026-01-01T10:00:00.001Z", "2026-01-01T10:00:00.002Z"
        times = {"claimed_at": early, "updated_at": late}
        swapped = dict(reversed(times.items()))
        self.assertEqual(normalize({"book": times}, "/tmp", "inn"),
                         normalize({"book": swapped}, "/tmp", "inn"))
        with self.assertRaisesRegex(AssertionError, "credential"):
            normalize({"error": {"token": "private"}}, "/tmp", "inn")


if __name__ == "__main__":
    unittest.main()
