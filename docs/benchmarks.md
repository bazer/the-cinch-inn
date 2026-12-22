# Reproduce the native comparison

Run on one idle x86-64 Linux host as an ordinary user. Use clean disposable
checkouts of both projects. The [build dependencies](../README.md#build-and-try-it)
must be installed, including Python 3.11 or later. Make `cc`, Node, Clang,
Make and Git available on the system search path. Set `CINCH_CLANG` if
Clang has a version suffix. Use a single shared system SQLite installation
and space for the builds and all three sets of disposable pools.

## Run

From the Cinch checkout at the revision under test, prepare the compilers
once. The reference installer requires a new `.tools` directory. Run the
following in Bash with network access for the initial downloads.

```sh
set -eu
umask 077
work=$(mktemp -d)
git clone -q --branch v0.8.0 --single-branch https://github.com/bazer/the-git-inn.git "$work/inn"
(cd "$work/inn" && bash scripts/ci-tools.sh .tools compiler-only)
make toolchain
python3 comparison/bench_sources.py --inn "$work/inn" > "$work/sources.json"
python3 comparison/bench_build.py --inn "$work/inn" --count 3 \
    --save-clean "$work/binaries" > "$work/build.json"
python3 comparison/bench_runtime.py --binaries "$work/binaries" \
    --sizes 1 6 24 --warmup 3 --count 30 > "$work/runtime.json"
python3 comparison/bench_report.py "$work"
echo "$work"
```

Keep all three reports together. [bench_report.py](../comparison/bench_report.py)
checks the host metadata, revisions and binary identities before rendering
the tables. It recomputes both timing summaries from the samples. Discard
incomplete runs. No step requires an installed
client, a live pool or a remote Git service during measurement.

## Build cost

[bench_build.py](../comparison/bench_build.py) takes the two HEAD commits.
It checks the reference against Git Inn 0.8.0. It alternates which client
runs first and creates an independent checkout and empty home for each
pair of clean and incremental builds. Only the preinstalled toolchain is
linked into the checkout. The OS page cache is left alone. Downloads,
compiler bootstrap, repository setup and verification are outside the timer.

- **Clean** starts with no application outputs.
- **Unchanged** repeats the same Make target. The output timestamp must
  remain unchanged.
- **Edit** changes one help heading in the command catalog. The binary
  must be rebuilt and show the new heading.

The timer covers Make through process exit. Each sample uses a fresh
Python helper. On Linux the peak resident set size in KiB is the largest
child high-water mark reported by `getrusage(RUSAGE_CHILDREN)`. Concurrent
processes can use more memory in total. The report retains individual
samples, range and median for elapsed time, memory and unstripped output
bytes as built by each project's Make target. The Cinch target passes
`-o .tools/cinch` to skip bootstrap in a fresh checkout.

## CLI latency

[bench_runtime.py](../comparison/bench_runtime.py) checks for native ELF
executables and records their versions and hashes. The full comparison
uses the first clean builds. The one-room smoke test in `make compare`
uses the downloaded Git Inn binary and the local Cinch build directly.
Neither run invokes the Git subcommand dispatcher or a launcher script.

Each client gets a private pool per size, seeded with an identical empty
commit and local bare origin. The environment excludes inherited sessions,
Git configuration and pool settings. Each round alternates the order of the
clients. Each client books the first available room, returns it and requests
full status with all rooms free. All three commands use JSON. The clients
run with synchronization disabled. A separate clone fetches an unchanged
`main` from its own local origin once per round. This measures a single
local Git fetch, independent of pool size and external network latency.

Timing uses a monotonic clock in nanoseconds from process launch through
output capture and exit. The script checks the JSON after stopping the
timer. Pool creation, clone setup and verification are excluded.
The report retains warmups as rounds numbered zero or below. Only positive
rounds contribute to the median and the nearest-rank 95th percentile
(sorted sample number `ceil(0.95 * count)`, starting at one).

## Source accounting

[bench_sources.py](../comparison/bench_sources.py) reads Git objects at the
specified revisions. It counts physical lines, including comments and blank
lines, and records the nonblank count per section. The implementation is
the sum of application code and native C. The three mixed Cinch modules
are split at reviewed boundaries. Dedicated proofs, finite models and the
native domain test program have separate categories. The inventory covers
tracked files in `src/` and `proofs/`. It excludes generated source, copied
dependencies, scripts, probes and external tests. Use the
[proof inventory](proofs.md) and [concurrency evidence](concurrency.md)
to interpret coverage. Line counts alone cannot establish a property.
