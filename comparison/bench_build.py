"""Time native application builds in temporary checkouts on one Linux host."""

import argparse
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile

from bench_common import BASELINE, digest, host
from compare import environment, require

TARGETS = {"inn": ["make", "build"], "cinch": ["make", "-o", ".tools/cinch", "all"]}

# Start one helper per observation so an earlier high-water mark cannot
# affect an incremental build. Linux reports the largest process RSS in
# the child tree. It does not sum concurrent processes.
TIMED_BUILD = """
import json, resource, subprocess, sys, time
start = time.perf_counter_ns()
job = subprocess.run(sys.argv[1:], stdout=sys.stderr)
elapsed = time.perf_counter_ns() - start
if job.returncode:
    raise SystemExit(job.returncode)
print(json.dumps(dict(ns=elapsed, max_rss_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)))
"""


def output(cwd, env, *args):
    return subprocess.run(args, cwd=cwd, env=env, capture_output=True, check=True,
                          text=True, timeout=120).stdout.strip()


def measure_stage(repo, name, env, stage, *, log=None, command=None):
    executable = repo / "bin" / ("git-" + name)
    marker = "Usage  git " + name
    modified = "Benchmark usage  git " + name
    if stage == "edit":
        catalog = repo / "src/cli" / ("catalog.bend" if name == "inn" else "catalog.cinch")
        original = catalog.read_text()
        require(original.count(marker) == 1, "Expected one help heading")
        catalog.write_text(original.replace(marker, modified))
    before = executable.stat().st_mtime_ns if executable.is_file() else None
    proc = subprocess.run([sys.executable, "-c", TIMED_BUILD, *(command or TARGETS[name])], env=env,
                          cwd=repo, capture_output=True, text=True, timeout=900)
    if log is not None:
        log.write(proc.stderr)
    if proc.returncode:
        raise RuntimeError(f"{name} {stage} build failed\n" + proc.stderr[-800:])
    stamp = executable.stat().st_mtime_ns
    if stage == "unchanged":
        require(stamp == before, "Unexpected rebuild")
    else:
        require(stamp != before, "Application was not rebuilt")
    help_text = output(repo, env, executable, "--help")
    require((modified if stage == "edit" else marker) in help_text, "Help text did not reflect source")
    return dict(stage=stage, **json.loads(proc.stdout), size_bytes=executable.stat().st_size,
                sha256=digest(executable), details=output(repo, env, executable, "--version", "--details").splitlines())


def build_trial(source, name, revision, run, save_clean):
    with tempfile.TemporaryDirectory(prefix="inn-build-", dir="/tmp") as tmp:
        base = Path(tmp)
        env = environment(base) | {"BEND_NO_TELEMETRY": "1", "XDG_CACHE_HOME": str(base / "cache")}
        if "CINCH_CLANG" in os.environ:
            env["CINCH_CLANG"] = os.environ["CINCH_CLANG"]
        repo = base / "source"
        output(base, env, "git", "clone", "-q", "--no-local", "--no-checkout", source, repo)
        output(repo, env, "git", "checkout", "-q", "--detach", revision)
        require(output(repo, env, "git", "rev-parse", "HEAD") == revision, "Revision changed")
        (repo / ".tools").symlink_to(source / ".tools", target_is_directory=True)
        for stage in ("clean", "unchanged", "edit"):
            sample = measure_stage(repo, name, env, stage)
            if save_clean and stage == "clean" and run == 1:
                binary = "git-" + name
                target = save_clean / binary
                shutil.copyfile(repo / "bin" / binary, target)
                target.chmod(0o700)
                require(digest(target) == sample["sha256"], "Saved binary changed")
            yield dict(run=run, client=name, **sample)


def summary(samples, count):
    results = []
    for name in TARGETS:
        for stage in ("clean", "unchanged", "edit"):
            group = [s for s in samples if s["client"] == name and s["stage"] == stage]
            require([s["run"] for s in group] == list(range(1, count + 1)), "Missing build samples")
            entry = dict(client=name, stage=stage)
            for key in ("ns", "max_rss_kib", "size_bytes"):
                values = [s[key] for s in group]
                entry[key] = dict(min=min(values), median=statistics.median(values), max=max(values))
            results.append(entry)
    return results


def benchmark(sources, count, save_clean=None):
    require(count > 0, "Run count must be positive")
    if save_clean:
        save_clean.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        env = environment(Path(tmp)) | {"BEND_NO_TELEMETRY": "1"}
        revisions = {name: output(path, env, "git", "rev-parse", "HEAD")
                     for name, path in sources.items()}
        require(revisions["inn"] == BASELINE, "Use Git Inn 0.8.0")
        compilers = {"inn": sources["inn"] / ".tools/bin/bend",
                     "cinch": sources["cinch"] / ".tools/cinch"}
        compiler_hashes = {name: digest(path) for name, path in compilers.items()}
        tools = {name: output(tmp, env, binary, "--version").splitlines()[0]
                 for name, binary in [("cc", "cc"), ("clang", os.getenv("CINCH_CLANG", "clang")),
                                      ("node", "node"), ("make", "make"), ("git", "git")]}
        tools["bend"] = output(tmp, env, compilers["inn"], "version")
    samples = []
    for run in range(1, count + 1):
        for name in list(sources)[::1 if run % 2 else -1]:
            samples.extend(build_trial(sources[name], name, revisions[name], run, save_clean))
    return dict(host=host(), count=count,
                revisions=revisions, tools=tools, compiler_sha256=compiler_hashes,
                commands=TARGETS, samples=samples, summary=summary(samples, count))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inn", type=Path, required=True)
    parser.add_argument("--cinch", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--count", type=int, default=3)
    parser.add_argument("--save-clean", type=Path, help="New directory for the first pair of clean binaries")
    args = parser.parse_args()
    sources = {"inn": args.inn.resolve(), "cinch": args.cinch.resolve()}
    print(json.dumps(benchmark(sources, args.count, args.save_clean), indent=2))
