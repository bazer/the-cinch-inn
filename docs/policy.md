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

Choose a policy with `--sync` when creating, importing or registering a
new repository. The default is `on-book`. Existing repositories keep
their policy when you omit the option.

| Policy | New booking | Return |
| --- | --- | --- |
| `on-book` | Fetch and fast-forward | Check locally, allow an offline return |
| `both` | Fetch and fast-forward | Fetch and fast-forward |
| `none` | Check locally without tracking | Check locally without tracking |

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

## Booking and return

[Booking](booking.md) skips ineligible rooms before reserving one. With
either automatic policy the local base must exist, track exactly the
registered branch and have no unpublished commits. Both refs must be
direct. The [Git adapter](../src/platform/git.cinch) checks for an
unfinished operation, top-level lock files in `.git`, a detached head
and local changes. A return from a clean task branch switches to the
base after these checks. A local return with `on-book` can leave the
base behind its tracking ref. The next booking catches up.

A successful automatic booking records `pulled_at`. An identical replay
returns the existing reservation without fetching. Neither `room` nor
`resume` fetches or refreshes the sync timestamp. A lookup checks any
saved source identity, even if fetching has since been disabled.

### What changes during a fetch

The [synchronization adapter](../src/platform/sync.cinch) checks that the
pending operation, session, reservation, marker and repository still match
before each mutation. Git runs outside the registry write transaction.

1. Fetch the named base into its single remote-tracking ref. Ignore other
   fetch mappings, tags, pruning, submodules and `FETCH_HEAD`. The deadline
   is 120 seconds for fetch and clone, 15 seconds for local Git commands.
   GNU `timeout` allows one more second before forcing the process to stop.
2. Check local readiness and tracking again. Merge only the inspected
   commit ID with `--ff-only`. Protect ignored files and disable automatic
   stashing. A diverged base stays in place.
3. [Verify](../src/domain/readiness.cinch) the branch, clean checkout,
   upstream, distances and exact agreement of HEAD, base and tracking
   ref with the inspected tip. Recheck even if Git reported no changes.

If Git fails after reservation, the owner keeps the room. A failed
fetch stops the operation even if a cached tip is available. Preserve
local work, inspect the reported issue, confirm Git has stopped and run
`git cinch --pool "$pool" retry --session NAME` with the original session.
A retry starts with fresh checks and repeats the recorded operation.

### Source checks and tests

Use trusted independent clones with a [local source](pool-creation.md#local-file-urls)
or a [network source](pool-creation.md#network-sources).
The client compares the identity of a configured URL during registration
and import. It excludes user information from a URI
authority, preserves the path, query and fragment, and treats SCP-style
addresses as opaque. The registry stores a digest. Multiple fetch URLs
are rejected. Fetch and expansion require a single verified source
with a permitted protocol. Use trusted local Git configuration and hooks.

Run `make test-sync` for the [process tests](../comparison/test_sync.py).
Both automatic policies are compared with Git Inn 0.8.0 in independent
fixtures, including offline operations, retries, public JSON and event
order. Additional Cinch tests cover a real two-minute timeout, removed
branches, rewritten history, changed tracking refs, ignored files,
lock files and the scope of ref updates. [Linux CI](development.md#linux-ci)
triggers the alarm early on pull requests and ordinary pushes to `main`.
Manual and version-tag runs check the elapsed time.
