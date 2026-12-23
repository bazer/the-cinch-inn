"""Pair clean builds and help edits using the same installed release seed."""

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

from bench_build import measure_stage, output
from bench_common import digest, host
from bench_compile import checkout, release_seed, timed_stage
from compare import ROOT, environment, require


def benchmark(before, after, count):
    require(count > 0, "Invalid run count")
    revisions = {name: output(ROOT, None, "git", "rev-parse", "--verify", "--end-of-options", ref + "^{commit}")
                 for name, ref in [("before", before), ("after", after)]}
    seed, compiler = release_seed(revisions.values())
    fingerprint = digest(compiler)
    samples = []
    with tempfile.TemporaryDirectory(prefix="cinch-warm-", dir="/tmp") as tmp:
        base = Path(tmp)
        env = environment(base) | dict(XDG_CACHE_HOME=str(base / "cache"), CINCH_DEBUG_BASE_ARTIFACT="1")
        if "CINCH_CLANG" in os.environ:
            env["CINCH_CLANG"] = os.environ["CINCH_CLANG"]
        tools = {name: output(base, env, name, "--version").splitlines()[0]
                 for name in ("cc", env.get("CINCH_CLANG", "clang"), "git", "make")}
        repos = {}
        for label, revision in revisions.items():
            (base / label).mkdir()
            repos[label] = checkout(base / label, env, revision, seed, "release")
            # Populate shared compiler caches outside the timed series.
            measure_stage(repos[label], "cinch", env, "clean")
        for run in range(1, count + 1):
            for label in (repos if run % 2 else reversed(repos)):
                repo = repos[label]
                output(repo, env, "git", "restore", "src/cli/catalog.cinch")
                output(repo, env, "make", "clean")
                for stage in ("clean", "edit"):
                    sample = timed_stage(repo, env, stage, "hit")
                    if stage == "edit":
                        require(samples[-1]["sha256"] != sample["sha256"], "Help edit reused the binary")
                    samples.append(dict(run=run, label=label, **sample))
                    print(run, label, stage, sample["ns"] / 1e9, file=sys.stderr, flush=True)
    require(fingerprint == digest(compiler), "Compiler changed")
    return dict(host=host(), seed=seed, compiler_sha256=fingerprint, tools=tools,
                revisions=revisions, count=count, samples=samples)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before")
    parser.add_argument("after", nargs="?", default="HEAD")
    parser.add_argument("--count", type=int, default=4)
    args = parser.parse_args()
    print(json.dumps(benchmark(args.before, args.after, args.count), indent=2))
