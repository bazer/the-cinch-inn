# Disposable pools in Stage 3A

After `make`, run this example from the repository root on Linux. It uses
a new private workspace, a separate local bare source and a fresh pool.
Keep the preview away from working pools.

```sh
(
  set -eu
  work=$(mktemp -d /tmp/cinch.XXXXXXXX)
  unset REPO_POOL CODEX_THREAD_ID GIT_INN_SESSION
  export HOME="$work" GIT_CONFIG_NOSYSTEM=1 GIT_ALLOW_PROTOCOL=file
  export PATH="$PWD/bin:$PATH"
  cd "$work"
  git init -q -b main seed
  git -C seed -c user.name=Demo -c user.email=demo@example.invalid \
      commit -q --allow-empty -m Initial
  git clone -q --bare --no-local seed server.git
  git cinch --pool "$work/pool" pool create "$work/server.git" 1 --sync none
)
```

The JSON result identifies the canonical root, repository `server`,
base branch `main`, remote `origin` and checkout `repo-0`. The suggested
booking command is part of the 0.8.0 response format. Stage 3B will
implement that command. The example leaves the test workspace in place
for inspection.

## Scope of the preview

- Supply an explicit destination. Its parent must exist below `/tmp`.
  After resolving symlinks, every directory between `/tmp` and the
  destination must belong to the caller and disallow group and other
  writes. Existing destinations, including symlinks, are refused. The
  client checks ancestors for pool metadata and Git repositories.
- Use a trusted local bare source under `/tmp` with a commit on `main`.
  The repository name comes from the resolved source directory without
  the final `.git`. It must start with an ASCII letter or digit and use
  only ASCII letters, digits, periods, underscores and hyphens.
- Only a count of 1 and explicit `--sync none` are supported. Output is
  JSON with or without the trailing `--json`. A failed clone exits 4 and
  omits the source and Git diagnostics. A refused destination exits 2.
- These limits keep development fixtures separate. Opening an existing
  pool with another client remains unsupported pending Stage 6.

## Creation and publication

[The Cinch command](../src/create.cinch) reserves a private sibling
directory with a random suffix. [Git](../src/platform/git.cinch) clones
with `--no-local`, an empty inherited environment, the file transport
and a private umask. A constant shell script redirects Git diagnostics.
All paths are positional arguments. The command checks the work tree,
Git directory, branch, remote and clean status.

[The schema](../src/storage/schema.cinch) records the final canonical
paths in the unpublished directory. The private directory
`.repo-pool-bend` contains the schema 5 WAL registry `pool.db`, an empty
`rooms.db` lock file, a Git ignore file and a preview identifier. The
registry stores a SHA-256 digest of the local remote path. It creates
the private `sessions` table eagerly. Git Inn 0.8.0 creates it on first
use. The room's `.git/repo-pool-bend.db` stores the same pool ID, the
checkout name, the final root and a separate publication nonce.

The directory becomes visible at the requested destination in one
`renameat2(RENAME_NOREPLACE)` after both databases close. Concurrent
creators cannot overwrite the winner. Ordinary setup failures remove
only the caller's staging directory. A killed process may leave a
private sibling ending in `.cinch-<id>`. Interrupted setup and recovery
are part of Stage 4. Atomic publication does not guarantee persistence
through power loss.

## Trust boundary and tests

The [SQLite adapter](../src/platform/sqlite.cinch) sequences statements
and binds values separately. [Native SQLite calls](../src/native/sqlite.c)
open existing files without following symlinks, enable foreign keys,
disable trusted schema, and finalize prepared statements. The
[Linux bridge](../src/platform/linux.cinch) holds buffers across
[native calls](../src/native/linux.c) for paths, permissions, randomness,
exclusive file creation and publication. These calls and Git are outside
the pure reservation proofs.

Run `make compare` for the [process tests](../comparison/test_create.py).
They compare the public response and both database schemas with independent
reference fixtures, check permissions, verify Git objects offline, race
two creators, exercise session constraints on an in-memory copy, and
check failure paths. Neither client opens a pool made by the other.
