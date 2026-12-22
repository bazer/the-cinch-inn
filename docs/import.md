# Import a disposable Python Repo Pool

`git cinch --pool PATH pool import` reads a version 1 Python `repo-pool.json`.
The preview accepts test data under a private workspace in `/tmp`. Keep it
away from live clones. Use a fresh destination or a disposable pool
created by this build. On a supported [older registry](schema.md), an
import preview preserves the original schema. Applying a new import
upgrades the registry in the same transaction.

## Try a complete import

Run `make` and paste the following at the project root. The example uses
a synthetic file with no active reservations and no Python process. The
first command previews the import. The second applies it. The third
checks that the same file has already been imported.

```sh
(
  set -eu
  work=$(mktemp -d /tmp/cinch.XXXXXXXX)
  unset REPO_POOL CODEX_THREAD_ID GIT_INN_SESSION
  export HOME="$work" GIT_CONFIG_NOSYSTEM=1 GIT_ALLOW_PROTOCOL=file
  export PATH="$PWD/bin:$PATH"
  cd "$work"
  git init -q -b main seed
  git -C seed -c user.name=Demo -c user.email=demo@example.invalid \
      commit -q --allow-empty -m Initial
  git clone -q --bare --no-local seed server.git
  mkdir old
  git clone -q --no-local "$work/server.git" old/vMaster-1
  printf '%s\n' '{"version":1,"leases":{},"history":[]}' >old/repo-pool.json
  set -- --pool "$work/new" pool import "$work/old/repo-pool.json" \
      --root "$work/old" --repo app --sync none --json
  git cinch "$@"
  git cinch "$@" --legacy-stopped
  git cinch "$@" --legacy-stopped
  git cinch --pool "$work/new" pool --json
)
```

The example leaves its workspace in place. The clone stays under
`old/vMaster-1` with its original branches and working tree. Only the
destination registry and the clone's private marker record its membership.
Use the [booking example](booking.md) with the destination as the pool.

## Preview and check the source

The required inputs are the file, `--root DIR` containing the old clones
and `--repo NAME` in the destination pool. For new repositories the defaults
are `--base-branch main --remote origin --sync on-book`. Existing settings
must agree with any explicit options. Use `--sync none` for a collection
without a shared fetch source. The [sync policy](policy.md) can
be changed separately for a repository with a bound source.

Preview is the default. Omit `--legacy-stopped` to leave the source,
markers and registry untouched. Use `--json` to see the SHA-256 digest.
Redirected output also uses JSON. An interactive terminal shows a short
summary with the rooms, missing clones, active states and event count.

- The source must have integer `version` 1, a `leases` object and optionally
  a `history` array. The [reader](../src/storage/legacy.cinch) checks the
  JSON, required fields, timestamps, state and operation pairs, duplicate
  keys, duplicate lease tokens and duplicate event IDs.
- The [room list](../src/pool/legacy.cinch) combines lease and history names
  with direct `vMaster-*` directories. Missing clones remain registered
  and unavailable. Present clones must be independent. Symlinks, shared
  object stores using alternates, .NET ownership markers and markers from
  another pool are refused.
- With synchronization enabled, all present clones must agree on one
  fetch identity. Only trusted local paths under `/tmp` support fetching
  in the preview. An existing source binding is checked
  even with `none`. A new local-only repository has no source binding.
- A destination repository with reservations or history cannot receive
  a new import. Resolve outstanding setup operations first.

## Apply and verify

Finish all reservations with the Python client. Stop every legacy writer,
keep the clones idle and back up the final file and any existing pool.
Preview these exact bytes again. Check the digest, room names, missing
clones, zero active reservations and the expected event count. Only then
repeat with `--legacy-stopped`. The flag acknowledges that writers have
stopped. The importer refuses active reservations even with the flag.

The [import transaction](../src/pool/migrate.cinch) records the rooms,
history and digest together. Timestamps are stored in UTC milliseconds.
The importer generates one new public ID per room and old reservation ID.
Original identifiers, source records and extra metadata remain in the
private database. Keep the source, database files and backups private.

Check `pool --json`, compare the digest and event count with the preview,
and inspect any missing clone before testing bookings. The terminal text
follows Git Inn 0.8.0 and mentions `doctor`, `status` and `history`. Those
commands are planned for Stage 5.

## Recover after interruption

Keep the legacy client stopped. Wait for the old process and its Git
children to exit. Preserve the registry and all markers. Repeat the same
command with the same paths, settings and file bytes. A trailing newline
changes the digest.

The client publishes each complete marker using a no-replace rename.
A crash before the registry commits can leave published markers or private
staging files. A matching published marker can be reused on retry. An
unregistered marker must match the pool, clone, original digest and settings.
Inspect any mismatch without deleting the marker. Unpublished temporary
files are never reused automatically.

If the commit succeeded but the reply was lost, retry returns
`already_imported: true` without appending events. A different repository
or source root for that digest returns `import_exists`. Previews use an
in-memory registry for new pools and the [read-only WAL reader](policy.md)
for existing ones. Applying the import validates the inputs again.

Run `make test-pools` for [reference comparisons, competing processes and
interrupted imports](../comparison/test_import.py). These tests use separate
pools and independent clones for each client.
