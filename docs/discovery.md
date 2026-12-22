# Selecting a disposable pool

Keep the preview inside a private temporary workspace under `/tmp`. For
scripts and agents, use an absolute `--pool PATH` on every invocation.
Pool selection and [session selection](booking.md) are independent.

Inside the [pool creation example](pool-creation.md) these calls all
select the same registry. The subshell keeps the working directory
change local.

```sh
git cinch --pool "$pool" pool --json
REPO_POOL="$pool" git cinch pool --json
(cd "$pool/repo-0" && git cinch pool --json)
```

## Search order

1. `--pool PATH` can appear before or after the command. Specify it once.
2. A nonempty `REPO_POOL` selects a path relative to the working directory
   or an absolute path.
3. Starting at the physical working directory, look for the nearest
   `.repo-pool-bend/pool.db` in that directory or its parents.
4. In a [registered clone](pool-creation.md#registering-an-existing-clone)
   outside the pool, read the marker under `.git`. Check the recorded
   pool root and identity, checkout name and physical checkout path
   against the registry before using it.

An invalid selection stops the search. For commands that require an
existing pool, a missing path supplied through `--pool` or `REPO_POOL`
gives a usage error. An existing directory without a registry gives
`pool_not_found`. Both errors use exit 2. The sandbox probe instead
reports an unhealthy location with exit 4. A copied clone cannot use
its original registration. A conflicting marker gives `binding_invalid`.
A marker without a location table gives `pool_location_missing`. Preserve
the marker and check the original pool with its explicit path.

Cinch verifies that Git's worktree contains the physical working
directory and that Git uses the clone's own `.git` directory. A copied
clone cannot redirect discovery using `core.worktree`. Discovery reads
committed WAL changes and refuses a marker that changes during the read
or has a rollback journal. It leaves recovery to the pool owner.

## Creation

Without `--pool` or `REPO_POOL`, `pool create` derives a destination
under the working directory from the source basename, removing a
trailing `.git`. For example, `server.git` gives `./server` even with
`--repo app`. The client rejects credentials in URI authorities, query
strings and fragments before deriving a destination, so an error cannot
print those values as part of the path.

To create a new pool through registration or import,
provide an explicit `--pool PATH`. The usual ownership, location and
preview identity checks apply to every selection.

Run `make test-pools` for the [discovery tests](../comparison/test_discovery.py).
They exercise both clients in separate workspaces, including invalid
overrides, physical paths, copied markers and a booking lifecycle.
Cinch tests also replace a marker during discovery and check that no
reservation or event is created.
