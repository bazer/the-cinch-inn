# Stage 2C concurrency checks

Run `make verify-concurrency` to check the [Cinch machines](../src/concurrency.cinch)
and reproduce the [counterexamples](../tests/counterexamples.json).
Both `make verify` and `make test` include this target. It runs in a
disposable environment without opening a pool.

## What was explored

Both machines call the [session](../src/domain/session.cinch) and
[reservation](../src/domain/reservation.cinch) functions. Alice and Bob
have independent binding slots. Each room has a separate lease state.
The checker can therefore detect disagreement between the two.

| Machine | Rooms | Reachable states | Edges | State cap | Deadlocks |
| --- | ---: | ---: | ---: | ---: | ---: |
| `RoomRace` | 1 | 305 | 1,106 | 4,096 | 0 |
| `TwoRooms` | 2 | 31 | 62 | 4,096 | 0 |

Neither search reached the cap. The [test runner](../tests/concurrency.py)
checks the graph sizes and named contracts. A changed graph needs review.

### RoomRace

- Both sessions can contend for the last room. A failed search can repeat
  while the winner works. Only one binding may exist, and it must verify
  against the current lease. A foreign return must fail even with the
  right reservation ID and token.
- A claim can finish with its response lost. The owner repeats the same
  request and must get `Reuse`. No second claim or heartbeat is needed.
- The clock starts at 0 and can advance to 2 with a stale threshold of 1.
  A heartbeat updates the time. Contention remains possible after aging.
- Git work can succeed, fail, or outlive a client crash during either
  operation. A surviving child keeps the marker locked until it exits.
  An idle owner can retry pending or blocked work in its saved direction.
- The model remembers the previous released binding and delivers a late
  success or failure during the next claim or release. Both `complete`
  and the lower-level `act` must reject it. Two alternating IDs distinguish
  consecutive reservations. A deliberately shared test token isolates the
  ID and owner checks. Production tokens must be private and fresh.

### TwoRooms

The second machine makes a duplicate booking possible if session lookup
breaks. Both clients can search in the same fixed room order. Starting a
claim, completing it, starting a return and completing it are separate
steps. Git always succeeds here. The checker compares the owners of the
two leases and verifies each session slot, including absence. This machine
has no fairness assumptions or progress claims.

## Progress depends on recovery

The safety checks apply to every reachable state. The three progress
checks on `RoomRace` quantify over fair executions.

| Progress contract | Required result |
| --- | --- |
| `claim-progress` | A pending or blocked claim eventually reaches claimed. |
| `return-progress` | A pending or blocked return eventually frees the room. |
| `reply-progress` | A lost claim response is eventually recovered by replay. |

Weak fairness requires a continuously enabled child exit, owner retry or
repeated request to happen eventually. Strong fairness for `succeed`
requires eventual success if Git work keeps becoming runnable. This
excludes permanent Git failures and infinitely repeated crashes without
a successful attempt. No rule forces a worker to leave a claimed room.

The test removes owner retry from weak fairness in a separate copy. Both
claim and return progress then fail. A worker can crash and another can
keep asking for the same occupied room forever. A stale timestamp never
authorizes a takeover.

## Regression traces

The tests change one comparison at a time in temporary copies. Each
variant must fail exactly the expected invariant with the saved shortest
action sequence. Compilation failures and capped searches fail the test.

1. Comparing the owner with itself lets Bob begin a return after Alice
   books and succeeds. The checker rejects this in three steps.
2. Ignoring the ID lets Alice book, succeed, return, succeed, book again
   and deliver the first booking's delayed success. The low-level decision
   accepts the old result in six steps. The session layer still checks
   the complete binding independently.

These are finite checks with one pool, repository and task. The model
assumes atomic state, binding and event commits, serialization for a session,
and enforcement of the marker lock. It admits delayed results from only
the preceding reservation. The [booking](booking.md) and [recovery](recovery.md)
tests exercise child lifetime, lock behavior, database rollback and
preservation of local Git work in separate processes.
