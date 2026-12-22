"""Smoke-test the comparison protocol without asserting a speed threshold."""

import unittest

import bench_build
import bench_report
import bench_runtime
import bench_sources


class Measurements(unittest.TestCase):
    def test_native_cycle(self):
        report = bench_runtime.benchmark(1, 0, [1])
        self.assertEqual(len(report["samples"]), 7)
        self.assertEqual(len(bench_runtime.summary(report)), 7)
        self.assertNotEqual(report["tools"]["inn"]["sha256"], report["tools"]["cinch"]["sha256"])

    def test_exclude_warmup_and_use_nearest_rank(self):
        samples = [dict(client=client, command=command, rooms=1, ns=run or 1000, run=run)
                   for client in ("inn", "cinch", "git")
                   for command in (["fetch"] if client == "git" else ["book", "leave", "status"])
                   for run in range(21)]
        data = dict(sizes=[1], samples=samples, count=20, warmup=1)
        for group in bench_runtime.summary(data):
            self.assertEqual((group["median_ns"], group["p95_ns"]), (10.5, 19))
        samples.pop()
        with self.assertRaisesRegex(AssertionError, "Missing samples"):
            bench_runtime.summary(data)

    def test_report_checks_binary_identity(self):
        samples = [dict(client=client, stage=stage, run=1, ns=123, max_rss_kib=100,
                        size_bytes=5, details=[client], sha256=client)
                   for client in ("inn", "cinch") for stage in ("clean", "unchanged", "edit")]
        versions = dict(inn=bench_report.BASELINE, cinch="candidate")
        sources = {c: dict(commit=rev, totals=dict(runtime=3, proofs=1)) for c, rev in versions.items()}
        build = dict(host={}, tools=dict(git="git"), revisions=versions, count=1,
                     samples=samples, summary=bench_build.summary(samples, 1))
        runtime = dict(host={}, git="git", warmup=0, count=1, sizes=[1],
                       tools={c: dict(sha256=c, details=[c], size_bytes=5) for c in versions},
                       samples=[dict(rooms=1, ns=2100000, run=1, client=c, command=verb)
                                for c in ("inn", "cinch", "git")
                                for verb in (["fetch"] if c == "git" else ["book", "leave", "status"])])
        runtime["summary"] = bench_runtime.summary(runtime)
        self.assertIn("| 1 | git | fetch | 2.100 | 2.100 |", bench_report.tables(build, runtime, sources))
        runtime["tools"]["cinch"]["sha256"] = "changed"
        with self.assertRaisesRegex(AssertionError, "binary changed"):
            bench_report.tables(build, runtime, sources)

    def test_bad_settings(self):
        for args in [(0, 0, [1]), (1, -1, [1]), (1, 0, []), (1, 0, [0]), (1, 0, [1, 1])]:
            with self.assertRaisesRegex(AssertionError, "Invalid sample settings"):
                bench_runtime.benchmark(*args)

    def test_build_ranges(self):
        samples = [dict(client=client, stage=stage, run=i, ns=i, max_rss_kib=i * 10, size_bytes=5)
                   for client in ("inn", "cinch")
                   for stage in ("clean", "unchanged", "edit")
                   for i in [1, 2, 3]]
        groups = bench_build.summary(samples, 3)
        self.assertEqual(len(groups), 6)
        for group in groups:
            self.assertEqual(group["max_rss_kib"], dict(min=10, median=20, max=30))
        samples[0]["run"] = 2
        with self.assertRaisesRegex(AssertionError, "Missing build samples"):
            bench_build.summary(samples, 3)

    def test_proof_boundaries(self):
        path, marker = next(iter(bench_sources.BOUNDARIES.items()))
        parts = bench_sources.sections(path, ["runtime", marker, "proof law"])
        self.assertEqual(parts, [("runtime", ["runtime"]), ("proofs", [marker, "proof law"])])
        for lines in [["runtime"], ["proof early", marker], [marker, "other: Int"]]:
            with self.assertRaises(AssertionError):
                bench_sources.sections(path, lines)
        with self.assertRaises(AssertionError):
            bench_sources.sections("src/new.cinch", ["proof new"])


if __name__ == "__main__":
    unittest.main()
