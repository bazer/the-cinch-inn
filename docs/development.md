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
