# Inspecting status and event history

Run the [booking example](booking.md) and add these commands before
`leave` in the same subshell. Both commands accept the explicit pool
path without a session. The default output is a table on a terminal and
JSON when redirected. Use `--json` for automation on either kind of
output. Errors appear on stderr as plain text in a terminal and as
JSON with `--json` or redirected stdout.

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

## Terminal output

```sh
git cinch --pool "$pool" status --table
git cinch --pool "$pool" status repo-0 --table
git cinch --pool "$pool" history --width 80 --color never
```

- Force a table with `--table`. A named room gets a summary, including
  any changes and recovery advice. Other tables include a JSON block per
  row with `--details`. An asterisk marks a stale heartbeat.
- Use `--width N` between 40 and 4096 to cap the table width. The default
  cap is 512. The client asks the terminal for its width and falls back
  to 120 columns when the size is unavailable.
- Use `--color always`, `--color never` or `--color auto`. Automatic color
  requires a terminal and respects `TERM=dumb` and `NO_COLOR`, even when
  `NO_COLOR` is empty. A width or color option requests a table unless
  `--json` is present.
- At 100 columns or wider the table shows local times in the pool's
  configured time zone. JSON timestamps stay in UTC. The client reads
  system zoneinfo and invokes GNU date in batches of up to 256 timestamps
  so each event uses the offset in effect at that instant.

The [renderer](../src/terminal/display.cinch) removes control characters
and direction overrides before applying color. It measures and clips
whole grapheme clusters using the terminal-ui width module from the
[pinned Cinch source](https://github.com/iand675/cinch/blob/65ea4eeaa34be0b5844f7129146261ee3b74182a/packages/terminal-ui/src/terminal-ui/width.cinch)
under Apache-2.0. The build copies that module into the generated build
directory from the verified toolchain archive. A small [width adapter](../src/terminal/cells.cinch)
accounts for additional two-cell symbols used by Git Inn 0.8.0.

## Watch mode

```sh
git cinch --pool "$pool" status --fast --watch
git cinch --pool "$pool" history --owner alice --watch --interval 0.5
```

Connect both input and output to a terminal. Watch mode uses the alternate
screen. It refreshes every three seconds by default. Set `--interval` to
0.1 through 3600 seconds with up to three decimal places. The history
view can browse all matching events by default. An explicit `--limit`
restricts navigation within the filtered results.

| Key | Action |
| --- | --- |
| Up, Down, Page Up, Page Down | Move by a row or a page. Scroll when details are open |
| Home, End | Move to the first or last item |
| Enter | Open a snapshot of the selected item or return to the list |
| Esc | Close the snapshot |
| d | Toggle additional history events |
| l | Follow live updates again |
| q | Exit normally |
| Ctrl+C | Interrupt and exit with code 130 |

The [cursor](../src/terminal/cursor.cinch) follows the selected room or
sequence when another worker appends events. Changing filters can remove
the selection and return to live mode. Opening details freezes the
snapshot. Closing it returns to the selected event or room. [Each refresh](../src/terminal/watch.cinch)
reads a bounded history window and finishes the read transaction before
waiting for input. A status screen with space to spare includes recent
history. Fast status still skips Git.

## Checks

`make compare-lifecycle` checks the full event order against Git Inn
0.8.0. `make compare` includes the [view tests](../comparison/test_views.py)
with independent pools, local bare sources, command errors, large sequence
numbers, imported history, unavailable rooms and concurrent SQLite writes.
The [terminal tests](../comparison/test_tables.py) cover pseudoterminals,
redirection, guidance for blocked rooms, Unicode, a daylight-saving
transition and time conversion across batch boundaries. The [watch tests](../comparison/test_watch.py)
run the two clients independently and check sparse history, signals,
resize, concurrent changes and restoration after a failed refresh.
