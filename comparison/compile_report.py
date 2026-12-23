"""Recompute the compiler study tables from the two measurement reports."""

import argparse
import json
from math import ceil
from pathlib import Path
from statistics import median

from compare import require

STAGES = {
    ("clean", "miss"): "Clean, cold",
    ("clean", "hit"): "Clean, warm",
    ("unchanged", None): "Unchanged",
    ("edit", "hit"): "Edit, warm",
}


def summarize(data):
    require(data["count"] > 0, "Invalid run count")
    rows = data["samples"]
    expected = [(run, profile, stage, base)
                for run in range(1, data["count"] + 1)
                for profile in (("release", "dev") if run % 2 else ("dev", "release"))
                for stage, base in STAGES]
    require([(r["run"], r["profile"], r["stage"], r["base"]) for r in rows] == expected,
            "Incomplete or out-of-order builds")
    require(len({tuple(r["details"]) for r in rows}) == 1, "Version changed")
    for start in range(0, len(rows), len(STAGES)):
        _, warm, unchanged, edit = rows[start:start + len(STAGES)]
        require(warm["sha256"] == unchanged["sha256"] != edit["sha256"], "Unexpected binary reuse")
    groups = {}
    for profile in ("dev", "release"):
        groups[profile, "Seed"] = [data["compilers"][profile]]
        for (stage, base), label in STAGES.items():
            groups[profile, label] = [r for r in rows if
                                      (r["profile"], r["stage"], r["base"]) == (profile, stage, base)]
    for group in groups.values():
        require(all(min(r["ns"], r["max_rss_kib"], r["size_bytes"]) > 0 for r in group),
                "Invalid build measurement")
    return groups


def break_even(groups):
    def delta(label):
        def time(profile):
            return median(row["ns"] for row in groups[profile, label])
        return time("release") - time("dev")

    # Start with a new seed and one cold client build, then repeat the same edit.
    extra = delta("Seed") + delta("Clean, cold")
    saving = -delta("Edit, warm")
    if extra <= 0:
        return 0
    return ceil(extra / saving) if saving > 0 else None


def build_table(data):
    lines = ["| Compiler | Build | Median s (range) | Peak MiB | Bytes |",
             "| --- | --- | ---: | ---: | ---: |"]
    for (profile, label), rows in summarize(data).items():
        times = [r["ns"] / 1e9 for r in rows]
        seconds = f"{median(times):.3f}"
        if len(times) > 1:
            seconds += f" ({min(times):.3f}–{max(times):.3f})"
        memory = median(r["max_rss_kib"] for r in rows) / 1024
        size = median(r["size_bytes"] for r in rows)
        lines.append(f"| {profile} | {label} | {seconds} | {memory:.1f} | {size:,} |")
    return "\n".join(lines)


def phase_table(data, traces):
    for key in ("host", "tools", "revision", "compilers", "seed"):
        require(data[key] == traces[key], f"Trace mismatch: {key}")
    samples = traces["samples"]
    require(samples and [s["run"] for s in samples] == list(range(1, traces["count"] + 1)),
            "Missing trace runs")
    require(all((s["profile"], s["base"], s["stage"]) == ("release", "hit", "clean") for s in samples),
            "Expected warm, clean release traces")
    steps = [
        ("Before check", "driver.begin", "check.begin"),
        ("Check", "check.begin", "check.end"),
        ("Contracts and interfaces", "check.end", "interface_bodies.end"),
        ("To optimization", "interface_bodies.end", "optimization.begin"),
        ("Optimization", "optimization.begin", "optimization.end"),
        ("To code generation", "optimization.end", "codegen.begin"),
        ("Code generation", "codegen.begin", "codegen.end"),
    ]
    lines = ["| Driver interval | Median s |", "| --- | ---: |"]
    drivers = [s["trace"]["driver"] for s in samples]
    for label, start, end in steps:
        values = [d[end]["us"] - d[start]["us"] for d in drivers]
        require(min(values) >= 0, "Driver clock reversed")
        lines.append(f"| {label} | {median(values) / 1e6:.3f} |")
    residual = [s["ns"] / 1e9 - s["trace"]["driver"]["codegen.end"]["us"] / 1e6 for s in samples]
    require(min(residual) >= 0, "Trace exceeds build duration")
    lines.append(f"| Outside driver trace | {median(residual):.3f} |")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("builds", type=Path)
    parser.add_argument("traces", type=Path)
    args = parser.parse_args()
    builds = json.loads(args.builds.read_text())
    traces = json.loads(args.traces.read_text())
    print(build_table(builds), phase_table(builds, traces), sep="\n\n")
    print("Edits to break even after one cold build:", break_even(summarize(builds)))
