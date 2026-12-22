# Reservation decisions

Run `make test-domain` to build and run the [native tests](../src/domain-tests.cinch).
The model takes values supplied by the caller. It has no access to the
filesystem, Git, SQLite, clocks or randomness. The [booking service](../src/booking/service.cinch)
supplies the live inputs and invokes these decisions.

## One room

[Reservation transitions](../src/domain/reservation.cinch) follow the
[Git Inn 0.8.0 domain](https://github.com/bazer/the-git-inn/tree/v0.8.0/src/domain).
An applied decision pairs the next state with one history event. A
rejection carries a reason. `next-state` preserves the old state and
`history-event` returns `None` on rejection. Events carry no credentials.

| Request | Condition | New state and event |
| --- | --- | --- |
| Claim | Free room, nonblank lease fields and ready checkout | Pending claim, `ClaimStarted` |
| Resume claim | Pending or blocked claim, same task and ready checkout | Pending claim, `ClaimResumed` |
| Begin release | Held room | Pending release, `ReleaseStarted` |
| Finish claim successfully | Pending claim | Claimed, `ClaimFinished` |
| Finish release successfully | Pending release | Free, `Released` |
| Finish with a failure | Matching pending operation | Blocked on that operation, `Failed` |
| Heartbeat | Held room | Same lease and phase with a new update time, `HeartbeatRecorded` |

Every change to a held room requires the original reservation ID, owner and
token. Age can block a path lookup until the owner resumes the session.
The room stays reserved even when its last update is older than the
threshold. In schema 5, a free room has no reservation row.
An invalid phase and operation pair fails decoding.

For automatic selection, the adapter filters by repository and sorts by
checkout name. `select-room` skips reserved and unready candidates. A
successful claim ends the search. If synchronization later fails, recovery
continues on that room.

## One session

[Session decisions](../src/domain/session.cinch) use the canonical pool
path and session name as the lookup key. Only `Vacant` allows a search.
The adapter must first rule out both a private binding and a reservation
owned by the session. A reservation without its binding is `Orphaned`.

For a saved binding, read the current registry entry and reservation
together. Verify the caller, repository, checkout and reservation key
before trusting the snapshot. An identical `book` on a claimed room returns
`Reuse` without a heartbeat or event. A different repository or task
conflicts. An identical request during an interruption identifies the
operation to retry.

| Phase | `resume` | `leave` | `retry` |
| --- | --- | --- | --- |
| Claimed | Heartbeat | Begin release | Nothing pending |
| Pending or blocked | Needs retry | Needs retry | Recover the recorded operation |

The adapter must serialize commands for a session, commit the pending
operation with the binding and event, and keep the original binding across
Git work. `complete` checks it against a fresh snapshot. Only a successful
release removes the binding. A late result for another reservation leaves
the current binding and room untouched.

## Git observations and evidence

[Readiness](../src/domain/readiness.cinch) reports local issues first,
then tracking issues, then a wrong branch. After synchronization, the
checkout HEAD, local base and tracking tip must all match the expected
commit, with zero commits ahead and behind.

The 15 test groups exercise concrete snapshots and transitions. In a
temporary copy, checking only owner and token in `act` caused the identity
test to fail. The Stage 2A build used `--deny-todo`. Its domain test
manifest listed only standard library primitives as declared assumptions.

See the [Stage 2B evidence](proofs.md) for named proofs, the finite phase
model and their assumptions. The [concurrency checks](concurrency.md) cover
interleavings, recovery assumptions and counterexamples.
The [booking tests](booking.md) check the adapter with real processes
and disposable pools. The [recovery tests](recovery.md) interrupt both
transactions and check the lifetime of the Git lock.
