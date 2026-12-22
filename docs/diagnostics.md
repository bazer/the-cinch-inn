# Checking pool health and generating agent instructions

Use the [disposable pool example](booking.md) and run these commands
inside its subshell. See [pool locations](pool-creation.md#pool-locations)
for the directory requirements.

```sh
git cinch --pool "$pool" doctor
git cinch --pool "$pool" doctor --sandbox --session alice --json
git cinch --pool "$pool" doctor --sandbox --session alice --probe-remote
git cinch --pool "$pool" instructions --repo server
```

## Check the pool

`doctor` reads local [status](views.md), checks SQLite integrity and
foreign keys, and reports blocked or interrupted operations, unusable
checkouts, broken session bindings and stale heartbeats. A stale
heartbeat never grants permission to take a booking. An occupied room
can have work in progress without making the pool unhealthy.

On a terminal the report shows the pool name and any issues. Redirect
stdout or pass `--json` for `healthy`, `issues`, `name`, `root`, `database`
and `time_zone`. An unhealthy report goes to stdout and exits with code
4. A healthy report exits with code 0. Command errors go to stderr.

## Check access

`doctor --sandbox` checks session availability, Git and flock execution,
pool access and SQLite writer access. It checks each room's marker
and Git index. A successful writer probe immediately rolls back. The
command never acquires a reservation, updates a heartbeat or switches
branches. Run it as the worker who will use the pool. For example, root
can write files that deny ordinary users access.

JSON output contains `healthy` and an array of `checks`. Each check gives
the capability, room name, status and a suggested remedy if needed.
The possible statuses are `ok`, `denied`, `unavailable` and `untested`.
A denied or unavailable check makes the report unhealthy. The sandbox
report omits paths, session values, remote URLs and raw tool output.

The client uses fixed executable paths under `/usr/bin` and supports
[local and network sources](pool-creation.md#network-sources).
Remote checks require both `--sandbox` and
`--probe-remote`. The client checks the marker, local clone and
registered source before running `git ls-remote` for the base branch,
with prompts disabled and a five-second timeout. It skips repositories
using `--sync none`. It never fetches or updates refs.

## Generate a guide

`instructions` prints seven lines of Markdown with ready-to-use
`git cinch` commands. Specify `--repo NAME` in a pool with multiple
repositories. Each example quotes the absolute pool path for the shell
and adapts Markdown delimiters when the path contains backticks.
Paths with terminal controls are rejected. The guide names the session
variables and omits the current worker's identity.

## Tests

`make compare` includes [diagnostic tests](../comparison/test_diagnostics.py)
against Git Inn 0.8.0. They run in separate pools with independent
clones. Permission tests require a non-root account. Additional checks
exercise foreign keys, busy writers, unchanged tracking refs and
shell quoting.
