# Building Git Cinch with two Rust seed profiles

The optimized seed reduced the median rebuild after a help edit by **80%**,
from 79.9 s to 16.3 s. It also cost 232 s more to compile and used about
11.3 GiB peak memory during bootstrap. The [profile switch](development.md#choose-the-seed-compiler)
is opt-in for local builds. New checkouts default to dev. [Linux CI](development.md#linux-ci)
now caches the release seed for reuse across builds.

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
warm build in this checker measurement. Its cost in other passes is
unknown. For 8C, measure the native tools separately and isolate the
cost of the checker and optimization passes before changing source.
Evaluate each candidate against the whole client build.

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
