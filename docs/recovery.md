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

These tests cover process death on a local filesystem. Power loss, network
filesystems, simultaneous access by different clients and remote fetches
are outside this test suite.
