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
