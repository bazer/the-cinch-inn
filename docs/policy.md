# Changing a repository's sync policy

Use the [disposable pool example](pool-creation.md) and run these commands
inside its subshell after returning the room. Include `--repo NAME` when
the pool has several repositories.

```sh
git cinch --pool "$pool" pool set-sync on-book --repo api --dry-run
git cinch --pool "$pool" pool set-sync on-book --repo api
git cinch --pool "$pool" pool --json
git cinch --pool "$pool" pool set-sync none --repo api
```

This preview validates and stores `none`, `on-book` and `both`. The latter
two request synchronization on booking or on both booking and return.
Automatic fetching is still under development. Use `none` for creation,
registration and bookings. Restore it with the last command above.

The JSON response lists the repository, `old_sync`, `new_sync`, `dry_run`
and `changed`. Only a committed change reports `changed: true`. Repeating
a committed request returns `changed: false`, even when a room is now
occupied. The schema stores `on-book` as `on-claim`. A stored `ff-only`
also appears as `both` in public output.

## What the command checks

[Policy changes](../src/pool/policy.cinch) require an idle repository.
Finish interrupted setup and return every reservation first. The client
checks each marker and holds its SQLite writer lock through the final
check. Other repositories can continue booking during Git inspection.

Enabling synchronization requires at least one clone and a bound source.
Each clone's effective fetch URL must match the stored source digest.
The [tracking checks](../src/platform/tracking.cinch) verify the local
base, its upstream mapping and the remote-tracking ref. A local base with
unpublished commits fails the check. A dirty file or a checked-out topic
branch can stay in place. The command uses local refs only and leaves the
working tree untouched.

The client rechecks the pool identity, repository settings, ordered room
names and paths, pending setup and reservations inside a short transaction.
It checks the affected row count and reads back the new value before commit.
If the repository changes during inspection, review `pool` and retry.

## Read-only previews and recovery

`--dry-run` takes the same room locks and performs the checks without
updating the registry. If a process died after committing, the newest
policy may still be in the SQLite write-ahead log (WAL). The
[preview reader](../src/native/sqlite.c) reads committed WAL frames
through read-only file handles with an in-memory index. It avoids updating
the shared index or checkpointing the log. The [catalog](../src/storage/catalog.cinch)
rejects a preview if the database or WAL identity, size, modification
time or change time differs across the read. A rollback journal also
prevents a preview. The command also refuses to lock a room marker with a
leftover journal or WAL during preview. Applying a change repeats validation using
the normal SQLite connection.

Run `make test-pools` for [reference comparisons and process tests](../comparison/test_policy.py).
The tests interrupt a change on both sides of the commit, retry a lost
response, compare the registry files across a preview and race the change
against expansion and a booking in another repository.
