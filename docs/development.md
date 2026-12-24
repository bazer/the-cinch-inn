# Linux development

## Toolchain

[The bootstrap script](../scripts/toolchain.sh) verifies SHA-256 digests
before extracting [Cinch 65ea4ee](https://github.com/iand675/cinch/tree/65ea4eeaa34be0b5844f7129146261ee3b74182a)
and Tree-sitter CLI 0.25.10. It builds the Rust seed compiler and runtime
with the upstream Cargo lockfiles. The compiler uses the standard library
from the same source tree. We use the seed because the Linux Stage 3
nightlies for 65ea4ee and 2b438d1 exited 1 without diagnostics on a minimal
program during setup. The seed supports linking native objects for probes.

Run `make toolchain` to build just the compiler and runtime. Run `make clean`
to discard project outputs. A fresh checkout with empty Cargo and Cinch
caches reproduces the cold build. Use `make test` to exercise installation
and Git dispatch with each executable alone and both PATH orders. The
[reference download](../scripts/reference.sh) pins the Linux x86-64 release
separately. It also verifies and builds SQLite 3.46.1 from the amalgamation
under `.tools/reference/`. Git Inn 0.8.0 needs `json_pretty` for detailed
tables. Ubuntu 24.04 ships SQLite 3.45.1, which lacks that function. The
private launcher selects the pinned library for the reference process.
Cinch continues to use the system SQLite. Building or installing Cinch
needs neither the reference client nor its private SQLite build.

The compiler runs with `--deny-todo`. Inspect the generated manifest in
`src/build/` for the trust boundary, including the standard library and
native primitives. Stage 1A declares no application axioms or proofs.

### Choose the seed compiler

A new checkout uses Cargo's dev profile for the compiler with debug information
and incremental compilation disabled. For repeated builds on a machine with
enough memory, switch to an optimized compiler in this checkout.

```sh
make toolchain-release
make
```

Use `make toolchain-dev` and then `make` to switch back. Run the switch as a
separate command with no builds running in the checkout. It updates the local
`.tools/cinch` link after both Cargo builds succeed. The next Make invocation
rebuilds dependent outputs even when switching back to a previously built
compiler. `make clean` preserves the selection. Updating the bootstrap script
can reset it to dev.

Both profiles use the same release runtime, standard library, client build
flags and verification requirements. The [compiler study](compiler-study.md)
covers the extra setup time and peak memory of the optimized compiler.

### Local test loop

Run `make test-fast` between edits. It builds the client, the test-only
pause library and the domain executable as needed. Each invocation runs
the domain examples, the full [recovery suite](recovery.md) in disposable
local pools and the CLI tests for the manifest, help, identity and errors.
It needs no reference client or network access once the toolchain is ready.

Keep the build outputs between edits to [reuse the compiler cache](compiler-study.md#stage-8d-local-tests).
If a client build fails, fix the error and rerun the same command.
Use `make verify` for proofs and concurrency models. Run `make test` for
the full suite, including verification, probes, Git Inn coexistence,
behavior comparisons and the two-minute fetch timeout.

### Initial measurements

On Linux x86-64 in a Debian container (Rust 1.99.1, Clang 21), one
`/usr/bin/time -v` run of the seed build took 114 s with 6,131,552 KiB
peak RSS. The first CLI build took 79.57 s and 568,056 KiB. After editing
the usage error and keeping the standard library cache, a clean application
build plus CLI tests took 14.57 s and 394,124 KiB. The unstripped executable
was 10,936,096 bytes. These early observations use a much smaller client. See the
[full native comparison](comparison.md) for repeated measurements of both
clients on the same host.

## Stage 1B boundary probes

Run `make probes` on Linux. Only the probe executable links the native
test helpers. The CLI uses [separate native adapters](pool-creation.md)
for SQLite and Linux in Stage 3.

| Boundary | What ran | Implication for the client |
| --- | --- | --- |
| Arguments | Cinch `process-args` and `process-run` passed spaces, empty strings, Unicode, dashes and shell punctuation to an external `printf`. | Use argument lists. This probe covers the one-shot API with small output. |
| File locks | A second process ran util-linux `flock -n` against a marker locked by Python and then retried after close. | The external tool works without a custom binding. Test the Git child's lock lifetime in Stage 3. |
| SQLite | Two C connections used WAL and `BEGIN IMMEDIATE`. The competing writer saw `SQLITE_BUSY`. Python checked rollback, commit and integrity independently. | This probe uses fixed SQL in a single native call. It does not expose a production connection API. |
| Signals | Cinch probed its own PID. A C handler posted a semaphore on SIGINT, then Cinch returned 130. | Cinch can send signals. Receiving them here requires native support. |

[The smoke model](../probes/model.cinch) assumes a child retains a lock
when its parent dies. It checks three reachable states with the default
4,096-state cap, no fairness assumptions and no liveness claim. This tests
the checker and the cap policy. See the [crash tests](recovery.md) for
actual process lifetime. The seed takes `--deny-todo` on `check` and
`build`, and
`--model-fail-on-capped` on `model inspect`. These probes declare no axioms.
The two project-specific foreign calls in the probe manifest are
`probe_transactions` and `probe_interrupt`.

## Test without installing host compilers

With rootless Podman, pipe the committed source into a disposable Debian
container. This keeps Git configuration, local pools and uncommitted changes
outside the test environment. Debian testing packages change over time.
The source and parser checksums are still enforced.

```sh
git archive HEAD | podman run --rm -i docker.io/library/debian:forky-20261123 sh -ec '
  mkdir /project
  cd /project
  tar xf -
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates curl git make gcc libc6-dev clang rustc cargo nodejs \
    python3 libsqlite3-dev util-linux
  make test
'
```

## Linux CI

The [workflow](../.github/workflows/linux.yml) runs on pull requests, pushes
to `main`, version tags and manual dispatch. A new PR revision cancels an
older run for that PR. Pushing a topic branch does not start a second run.
Only publish artifacts after **every job** succeeds.

- Build and verification start together. Both restore a
  [tool archive](../scripts/ci-tools.sh) containing
  Clang 19, Fish, Zsh, the release seed, its runtime, packages and notices,
  the strict base library and the Git Inn reference tools. Only the build
  job saves the archive. A hit skips package installation. The key covers
  the platform, architecture, bootstrap compiler versions, checkout path
  and setup scripts. Change the key to refresh the archived Ubuntu packages.
- On a miss, both jobs look for a [prebuilt release seed](#prebuilt-release-seed)
  and independently prepare the remaining tools. They use Ubuntu's signed
  indexes and extract packages in the checkout. The runner supplies SQLite
  headers and Git completion. Without a trusted seed, both jobs build it
  from the pinned sources. [PR caches](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#restrictions-for-accessing-a-cache)
  cannot warm the default branch.
- Before archiving the tools, CI checks a standalone program with
  `--deny-todo` to populate the strict Cinch base library. Keep the
  completion settings `CINCH_ZSH_ROOT` and `CINCH_FISH_DATA` local to
  the shell tests. The [seed](https://github.com/iand675/cinch/blob/65ea4eeaa34be0b5844f7129146261ee3b74182a/seed/src/base_artifact.rs#L174-L200)
  hashes extra `CINCH_*` variables into the base library key. When the
  client compiles, look for `base artifact: hit` with the same key in
  both build and verify logs.
  The [Make wrapper](../scripts/ci-make.sh) warns if a job reports a miss
  or never reports a hit. Client builds, tests and disposable pools stay
  out of this cache.
- A separate cache stores the executable, manifest and the reusable
  objects of generic functions selected by the compiler during linking.
  The build job always prepares the native objects and generated source.
  The [client key](../scripts/ci-client-key.sh) covers the tool archive key,
  runner image, tracked source paths and contents, Makefile, scripts, Linux
  workflow, compiler, runtime, native objects, generated width module and
  SQLite library. Only an exact PR hit can reuse the pair. Make checks the
  restored target against the new checkout.
- For a source edit, a matching tools key, runner image, seed, runtime and
  Clang allow a partial hit. The [build step](../scripts/ci-client.sh)
  extracts only the instantiation objects and their package interfaces.
  [Cinch](https://github.com/iand675/cinch/blob/65ea4eeaa34be0b5844f7129146261ee3b74182a/seed/src/instantiate.rs#L195-L286)
  keys each by its template, representation, contracts and compiler settings.
  A changed key requires a new object. The client always goes through
  `cinch build --deny-todo` on a partial hit. Only the pairs used by this
  build enter the next archive. It contains no query cache or LLVM IR.
  Pushes to `main` always compile
  and can populate the cache for later PRs. Tags and manual runs always
  compile and bypass this cache. No test results are cached.
- The build job checks installation, completions and the release package
  in parallel on every run. All three must pass before it bundles the
  tracked files from `git ls-files -z`, the release package, the reference
  client and the test pause library in a Zstandard-compressed tar file. The comparison
  and SSH jobs unpack it in empty workspaces. They need no Git checkout.
  Each checks the release digests and tests the packaged executable.
  The first comparison job saves the release files as `linux-x86_64`.
- In the verification job, `make test-reference` runs the Git Inn cases
  while the client builds. Reserve the `Reference*` class prefix for tests
  that can run with only Git Inn and the pause library. All other cases,
  including mixed-client comparisons, run after the build in five jobs.
  Running `python3 comparison/ci_tests.py 0 1` without a group still
  selects every comparison. The proof checks wait for the domain tests.
  The concurrency models use distinct temporary directories for the retry
  and ownership variants.
  The two counterexamples run separately. All inspections still use
  `--model-fail-on-capped`.
- The [CI runner](../comparison/ci_tests.py) discovers every
  `comparison/test_*.py` case. It schedules longer scenarios first, using
  the test ID to break ties. Each case goes to the job with the least
  estimated work so far. Estimates affect order and placement only.
  Cases without an estimate get one unit of work. Four worker processes per group
  take the next case as they finish. The log shows cases taking at least
  two seconds to help spot changes in the distribution. Each fixture
  has a new working repository and a bare server with copied Git objects.
  The local Make targets still run their named suites directly.
- The SSH job also runs the booking history comparison. The [SSH script](../tests/ssh.sh)
  caches only the empty image built from the pinned Dockerfile. A separate
  container runs each combination of client and address format. All four
  start in parallel with loopback only, temporary keys and a new agent.
  Both clients must pass the SSH and SCP cases.
  Local runs still build and remove their own image by default.
- On PRs and ordinary pushes to `main`, the [upload-pack fixture](../comparison/alarm_upload.py)
  checks the timeout supervisor's arguments, sends it an early alarm and
  requires termination of the stalled transport. The test checks the
  blocked reservation and successful retry. Local `make test`, manual CI
  and version tags still wait for the real 120-second deadline. Use
  `TEST_FETCH_ALARM=1 make test-sync` to exercise the fast path locally.

To evaluate latency, report the wall time from workflow creation through
completion, separate hits or misses for tools, client and SSH image,
and the interval from the first post-build job starting through the last
one finishing. Include the separate SSH job in that interval.
The earlier Git Inn tests count toward verification and the whole run.
Sum job durations separately to estimate runner use. See
[stage 9](compiler-study.md#stage-9-linux-ci) for cold and warm runs on
the same commit and [stage 10C](compiler-study.md#10c-complete-pr-runs-after-source-edits)
for first attempts compiling a changed client.

### Prebuilt release seed

A push to `main` saves the optimized Cinch compiler, matching runtime,
packages, license and Unicode notice as a separate Actions artifact.
The [lookup](../scripts/ci_seed.py) keys the bundle by its format, Ubuntu
24.04 x86-64, absolute installation path and the full bootstrap script
(including the Cinch revision and both download checksums). The seed embeds
the path. Updating Rust on the runner or changing the reference client can
invalidate the tools cache while leaving the seed usable.

Only a successful push to `main` in this repository's Linux workflow
can supply the seed. CI checks the producing run and verifies the downloaded
ZIP against the SHA-256 digest from the Actions API before unpacking it.
A digest mismatch stops the job. A missing artifact or unavailable API
leaves the normal source build in place. The archive is retained for 90
days. A push to `main` refreshes it when fewer than 14 days remain.
The first successful push with a new recipe has to supply it before
subsequent cold jobs can reuse it.

This artifact is for CI only. Local builds still use the pinned sources.
The seed is independent of the client and the strict base library, which
CI prepares with the selected Clang when rebuilding the tools cache.

## Package and verify a release

Use a clean checkout of the intended release commit. Manually run the Linux
workflow on that commit to include the real fetch deadline. The local
equivalents are `make test`, `make test-completions`, `make test-ssh` and
`make test-release TAG=v0.1.0`. The [packaging script](../scripts/package.sh)
checks the tag against the executable, the pinned compiler revision and
the database schema. It stages the tested executable, third-party notices
and SHA-256 checksums in `build/release/`.

The [release tests](../tests/release.py) keep a Git Inn booking active in
a separate pool throughout installation and removal. They also check
source installation in a private prefix, an incorrect tag and refusal to
uninstall a different build.

The [Linux workflow](../.github/workflows/linux.yml) saves the tested files
as `linux-x86_64` for each run. Publication is
separate. Use the artifact from the successful run for the release commit
on `main`. Run `sha256sum --strict -c SHA256SUMS` inside the download
directory and follow the [installation check](installation.md). Publish
those three files at the same commit, then repeat the checks with a
fresh download from the release.

## Complete Linux PR time

After a successful first PR attempt, [Linux PR timing](../.github/workflows/feedback.yml)
reads the completed Linux workflow metadata. It adds no jobs to the PR
workflow. Find the summary and the `linux-run-<run-id>` artifact on the
separate reporting run on the default branch. The JSON is retained for
30 days. It contains timestamps, job names, conclusions, commit and run
identity. The report never reads a PR checkout, its logs or its artifacts.

In `linux-run.json`, `seconds.queue` ends when the first job starts,
`seconds.first` when the first job finishes and `seconds.complete` at the
workflow's `updatedAt`. All three start at workflow creation and include
initial queue time. GitHub reports whole seconds. A rerun retains the
original creation time, so the report excludes reruns. A failed, cancelled
or partial run is unsuitable for a successful-run latency baseline.
The timing report itself runs after the measured interval. Use the job
list and cache information in the original run to interpret changes in
coverage or build costs.
