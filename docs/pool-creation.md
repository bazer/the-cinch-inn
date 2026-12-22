# Creating and expanding pools

After `make`, run this example from the repository root on Linux. It uses
a new private workspace, a separate local bare source and a fresh pool.
See [pool locations](#pool-locations) to choose a permanent location.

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
  pool="$work/pool"
  git cinch --pool "$pool" pool create "$work/server.git" 1 --sync none
  git cinch --pool "$pool" pool expand to 3
  git cinch --pool "$pool" pool create "$work/server.git" 2 --repo api --sync none
  git cinch --pool "$pool" pool --json
  git cinch --pool "$pool" book "Update API" --repo api --session alice
  git cinch --pool "$pool" leave --session alice
)
```

The first command creates repository `server` with checkout `repo-0`,
base branch `main` and remote `origin`. The next two commands add two
more rooms to `server` and two to a separate repository called `api`.
Both use the same test source. Each clone has independent objects and refs.
The example leaves the temporary workspace in place for inspection.

On a terminal the client prints a summary of registered or added rooms.
An unhealthy room can produce a report on standard output with exit
code 4. Check the exit code before booking. Redirect the output or use
`--json` for the machine-readable report.

When you add a repository to an existing pool, its configuration can
remain in the inventory as `No rooms` if the first clone fails. Resolve
the reported path conflict or restore the original source and repeat
the same `pool create` command. The client preserves existing rooms and
files. For a brand new pool, the first room is staged before publication.

## Choosing a repository and a room

`pool` lists the pool name, canonical root, time zone and repository
settings. Use [`pool set-sync`](policy.md) to preview or change the
policy of an idle repository. Repositories and rooms appear in name order.
With more than one repository, specify `--repo NAME` for expansion and
new bookings.
An existing booking takes precedence, so a replay still reaches the
[original room](booking.md) after the pool grows.

The first eligible room wins in lexical order. For example, `repo-10`
precedes `repo-2`. A busy marker, a missing clone, a dirty working tree or
an existing lease makes a candidate ineligible. A session with a pending
operation must recover it before making a new booking.

## Registering an existing clone

For a Python Repo Pool file with historical events, follow the
[import guide](import.md) to bring the rooms and history across together.

To add another clone from the example source, run these commands inside
the same temporary workspace.

```sh
git clone -q --no-local "$work/server.git" "$work/external"
git cinch --pool "$pool" pool register "$work/external" --repo api --name desk
git cinch --pool "$pool" pool --json
```

Registration leaves local branches, permissions and files in place. A
room may be on a task branch or have uncommitted changes. Booking skips
it until it is ready. The checkout name defaults to the directory name.
Identical registrations return the same JSON. Reusing the name or path
for a different room fails.

Use `--repo NAME` for the first registration or to add a new repository.
Defaults are `--base-branch main --remote origin --sync on-book`. The
client checks the fetch identity and upstream for synchronized clones.
A new collection registered with `--sync none` has no bound source for
expansion. Disabling fetching on a bound repository preserves its digest.
Additional clones must agree with that binding.

The clone must be in a [trusted directory](#pool-locations). The client checks
ownership and rejects group or other write access, linked worktrees,
shared object stores using alternates, .NET ownership markers, nested
clones and pool metadata directories. Existing markers from another pool
are never replaced.

### Recovering an interrupted registration

Repeat the exact registration command. [Registration](../src/pool/bind.cinch)
writes the new marker under a unique temporary name inside the clone's
Git directory. It records the directory, Git directory and marker identities
in `pending_rooms`. The `head` column holds the canonical path for this
operation. Its leading slash distinguishes it from a clone's commit ID.
This Cinch convention also reserves the name and path during
expansion. Do not hand a pool with an unfinished operation to another client.

A no-replace rename publishes the marker. Only one pool can win this
rename. The client checks the marker under lock before registering the
checkout and removing its receipt together. A replaced marker or renamed
clone requires inspection. A crash before the receipt commits can leave
an unreferenced private marker with a `.cinch-<id>` suffix. The client
does not reuse these files.

## Expanding a repository

`pool create SOURCE [N]` and `pool expand to N` use a target
total per repository from 1 through 1000. Creation defaults to one room.
The count includes held and unavailable rooms. Repeating a target or
specifying a smaller total leaves all rooms in place. Names are unique
across the pool. Repeating creation must match the existing source and
any explicit configuration.

Expansion checks the effective remote of registered rooms against the
saved source identity. Supply `--source SOURCE` if no room has the expected
remote. A different source cannot change the binding. The report lists
the paths added by this invocation and all registered paths. An unhealthy
pool can produce a report on stdout and exit 4 even if new clones were
created successfully. A failed publication reports partial progress on
stderr. Keep any existing work and inspect the named path before retrying.

## Pool locations

Choose a directory that you own on a local Linux filesystem. For
example, create a parent once and use a separate subdirectory per
project. Keep each clone under a single manager.

```sh
mkdir -p -m 700 "$HOME/pools"
pool="$HOME/pools/example"
git cinch --pool "$pool" pool create /path/to/your/server.git 3
git cinch --pool "$pool" doctor --json
```

- The parent must exist. After resolving symlinks, its owner must be
  the current user. Higher directories can belong to that user or to
  root. Group and other writes are forbidden. A root-owned, sticky
  `/tmp` or `/var/tmp` is allowed above a workspace you own. Create
  a private subdirectory first, as in the example at the top.
- The [Linux adapter](../src/native/linux.c) checks ancestors for Git
  repositories and existing pools. It repeats the checks on access.
  The same restrictions apply to external clones. Each registered
  checkout also needs a verified marker and an independent Git directory.
- Keep the pool root and metadata directory private (mode `0700`).
  Database files and sidecars must be regular files with one link,
  owned by the pool user with mode `0600`. Use a new destination.
  See [handoff](handoff.md) before testing a registry from another client.
- If the checks fail after a move or a permissions change, preserve
  the entire workspace. Check the physical path, ownership and
  [backup](schema.md#rehearse-a-restore). A rejected booking or return
  does not grant another worker permission to use a reserved clone.

Run `make test-pools` for the [location tests](../comparison/test_locations.py).
See [pool selection](discovery.md) for lookup and default paths.

## Source and repository options

- Use a trusted bare repository or an independent working tree with its
  own `.git` directory. Only committed content is cloned.
  The source must have a commit on `main`
  or the branch passed to `--base-branch`. Avoid newlines, `?` and `#`
  in source paths. The repository name defaults to the resolved source
  directory without the final `.git`. Repository and remote names start
  with an ASCII letter or digit and use only ASCII letters, digits,
  periods, underscores and hyphens.
- Creation accepts `--repo`, `--remote`, `--base-branch`, `--name` (pool
  name) and `--time-zone` (system zoneinfo name). Choose a [sync policy](policy.md)
  with `--sync on-book`, `--sync both` or `--sync none`. The default for
  a new repository is `on-book`. Existing repositories keep their policy.
  Redirect output or pass `--json` for JSON. A failed clone exits 4
  and omits the source and Git diagnostics. A refused destination exits 2.
- These limits keep development fixtures separate. Opening an existing
  pool with another client remains unsupported pending Stage 6.

## Local file URLs

An absolute `file:///path/…` or `file://localhost/path/…` URL works for
creation and expansion. Use a canonical path, including any percent
encoding needed for spaces or Unicode. To try a file URL, insert these
commands after `git clone` inside the example's subshell.

```sh
url=$(python3 -c 'from pathlib import Path; print(Path("server.git").resolve().as_uri())')
git cinch --pool "$PWD/another" pool create "$url" 1
git cinch --pool "$PWD/another" pool expand to 2 --source "$url"
```

Git keeps the exact URL. A local path and a file URL have distinct source
identities, even when both locate the same repository. Cinch
decodes the URL to validate the physical temporary path. It rejects
malformed escapes, control characters, directional overrides, symlink
aliases and nonlocal hosts.

If the original source goes offline, you can still repeat `pool create`
at the current total. A request for additional rooms reports the failed
clone and its destination. Restore the original source and repeat the
request. A different path or URL cannot replace the saved binding.

## Network sources

Use a trusted Git server. Prefer an `https://` URL and supply its final
address directly. Cinch also accepts `http://` and `git://` for
isolated test networks. Those transports do not authenticate the server
or encrypt traffic.

Use an address without credentials, a query string or a fragment.
Git stores the address in the clone's private configuration. The registry
stores a digest. The client omits the address and Git diagnostics from
errors. Changing the recorded URL requires a new binding.

HTTP and HTTPS require anonymous read access. The client rejects
redirects, disables checkout credential helpers and never prompts for
credentials. HTTPS requires a trusted certificate. Set `GIT_SSL_CAINFO`
to the absolute path of a CA certificate file for a private server.
The client restricts each Git transfer to the selected protocol and
respects tighter limits in `GIT_ALLOW_PROTOCOL`.

Only provisioning, automatic synchronization and an explicit
`doctor --sandbox --probe-remote` access the network. A failed
fetch keeps the reservation. Restore access and run `retry` with
the original session.

## SSH sources

Use an SSH host you trust, for example `ssh://git.example.org:2222/team/project.git`
or `git@git.example.org:team/project.git`. Use the second form to supply
a username. As in Git Inn 0.8.0, URLs containing both `://` and `@` are
refused. Write the SSH host and port literally. Percent escapes are
supported in the URL path only. Choose `--repo project` when the
address has no usable basename.

The client uses `/usr/bin/ssh` with batch mode and strict host key checking.
Verify the host key independently and configure access for the current
user in advance. The client can pass an absolute `SSH_AUTH_SOCK` to SSH.
It ignores the caller's `GIT_SSH_COMMAND` and a clone's `core.sshCommand`.
Use trusted SSH configuration. The client disables SSH agent and port
forwarding, automatic host key updates and password prompts. A missing
or changed host key blocks the transfer.

If the first clone fails, restore access and repeat the same creation
request. If an automatic fetch fails, the reservation stays active.
Restore access and run `retry` with the original session.

To reproduce the test, run `make test-ssh` with Docker or
`make test-ssh CONTAINER_ENGINE=podman`. The build downloads a Debian
base image and installs Git, Python and OpenSSH. The runner sends only
the two clients, the reference's private SQLite library and the test
files into a fresh container. The test generates temporary keys, serves
one bare repository on loopback and checks both clients in separate
pools. It uses no external network during execution.

## Creation and publication

[The Cinch command](../src/create.cinch) reserves a private sibling
directory with a random suffix. [Git](../src/platform/git.cinch) clones
with `--no-local`, a restricted environment, the selected transport
and a private umask. A constant shell script redirects Git diagnostics.
All paths are positional arguments. The command checks the work tree,
Git directory, branch, remote and clean status.

[The schema](../src/storage/schema.cinch) records the final canonical
paths in the unpublished directory. The private directory
`.repo-pool-bend` contains the schema 5 WAL registry `pool.db`, an empty
`rooms.db` lock file, a Git ignore file and a Cinch ID file named `cinch-preview`. The
registry stores a SHA-256 digest of the source identity. It creates
the private `sessions` table eagerly. Git Inn 0.8.0 creates it on first
use. The room's `.git/repo-pool-bend.db` stores the same pool ID, the
checkout name, the final root and a separate publication nonce.

The directory becomes visible at the requested destination in one
`renameat2(RENAME_NOREPLACE)` after both databases close. Concurrent
creators cannot overwrite the winner. Ordinary setup failures remove
only the caller's staging directory. A killed process may leave a
private sibling ending in `.cinch-<id>`. Repeating creation either starts
a fresh private tree or continues from the first published room.

[Additional clones](../src/pool/publish.cinch) are staged under the
metadata directory. A writer on `rooms.db` serializes growth. The pool
writer is free while Git runs. Before renaming each clone, the client
commits a receipt in `pending_rooms`. It identifies the room, repository,
device and inode numbers of the clone, Git directory and marker, plus
a publication nonce and the observed commit. Retrying can find that
clone on either side of the rename. The client checks the receipt and
marker before running Git on the published path, then verifies the
source, local state, base and commit. Registration and receipt removal
commit together. Conflicting paths are preserved. Private staging trees
left without a receipt are never automatically reused or removed.

These checks cover process death on a local Linux filesystem. Atomic
publication does not guarantee persistence through power loss.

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
check failure paths. Run `make test-pools` for [registration and recovery](../comparison/test_register.py),
[selection races](../comparison/test_selection.py) and [expansion tests](../comparison/test_expand.py),
including simultaneous
requests for the same target, process death at publication boundaries,
changed clones, missing rooms and independent objects. Neither client
opens a pool made by the other.
