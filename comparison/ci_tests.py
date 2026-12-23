"""Distribute independent Linux test cases across jobs and worker processes."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import io
import sys
import time
import unittest


def names(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from names(item)
        else:
            yield item.id()


def cost(case):
    # Coarse relative costs from the stage 10C profile. A new test always
    # runs, even if it has no estimate or its method has been renamed.
    method = case.rsplit(".", 1)[-1]
    if method in {"test_booking_and_return", "test_commands_through_git", "test_pool_commands"}:
        return 12
    if method.endswith("_against_reference") or method in {
        "test_reference", "test_review_and_confirmation_keep_the_original_schema",
        "test_inventory_and_changes", "test_booking_and_recovery", "test_manual_lease",
        "test_private_session",
    }:
        return 6
    if case.startswith(("test_transport.", "test_fetch_race.", "test_local_sources.")):
        return 2
    return 1


def shard(cases, index, total):
    if not 0 <= index < total <= len(cases):
        raise ValueError("Invalid or empty comparison shard")
    # All runners must compute the same assignment. Start the longer
    # scenarios first so workers can fill the tail with short cases.
    loads = [0] * total
    selected = []
    for case in sorted(cases, key=lambda case: (-cost(case), case)):
        target = loads.index(min(loads))
        loads[target] += cost(case)
        if target == index:
            selected.append(case)
    return selected


def run(case):
    start = time.monotonic()
    stream = io.StringIO()
    suite = unittest.defaultTestLoader.loadTestsFromName(case)
    result = unittest.TextTestRunner(stream=stream).run(suite)
    elapsed = time.monotonic() - start
    if elapsed >= 2:
        print(f"{elapsed:.2f} s  {case}", flush=True)
    if result.testsRun != 1 or result.skipped or not result.wasSuccessful():
        return f"{case}\n{stream.getvalue()}"
    return None


def select(cases, group):
    if group not in ("reference", "client"):
        return cases
    # Reference* classes run against Git Inn alone. Keep mixed-client
    # tests with the packaged Cinch client even if they start with Git Inn.
    reference = group == "reference"
    return [case for case in cases if case.rsplit(".", 2)[-2].startswith("Reference") == reference]


def main(index, total, group):
    loader = unittest.TestLoader()
    suite = (loader.discover("tests", pattern="concurrency.py") if group == "models"
             else loader.discover("comparison"))
    cases = list(names(suite))
    if loader.errors or len(set(cases)) != len(cases):
        raise RuntimeError("Discovery failed or found duplicate tests\n" + "\n".join(loader.errors))
    selected = shard(select(cases, group), index, total)
    print(f"Running {len(selected)} of {len(cases)} cases", flush=True)
    with ProcessPoolExecutor(max_workers=4) as workers:
        failures = [failure for failure in workers.map(run, selected) if failure]
    if failures:
        sys.exit("\n".join(failures))
    print(f"Passed {len(selected)} cases")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=int, help="Zero-based strategy.job-index")
    parser.add_argument("total", type=int, help="Number of comparison jobs")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--models", dest="group", action="store_const", const="models",
                       help="Run the isolated concurrency checks")
    group.add_argument("--reference", dest="group", action="store_const", const="reference",
                       help="Run only the Git Inn reference classes")
    group.add_argument("--client", dest="group", action="store_const", const="client",
                       help="Run all other comparison cases")
    args = parser.parse_args()
    main(args.index, args.total, args.group)
