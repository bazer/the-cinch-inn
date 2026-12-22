"""Verify three matching reports and render the comparison tables."""

import argparse
import json
from pathlib import Path

import bench_build
import bench_runtime
from bench_common import BASELINE
from compare import require


def tables(build, runtime, sources):
    require(build["host"] == runtime["host"], "Host mismatch")
    require(build["tools"]["git"] == runtime["git"], "Git version mismatch")
    require(build["revisions"]["inn"] == BASELINE, "Wrong Git Inn commit")
    require(build["count"] > 0 and runtime["count"] > 0 and runtime["warmup"] >= 0, "Invalid run count")
    require(len(build["samples"]) == 6 * build["count"], "Wrong number of builds")
    require(len(runtime["samples"]) == 7 * len(runtime["sizes"]) * (runtime["warmup"] + runtime["count"]),
            "Wrong number of latency samples")
    require(build["summary"] == bench_build.summary(build["samples"], build["count"]), "Build summary changed")
    require(runtime["summary"] == bench_runtime.summary(runtime), "Runtime summary changed")

    for name in ("inn", "cinch"):
        require(build["revisions"][name] == sources[name]["commit"], "Source revision mismatch")
        sample, = [s for s in build["samples"]
                   if s["client"] == name and s["stage"] == "clean" and s["run"] == 1]
        for field in ("details", "sha256", "size_bytes"):
            require(sample[field] == runtime["tools"][name][field], f"{name} binary changed")

    def interval(group, key, divisor):
        values = group[key]
        return " ".join([f"{values['median']/divisor:.3f}",
                         f"({values['min']/divisor:.3f}–{values['max']/divisor:.3f})"])

    lines = ["| Client | Build | Seconds | Peak RSS (MiB) | Binary (bytes) |",
             "| --- | --- | ---: | ---: | ---: |"]
    for row in build["summary"]:
        lines.append(f"| {row['client']} | {row['stage']} | {interval(row, 'ns', 1e9)} | "
                     f"{interval(row, 'max_rss_kib', 1024)} | {row['size_bytes']['median']:,} |")
    lines.extend(["", "| Rooms | Client | Command | Median (ms) | p95 (ms) |",
                  "| ---: | --- | --- | ---: | ---: |"])
    for row in runtime["summary"]:
        lines.append(f"| {row['rooms']} | {row['client']} | {row['command']} | "
                     f"{row['median_ns']/1e6:.3f} | {row['p95_ns']/1e6:.3f} |")
    lines.extend(["", "| Client | Application | C | Implementation | Proofs | Models |",
                  "| --- | ---: | ---: | ---: | ---: | ---: |"])
    for name in ("inn", "cinch"):
        totals = sources[name]["totals"]
        app, native = totals["runtime"], totals.get("native", 0)
        lines.append(f"| {name} | {app:,} | {native:,} | {app + native:,} | "
                     f"{totals['proofs']:,} | {totals.get('models', 0):,} |")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    folder = parser.parse_args().directory
    print(tables(*(json.loads((folder / f"{stem}.json").read_text())
                   for stem in ("build", "runtime", "sources"))))
