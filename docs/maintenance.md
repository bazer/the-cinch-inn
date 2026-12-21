# Review local branches

Use a [disposable pool](pool-creation.md) with tracking enabled. Try
the preview after returning a room. Replace `server` with the name
reported by `git cinch --pool "$pool" pool`.

```sh
git cinch --pool "$pool" maintenance
git cinch --pool "$pool" maintenance --repo server --json
```

The preview lists rooms in checkout order. Redirected output defaults to
JSON. The repository filter applies to rooms. Session lock counts cover
the whole pool because the private file names do not identify repositories.
The `old` count uses a threshold of 60 minutes. A null count means the
directory could not be inspected. Keep every lock in place. Age cannot
establish whether another process is using the file.

## Interpreting a report

- Reserved rooms skip Git inspection. Contact the owner if the heartbeat
  is stale. Use [owner recovery](recovery.md) for a blocked operation.
- For a verified room, `git.comparison_ref` names the local base and
  `base_tip` identifies the exact commit used to test reachability.
  The upstream fields describe a local snapshot. No fetch runs.
- A candidate is a direct local branch fully merged into that base.
  The base itself, the current branch and symbolic refs are protected.
  Check the full ref and commit with the owner before acting. A merged
  branch name or its reflog may still be important.
- A null comparison and empty branch list mean inspection was inconclusive
  or unsafe. Check `git.reason`. Examples include local-only policy, a
  dirty checkout, unpublished base commits and a changed remote.

The [Git checks](../src/pool/branches.cinch) reject helper settings,
submodules, incomplete history, pending updates, unsafe names and
inconsistent ref walks. A marker with a rollback journal or WAL also
suppresses branch suggestions in the preview. Use trusted configurations
and avoid concurrent manual Git operations.
The [report](../src/pool/maintenance.cinch)
reads the registry through the same read-only connection as the
[policy preview](policy.md). Retry after `pool_changed` (exit 3).
A successful result can become stale as soon as it is printed.

## Checks

`make test-pools` runs the [maintenance suite](../comparison/test_maintenance.py)
against both clients with independent clones. It checks the files and
timestamps around a preview, holds a prepared Git transaction open,
and exercises ambiguous names, helper settings and private leases.
Cinch tests keep an interrupted claim in the registry WAL, preserve
marker journals and complete a booking and return during the preview.
The last case must discard the whole report.

## Scripted removal

Coordinate with the room owner first. Stop manual Git commands and editor
background updates. Keep work and unpublished commits backed up. Choose a
candidate from a fresh report and retain its exact room, full local ref
and full lowercase commit ID. Set `room`, `ref` and `tip` from that
review. Never update `tip` automatically on retry.

```sh
git cinch --pool "$pool" maintenance remove "$room" "$ref" "$tip" --dry-run
```

Check the proposed change. To approve removal of that branch and its
local reflog, use the same arguments with `--apply`.

```sh
git cinch --pool "$pool" maintenance remove "$room" "$ref" "$tip" --apply
```

Repeat the three arguments for more items. Each room and ref pair must
be unique. Invalid selections reject the entire command before any write.
Valid items run independently. Check the JSON arrays `planned`, `removed`,
`skipped` and `failed`. Skips alone exit 0. A failed transaction exits 4.
Earlier successful removals remain in effect. If interrupted, wait for
the CLI and Git processes to stop and check the refs again before retrying.

Both modes skip a marker with a rollback journal or WAL before opening
it for writing. [Each item](../src/pool/removal.cinch) takes the checkout
gate, verifies the marker, checks reservations and session bindings,
then repeats the local comparison. Linked worktrees and symbolic
aliases, including root refs such as `ORIG_HEAD`, prevent removal.
A dry run releases its gate after checking the item.

With `--apply`, the [Git transaction](../src/platform/removal.cinch)
locks and verifies HEAD, the local base, tracking ref and selected ref.
With those locks held, the client confirms the exact HEAD target and
all direct refs. It rechecks aliases, marker identity, registration,
reservations and the registry version before committing.
A supervisor limits the exchange to 15 seconds with a one-second grace
period. Reference transaction hooks are disabled for this operation.
Remote refs and local branch configuration remain.

The gate coordinates pool clients. Manual changes to configuration,
worktree files or aliases can race the checks. A ref that changes and
returns to its reviewed value before locking can escape detection.
Only use trusted, quiescent clones.

The [removal suite](../comparison/test_removal.py) covers packed refs,
reflogs, stale reservations, lock contention, changed tips and partially
successful requests. Cinch tests also preserve marker journals and
exercise a late tip change, a same-tip HEAD switch and a concurrent
booking. Other cases introduce an alias just before Git takes the locks,
change the registry after prepare or kill the client while Git holds
the prepared transaction.

## Interactive removal

Connect both input and output to a terminal. To choose branches by
number, run the command without additional arguments.

```sh
git cinch --pool "$pool" maintenance remove
```

Enter one or more numbers separated by spaces. The numbers refer to
the displayed preview only. Empty input, duplicates and invalid numbers
cancel the selection. Alternatively, supply a room and short branch name.

```sh
git cinch --pool "$pool" maintenance remove repo-0 topic
```

The [prompt](../src/terminal/approval.cinch) shows each room, branch and
full commit ID. Press Enter to cancel. To approve the listed removals
and deletion of their reflogs, type `y` and press Enter. Only a complete
line containing exactly `y`, `Y`, `yes` or `YES` approves removal.

The preview holds no pool or room locks while waiting. The client
rechecks the selection under each room's gate, including the comparison
refs and tips used for the preview. Cinch also checks the registered
path, repository configuration and file identities of the clone, Git
directory and marker. If one changes, repeat the preview and review
the new selection. Check every result.

The [terminal tests](../comparison/test_approval.py) exercise cancellation,
incomplete input, multi-item selection, concurrent bookings, tip changes
and replacement of a reviewed checkout or marker.
