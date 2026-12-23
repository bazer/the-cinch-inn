"""Check published measurements against their raw observations and tables."""

from collections import Counter
from datetime import datetime
import json
from pathlib import Path
from statistics import median
import unittest

from bench_report import tables
import compile_report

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

    def test_compiler_study(self):
        builds, traces = load("compiler-builds"), load("compiler-traces")
        report = (ROOT / "docs/compiler-study.md").read_text()
        self.assertEqual((builds["count"], traces["count"]), (3, 3))
        self.assertIn(builds["revision"], report)
        self.assertIn(compile_report.build_table(builds), report)
        self.assertIn(compile_report.phase_table(builds, traces), report)
        self.assertEqual(compile_report.break_even(compile_report.summarize(builds)), 3)
        samples = builds["samples"] + traces["samples"]
        self.assertEqual(len({s["sha256"] for s in samples if s["stage"] != "edit"}), 1)
        self.assertEqual(len({s["sha256"] for s in samples if s["stage"] == "edit"}), 1)
        for sample in traces["samples"]:
            for key in ("modules", "declarations"):
                hits = sample["trace"][key]["top_us"]
                self.assertEqual(len(hits), 10)
                self.assertGreater(min(hits.values()), 0)

    def test_warm_comparison(self):
        data = load("compiler-warm")
        report = (ROOT / "docs/compiler-study.md").read_text()
        samples = data["samples"]
        expected = [(run, label, stage)
                    for run in range(1, data["count"] + 1)
                    for label in (("before", "after") if run % 2 else ("after", "before"))
                    for stage in ("clean", "edit")]
        self.assertEqual([(s["run"], s["label"], s["stage"]) for s in samples], expected)
        self.assertEqual(len({tuple(s["details"]) for s in samples}), 1)
        for label in ("before", "after"):
            self.assertIn(data["revisions"][label], report)
            for stage in ("clean", "edit"):
                group = [s for s in samples if (s["label"], s["stage"]) == (label, stage)]
                self.assertEqual(len({s["sha256"] for s in group}), 1)
                self.assertIn(f'{median(s["ns"] for s in group) / 1e9:.3f}', report)
        for clean, edit in zip(samples[::2], samples[1::2], strict=True):
            self.assertNotEqual(clean["sha256"], edit["sha256"])

    def test_incremental_builds(self):
        data = load("compiler-incremental")
        report = (ROOT / "docs/compiler-study.md").read_text()
        self.assertIn(data["revision"], report)
        samples = data["samples"]
        self.assertEqual([(s["run"], s["reuse"]) for s in samples],
                         [(run, reuse) for run in range(1, data["count"] + 1)
                          for reuse in ((False, True) if run % 2 else (True, False))])
        for field in ("sha256", "manifest_sha256"):
            self.assertEqual(len({s[field] for s in samples}), 1)
        self.assertNotEqual(data["original"]["sha256"], samples[0]["sha256"])
        for reuse in (False, True):
            group = [s for s in samples if s["reuse"] == reuse]
            self.assertEqual({(s["hits"], s["misses"]) for s in group}, {(32, 0) if reuse else (0, 32)})
            times = [s["ns"] / 1e9 for s in group]
            self.assertIn(f"| {median(times):.3f} | {min(times):.3f}–{max(times):.3f} |", report)

    def test_release_cycle(self):
        data = load("compiler-cycle")
        report = (ROOT / "docs/compiler-study.md").read_text()
        self.assertIn(data["revision"], report)
        self.assertEqual(data["count"], 3)
        cases = [("all", stage, base) for stage, base in compile_report.STAGES]
        cases += [("test-fast", "unchanged", None), ("test-fast", "edit", "hit")]
        rows = data["samples"]
        self.assertEqual([(r["run"], r["target"], r["stage"], r["base"]) for r in rows],
                         [(run, *case) for run in range(1, data["count"] + 1) for case in cases])
        self.assertTrue(all(r["profile"] == "release" and r["ns"] > 0 for r in rows))
        original = {r["sha256"] for r in rows if r["stage"] != "edit"}
        edited = {r["sha256"] for r in rows if r["stage"] == "edit"}
        self.assertEqual((len(original), len(edited)), (1, 1))
        self.assertNotEqual(original, edited)
        for index, (target, stage, base) in enumerate(cases):
            times = [r["ns"] / 1e9 for r in rows[index::len(cases)]]
            label = compile_report.STAGES[stage, base]
            self.assertIn(f"| `make {target}` | {label} | {median(times):.3f} | "
                          f"{min(times):.3f}–{max(times):.3f} |", report)

    def test_compiler_ci_times(self):
        report = (ROOT / "docs/compiler-study.md").read_text()
        runs = load("compiler-ci")
        self.assertEqual([(r["pr"], r["attempt"]) for r in runs],
                         [(39, 1), (40, 1), (40, 2), (41, 1), (42, 1)])
        self.assertEqual(runs[1]["headSha"], runs[2]["headSha"])
        for run in runs:
            self.check_ci_row(report, run, f'#{run["pr"]}', run["toolCache"], 3 if run["pr"] >= 40 else 0)

    def test_compiler_edit_ci_times(self):
        report = (ROOT / "docs/compiler-study.md").read_text()
        edits = load("compiler-edit-ci")
        self.assertEqual(len(edits), 4)
        self.assertEqual(len({r["headSha"] for r in edits}), len(edits))
        for run, early_cases in zip(edits, (0, 0, 81, 81), strict=True):
            self.assertEqual((run["event"], run["attempt"]), ("pull_request", 1))
            self.assertEqual((run["toolCache"], run["clientCache"], run["sshCache"]),
                             ("hit", "objects", "hit"))
            jobs = run["jobs"]
            self.assertCountEqual([j["name"] for j in jobs], [
                "build", "verify", "ssh", *(f"behavior ({i})" for i in range(1, 6))])
            verify = next(j for j in jobs if j["name"] == "verify")
            self.assertEqual(verify.get("passed", 0), early_cases)
            self.assertEqual(sum(j["passed"] for j in jobs if j["name"].startswith("behavior (")),
                             401 - early_cases)
            step = run["compile"]
            build = next(j for j in jobs if j["name"] == "build")
            self.assertLessEqual(build["startedAt"], step["startedAt"])
            self.assertLessEqual(step["completedAt"], build["completedAt"])
            duration = datetime.fromisoformat(step["completedAt"]) - datetime.fromisoformat(step["startedAt"])
            self.assertGreater(duration.total_seconds(), 0)
            self.check_ci_row(report, run, run["headSha"][:7], f"{duration.total_seconds():.0f} s", 6)

    def check_ci_row(self, report, run, label, detail, expected_behavior):
        self.assertEqual(run["conclusion"], "success")
        jobs = run["jobs"]
        self.assertTrue(all(j["conclusion"] == "success" for j in jobs))
        # A rerun keeps the original workflow creation timestamp.
        start = datetime.fromisoformat(run["startedAt"] if run["attempt"] > 1 else run["createdAt"])
        end = datetime.fromisoformat(run["updatedAt"])
        intervals = [(datetime.fromisoformat(j["startedAt"]), datetime.fromisoformat(j["completedAt"]))
                     for j in jobs]
        self.assertTrue(all(start <= a < b <= end for a, b in intervals))
        first = min(b for _, b in intervals) - start
        total = sum(int((b - a).total_seconds()) for a, b in intervals)
        behavior = [span for job, span in zip(jobs, intervals, strict=True)
                    if job["name"].startswith("behavior (") or job["name"] == "ssh"]
        self.assertEqual(len(behavior), expected_behavior)
        span = "—"
        if behavior:
            delta = max(b for _, b in behavior) - min(a for a, _ in behavior)
            span = f"{delta.total_seconds():.0f} s"
        url = f'{run["url"]}/attempts/{run["attempt"]}'
        self.assertIn(f'| [{label}]({url}) | {detail} | {first.total_seconds():.0f} s | '
                      f'{span} | {(end - start).total_seconds():.0f} s | {total} s |', report)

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
