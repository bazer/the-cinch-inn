# Inspecting status and event history

Run the [booking example](booking.md) and add these commands before
`leave` in the same subshell. Both commands accept the explicit pool
path without a session. The preview emits JSON by default, including
when redirected. Terminal tables, colors and watch mode are still in
development.

```sh
git cinch --pool "$pool" status --fast
git cinch --pool "$pool" status repo-0 --details
git cinch --pool "$pool" history --owner alice --details --include-heartbeats
git cinch --pool "$pool" history --repo server --limit 2
```

## Availability

`status [ROOM]` reads the registered rooms in name order. Filter with
`--repo NAME`. A named room must belong to the selected repository.
An occupied room retains its reservation state. Its `note` can explain a
Git issue or a missing session binding. Only a successful inspection of
an unoccupied room can report `free`. Use `book` to acquire a reservation.

The [inspection](../src/platform/inspection.cinch) checks the marker,
branch, commits, work tree and configured tracking refs locally. It
never fetches or switches branches. A named room or `--details` includes
file changes for a dirty checkout. Each room's lease is read after its
Git checks. The results can span concurrent bookings and returns.

`--fast` reads one registry snapshot and skips checkout inspection.
A room without a lease appears as `unreserved`, even when the clone is
missing. Its Git readiness is `unchecked`. Both modes flag heartbeats
older than 60 minutes by default. Change the display threshold with
`--stale-minutes N`. This never changes ownership or the timeout for
`room`.

## History

`history [ROOM]` returns events in descending sequence order. Combine
`--repo NAME`, a room name and `--owner ID` to narrow the results.
An unknown repository is an error. A room with no matching events
produces an empty array.

- Use `--details` to include operation starts and claim retries.
- Use `--include-heartbeats` to include heartbeat events independently.
- The default page contains up to 30 matching events. Use `--limit N`
  to change the size or `--limit 0` for all matching events.
- Use the last sequence in one page as `--before SEQUENCE` on the next.
  The boundary is exclusive. Preserve the integer exactly through
  9223372036854775807. Timestamps are UTC with millisecond precision.

The [registry queries](../src/storage/views.cinch) bind filter values
and select public fields. Imported events use a generated reservation
identity and a public `legacy-SEQUENCE` event ID. The original source
document and session credentials stay private.

## Checks

`make compare-lifecycle` checks the full event order against Git Inn
0.8.0. `make compare` includes the [view tests](../comparison/test_views.py)
with independent pools, local bare sources, command errors, large sequence
numbers, imported history, unavailable rooms and concurrent SQLite writes.
