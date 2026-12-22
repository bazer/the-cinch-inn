# Compatibility with Git Inn 0.8.0

The reference is [831357f](https://github.com/bazer/the-git-inn/tree/831357f7cad778ad6e586af0617261400cd78b6c),
schema 5. The comparison verifies the exact [version details](../comparison/reference/version.txt)
and [command and flag inventory](../comparison/reference/commands.txt) on every run.
This table tracks the target surface. Unlisted failure cases remain open.
The preview creates [disposable pools](pool-creation.md). Never point it at a live pool.

| Command | Target options and output | Failure cases to cover | Evidence |
| --- | --- | --- | --- |
| Global selection | `--pool`, `REPO_POOL`, discovery, `--repo` | Invalid pool, ambiguous repository | [Discovery](discovery.md) compared for options, environment, parent directories and external markers. Booking accepts `--repo` |
| `help`, `help commands` | Text, `-h`, direct `--help` | Unknown topic | [Catalog](../src/cli/catalog.cinch) checked against the capture. [Topic pages and usage diagnostics](../comparison/test_help.py) compared with Git Inn |
| `--version` | Text, `--details` | Extra operand, invalid flag | Identity checked separately. Extra operands, unknown, repeated and invalid flags compared |
| `pool create` | Source, count, name, zone, repo, branch, remote, sync, JSON | Interrupted setup, invalid source | All three policies. Multiple repositories, schema, output and interrupted creation checked |
| `book` | Task, repo, session, JSON | No room, busy, conflict, failed claim | Both clients, repeat, conflict, failed fetch and no room. Concurrent same-session calls tested |
| `room` | Session, path, JSON | Missing session, unsafe path, changed binding | Both clients, path, JSON, stale heartbeat and [GitHub address handling](../comparison/test_room_address.py). Control characters withheld from terminal and path output. Marker and binding refusals tested |
| `resume` | Session, JSON | Missing, changed or pending session | Both clients, heartbeat and branch |
| `leave` | Session, JSON | Wrong session, dirty room, failed sync | Both clients, wrong session, dirty, clean and offline returns |
| `retry` | Session, JSON | Busy, pending claim, failed return | Both clients, blocked claim and return. Also tested interrupted transactions and busy Git |
| `pool` | JSON | Invalid pool | Ordered multi-repository inventory compared |
| `pool register` | Path, name, repo, branch, remote, sync, JSON | Duplicate path, linked worktree | Both clients with local collections. Synchronized registration, competing pools and recovery tested in Cinch |
| `pool expand to` | Count, repo, source, JSON | Interrupted growth, changed source | [Local paths and file URLs](../comparison/test_local_sources.py), idempotent expansion and process death tested |
| `pool set-sync` | Policy, repo, dry run, JSON | Active rooms, stale configuration | [Policy changes](policy.md) compared. Concurrent changes and crash recovery tested in Cinch. See [network tests](../comparison/test_transport.py) |
| `pool import` | File, root, legacy stopped, repo, branch, remote, sync, JSON | Unsafe import, bad schema | [Python v1 import](import.md) compared with JSON and terminal output. Interrupted import, replay, races and marker conflicts tested in Cinch. [Schema 1–5](schema.md) previews, apply and rollback checked |
| `status` | Room, fast, stale minutes, repo, details, table, JSON, watch, interval, width, color | Bad filter, interrupted watch | [JSON and redirected status](views.md) compared with Git and fast checks. Tables compared. Watch tested on pseudoterminals |
| `history` | Room, owner, limit, before, heartbeats, repo, details, table, JSON, watch, interval, width, color | Invalid sequence, interrupted watch | [JSON and redirected history](views.md) compared with filters, paging and imported events. Tables compared. Watch tested on pseudoterminals |
| `doctor` | Sandbox, session, probe remote, JSON | Unhealthy pool, remote failures | [Compared](diagnostics.md) with local sources, writer contention, missing markers and offline remotes. Explicit probes tested on loopback |
| `maintenance` | Repo, JSON | Changed pool | [Preview](maintenance.md) compared with independent pools. Concurrent booking invalidation tested in Cinch |
| `maintenance remove` | Interactive selection or room/ref/tip triples, dry run, apply, JSON | Unapproved, changed tip, unsafe base | [Scripted removal](maintenance.md#scripted-removal) compared. Prepared Git transaction tested against late changes. [Interactive prompts](maintenance.md#interactive-removal) compared on pseudoterminals. Cinch also invalidates approval after a clone, path, marker or configuration change |
| `instructions` | Repo, Markdown | Ambiguous repo | [Compared](diagnostics.md) with one and multiple repositories. Shell and Markdown quoting tested |

Session precedence is `--session`, `CODEX_THREAD_ID`, then `GIT_INN_SESSION`.
The reference uses exit 1 for general failures, 2 for usage or configuration,
3 for contention or ownership, 4 for Git, recovery or health failures, and
130 for interrupted terminal views. Redirected bookings and views default
to JSON. The [booking tests](booking.md) exercise session precedence.

The help comparison checks the full command index, usage lines and
flag signatures. It also checks that invalid commands such as
`room --path --json` give usage errors before looking up a pool, even
when a checkout marker is damaged. Suggestions come from the command catalog and omit
the rejected input. When refusing a private source URL, Cinch omits the
reference's suggestion to use a Git credential helper. The preview
disables HTTP credential helpers and requires a server that allows
unauthenticated reads. See [network sources](pool-creation.md#network-sources).

The [SSH comparison](../comparison/ssh_loopback.py) checks strict host
verification, authentication, expansion, explicit probes and recovery
after losing access. When the initial clone fails, both clients report
exit 4 and leave no room. Git Inn 0.8.0 can leave a pool directory with
`.repo-pool-bend` inside. Cinch discards its temporary directory. Both
accept the original creation request after access is restored.

[Booking and return messages](../comparison/test_booking_terminal.py) are
compared on terminals, including retries, errors and explicit JSON.
[Pool reports](../comparison/test_pool_terminal.py) cover inventory,
creation, partial expansion, registration, sync policy and unhealthy rooms.
For an existing pool the tests compare failed clones, repositories without
rooms and recovery after a local source becomes available.
The preview manages disposable pools and rejects unsupported commands
with exit 2.

## Public command coverage

[The CLI comparison](../comparison/test_public.py) invokes each client
through Git with a private command search path. It requires a successful
call for each of the 17 [command topics](../comparison/test_help.py).
It checks version and help separately and compares JSON, event order,
exit codes and output streams across independent pools.

The test parses the five agent examples into words, checks the selected
executable, pool and repository, and runs them as another session.
It checks that a blocked return preserves an unsaved file, then removes
the test file and completes the return with `retry`. The separate tests
linked above cover interactive sessions and concurrent commands.

## Registry versions

See [registry upgrades](schema.md) for when commands migrate schema 1–4
to schema 5. The comparison uses a different fixture for each client.
Without a Cinch preview ID, the client only accepts a verified private
schema 5 test pool. The [handoff tests](handoff.md) check both clients
against the same fixture. Sharing a live pool remains unsupported.

## Reproduce the comparison

- `make test-sync` compares both automatic [sync policies](policy.md),
  [slow fetches](recovery.md#concurrent-fetches) and stale lookups in separate
  pools.
- `make test-pools` exercises [selection, registration and expansion](pool-creation.md),
  [policy changes](policy.md) and [legacy import](import.md). Local HTTP,
  HTTPS and native Git servers cover clone, expansion, offline booking,
  retry and the sandbox probe. The HTTPS tests include Git's smart HTTP
  protocol and a static file server.
- `make test-schema` checks supported layouts, interrupted transactions,
  unsupported versions and recovery from offline copies.
- `make test-handoff` checks session and marker identity, cross-client
  races, blocked returns and recovery after killing either client.
- `make test-ssh` runs the [SSH fixture](pool-creation.md#ssh-sources)
  separately from `make test`. CI runs both targets.
- `make compare` verifies the captures, compares the public commands and
  runs the reference lifecycle twice in independent fixtures. It changes
  an ID, event order, error code and exit status to test the comparator.
- `python3 comparison/compare.py .tools/reference/git-inn --history` runs the
  full positive control, including event history.
- `make compare-lifecycle` compares the actual Cinch binary to the reference.
  It includes `--history` and runs under `make compare` and `make test`.

Each run starts with an empty temporary home, an explicit environment,
a deterministic seed commit, a local bare remote and a separate pool.
The harness permits the file protocol and adds each network protocol
only in its own loopback tests. It keeps stdout, stderr and
exit status separate. It checks JSON values, array order, event sequences
and repeated identities. Temporary root paths, generated reservation IDs
and UTC timestamps are mapped within each trace. Only command references
in instructions and messages change spelling. The harness checks for
private credentials before reporting a difference.

The executable, build version, compiler metadata and examples in the help
text differ intentionally at this stage. See the [third-party notices](../NOTICES.md).
The preview reports its own compiler revision and schema 5. Generated
instructions use `git cinch`.
The [shell tests](completions.md) cover both spellings of the Cinch command
and keep Git's own completion available.
