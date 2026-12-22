# Booking a disposable room

Each room is an independent clone. The default [sync policy](policy.md)
fetches on booking. The example uses `none` to work entirely locally.
Use a [private workspace](pool-creation.md#pool-locations). The client checks pool identity
before opening a registry for writes. The [handoff tests](handoff.md)
use both clients in disposable fixtures only. Give each working clone
one manager.

When standard output is a terminal, booking commands print a short
confirmation or a recovery message. Redirecting output or using `--json`
keeps the machine-readable result. A successful `room --path` prints only
the verified path. Errors go to standard error in either mode.

## Try it

Run `make` and then paste this block at the repository root. The environment
inside the subshell belongs to the example. It creates a new local remote
and leaves the workspace in place for inspection.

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
  git cinch --pool "$pool" book "Fix login" --session alice --json
  git cinch --pool "$pool" book "Fix login" --session alice --json
  git cinch --pool "$pool" room --session alice --path
  git cinch --pool "$pool" resume --session alice --json
  git cinch --pool "$pool" leave --session alice --json
)
```

The two bookings have the same path, timestamps and reservation ID. An
identical request recovers a lost reply. Another task for that session
returns `session_conflict`. A second session cannot take the occupied
room. A stale heartbeat never changes ownership.

For scripts, select the [pool](discovery.md) with an absolute `--pool`.
The first nonblank session name wins in this order.

1. `--session NAME`
2. `CODEX_THREAD_ID`
3. `GIT_INN_SESSION`

`book TASK` requires `--repo NAME` for a new reservation when several
repositories are configured. An existing session takes precedence. An
identical request with no repository still finds the original booking.
A conflicting task or repo leaves the reservation intact. New bookings
try rooms in name order, skipping unavailable, held, dirty and locked
rooms. After starting a claim, all retries stay on that room.

Use `room --path` to print the absolute path and a newline. If a
path contains control characters, this command returns `unsafe_path`
(exit 4) and prints nothing on stdout. The terminal summary also
withholds the path. Use `room --json` to read the exact value.
A missing Git checkout gives `binding_invalid`. A detached HEAD in
a valid checkout has a null branch in JSON. A failed branch lookup
returns `branch_unavailable`.
`room` leaves the heartbeat unchanged. After more than one hour without
a heartbeat it returns `session_stale` (exit 3) and withholds the path.
Verify that you own the session and use `resume` to record a heartbeat
and see the current branch. The room remains reserved throughout.

For a conventional GitHub fetch address, `room` shows `owner/project`.
Other servers, embedded credentials and ambiguous or malformed addresses
never supply a public name. A local collection can omit its remote and
use the pool's repository name. For a registered remote identity the
same lookup also verifies the binding. A different repository, multiple
fetch URLs or Git output over 512 bytes including the final newline
result in `remote_changed` (exit 4), including with `--path`. This
check never contacts the server.

### Recover a blocked return

Commit or save work on a task branch before returning a room. `leave`
checks the working tree and switches to the base branch when necessary.
A dirty checkout keeps the lease and the binding. Resolve the cause in
the original clone, check that the prior Git process has stopped, then
run `git cinch --pool "$pool" retry --session alice`. Retry follows the
recorded direction, including an interrupted claim. Only a successful
return reports `free` and clears the binding. Preserve all lock files and
private metadata while investigating a failure.

## Transaction boundaries

[Session and room access](../src/booking/service.cinch) checks the canonical
root, permissions, pool ID, registry version, room path and marker. A
read-only inspection includes committed WAL changes without creating
sidecars or replaying a journal. The live connection checks the registered
identity again. See [registry upgrades](schema.md) and the additional
requirements for [booking handoff](handoff.md).

For a mutating command, the [service](../src/booking/transaction.cinch)
acquires locks in a fixed order.

1. A persistent `session-<sha256>.db` file serializes calls for the same
   session. The marker in `.git/repo-pool-bend.db` has its own SQLite
   writer lock. Both locks stay held across Git work. A read-only `room`
   lookup needs neither writer lock.
2. With the marker locked, preflight checks the checkout. The first short
   registry write transaction checks the configuration, session slot
   and lease again. The [domain decisions](reservations.md) determine the
   pending state. The [storage adapter](../src/storage/booking.cinch)
   commits the lease, binding and event together.
3. [Git work](../src/platform/git.cinch) runs while the registry writer
   is available to other processes. Each switch, fetch and fast-forward
   uses a nonblocking `flock -F` on the marker. The timeout supervisor
   inherits the lock. A retry checks that Git has released it before
   resuming. Switches and merges protect ignored files.
4. The second registry transaction loads a new snapshot. The model
   compares the binding saved before Git ran with the live session,
   room, owner, token, reservation ID and pending operation. A rejected
   result appends no event. A successful return deletes exactly the
   checked lease. Its binding is removed by a foreign key cascade in
   the same transaction as the release event.

## What the tests establish

`make compare-lifecycle` runs the [same lifecycle](../comparison/compare.py)
against the two binaries in separate pools. It compares stdout, stderr,
exit status, ordering and identity relationships. It also checks that
private tokens never appear in the observed responses.

`make compare` includes the [booking tests](../comparison/test_booking.py).
Two simultaneous requests from one session must get a single reservation.
Injected SQLite event failures exercise rollback before the initial commit,
after a claim starts and after a return starts. A post-checkout hook checks
the SQLite marker lock, the independent Git lock and availability of the
pool writer. It then changes the reservation ID in both live rows, retaining
the owner and token. The returning client must reject its stale result.

The [recovery tests](recovery.md) cover process death at commit boundaries,
a surviving Git child and two sessions racing for the last room. The
[synchronization suite](policy.md#booking-and-return) checks both automatic
policies. Use [status and history](views.md) to inspect active reservations
and events.
