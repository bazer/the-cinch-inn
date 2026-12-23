"""Distribute independent Linux test cases across jobs and worker processes."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import io
import sys
import unittest


def names(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from names(item)
        else:
            yield item.id()


def shard(cases, index, total):
    if not 0 <= index < total <= len(cases):
        raise ValueError("Invalid or empty comparison shard")
    # Spread adjacent (often equally expensive) cases across different runners.
    return cases[index::total]


def run(case):
    stream = io.StringIO()
    suite = unittest.defaultTestLoader.loadTestsFromName(case)
    result = unittest.TextTestRunner(stream=stream).run(suite)
    if result.testsRun != 1 or result.skipped or not result.wasSuccessful():
        return f"{case}\n{stream.getvalue()}"
    return None


def main(index, total, models):
    loader = unittest.TestLoader()
    suite = loader.discover("tests", pattern="concurrency.py") if models else loader.discover("comparison")
    cases = sorted(names(suite))
    if loader.errors or len(set(cases)) != len(cases):
        raise RuntimeError("Discovery failed or found duplicate tests\n" + "\n".join(loader.errors))
    selected = shard(cases, index, total)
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
    parser.add_argument("--models", action="store_true", help="Run the isolated concurrency checks")
    args = parser.parse_args()
    main(args.index, args.total, args.models)
