# Recovery and last-room race tests

Run `make test-recovery` on Linux. It builds the client and a test-only
shared library, then runs the [process tests](../comparison/test_recovery.py).
The same target runs in CI under `make test`. Each case uses a private
temporary home, a local bare remote and an independent one-room pool
with `--sync none`. See the [booking example](booking.md) for a manual run.

## Who gets the room?

Two workers start at a barrier and launch separate clients. Either Alice
or Bob can win. The winner must receive `claimed` and the loser must get
`no_checkout` on stderr with exit 3. The losing session cannot return
the room. The winner's request for a different task must fail with
`session_conflict`. Replaying the original request must recover the same
reservation without appending an event or changing the heartbeat.

A separate test calls `git cinch` through Git. It checks the returned
path and stored heartbeat before and after `room --path`, verifies that
`resume` advances the heartbeat, and checks for `free` after `leave`.

## Interruptions at the two registry commits

The [test library](../tests/pause.c) wraps the dynamically linked SQLite
step function for one client via `LD_PRELOAD`. It counts explicit commits
on that fixture's registry. It stops the process immediately before the
selected call or immediately after SQLite reports success. The parent
requires an observed `SIGSTOP`, sends `SIGKILL` and checks that no reply
was delivered. Missing the stop or exceeding the deadline fails the test.
The library is never linked into the client or installed. The separate
[pool tests](pool-creation.md) also use it to pause the first pool directory
rename before or after publication.

| Interrupted command | Stop point | Durable state | Next action by the owner |
| --- | --- | --- | --- |
| `book` | Before first commit | Free, no event or binding | Repeat the booking |
| `book` | After first commit | Claiming | Retry the claim |
| `book` | Before second commit | Claiming | Retry the claim |
| `book` | After second commit | Claimed, reply lost | Repeat the booking and recover the same ID |
| `leave` | Before first commit | Claimed | Request a return |
| `leave` | After first commit | Releasing, still on task branch | Retry the return |
| `leave` | Before second commit | Releasing, already on base | Retry the return |
| `leave` | After second commit | Free, no binding | Retry reports `no_session` |

The parent checks SQLite integrity, foreign keys, the event sequence,
owner, reservation ID and matching session credentials. Each pending
operation must survive a retry attempt by a different session. Recovery
must follow the saved direction. A new claim attempt after an interrupted
claim records `claim_resumed`. Retrying a return records another
`release_started` before `released`.

## Surviving Git work

A post-checkout hook holds a real Git switch open. After killing the
client, the test acquires the SQLite marker writer and independently
confirms the Linux file lock is still held. An early retry must get
`busy` and leave the event log unchanged. Releasing the hook lets Git
exit and the original session finish the return.

The tests keep a local topic branch, an unpublished commit and an
ignored file across interrupted returns. A separate interrupted dirty
return checks the index, unstaged content and untracked bytes before
saving the work and retrying. Another test puts ignored local data in
the way of a tracked base file. The return must block until the owner
moves that data to safety.

## Concurrent fetches

Run `make test-sync` for the [fetch races](../comparison/test_fetch_race.py).
The tests run Git Inn 0.8.0 and Cinch in separate disposable pools with
`--sync both`. A wrapper pauses the first room's local upload service.
The test waits for a signal from the wrapper before starting the other
client. It releases the wrapper only after the second booking and return
have finished. Deadlines detect hangs.

During both a claim and a return in the first room, the registry writer
must be available, the first marker locked and the pending reservation
visible. A policy preview or change must fail with `repo_busy`. A second
session must be able to book and return the other room in that repository.
Publishing a commit before unblocking the first fetch checks which tip
the first client actually used. The tests verify event order and database
integrity.

A separate case ages a claimed lease. The owner gets `session_stale`
on lookup, another session cannot take the room and only the owner can
refresh the heartbeat. A heartbeat leaves the last fetch time intact.

Two Cinch cases interrupt the protocol. Killing the booking client while
the server is paused releases the SQLite lock. The surviving Git operation
must still block retry until it exits. Changing the stored policy directly
during fetch simulates a writer that ignores the locks. The stale client
must leave the base and pending reservation untouched. Restoring the
original settings lets the owner retry.

The tests cover process death on a local filesystem. Power loss, network
filesystems, network transports and simultaneous access by different pool
managers remain outside this suite. The [handoff suite](handoff.md)
checks the same lock with Git Inn and Cinch sharing a test pool.
