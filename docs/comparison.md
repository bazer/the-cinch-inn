# Git Cinch 0.1.0 and Git Inn 0.8.0 on Linux

On this host Git Cinch had lower median and p95 latency for all three
commands at all three pool sizes. Median booking time was 12–15% lower
and median return time was 30–31% lower. Full status remained the
slowest operation in the larger pools. With 24 rooms, the median fell
from 676 ms to 574 ms.

Building Git Cinch took longer. Its median clean build used about 736 MiB
at peak in the largest process, compared with 9,567 MiB for Git Inn.
The Git Cinch binary was about three times the size. These results
describe the two implementations with their pinned toolchains on one
machine. They cannot isolate the effect of the programming language.

The measurements and source counts use the revision named below. A
subsequent [registry change](schema.md#validation-and-recovery) handles
concurrent WAL updates during booking. The timed commands ran sequentially
and did not measure that contention path.

## What we measured

On 22 December 2026 we built [Git Inn 0.8.0](https://github.com/bazer/the-git-inn/tree/831357f7cad778ad6e586af0617261400cd78b6c)
(`inn` in the tables) and [Git Cinch 0.1.0](https://github.com/bazer/the-cinch-inn/tree/e588746a683ea54de7fc7c474fbf4aa4b6d4aab4)
(`cinch`) in a rootless Podman container on one Linux host. The scripts
ran as an ordinary user. Each clean build started from an independent local
checkout. Both clients used independent repositories with the same seed
commit and the same system SQLite library. We timed locally built native
executables. Release downloads can differ in size and checksum.

| Component | Configuration |
| --- | --- |
| Host | AMD Ryzen 9 5900X, 12 cores, 24 logical CPUs available, x86-64 |
| Linux | Kernel 7.3.9-1-default, Debian forky/sid userspace, glibc 2.43 |
| Clients | Bend 2.0.41 and [Cinch seed 65ea4ee](https://github.com/iand675/cinch/tree/65ea4eeaa34be0b5844f7129146261ee3b74182a) |
| Build tools | GCC 16.2.0, Clang 21.1.8, GNU Make 4.4.1, Rust 1.99.1, Node 24.24.0 |
| Runtime and harness | Git 2.53.0, SQLite 3.54.1, Python 3.14.11 |

[Commands and methodology](benchmarks.md) cover setup, measurement and
table generation. The [build data](../comparison/results/build.json)
include the compiler hashes and flags passed to Make. The
[runtime data](../comparison/results/runtime.json) include every warmup
and measured round. To check the tables from the repository root, run
`python3 comparison/bench_report.py comparison/results`. Run
`python3 comparison/test_results.py` to check the published report.

## Build time, memory and binary size

We ran each build three times per client, alternating which built first.
Time and peak
resident memory show the median with the minimum and maximum in parentheses.
The size was constant for each client. The three clean builds of each
client had identical SHA-256 digests on this host. We measured command latency
using the binaries from the first clean builds.

| Client | Build | Seconds | Peak RSS (MiB) | Binary (bytes) |
| --- | --- | ---: | ---: | ---: |
| inn | clean | 79.316 (79.111–79.918) | 9567.449 (9437.066–11154.109) | 4,909,400 |
| inn | unchanged | 0.053 (0.050–0.057) | 27.520 (26.641–27.996) | 4,909,400 |
| inn | edit | 70.644 (70.538–71.170) | 10267.582 (9729.879–11362.105) | 4,909,400 |
| cinch | clean | 147.598 (146.701–147.711) | 736.082 (733.184–740.750) | 15,202,136 |
| cinch | unchanged | 0.009 (0.009–0.009) | 11.484 (11.273–12.105) | 15,202,136 |
| cinch | edit | 79.549 (79.127–80.691) | 686.309 (685.078–687.234) | 15,202,136 |

The Cinch clean build took 1.86 times as long and its executable was
3.10 times as large. The median peak memory of the largest process was
92.3% lower. This measure excludes the combined memory of concurrent
children. The gap in build time narrowed to 12.6% after changing one
help heading. An unchanged build took under 60 ms for either client.
Even the fastest Cinch rebuild after that edit took over 79 seconds,
before running any tests. A 30-second feedback target on this host would
need a different build configuration or a separate quick check.

A clean build starts with no local application build outputs and a
fresh home. Compiler installation, downloads and verification are outside
the timed region. We did not flush the operating system page cache. The
[Cinch bootstrap](../scripts/toolchain.sh) uses Cargo's development
profile for the seed compiler and release profile for the runtime.
The Bend compiler comes from its prebuilt distribution. A different
compiler profile or edit can change the outcome.

## Command latency

The comparison uses JSON output, `--sync none` and a local repository
with a single empty commit. Each client booked the first available room,
returned it, then requested full status for the entire pool. Each size
used fresh pools. The clients alternated which went first. A separate
clone fetched an unchanged local branch each round.

Each row summarizes 30 measurements after three warmups. The 21 rows
account for 630 measured calls and 63 warmup calls. The timer includes
process creation, output collection and exit. The p95 is the 29th
smallest observation in each set of 30.

| Rooms | Client | Command | Median (ms) | p95 (ms) |
| ---: | --- | --- | ---: | ---: |
| 1 | inn | book | 96.052 | 104.301 |
| 1 | inn | leave | 83.573 | 87.553 |
| 1 | inn | status | 59.147 | 62.579 |
| 1 | cinch | book | 81.911 | 85.272 |
| 1 | cinch | leave | 58.750 | 66.846 |
| 1 | cinch | status | 30.026 | 33.233 |
| 1 | git | fetch | 13.221 | 14.706 |
| 6 | inn | book | 99.317 | 105.534 |
| 6 | inn | leave | 84.408 | 90.598 |
| 6 | inn | status | 190.948 | 201.157 |
| 6 | cinch | book | 85.336 | 92.189 |
| 6 | cinch | leave | 58.292 | 64.403 |
| 6 | cinch | status | 147.605 | 161.236 |
| 6 | git | fetch | 12.919 | 14.000 |
| 24 | inn | book | 97.032 | 104.484 |
| 24 | inn | leave | 82.292 | 87.901 |
| 24 | inn | status | 675.802 | 708.667 |
| 24 | cinch | book | 85.360 | 91.244 |
| 24 | cinch | leave | 57.921 | 62.367 |
| 24 | cinch | status | 573.524 | 609.933 |
| 24 | git | fetch | 12.891 | 13.648 |

Booking and return times varied little with room count in this scenario.
The first room was always available. This leaves searches through many
busy or dirty rooms unmeasured. Full `status` checks Git in every room.
Its median grew from 30 to 574 ms for Git Cinch and from 59 to 676 ms
for Git Inn as the pool grew from one room to 24.
Use [fast status](views.md) when a registry snapshot is sufficient.

The three fetch rows measure the same standalone Git operation at
different points in the run. Network latency, data transfer for new
commits, fast-forward updates and contention can all change the cost
of a real synchronized booking. The tables make no prediction for those
workloads.

## Implementation and evidence size

The [source inventory](../comparison/results/sources.json) includes
physical lines, comments and blanks from the two commits. Each record
gives the source file, first line, line count and nonblank count.
Implementation includes native adapters. Proofs and finite models have
separate columns. The Cinch domain test program adds 285 test lines
outside the table. The inventory excludes both projects' external test
suites, build scripts and generated dependencies.

| Client | Application | C | Implementation | Proofs | Models |
| --- | ---: | ---: | ---: | ---: | ---: |
| inn | 6,498 | 0 | 6,498 | 1,055 | 0 |
| cinch | 7,507 | 491 | 7,998 | 435 | 423 |

Git Cinch has 1,500 more implementation lines, including 491 lines
for Linux, SQLite and terminal adapters. Git Inn keeps its proof laws
and proofs in dedicated files. Cinch places proof terms next to the
domain code and uses separate finite models for state exploration.
The line counts measure source size. Read the coverage below before
drawing conclusions about the properties each implementation checks.

## Verification and counterexamples

The [law inventory](proofs.md) maps 24 reservation laws, 12 session
properties and seven Git decision properties. Of those 43, Cinch proves
42 and checks the five possible phase encodings exhaustively. The
57 named Cinch proofs include intermediate lemmas. Git Inn's
[BendTT proofs](https://github.com/bazer/the-git-inn/tree/v0.8.0/proofs)
include the phase round trip and omission of the optional token column
in public query projections. Cinch tests the latter on actual status
and history output. This remains a gap in its formal coverage. Both
approaches depend on correct inputs and transaction boundaries.

The [Git Inn 0.8.0 Linux run](https://github.com/bazer/the-git-inn/actions/runs/49760675389/job/153294519016)
checks the model including [two deliberately broken variants](https://github.com/bazer/the-git-inn/blob/v0.8.0/tests/mutation.sh).
One encodes a blocked claim as a blocked release. The other drops a binding
after a failed completion. In a separate disposable checkout,
`make property-mutation` reproduced the
[lost binding](https://github.com/bazer/the-git-inn/blob/v0.8.0/tests/property-mutation.sh)
twice at seed 42, trial 6. The reduced sequence `book finish leave fail`
failed on replay against the mutation and passed on the original.

In Cinch the incorrect phase encoding produced a one-step counterexample.
The [concurrency checks](concurrency.md) also reproduce a three-step
unauthorized return and a six-step stale completion when the corresponding
checks are disabled. The two models explored 305 and 31 states below a
4,096-state cap. Progress requires eventual owner retry and Git success.
Neither model establishes durability or general freedom from races.
See the [real process tests](recovery.md) and [handoff limits](handoff.md).

## Integration failures

These two examples compare the interval between a failed pull request run
and the successful run for its direct fix. The clock starts at the failed
workflow's last update. The first interval ends when the next run
starts. The second ends at its final update. Both include any waiting.
The [workflow records](../comparison/results/ci.json) use UTC.
They provide no comparable measure of hands-on time or agent usage.

| Project | Failure | Until next run | Until green |
| --- | --- | ---: | ---: |
| Git Inn | [Source integration terminated](https://github.com/bazer/the-git-inn/actions/runs/49148833311) | 18 min 23 s | [85 min 54 s](https://github.com/bazer/the-git-inn/actions/runs/49151685780) |
| Cinch Inn | [Detailed status comparison failed](https://github.com/bazer/the-cinch-inn/actions/runs/50907491608) | 4 min 17 s | [15 min 51 s](https://github.com/bazer/the-cinch-inn/actions/runs/50910051115) |

- Git Inn's hosted runner reported a shutdown during source integration.
  The log does not establish why. The [fix](https://github.com/bazer/the-git-inn/commit/f192f02d0147e8f9091c90267fe53fca77a1cc58)
  reduced concurrent source compilations from eight to two in the claim
  race and retained eight simultaneous native claims.
- The Cinch comparison called Git Inn's detailed status on Ubuntu 24.04.
  SQLite 3.45.1 lacked `json_pretty`. The [fix](https://github.com/bazer/the-cinch-inn/commit/919883d158ef42ad1d84491156ae32ac6f9f7492)
  supplied a pinned private SQLite 3.46.1 for the reference launcher in
  tests. Both timed clients use the same system SQLite.

These workflows differ in scope, runner load and test setup. Two incidents
cannot establish a general difference in reliability or development speed.
