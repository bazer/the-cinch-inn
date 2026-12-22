"""Record native client latency in private, independent Linux fixtures."""

import argparse
import json
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

from bench_common import digest, host
from compare import CINCH, REFERENCE, environment, require, seed


def command(root, words):
    # Exclude setup and parsing, include process launch, I/O and exit.
    env = environment(root)
    start = time.perf_counter_ns()
    proc = subprocess.run(words, cwd=root, env=env, capture_output=True, timeout=120)
    ns = time.perf_counter_ns() - start
    require(proc.returncode == 0, f"{Path(words[0]).name} exited {proc.returncode}")
    return proc.stdout, ns


def identity(root, cli):
    version, _ = command(root, [cli, "--version", "--details"])
    with cli.open("rb") as stream:
        require(stream.read(4) == b"\x7fELF", "The benchmark requires native Linux executables")
    return dict(sha256=digest(cli), size_bytes=cli.stat().st_size, details=version.decode().splitlines())


def sample(root, cli, rooms):
    pool = root / "pool"
    base = [cli, "--pool", pool]
    for verb, args in [("book", ["Trial", "--session", "worker"]),
                       ("leave", ["--session", "worker"]), ("status", [])]:
        out, ns = command(root, [*base, verb, *args, "--json"])
        data = json.loads(out)
        if verb == "book":
            require(data["state"] == "claimed" and data["checkout"] == "repo-0", "Unexpected booking")
        elif verb == "leave":
            require(data["status"] == "free" and data["checkout"] == "repo-0", "Unexpected return")
        else:
            require(len(data) == rooms and all(item["status"] == "free" for item in data), "Unexpected status")
        yield verb, ns


def fixture(root, cli, rooms):
    root.mkdir()
    seed(root)
    command(root, [cli, "--pool", root / "pool", "pool", "create", root / "server.git",
                   str(rooms), "--sync", "none", "--json"])


def benchmark(count, warmup, sizes, binaries=None):
    require(count > 0 and warmup >= 0 and sizes and len(set(sizes)) == len(sizes)
            and all(0 < size <= 1000 for size in sizes), "Invalid sample settings")
    clients = [("inn", REFERENCE.with_name("git-inn.bin")), ("cinch", CINCH)]
    if binaries:
        clients = [(name, binaries.resolve() / ("git-" + name)) for name, _ in clients]
    rows = []
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="inn-latency-") as directory:
        workspace = Path(directory)
        tools = {name: identity(workspace, cli) for name, cli in clients}
        for name, details in tools.items():
            require(details["details"][0].startswith("git-" + name + " "), "Wrong client")
        git, _ = command(workspace, ["git", "--version"])
        for rooms in sizes:
            group = workspace / str(rooms)
            group.mkdir()
            for name, cli in clients:
                fixture(group / name, cli, rooms)
            # Fetch into a third clone. No client uses its repository.
            remote = group / "fetch"
            remote.mkdir()
            seed(remote)
            command(remote, ["git", "clone", "--no-local", "server.git", "clone"])
            for index in range(warmup + count):
                run = index - warmup + 1
                for name, cli in clients[::1 if index % 2 == 0 else -1]:
                    for verb, ns in sample(group / name, cli, rooms):
                        rows.append(dict(client=name, rooms=rooms, command=verb, run=run, ns=ns))
                _, ns = command(remote, ["git", "-C", "clone", "fetch", "--no-tags",
                                         "--no-recurse-submodules", "--no-write-fetch-head", "origin",
                                         "+refs/heads/main:refs/remotes/origin/main"])
                rows.append(dict(client="git", rooms=rooms, command="fetch", run=run, ns=ns))
    return dict(host=host(), git=git.decode().strip(), tools=tools, count=count,
                warmup=warmup, sizes=sizes, samples=rows)


def summary(report):
    results = []
    for rooms in report["sizes"]:
        for name, verbs in [("inn", ["book", "leave", "status"]), ("cinch", ["book", "leave", "status"]),
                            ("git", ["fetch"])]:
            for verb in verbs:
                group = [s for s in report["samples"] if s["rooms"] == rooms and s["client"] == name
                         and s["command"] == verb]
                runs = range(1 - report["warmup"], report["count"] + 1)
                require([s["run"] for s in group] == list(runs), "Missing samples")
                values = sorted(s["ns"] for s in group if s["run"] > 0)
                results.append(dict(rooms=rooms, client=name, command=verb, median_ns=statistics.median(values),
                                    p95_ns=values[(95 * len(values) + 99) // 100 - 1]))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=30)
    parser.add_argument("--warmup", type=int, default=3)
    parser.add_argument("--sizes", type=int, nargs="+", default=[1, 6, 24])
    parser.add_argument("--binaries", type=Path, help="Directory from bench_build.py --save-clean")
    args = parser.parse_args()
    results = benchmark(args.count, args.warmup, args.sizes, args.binaries)
    results["summary"] = summary(results)
    print(json.dumps(results, indent=2))
