"""Measure the pinned Cinch seed and the native client independently on Linux."""

import argparse
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from bench_build import TIMED_BUILD, measure_stage, output
from bench_common import digest, host
from compare import ROOT, environment, require
from compile_trace import parse_trace

PROFILES = {"release": "release", "dev": "debug"}


def bootstrap():
    require(not any(k.startswith(("CARGO_PROFILE_", "CARGO_TARGET_", "RUSTFLAGS", "CARGO_ENCODED_RUSTFLAGS",
                                  "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER")) for k in os.environ),
            "Remove Cargo and Rust build overrides before benchmarking")
    prepared = subprocess.check_output(["scripts/toolchain.sh", "--prepare"], cwd=ROOT, text=True)
    source, parser = prepared.splitlines()
    root = ROOT / source
    require(not (root / "seed/target").exists(), "Use a fresh checkout for the compiler study")
    env = os.environ | dict(TREE_SITTER=parser,
                            CARGO_PROFILE_DEV_DEBUG="0", CARGO_INCREMENTAL="0")
    manifest = ["--locked", "--manifest-path", "seed/Cargo.toml"]
    subprocess.run(["cargo", "fetch", *manifest, "--target", "x86_64-unknown-linux-gnu"],
                   cwd=root, env=env, check=True, stdout=sys.stderr)
    subprocess.run(["cargo", "build", "--locked", "--release", "--manifest-path",
                    "seed/runtime/Cargo.toml"], cwd=root, env=env, check=True, stdout=sys.stderr)
    seeds = {}
    for profile, target in PROFILES.items():
        cmd = ["cargo", "build", *manifest, "--offline", "--profile", profile, "--bin", "cinch"]
        result = subprocess.run([sys.executable, "-c", TIMED_BUILD, *cmd], cwd=root,
                                env=env, check=True, text=True, stdout=subprocess.PIPE)
        binary = root / "seed/target" / target / "cinch"
        seeds[profile] = dict(command=cmd, sha256=digest(binary), size_bytes=binary.stat().st_size,
                              **json.loads(result.stdout))
        print(profile, seeds[profile], file=sys.stderr)
    return dict(host=host(), seed=root.name, compilers=seeds)


def compiler_path(seed, profile):
    return ROOT / ".tools" / seed / "seed/target" / PROFILES[profile] / "cinch"


def checkout(base, env, revision, seed, profile):
    repo = base / "source"
    output(base, env, "git", "clone", "-q", "--no-local", "--no-checkout", ROOT, repo)
    output(repo, env, "git", "checkout", "-q", "--detach", revision)
    require(output(repo, env, "git", "rev-parse", "HEAD") == revision, "Revision changed")
    tools = repo / ".tools"
    tools.mkdir()
    (tools / seed).symlink_to(ROOT / ".tools" / seed)
    (tools / "cinch").symlink_to(Path(seed) / "seed/target" / PROFILES[profile] / "cinch")
    return repo


def timed_stage(repo, env, stage, expected, *, test_fast=False, trace=False):
    log = io.StringIO()
    command = ["make", "test-fast"] if test_fast else None
    sample = measure_stage(repo, "cinch", env, stage, log=log, command=command)
    events = re.findall(r"cinch: base artifact: (hit|miss) ", log.getvalue())
    require(events == ([expected] if expected else []), f"Unexpected cache result: {events}")
    if trace:
        sample["trace"] = parse_trace(log.getvalue())
    return sample


def trial(revision, seed, profile, run, trace=False, *, cycle=False):
    with tempfile.TemporaryDirectory(prefix="cinch-build-", dir="/tmp") as tmp:
        base = Path(tmp)
        env = environment(base) | dict(XDG_CACHE_HOME=str(base / "cache"), CINCH_DEBUG_BASE_ARTIFACT="1")
        if "CINCH_CLANG" in os.environ:
            env["CINCH_CLANG"] = os.environ["CINCH_CLANG"]
        repo = checkout(base, env, revision, seed, profile)
        stages = [("clean", "miss"), ("clean", "hit")]
        if not trace:
            stages.extend([("unchanged", None), ("edit", "hit")])
        for stage, expected in stages:
            if stage == "clean" and expected == "hit":
                output(repo, env, "make", "clean")
                require(not (repo / "src/build").exists() and not (repo / "bin").exists(),
                        "Project outputs survived make clean")
                if trace:
                    env.update(CINCH_TRACE_DRIVER_PHASES="1", CINCH_MEM_PROFILE="1")
            sample = timed_stage(repo, env, stage, expected, trace=trace and expected == "hit")
            print(run, profile, stage, expected, sample["ns"] / 1e9, file=sys.stderr, flush=True)
            if trace and expected == "miss":
                continue
            if cycle:
                sample["target"] = "all"
            yield dict(run=run, profile=profile, base=expected, **sample)

        if cycle:
            # The temporary checkout is newer than the installed seed. Keep
            # nested 'make install' calls from bootstrapping a dev compiler.
            stamp = (repo / ".tools/cinch").stat().st_mtime_ns
            os.utime(repo / "scripts/toolchain.sh", ns=(stamp, stamp))
            output(repo, env, "git", "restore", "src/cli/catalog.cinch")
            output(repo, env, "make", "test-fast")
            for stage, expected in [("unchanged", None), ("edit", "hit")]:
                sample = timed_stage(repo, env, stage, expected, test_fast=True)
                print(run, "test-fast", stage, sample["ns"] / 1e9, file=sys.stderr, flush=True)
                yield dict(run=run, profile=profile, base=expected, target="test-fast", **sample)


def release_seed(revisions):
    bootstrap = (ROOT / "scripts/toolchain.sh").read_text().strip()
    for revision in revisions:
        require(output(ROOT, None, "git", "show", revision + ":scripts/toolchain.sh") == bootstrap,
                "The compared builds must use the same toolchain")
    pinned = re.search(r"^revision=([a-f0-9]{40})$", bootstrap, re.MULTILINE)
    require(pinned, "Missing Cinch revision")
    seed = "cinch-" + pinned[1]
    compiler = compiler_path(seed, "release")
    require(compiler.is_file() and (ROOT / ".tools/cinch").resolve() == compiler.resolve(),
            "Select the release compiler with make toolchain-release")
    return seed, compiler


def cycle_benchmark(revision, count):
    require(count > 0, "Invalid run count")
    revision = output(ROOT, None, "git", "rev-parse", "--verify", "--end-of-options", revision + "^{commit}")
    seed, compiler = release_seed([revision])
    fingerprint = digest(compiler)
    samples = []
    for run in range(1, count + 1):
        samples.extend(trial(revision, seed, "release", run, cycle=True))
    require(digest(compiler) == fingerprint, "Compiler changed")
    return dict(host=host(), seed=seed, compiler_sha256=fingerprint, tools=versions(),
                revision=revision, count=count, samples=samples)


def versions():
    return {name: output(ROOT, None, name, "--version").splitlines()[0]
            for name in ("cargo", "rustc", "cc", os.getenv("CINCH_CLANG", "clang"), "git", "make")}


def benchmark(setup, revision, count, trace=False):
    require(count > 0, "Invalid run count")
    require(host() == setup["host"], "Host mismatch")
    seed = setup["seed"]
    require(re.fullmatch(r"cinch-[a-f0-9]{40}", seed), "Invalid Cinch revision")
    require(setup["compilers"]["release"]["sha256"] != setup["compilers"]["dev"]["sha256"],
            "Expected different seed binaries")
    for profile in PROFILES:
        require(digest(compiler_path(seed, profile)) == setup["compilers"][profile]["sha256"],
                "Compiler changed")
    revision = output(ROOT, None, "git", "rev-parse", "--verify", "--end-of-options", revision + "^{commit}")
    tools = versions()
    samples = []
    for run in range(1, count + 1):
        profiles = ["release"] if trace else list(PROFILES)[::1 if run % 2 else -1]
        for profile in profiles:
            samples.extend(trial(revision, seed, profile, run, trace))
    return dict(**setup, revision=revision, tools=tools, count=count, samples=samples)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--bootstrap", action="store_true", help="Build and measure both seeds in a fresh checkout")
    modes.add_argument("--cycle", action="store_true", help="Measure client builds and test-fast with the installed release seed")
    modes.add_argument("--run", type=Path, help="Compiler report from --bootstrap")
    modes.add_argument("--trace", type=Path, help="Profile warm release builds using the --bootstrap report")
    parser.add_argument("--revision", default="HEAD")
    parser.add_argument("--count", type=int, default=3)
    args = parser.parse_args()
    if args.bootstrap:
        report = bootstrap()
    elif args.cycle:
        report = cycle_benchmark(args.revision, args.count)
    else:
        report = benchmark(json.loads((args.run or args.trace).read_text()), args.revision, args.count, bool(args.trace))
    print(json.dumps(report, indent=2))
