# Registry upgrades

Cinch recognizes five SQLite layouts in private pools with
a Cinch ID. Without one it requires [schema 5](handoff.md). An
ordinary command can commit an upgrade before it reads any rooms. **Make
an offline backup before the first command**, including `status` or
`doctor`. Rehearse the upgrade and restore on disposable copies first.

## What changes

| Input | Data preserved or supplied during upgrade |
| --- | --- |
| 1 | Existing repositories stay offline with policy `none`, default remote `origin` and an empty remote identity. Missing error and event tip fields start empty. The last fetch time starts unset. |
| 2 | Keep tracking settings and add import records and optional source fields on historical events. |
| 3 | Keep import records and add the pool time zone, defaulting to UTC. |
| 4 | Keep the time zone, widen the sync policy constraint and preserve the stored mode, including `ff-only`. |
| 5 | Use the current layout without replaying an upgrade. |

Changes accumulate through schema 5. The public spelling for `ff-only`
is `both`. Version 1 has no recorded source identity. Cinch never infers
one from a clone during migration. A historical lease without a private
session binding remains occupied. Matching the owner string alone is
insufficient to resume or release it. `doctor` reports
`unverified_session` for that lease.

## When the upgrade runs

| Command | Behavior on an older supported registry |
| --- | --- |
| `pool`, `status`, `history`, `instructions`, `doctor` | Upgrade before producing the report. |
| `book`, `resume`, `leave`, `retry` | Upgrade before processing the requested operation. A later refusal can leave the upgrade committed. |
| `room`, `doctor --sandbox` | Check the current booking or access without migrating. |
| `pool set-sync` | Keep previews and unchanged settings on the old version. Commit a policy change and upgrade together. |
| `pool import` | Keep previews on the old version. Commit a new import and upgrade together after `--legacy-stopped`. |
| `pool register` | Validate the clone. The registration receipt and upgrade commit together. |
| `pool create`, `pool expand to` | A new pool starts at 5. An existing pool can upgrade before a clone is needed. Expansion selects the repository first. |
| `maintenance`, `maintenance remove` | Require tracking metadata from version 2 or later. Preserve the registry version, including during an approved branch removal. |

Older registries may lack `sessions` and `pending_rooms`. Upgrading alone
leaves these tables absent. A booking can create `sessions`. Cinch uses
`pending_rooms` to recover an interrupted registration and can create
that table even where Git Inn 0.8.0 would leave it absent.

## Validation and recovery

The [catalog](../src/storage/catalog.cinch) checks the selected path,
permissions and pool identity before accepting a registry. It inspects
committed changes in an existing write-ahead log (WAL) through a
read-only connection before allowing a normal connection to checkpoint
the log. A stable unsupported version is refused without modifying its
files. A concurrent commit can invalidate the observation. Before opening
a live connection, the client tries up to 64 times to read a stable
snapshot. This allows for the two commits per booking in a burst of
requests. If the pool keeps changing, booking commands report `busy`
without starting the operation. Only the identity check is repeated.
See the [concurrent booking tests](../comparison/test_selection.py).

The [layout check](../src/storage/layout.cinch) requires the recognized
table definitions, constraints, column order and index. Custom definitions,
including semantically equivalent SQL written differently, can be refused.
An older registry with a trigger is ineligible for migration.
The [upgrade](../src/storage/upgrade.cinch) rechecks the version and
identity under the SQLite writer. A second worker may have finished the
upgrade already. The command checks foreign keys, integrity and the
resulting definitions before committing. After a process dies, the
database can contain the old layout or the committed new layout. Let
SQLite recover its journals. Never delete a lock, WAL or marker by hand.

## Rehearse a restore

1. Stop all workers and wait for their Git children to exit. Record the
   canonical pool root and every registered external checkout.
2. Copy the complete offline pool and external clones to a private
   backup. Include hidden files, Git directories, markers, database
   sidecars and private session data. Preserve permissions and symlinks.
3. Exercise the upgrade in the disposable workspace. Check the registry
   version, repository settings, active reservations and event order.
4. To restore, stop every worker again. Preserve the post-upgrade
   workspace separately. Restore the complete backup to its original
   paths before running a client. Restoring only the database can leave
   checkouts and reservations out of sync.

Run `make test-schema` to reproduce the [migration and restore tests](../comparison/test_schema.py)
and [pool command tests](../comparison/test_schema_pool.py). The tests
reconstruct historical layouts on independent fixtures for each client.
They compare rows including private bindings without logging credentials,
interrupt schema changes and commits, and check SQLite integrity and
foreign keys. This evidence covers process interruption on Linux.
