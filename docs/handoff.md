# Booking handoff with Git Inn 0.8.0

Run `make test-handoff` to exercise both binaries on one disposable pool.
The [process tests](../comparison/test_handoff.py) use the
[pinned reference](compatibility.md), a local bare remote and one
independent room below a private directory in `/tmp`. Each scenario
starts with a fresh pool. Both clients get a turn creating it.

**Keep the preview away from live pools.** These tests cover booking
and recovery on Linux. They do not establish that two clients can
administer the same pool concurrently.

## Which fixtures can be shared

| Registry | Cinch behavior |
| --- | --- |
| Cinch preview with a valid ID file | Verify the ID and the [schema](schema.md). The handoff suite uses version 5 only. |
| Git Inn 0.8.0, private schema 5 | Verify the registry directly, without writing a Cinch ID file. |
| Registry without a Cinch ID and an older or unknown version | Refuse access before migration. |
| Missing, nonprivate or unrecognized database files | Refuse the affected operation. Preserve the existing files. |

Run both clients as the same Linux user with `umask 077` from the start
of each test. Cinch requires a private pool root and metadata directory
(mode `0700`), single-link database files and sidecars (mode `0600`),
and trusted parents. Git Inn can create files with mode `0644` under
`umask 022`, including a new session lock inside a private pool. Cinch
refuses to take that lock. Finish the operation with the original client.
Keep the session name and the private state together. Never remove lock
files or copy credentials between pools.

The [catalog](../src/storage/catalog.cinch) accepts a missing
`cinch-preview` file only with a private `rooms.db` gate. It checks the
schema 5 definitions, absence of triggers, canonical root and a pool ID
of 32 lowercase hexadecimal characters. It inspects committed WAL changes
before a normal connection can checkpoint them, then verifies the live
registry. A present ID file must itself be private and match. Changing
the checkout marker or private session binding prevents a handoff.

## What the tests check

- A booking can start in either client. The other can look it up, refresh
  it and attempt a return. A dirty file blocks both clients. After it is
  removed, retry in the second client releases the same reservation and
  clears the binding.
- A damaged marker or mismatched session token leaves the lease and event
  history intact. Restoring the test fixture permits a clean return.
- Two processes start at a barrier. Distinct sessions get one reservation
  and one `no_checkout`. Two calls for the same task and session get
  identical replies and generate just one pair of booking events.
- During a real fetch, the test kills the first client on booking or
  return. The marker's SQLite writer becomes available. The surviving Git
  child retains the independent file lock, so the other client must report
  `busy` on retry. Once Git exits, retry completes the pending operation.
  A local branch survives the return.

Each successful scenario checks marker identity, the event sequence,
SQLite integrity and foreign keys. The tests also reject changes to the
registry layout, an invalid identity visible only in the WAL and overly
permissive files. See [recovery](recovery.md) for the single-client
crash scenarios and [backup and restore](schema.md#rehearse-a-restore)
before any migration.
