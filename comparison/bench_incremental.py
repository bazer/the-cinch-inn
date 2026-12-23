"""Measure reuse of the seed's instantiation objects across a Cinch edit."""

import argparse
import io
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

from bench_build import measure_stage, output
from bench_common import digest, host
from bench_compile import checkout, release_seed, versions
from compare import ROOT, environment, require


def observe(repo, env, stage):
    log = io.StringIO()
    result = measure_stage(repo, "cinch", env, stage, log=log)
    text = log.getvalue()
    if stage == "edit":
        require(re.findall(r"cinch: base artifact: (hit|miss) ", text) == ["hit"], "Expected warm base")
        require("cinch: query-cache miss" in text, "Expected fresh client compilation")
    events = re.findall(r"cinch: instantiation: (hit|miss) ", text)
    require(events, "No instantiation diagnostics")
    return dict(**result, hits=events.count("hit"), misses=events.count("miss"),
                manifest_sha256=digest(repo / "src/build/main.manifest.json"))


def benchmark(count):
    require(count > 0, "Invalid run count")
    revision = output(ROOT, None, "git", "rev-parse", "HEAD")
    seed, compiler = release_seed([revision])
    fingerprint = digest(compiler)
    samples = []
    with tempfile.TemporaryDirectory(prefix="cinch-incremental-", dir="/tmp") as tmp:
        base = Path(tmp)
        shared = base / "shared"
        objects = shared / "instantiation"
        env = environment(base) | dict(CINCH_SHARED_CACHE=str(shared), CINCH_DEBUG_BASE_ARTIFACT="1",
                                       CINCH_DEBUG_INSTANTIATION="1", CINCH_DEBUG_QUERY_CACHE="1")
        if "CINCH_CLANG" in os.environ:
            env["CINCH_CLANG"] = os.environ["CINCH_CLANG"]
        repo = checkout(base, env, revision, seed, "release")
        original = observe(repo, env, "clean")
        saved = base / "saved"
        objects.rename(saved)
        size = sum(path.stat().st_size for path in saved.rglob("*") if path.is_file())
        for run in range(1, count + 1):
            # Neither arm sees query sidecars, IR or objects from the edited client.
            for reuse in ((False, True) if run % 2 else (True, False)):
                output(repo, env, "git", "restore", "src/cli/catalog.cinch")
                output(repo, env, "make", "clean")
                if reuse:
                    shutil.copytree(saved, objects)
                sample = observe(repo, env, "edit")
                require(sample["sha256"] != original["sha256"], "Stale executable")
                require(bool(sample["hits"]) == reuse, "Unexpected instantiation reuse")
                samples.append(dict(run=run, reuse=reuse, **sample))
                print(run, reuse, sample["hits"], sample["misses"], sample["ns"] / 1e9,
                      file=sys.stderr, flush=True)
                shutil.rmtree(objects)
        require(len({s["sha256"] for s in samples}) == 1, "Edited binaries differ")
        require(len({s["manifest_sha256"] for s in samples}) == 1, "Edited manifests differ")
    require(digest(compiler) == fingerprint, "Compiler changed")
    return dict(host=host(), seed=seed, compiler_sha256=fingerprint, tools=versions(), revision=revision,
                count=count, cache_bytes=size, original=original, samples=samples)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=3)
    print(json.dumps(benchmark(parser.parse_args().count), indent=2))
