# 🛎️ The Cinch Inn

*Where checking out is a Cinch.*

The Cinch Inn is a Linux implementation of
[The Git Inn](https://github.com/bazer/the-git-inn) in
[Cinch](https://github.com/iand675/cinch). Each room is an independent
Git clone. The goal is to compare both clients on the same tasks, from a
routine booking to recovery after a crash.

**Experimental.** [Book, resume and return a room](docs/booking.md) in
a [private pool](docs/pool-creation.md#pool-locations) with one or more repositories,
independent clones, [local repositories](docs/pool-creation.md#local-file-urls)
and [network sources](docs/pool-creation.md#network-sources), including
[SSH](docs/pool-creation.md#ssh-sources).
The default [sync policy](docs/policy.md)
fetches on booking. Choose `both` to fetch again on return or `none` to
work locally. You can also [import a disposable Python pool](docs/import.md).
Inspect [status and history](docs/views.md) in a table, live or as JSON.
Use [doctor and instructions](docs/diagnostics.md) to check local access
and generate a guide for agents. Review [merged local branches](docs/maintenance.md)
with a read-only preview. Start with a new pool on a local filesystem.
Keep each clone under a single manager.
See the [roadmap](PLAN.md) for crash testing and compatibility criteria.

## Install Git Cinch

[Install the Linux x86-64 binary](docs/installation.md) from the
[0.1.0 release](https://github.com/bazer/the-cinch-inn/releases/tag/v0.1.0)
and verify its SHA-256 checksum. The guide covers
[agent sessions](docs/installation.md#agent-example) and
[removal](docs/installation.md#remove). The executable works alongside
`git inn` and uses a separate command name. Read the
[compatibility limits](docs/handoff.md) before choosing a pool.

## Build and try it

On x86-64 Linux, install Git, Make, Bash, curl, tar, gzip, sha256sum,
a C toolchain, Clang 19 or newer, current stable Rust with Cargo, Node.js
24, Python 3.11 or newer and the SQLite development library. The client
uses Git at `/usr/bin/git`, GNU coreutils including `timeout` and `date`,
system time zone data, `/bin/sh` and util-linux `flock` at runtime.
The [maintenance preview](docs/maintenance.md) also uses GNU `find`.
Removal requires Bash, util-linux `setpriv` and Git with interactive
`update-ref --stdin` transactions.
Set `CINCH_CLANG` if Clang has a versioned name.
The first build downloads and builds the pinned compiler under `.tools/`.
Allow several minutes and a few GiB of free space. For repeated builds,
see [how to select the optimized compiler](docs/development.md#choose-the-seed-compiler)
and its memory requirements.

```sh
make
./bin/git-cinch --help
./bin/git-cinch help commands
./bin/git-cinch help pool create
./bin/git-cinch --version --details
make test
```

Try both clients together under a temporary prefix. Git intercepts
`git cinch --help` for its manual viewer, so use `git cinch help` or
`git cinch -h` through Git. For command options and an example, run
`git cinch help pool expand` or `git cinch pool expand -h`. Help and
version requests work outside a pool.

```sh
prefix=$(mktemp -d)
make install PREFIX="$prefix"
PATH="$prefix/bin:$PATH" git cinch help
make uninstall PREFIX="$prefix"
```

Only `git-cinch` is installed. No aliases, shell startup files or other
executables are changed. Load [optional shell completions](docs/completions.md)
from the checkout for Bash, Zsh or Fish. The full test suite fetches a
private copy of Git Inn 0.8.0. See [development notes](docs/development.md)
for build details.

Run [`make test-fast`](docs/development.md#local-test-loop) between edits for
domain, CLI, race and crash tests. It works offline after toolchain setup.
See [build, local test and CI timings](docs/compiler-study.md#stage-8e-build-test-and-ci-times)
for the measured cost of a help edit and the effects of caching.
Run `make test-domain` to exercise the [reservation model](docs/reservations.md)
without a pool or a reference client. Run `make verify` to include the
[proof checks](docs/proofs.md) and [concurrency models](docs/concurrency.md).
Run `make test-recovery` for the [last-room race and crash tests](docs/recovery.md).
Run `make test-pools` to check selection, registration, expansion,
policy changes, legacy imports, [pool discovery](docs/discovery.md) and
interruption recovery.
The network tests use `openssl` for temporary certificates and Git's
`daemon` and `http-backend` commands on loopback. Run `make test-sync`
for fast-forward checks, offline returns and recovery from a real
two-minute fetch timeout. All these targets run under `make test`.

Run `make test-schema` for [registry upgrades](docs/schema.md) on offline
copies of schema 1–5 fixtures. This target also runs under `make test`.
Back up a disposable pool before testing an upgrade. Even a status query
can migrate its database.

Run `make test-handoff` to check [booking handoff](docs/handoff.md) with
Git Inn 0.8.0 in both directions. Only this suite shares a pool between
the two clients. It uses private schema 5 fixtures and runs under
`make test`. Shared production use remains unsupported.

Run `make test-ssh` separately with Docker or use
`make test-ssh CONTAINER_ENGINE=podman`. The test builds an image and
exercises the clients in separate disposable containers with only loopback,
temporary keys and its own SSH agent. No home directories are mounted.

## Compare the clients

Run `make compare-lifecycle` to compare a complete booking and return
including its event history with Git Inn 0.8.0. Run `make compare` for pool
creation, rollback, locking and the rest of the comparison suite. The
[compatibility table](docs/compatibility.md) lists the supported commands,
known differences and coverage limits.

The [native comparison](docs/comparison.md) includes build times, peak
memory, binary sizes, booking and return latency, status, Git fetch and
verification coverage. [Reproduce the measurements](docs/benchmarks.md)
on one Linux host using independent temporary pools.
