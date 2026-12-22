"""Count tracked runtime and verification sources at two explicit commits."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess

from bench_common import BASELINE
from compare import require

# In these three modules all proof terms and their private specifications
# follow the marked runtime section. Fail on an unreviewed new declaration.
BOUNDARIES = {
    "src/domain/readiness.cinch": "-- Local observations take precedence over tracking, then branch checks.",
    "src/domain/reservation.cinch": "-- Reservation laws",
    "src/domain/session.cinch": "-- Session identity and dispatch",
}
MODELS = {"src/phase-codec.cinch", "src/concurrency.cinch"}


def sections(path, lines):
    if path in BOUNDARIES:
        mark = BOUNDARIES[path]
        require(lines.count(mark) == 1, f"Review boundary for {path}")
        i = lines.index(mark)
        require(not any(line.startswith("proof ") for line in lines[:i]), "Proof above boundary")
        require(not any(re.match(r"^(?:export |import |[a-z][\w-]*:)", line)
                        for line in lines[i:]), "Review definitions after boundary")
        return [("runtime", lines[:i]), ("proofs", lines[i:])]
    if path.startswith("proofs/"):
        return [("proofs", lines)]
    if path in MODELS:
        return [("models", lines)]
    if path == "src/domain-tests.cinch":
        return [("tests", lines)]
    require(not any(line.startswith("proof ") for line in lines), "Review new proof module")
    return [("native" if path.endswith(".c") else "runtime", lines)]


def inventory(repo, rev):
    def git(*args):
        return subprocess.check_output(["git", "-C", repo, *args], text=True)

    commit = git("rev-parse", "--verify", "--end-of-options", rev + "^{commit}").strip()
    paths = git("ls-tree", "-r", "--name-only", commit, "--", "src", "proofs").splitlines()
    result = []
    total = Counter()
    for path in paths:
        require(path.endswith((".cinch", ".bend", ".c")), f"Classify {path}")
        lines = git("show", commit + ":" + path).splitlines()
        first = 1
        for category, part in sections(path, lines):
            total[category] += len(part)
            result.append(dict(path=path, category=category, first=first, lines=len(part),
                               nonblank=sum(1 for line in part if line.strip())))
            first += len(part)
        require(first == len(lines) + 1, "Uncounted lines")
    require(total["runtime"] and total["proofs"], "Missing implementation or proof files")
    return dict(commit=commit, totals=total, files=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inn", type=Path, required=True)
    parser.add_argument("--cinch", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--revision", default="HEAD")
    args = parser.parse_args()
    print(json.dumps({"inn": inventory(args.inn, BASELINE),
                      "cinch": inventory(args.cinch, args.revision)}, indent=2))
