# Building Git Cinch with two Rust seed profiles

The optimized seed reduced the median rebuild after a help edit by **80%**,
from 79.9 s to 16.3 s. It also cost 232 s more to compile and used about
11.3 GiB peak memory during bootstrap. The [profile switch](development.md#choose-the-seed-compiler)
is opt-in for local builds. New checkouts default to dev. [Linux CI](development.md#linux-ci)
now caches the release seed for reuse across builds.
The [final measurements](#stage-8e-build-test-and-ci-times) include
the local test loop and the time until every PR check finished.

We measured [Git Cinch 0.1.0](https://github.com/bazer/the-cinch-inn/tree/ad61712c839fdf3dc886b7bfdce4e9942d33560c)
on 23 December 2026 in a rootless Debian container on a Ryzen 9 5900X
with 24 logical CPUs available. Both profiles used Cinch seed `65ea4ee`,
Rust 1.99.1, Clang 21.1.8 and SQLite 3.54.1. The
[build samples](../comparison/results/compiler-builds.json) include the
host, compiler commands, hashes and versions. The [earlier comparison](comparison.md)
used a different Git Cinch commit and is unchanged.

## Cost per build

Seed rows cover one compiler build each. The remaining rows show the
median and range of three client builds. Peak memory is the median
high-water mark of the largest process. Concurrent children can use more
in total. Bytes are for the resulting compiler or client executable.

| Compiler | Build | Median s (range) | Peak MiB | Bytes |
| --- | --- | ---: | ---: | ---: |
| dev | Seed | 124.651 | 5964.6 | 196,241,392 |
| dev | Clean, cold | 145.767 (145.135–146.850) | 738.5 | 15,206,240 |
| dev | Clean, warm | 79.297 (78.557–80.008) | 689.2 | 15,206,240 |
| dev | Unchanged | 0.010 (0.009–0.011) | 11.9 | 15,206,240 |
| dev | Edit, warm | 79.894 (77.862–80.059) | 688.3 | 15,206,240 |
| release | Seed | 356.436 | 11585.9 | 82,544,800 |
| release | Clean, cold | 58.877 (58.774–60.714) | 679.8 | 15,206,240 |
| release | Clean, warm | 16.552 (16.443–16.952) | 639.6 | 15,206,240 |
| release | Unchanged | 0.010 (0.009–0.013) | 11.8 | 15,206,240 |
| release | Edit, warm | 16.273 (16.127–16.986) | 639.7 | 15,206,240 |

Starting from scratch, the cold client build saved 86.9 s with the release
seed. That left 144.9 s of extra setup time. Each subsequent edit saved
63.6 s, so the optimized seed paid for itself after **three edits** on
this host. This estimate compares two fresh installations. Switching
from an already installed dev compiler incurs the entire release build
cost. With a warm cache, a real edit still cost nearly as much as a
clean client build. The unchanged figure measures Make skipping work.

For each source variant both profiles produced the same SHA-256 digest
across runs. The edited binary differed from the original and displayed
the new help text. These measurements cover the build alone. They exclude
test time, CI setup and queue delays.

## Where the warm build spent time

The [three instrumented builds](../comparison/results/compiler-traces.json)
used the release seed. The table shows medians of intervals between
driver events. The final row is the difference between the wall time
of each Make invocation and the driver's last timestamp. It includes
several operations, so it cannot isolate the cost of linking.

| Driver interval | Median s |
| --- | ---: |
| Before check | 1.023 |
| Check | 6.118 |
| Contracts and interfaces | 0.826 |
| To optimization | 0.254 |
| Optimization | 3.118 |
| To code generation | 0.376 |
| Code generation | 0.465 |
| Outside driver trace | 4.835 |

Each trace recorded 153 module names and 2,697 declaration names.
The largest module body intervals were `data/unicode/tables` (524 ms
median), `text/json/value` (343 ms) and `cli/catalog` (159 ms).
The costliest individual declaration was `cli/catalog.command-index`
(101 ms), followed by `build/width.is-wide-codepoint` (36 ms) and
`data/unicode/names.unicode-table` (36 ms).

Even the largest single declaration accounted for less than 1% of the
warm build in this checker measurement. The follow-up measures changes
across the entire client build.

## Stage 8C. Reducing the work per build

The [before](https://github.com/bazer/the-cinch-inn/tree/506fc001e943dc4a236b82204ecd2d429a2f2e71)
and [after](https://github.com/bazer/the-cinch-inn/tree/c77886690be5e0cc11044d55e9485c46f9712b52)
builds use the same release seed and strict proof checks. Two small
changes reduce the work on a warm build.

- The generated terminal width module imports `unicode-is-mark-code`
  directly from `data/unicode/kernel`. This is the function the public
  Unicode module re-exports. The client still uses the same Unicode 17
  classification tables. Its manifest now lists 150 modules, down from
  153 after dropping `data/unicode`, `data/unicode/names` and
  `data/unicode/range`. The pinned sources stay unchanged.
- The overview and command index take the topic list as an argument.
  The checker previously evaluated the two constant pages. Passing the
  list when help is requested moves some work to that command.

### Measurements

The [samples](../comparison/results/compiler-warm.json) cover four rounds
on the same Linux machine as the original study. Each round measures a
clean client build and a rebuild after changing a help heading. Both
use a warm base library. The table shows medians in seconds.

| Warm client build | Before (range) | After (range) | Time saved |
| --- | ---: | ---: | ---: |
| Clean | 15.447 (15.388–15.576) | 14.627 (14.575–14.638) | 5.3% |
| After a help edit | 15.236 (15.171–15.306) | 14.353 (14.298–14.420) | 5.8% |

The client built faster in every pair. Median peak memory for a clean
build fell from 642 to 617 MiB. The binary grew by 41,384 bytes (0.27%).
In a separate spot check of 100 invocations per variant after four
warmups, median `help commands` time rose from 2.26 to 2.40 ms.
The median for `--help` stayed near 2.21 ms. Both commands produced
byte-identical output. These timings include process startup.

### Choosing the changes

In a separate diagnostic build of the original client, the checker took
7.45 s and optimization took 3.24 s. Timing wrappers recorded 0.20 s
in the native C compiler and 4.55 s in Clang, **including** 0.49 s in the
linker. We timed the real executables on `PATH` and used Clang's `-B`
option to route the link through the timed `ld`. The resulting binary
matched the original byte for byte. With both changes the checker took
6.11 s and optimization took 2.30 s. These individual instrumented builds
guide the investigation. The paired runs above exclude tracing and wrappers.

We also tested a single simplifier iteration. It reduced optimization
time but changed code generation across the client. We kept the normal
optimizer settings. Precompiling just the Unicode tables cost 5.81 s
up front. A larger package containing JSON and Unicode failed the
compiler's interface check for the layout of `UnicodeCase`. Neither
package is required by the build.

### Reproduce the paired builds

Use a checkout containing both commits. The [runner](../comparison/bench_warm.py)
creates two temporary clones and warms each once. They share a private
compiler cache. The first revision alternates each round. Each timed build
must record a base hit, and each edit must produce a different binary
whose help shows the new heading.

```sh
make toolchain-release
work=$(mktemp -d)
python3 comparison/bench_warm.py 506fc00 c778866 --count 4 > "$work/compiler-warm.json"
```

## Stage 8D. Local tests

[`make test-fast`](development.md#local-test-loop) keeps the existing Make
and Cinch caches and reruns the tests every time. We measured the whole
command on the same host with the release seed, a warm base library, a
primed client and domain executable, and disposable Git fixtures on tmpfs.
The reference client was absent. Five unchanged runs took 3.93, 3.92,
3.92, 3.93 and 3.97 seconds. Each edit below was measured once.

| Input to `make test-fast` | Compiler work | Seconds |
| --- | --- | ---: |
| Unchanged, median | Make skipped compilation | 3.93 |
| Touch the catalog or append a comment | Cinch verified the cached output | 4.20 each |
| Add a string constant to `src/native/linux.c` | Recompile one object and relink from cached LLVM IR | 8.59 |
| Change the help heading in `src/cli/catalog.cinch` | Rebuild client using the cached base library | 18.32 |

To inspect a run, set `CINCH_DEBUG_QUERY_CACHE=1` and
`CINCH_DEBUG_BASE_ARTIFACT=1` in the environment. The comment preserved
the client digest. The new heading appeared in `--help`. The string
constant appeared in the binary and disappeared when the C edit was undone.

The relink after undoing the C edit produced a different digest from a
full compile of the same source. We recorded Clang's arguments for both
builds. The seed placed `base.o` before the 32 instantiation objects on
a full compile and after them on an IR cache hit. Moving that one argument
back and replaying the link reproduced the full build byte for byte.
Use a clean project build for binary comparisons.

Deleting an imported file used to leave Make with fewer prerequisites
and an apparently current client. The build now tracks module directories
as well as individual sources. Removing the catalog failed twice in a row
before the client tests could run. Restoring it allowed a cache hit.
A syntax error also stopped the run. Repairing the file and restoring the
original heading reproduced the original client digest without cleaning.

## Stage 8E. Build, test and CI times

### Local feedback

We repeated the release measurements on [the merged 8D client](https://github.com/bazer/the-cinch-inn/tree/10ae0f161924b4c613a06a31fa3234657213cc1b).
The [18 samples](../comparison/results/compiler-cycle.json) cover three
rounds on the same host as the original study. Each round uses a new
clone and empty private cache, with the release seed already installed.
The timings include the full Make invocation. The fast test rows include
the build, domain examples, recovery tests and independent CLI tests.

| Command | Input | Median s | Range s |
| --- | --- | ---: | ---: |
| `make all` | Clean, cold | 55.466 | 55.431–55.520 |
| `make all` | Clean, warm | 14.220 | 14.212–14.233 |
| `make all` | Unchanged | 0.009 | 0.009–0.009 |
| `make all` | Edit, warm | 14.024 | 13.989–14.077 |
| `make test-fast` | Unchanged | 3.916 | 3.908–3.918 |
| `make test-fast` | Edit, warm | 17.869 | 17.829–17.970 |

After a help edit the entire `make test-fast` run took **17.87 s** at the
median. Building the client alone accounted for about 14 s. An unchanged
run still spent 3.92 s running the tests. The original and edited clients
each had a stable, distinct SHA-256 digest across all three rounds.

Use the [runner](../comparison/bench_compile.py) from a checkout containing
the measured commit. The first four observations in each round follow
the original build protocol. The runner then restores the help heading
and runs `make test-fast` once outside the timer to prepare the domain
executable and pause library. It measures the unchanged test run and
repeats the same heading edit. Only the temporary clone's bootstrap script
timestamp is aligned to the installed seed to preserve the profile during
installation tests.

```sh
make toolchain-release
work=$(mktemp -d)
python3 comparison/bench_compile.py --cycle --revision 10ae0f1 --count 3 > "$work/compiler-cycle.json"
```

### Pull request latency

The three warm attempts finished in **103–126 s**. In each, the behavior
jobs finished within 42 s of the first one starting. The build job ran
before them. Even a warm run exceeded one minute end to end.

| PR | Tool cache | First check | Behavior span | Whole run | Job sum |
| --- | --- | ---: | ---: | ---: | ---: |
| [#39](https://github.com/bazer/the-cinch-inn/actions/runs/51224140060/attempts/1) | none | 1112 s | — | 1113 s | 1110 s |
| [#40](https://github.com/bazer/the-cinch-inn/actions/runs/51233972324/attempts/1) | miss | 632 s | 52 s | 686 s | 761 s |
| [#40](https://github.com/bazer/the-cinch-inn/actions/runs/51233972324/attempts/2) | hit | 60 s | 41 s | 103 s | 167 s |
| [#41](https://github.com/bazer/the-cinch-inn/actions/runs/51325873558/attempts/1) | hit | 88 s | 36 s | 126 s | 189 s |
| [#42](https://github.com/bazer/the-cinch-inn/actions/runs/51329311472/attempts/1) | hit | 63 s | 42 s | 108 s | 173 s |

The [workflow timestamps](../comparison/results/compiler-ci.json) come from
`gh run view RUN --attempt N --json createdAt,startedAt,updatedAt,jobs,headSha`
and the cache status from the build logs. First check and whole run start
at workflow creation and end at the earliest job completion and workflow
completion respectively. The rerun starts at its own `startedAt` because
GitHub retains the original creation time. Behavior span includes runner
setup, downloads and teardown across all three parallel jobs. Job sum
adds individual job durations and includes overlapping time. For #39 the
steps alone spanned 18 min 28 s. Workflow creation through completion
took 18 min 33 s.

The two #40 attempts tested the same commit. Preparing tools took 556 s
on the miss and less than one reported second on the hit. In #42 the
dependency installation took 17 s and the build and verification step
took 29 s. The old #39 workflow built the dev seed and ran tests serially
with a real fetch deadline. The [new workflow](development.md#linux-ci)
also changes scheduling and uses an early alarm on PRs. The total
improvement combines these changes with the compiler work.

### Complete verification

On the measured revision, the following command passed in **287.42 s**
with clean client outputs, warm tools and a warm base library. It includes
the real 120-second fetch deadline. The 38 Python suites reported 410
passing cases. Domain examples, shell completion checks and package
checksums also passed. We ran the [isolated SSH tests](../tests/ssh.sh)
separately using the same binaries and rootless Podman. Both clients
passed both SSH URL and SCP-style address cases.

```sh
unset TEST_FETCH_ALARM
make clean
make -j4 --output-sync=target test test-completions test-release TAG=v0.1.0
make test-ssh CONTAINER_ENGINE=podman
```

The [proof index](proofs.md) covers 42 named proofs and the five-state
phase model. Builds and checks used `--deny-todo`. The client, domain,
phase and concurrency manifests declared only standard library primitives.
With `--model-fail-on-capped`, all four machines stayed below 4,096 states.
The [concurrency checks](concurrency.md) covered 305 states for `RoomRace`
and 31 for `TwoRooms`. Only `RoomRace` assumes weak fairness for child exit,
owner retry and request replay, and strong fairness for success.
The [lock probe](development.md#stage-1b-boundary-probes) covered three states.

## Stage 9. Linux CI

The full PR workflow finished in **49 s** when it reused the client and
its manifest. Compiling the client took the total to **73 s**. Both
attempts on `1dd5a30` reused the tool archive and SSH image. Only the
rerun met the one-minute target.

| Attempt | Client | First check | Behavior span | Whole run | Job sum |
| --- | --- | ---: | ---: | ---: | ---: |
| [First](https://github.com/bazer/the-cinch-inn/actions/runs/51362045750/attempts/1) | compiled | 32 s | 26 s | 73 s | 202 s |
| [Rerun](https://github.com/bazer/the-cinch-inn/actions/runs/51362045750/attempts/2) | reused | 23 s | 23 s | 49 s | 177 s |

The first attempt spent 24 s building the client. The rerun logged
`REUSE_CLIENT: true`. All eight jobs passed both times, including 396
comparison cases, five concurrency tests and all four SSH and SCP cases.
The [cache key test](../comparison/test_compile.py) checks that edits,
renames and deletions invalidate the client. Changes to client sources
require recompilation. This pair measures one workflow on one revision.
Runner availability and cache state can change the total.

### Earlier measurements

The [first attempt](https://github.com/bazer/the-cinch-inn/actions/runs/51348614045/attempts/1)
and [rerun](https://github.com/bazer/the-cinch-inn/actions/runs/51348614045/attempts/2)
on `7c968a6` passed all eight jobs. Using the [same timing rules](#pull-request-latency),
the complete runs took 521 s and 211 s. The behavior jobs including SSH
spanned 38 s and 31 s respectively. Both runs missed the one-minute target.

The rerun restored both archives, but the client build and verification
still rebuilt the base library. The preparation step stored key `07dbd60a…`.
Adding two shell completion variables to later steps changed the key to
`02a02f41…`. Parallel verification processes then compiled the same library
before any could store it. Check the [compiler cache logs](development.md#linux-ci)
as well as the GitHub cache result when reproducing these measurements.

After scoping those variables to the shell tests, all six compiler lookups
used the prepared key on `b4701c5`. Both runs passed all eight jobs.
Each run covered 395 comparison cases and tested both clients over SSH
and SCP.

| Attempt | Tools | First check | Behavior span | Whole run | Job sum |
| --- | --- | ---: | ---: | ---: | ---: |
| [First](https://github.com/bazer/the-cinch-inn/actions/runs/51351992308/attempts/1) | miss | 431 s | 33 s | 469 s | 613 s |
| [Rerun](https://github.com/bazer/the-cinch-inn/actions/runs/51351992308/attempts/2) | hit | 49 s | 28 s | 87 s | 221 s |

Tool preparation took 401 s on the first attempt. On the rerun, the
client compiled in 18 s, but the build job finished 49 s after the start.
Verification needed no client files and still waited until second 52 to
start. It finished last, at second 87. This led us to start verification
alongside the build and move the separate release upload to the SSH job.

On `81df91f`, the two warm runs with parallel verification passed all
eight jobs. The SSH job finished last in both runs. The client compiled
in 20 s and 21 s respectively.

| Attempt | Tools | First check | Behavior span | Whole run | Job sum |
| --- | --- | ---: | ---: | ---: | ---: |
| [First](https://github.com/bazer/the-cinch-inn/actions/runs/51356528712/attempts/1) | hit | 30 s | 25 s | 69 s | 202 s |
| [Rerun](https://github.com/bazer/the-cinch-inn/actions/runs/51356528712/attempts/2) | hit | 35 s | 31 s | 71 s | 203 s |

On the rerun, the SSH job took 30 s, including 9 s for the lifecycle
and transport tests. The last comparison finished at 64 s. To shorten
both paths, we bundled the tracked files with the clients, increased
the number of comparison jobs from five to seven and ran the two SSH
address formats concurrently. The first comparison job took over the
release upload.

Both runs on `4e668f3` passed all ten jobs with warm tools. The first
rebuilt the SSH image. The rerun reused it. Both compiled the client.

| Attempt | SSH image | First check | Behavior span | Whole run | Job sum |
| --- | --- | ---: | ---: | ---: | ---: |
| [First](https://github.com/bazer/the-cinch-inn/actions/runs/51359681869/attempts/1) | miss | 33 s | 34 s | 83 s | 236 s |
| [Rerun](https://github.com/bazer/the-cinch-inn/actions/runs/51359681869/attempts/2) | hit | 41 s | 26 s | 77 s | 226 s |

Excluding SSH, the seven comparison jobs spanned 26 s on both attempts
and consumed 129 and 128 runner-seconds. The five on `81df91f` spanned
24 and 25 s and consumed 110 and 111 runner-seconds. These are small
samples on different runners. We returned to five jobs because the extra
parallelism showed no time saving. We kept the single test archive and
the four isolated SSH cases.

The rerun spent 28 s compiling the same client. This led to the
[PR cache](development.md#linux-ci) measured at the start of this section.

## Stage 10. Compiler reuse

### 10A. Recovering a prebuilt seed

The [first push to main after stage 9](https://github.com/bazer/the-cinch-inn/actions/runs/51370678228)
took 720 s. The build job spent 640 s preparing tools on a cache miss.
The [prebuilt seed](development.md#prebuilt-release-seed) gives both jobs
a second source for the compiler when the Linux tools cache is empty.
It does not replace installation of the Ubuntu dependencies, the Git Inn
reference build or preparation of the strict base library.

In one local round trip on the host below, Cargo reported 5 min 56 s
for the release compiler and 8.23 s for the runtime. Extracting the
155,863,040-byte seed tar into an empty tools directory at the original
path took 0.48 s. The compiler and runtime digests matched. With no Rust
source tree present, the strict base took 41.87 s and the application
build took 18.68 s. All four CLI smoke tests passed. These local timings
exclude GitHub transfers and do not estimate the full cold workflow.

### 10B. Rebuilding after an edit

We built [504bce3](https://github.com/bazer/the-cinch-inn/tree/504bce3c7144242390106ca60ed0206e83cdbfbb)
with the pinned release seed on a Ryzen 9 5900X in rootless Podman.
Each timed build changed the same help heading and started with the
strict base library cached. We deleted all project outputs, including
the query cache, before each measurement. Each pair alternated which
variant went first. The object reuse variant started with a copy of the
compiler's instantiation directory from the **unedited** program.

| Instantiation objects | Hits | Misses | Median s | Range s |
| --- | ---: | ---: | ---: | ---: |
| Empty | 0 | 32 | 18.845 | 18.680–19.158 |
| From previous build | 32 | 0 | 15.604 | 15.513–16.078 |

The median fell by 3.24 s (17.2%). All eight edited binaries had the same
digest and displayed the changed help text. Their compiler manifests
also matched byte for byte. The original executable had a different digest.
These [samples](../comparison/results/compiler-incremental.json) time
the Make invocation only. They exclude copying the cache, network transfers
and CI scheduling. Changes that require different generic instantiations
can have fewer hits.

The pinned driver's query cache covers the whole program's tokens.
A changed heading misses it. Instantiation objects have independent keys,
so a build can reuse compiled copies of generic functions while checking
and generating the edited application again. CI stores just the required
object and interface files alongside the existing client archive. The
full benchmark directory also contains intermediate LLVM files.

A separate local exercise of the CI scripts tested the smaller archive.
We removed the client outputs and instantiation directory, changed the
heading, and restored the 32 object and interface pairs. This build
took 15.71 s. Repeating the build from the same source with an empty
instantiation directory took 18.86 s and produced identical binary and
manifest digests. Restoring the original source reproduced its digests.

To repeat the [experiment](../comparison/bench_incremental.py), use a
checkout of the revision to measure with the release seed selected. The
benchmark checks out its own copy of HEAD in a temporary directory.

```sh
make toolchain-release
python3 comparison/bench_incremental.py --count 4 > /tmp/compiler-incremental.json
```

### 10C. Complete PR runs after source edits

Each row is a first attempt on [PR #46](https://github.com/bazer/the-cinch-inn/pull/46).
Each changed a help page in `src/cli/catalog.cinch` and required the new
text in a comparison test. Locally the previous executable failed that
assertion. The build logs show `REUSE_CLIENT: false`, a strict base hit,
restored compiler objects and 64 files saved from the link. The tools
and SSH image caches were warm. Each run passed all 401 comparison cases,
all four SSH combinations, all five model cases and the other checks.

The [timestamps](../comparison/results/compiler-edit-ci.json) use the
same clock as stage 9. Compile measures the client build step, including
object extraction and archiving. The behavior span covers the five
comparison jobs and SSH, including setup and teardown. Whole run includes
queueing and ends at workflow completion. Job sum counts overlapping work.

| Client edit | Compile | First check | Behavior span | Whole run | Job sum |
| --- | ---: | ---: | ---: | ---: | ---: |
| [33ca648](https://github.com/bazer/the-cinch-inn/actions/runs/51442974703/attempts/1) | 18 s | 36 s | 34 s | 77 s | 214 s |
| [22151f0](https://github.com/bazer/the-cinch-inn/actions/runs/51444150431/attempts/1) | 15 s | 33 s | 28 s | 63 s | 200 s |
| [81283fb](https://github.com/bazer/the-cinch-inn/actions/runs/51444972410/attempts/1) | 23 s | 44 s | 21 s | 68 s | 208 s |
| [e71cff6](https://github.com/bazer/the-cinch-inn/actions/runs/51445521845/attempts/1) | 21 s | 44 s | 20 s | 67 s | 184 s |

The first edit clarified stale heartbeats in `status`. Its comparison
steps took 11–24 s. We timed all 401 cases locally with four worker
processes and grouped them by approximate cost. Several long scenarios
exercise both clients or repeat a full lifecycle for each schema.
We used four relative weights. Unclassified cases cost one unit,
transport and local source cases generally cost two, the longer
comparisons cost six and the longest scenarios cost twelve. Each job
takes the next case when it has the least estimated work.

The second edit clarified which session to use for `retry`. It also
scheduled the longer scenarios first and ran the installation tests
alongside completions and release checks. No test result was reused.

In the third edit, `room` explained how to recover from a stale heartbeat.
For this and the fourth edit we ran the 81 Git Inn-only cases alongside
the proofs and models in `verify`. A local run passed these cases
with no Cinch executable present. The five comparison jobs after the
build ran the other 320 cases against the packaged
client and the reference. The behavior span covers only the work after
the build. The whole run and job sum include the earlier cases.

The fourth edit clarified which task and session to use after a lost
`book` response. The workflow and test distribution were unchanged from
the third edit.

The new schedule finished in 68 s and 67 s with warm tools. Neither run
met the 60 s target. In both, the build finished at second 44 and the
post-build jobs began at second 46. Their span fell from 34 s on the
first edit to 21 s and 20 s. The fastest full run took 63 s on the
second edit, when compilation took 15 s. Compiler time varied from 15 s
to 23 s across these four runners, so the change in total time cannot
be attributed to scheduling alone. The next place to look is the time
from workflow creation to the packaged client reaching the test jobs.

We also checked the fourth edit locally with the seed from
[the successful main build](https://github.com/bazer/the-cinch-inn/actions/runs/51405073957).
With a warm strict base library, the client script took 15.38 s with
objects from the previous edit and 18.77 s with an empty instantiation
directory. Each started with clean project outputs. Both builds and a
subsequent exact cache restore produced identical SHA-256 digests for
the executable and manifest.

To repeat the measurement, push a distinct help edit and an assertion
that fails against the old client. Take the first attempt for that commit.
Record the build and verification cache keys, client restore mode, strict
base hit and SSH image hit from the logs. Add the comparison counts from
`verify` and the five shards, keeping the five model checks separate.
Use the following command for timestamps and the client step interval.

```sh
gh run view "$RUN_ID" --repo bazer/the-cinch-inn --attempt 1 \
  --json url,event,headSha,createdAt,startedAt,updatedAt,conclusion,attempt,jobs
```

## Reproduce the study

Use a fresh checkout with the [Linux development tools](../README.md#build-and-try-it).
Run as an ordinary user on one idle machine with no custom Cargo configuration
or Rust flags. Leave enough memory for the release compiler build. Run the
following commands at the repository root with the measured client commit
available locally. Only the bootstrap needs network access.

```sh
set -eu
work=$(mktemp -d)
rev=ad61712c839fdf3dc886b7bfdce4e9942d33560c
python3 comparison/bench_compile.py --bootstrap > "$work/seed.json"
python3 comparison/bench_compile.py --run "$work/seed.json" --revision "$rev" --count 3 > "$work/builds.json"
python3 comparison/bench_compile.py --trace "$work/seed.json" --revision "$rev" --count 3 > "$work/traces.json"
python3 comparison/compile_report.py "$work/builds.json" "$work/traces.json"
```

The [runner](../comparison/bench_compile.py) prepares the pinned sources
and parser, fetches locked Rust dependencies and builds the release runtime
once. It times one offline build of each seed, release first, from empty
profile directories with incremental compilation and dev debug information
disabled. Treat setup costs as estimates. Downloads, runtime compilation and
client work are outside the seed timer. No compiler is selected in the
calling checkout.

Each round uses separate temporary clones, homes and XDG caches for the two
profiles. Release goes first in odd rounds, dev in even rounds. Runs are
sequential. The kernel page cache stays warm where possible. Each observation
uses the [native comparison timer](benchmarks.md#build-cost) and
`make -o .tools/cinch all`. The Make timer includes native objects, Cinch,
Clang and linking. Version and help checks run afterward.

1. **Clean, cold** starts with no client outputs and no shared Cinch cache.
2. **Clean, warm** repeats the build after `make clean` removes project
   outputs, including the project query cache. The shared cache survives.
3. **Unchanged** repeats Make. The binary timestamp must stay unchanged.
4. **Edit, warm** changes one help heading in `src/cli/catalog.cinch`.
   The timestamp must change and the new heading must appear in help.

The runner requires an explicit base artifact miss, hit, no lookup and hit
respectively from `CINCH_DEBUG_BASE_ARTIFACT=1`. The cold to warm difference
includes all reusable shared compiler work. The edit measures one source
change with prior project outputs still present.

The separate trace series repeats the cold and warm clean builds with the
release seed, enabling `CINCH_TRACE_DRIVER_PHASES=1` and `CINCH_MEM_PROFILE=1`
only for the warm build. The [trace reader](../comparison/compile_trace.py)
subtracts timestamps within each clock. It retains driver boundaries,
resident memory and the ten most expensive module and declaration bodies
per trace. These checker intervals include nested work and can overlap.
The time outside the driver trace includes Make, native compilation, Clang,
linking and process overhead.
