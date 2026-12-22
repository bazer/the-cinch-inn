"""Check published measurements against their raw observations and tables."""

from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import unittest

from bench_report import tables

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "comparison/results"


def load(name):
    return json.loads((RESULTS / f"{name}.json").read_text())


class PublishedResults(unittest.TestCase):
    def test_tables(self):
        build, runtime, sources = load("build"), load("runtime"), load("sources")
        self.assertEqual(build["count"], 3)
        self.assertEqual(runtime["sizes"], [1, 6, 24])
        self.assertEqual((runtime["count"], runtime["warmup"]), (30, 3))
        self.assertTrue(all(row["ns"] > 0 for row in build["samples"] + runtime["samples"]))
        self.assertTrue(all(row["max_rss_kib"] > 0 for row in build["samples"]))
        report = (ROOT / "docs/comparison.md").read_text()
        for revision in build["revisions"].values():
            self.assertIn(revision, report)
        for table in tables(build, runtime, sources).split("\n\n"):
            self.assertIn(table, report)

    def test_workflow_intervals(self):
        report = (ROOT / "docs/comparison.md").read_text()
        runs = load("ci")
        self.assertEqual(len(runs), 4)
        for failed, passed in zip(runs[::2], runs[1::2], strict=True):
            self.assertEqual((failed["conclusion"], passed["conclusion"]), ("failure", "success"))
            self.assertEqual(failed["workflowName"], passed["workflowName"])
            for job in (failed, passed):
                self.assertEqual(job["event"], "pull_request")
                self.assertIn(job["url"], report)
            start = datetime.fromisoformat(failed["updatedAt"])
            for end in ("createdAt", "updatedAt"):
                delta = datetime.fromisoformat(passed[end]) - start
                self.assertGreater(delta.total_seconds(), 0)
                minutes, seconds = divmod(int(delta.total_seconds()), 60)
                self.assertIn(f"{minutes} min {seconds} s", report)

    def test_source_inventory(self):
        for name, inventory in load("sources").items():
            with self.subTest(client=name):
                totals = Counter()
                counts = Counter()
                for row in inventory["files"]:
                    self.assertEqual(row["first"], counts[row["path"]] + 1)
                    self.assertLessEqual(0, row["nonblank"])
                    self.assertLessEqual(row["nonblank"], row["lines"])
                    counts[row["path"]] += row["lines"]
                    totals[row["category"]] += row["lines"]
                self.assertEqual(dict(totals), inventory["totals"])
                self.assertGreater(totals["proofs"], 0)
                self.assertGreater(totals["runtime"], 0)


if __name__ == "__main__":
    unittest.main()
