# The Cinch Inn implementation plan

Build the full Linux CLI of [The Git Inn 0.8.0][release] in [Cinch][cinch].
Keep the command line familiar and measure what changes when we implement
the same reservation protocol in a different language.

**First milestone** — Two workers race for the last room. One gets it.
If the winner loses the response, repeating the booking recovers the same
room. Only the owner can return it. Demonstrate this in separate processes
against a disposable local repository.

## Compatibility contract

- Install one executable, `git-cinch`, invoked as `git cinch`. Leave
  `git-inn`, Git aliases and the `cinch` compiler untouched. Either client
  must work with the other absent.
- Pin the reference to [commit 831357f][baseline] (0.8.0, schema 5).
  Capture `git inn --version --details` and `git inn help commands`.
  Track each command, flag, output mode and failure in a compatibility
  table. Record intentional differences such as executable names, build
  identity, generated instructions and shell completions.
- Preserve [automation behavior][automation], including `--pool`,
  `REPO_POOL`, discovery, `--repo` and the session precedence
  `--session` → `CODEX_THREAD_ID` → `GIT_INN_SESSION`. Match JSON fields,
  error codes, stdout, stderr and process exit codes. Keep credentials
  and remote URLs containing secrets out of public output.
- **Use separate pools and independent clones throughout development.**
  Clear inherited pool and session settings in tests. Require an explicit
  disposable root in early builds and reject unfamiliar pools before
  opening SQLite for writes. Even a status query can migrate old data.
  Test cross-client access only in the dedicated compatibility stage.

## First working demo

Run the [complete example](docs/booking.md) or `make test-recovery`.
The tests supply a fresh directory and a local bare remote with a commit
on `main`.

```sh
git cinch --pool "$pool" pool create "$remote" 1 --sync none
git cinch --pool "$pool" book "Fix login" --session alice --json
git cinch --pool "$pool" book "Fix login" --session alice --json
git cinch --pool "$pool" room --session alice --path
git cinch --pool "$pool" resume --session alice --json
git cinch --pool "$pool" leave --session alice --json
```

Check that both bookings return the same `reservation_id` and path.
Verify that `room` leaves the heartbeat unchanged, `resume` refreshes it
and `leave` reports `free`.

Run the race separately with Alice and Bob starting at a barrier. Expect
one `claimed` result and one `no_checkout` error (exit 3). The loser cannot
release the room. A different task from the winner must return
`session_conflict` and preserve the original booking.

## Implementation stages

### 1. Establish the toolchain and comparison harness

- [x] Pin a Cinch compiler revision and verify a clean Linux build in CI.
  Exercise SQLite transactions, process arguments, file locks and signal
  handling in small probes. Record which operations need native bindings.
- [x] Build `git-cinch` with help and version output. Install it under a
  temporary prefix and test both commands on the same `PATH` in either order.
- [x] Run the reference against local bare remotes. Adapt the isolation
  pattern from [the comparison harness][compare] to two 0.8.0-style CLIs.
  Normalize paths, timestamps and generated IDs while preserving identity
  relationships and event order. Deliberately change a result to verify
  the harness detects the difference.

### 2. Implement and verify the reservation model

- [x] Keep [reservation decisions](docs/reservations.md) in pure Cinch
  functions. Feed them snapshots and return a decision, next state and
  history event. Keep Git, SQLite, clocks and randomness in adapters.
- [x] Map the [24 reservation laws][laws] and the [session and Git
  properties][architecture] to named Cinch proofs. [Track each](docs/proofs.md)
  as proved, model-checked, tested or open. Preserve the distinction in reports.
- [x] Reuse the transition functions in a finite [Cinch machine][machine].
  Start with two sessions and one room. Explore lost replies, contention,
  stale heartbeats, interrupted claims and returns, retries and late
  completions. A late result must never alter a replacement reservation.
- [x] Verify [mutual exclusion and one booking per session](docs/concurrency.md).
  State the assumptions needed for progress, including a retry by the owner
  after a crash. Remove an ownership check in a test variant and save the
  counterexample as a regression test.

### 3. Deliver the first booking lifecycle

- [x] Implement [`pool create`](docs/pool-creation.md) for one room with
  `--sync none`, the schema 5 registry, private session bindings and room
  markers in test pools.
  Check canonical paths, independent clones, ownership and permissions.
- [x] Implement [`book`, `room`, `resume`, `leave` and `retry`](docs/booking.md).
  Serialize competing calls from one session. Commit the pending operation,
  its event and any new binding together. Release the pool writer while Git
  runs under the room lock. Recheck lease identity in a second transaction.
  Clear the binding only after a successful return.
- [x] Pass the [demo and race](docs/recovery.md). Kill the client on either
  side of each commit and while a Git child still holds the lock. Preserve
  dirty files, local branches and unpublished commits. Recover with the
  original session.

### 4. Complete pool management and synchronization

- [x] Support [multiple repositories and rooms](docs/pool-creation.md),
  ordered selection, `pool` and `pool expand to`. Test interrupted setup
  and repeated expansion with `--sync none`.
- [x] Support [registration](docs/pool-creation.md#registering-an-existing-clone)
  with `--sync none`, including interrupted setup and competing pools.
- [x] Support [`pool set-sync`](docs/policy.md) with read-only previews.
  Check interrupted commits, concurrent expansion and active reservations.
- [x] [Import legacy Python pools](docs/import.md) with `pool import`.
  Test interrupted setup, read-only previews and recovery after a lost reply.
- [x] Match [sync policies](docs/policy.md) to [Git Inn][pools] for `on-book`, `both` and `none`.
  Verify the remote, upstream and base before mutations. Fast-forward
  only to the inspected tip and recheck the result. Test offline returns,
  changed remotes, diverged history, Git locks and fetch timeouts.
- [x] [Show that a slow fetch](docs/recovery.md#concurrent-fetches) in one
  room does not block another. Check that an old heartbeat never transfers
  ownership and a policy change cannot alter an in-flight operation.

### 5. Complete the public CLI

- [x] Support [status and history](docs/views.md) in JSON and redirected
  output, including filters, fast status, details and history pagination.
- [x] Add [terminal tables and time zones](docs/views.md#terminal-output)
  for both views, with room summaries and controls for color and width.
- [x] Support [interactive watch mode](docs/views.md#watch-mode) for status
  and history, including navigation, resize and terminal restoration.
- [x] Support [doctor and instructions](docs/diagnostics.md) for disposable
  pools. Compare sandbox checks, terminal output, JSON and redirection.
  Include network sources when qualifying remote transports.
- [x] Add a [read-only maintenance preview](docs/maintenance.md) and
  reject the report if the registry changes during inspection.
- [x] Support [scripted removal](docs/maintenance.md#scripted-removal).
  Require explicit approval and revalidate the reviewed room, full ref
  and tip under lock. Refuse changed tips, active rooms and unsafe bases.
- [x] Support [interactive selection and confirmation](docs/maintenance.md#interactive-removal)
  with fresh checks after approval.
- [x] Support [pool discovery](docs/discovery.md) using options, the
  environment, parent directories and verified checkout markers.
- [x] Add command and topic help, contextual usage errors and typo
  suggestions. Validate command forms before selecting a pool.
- [x] Add [shell completions](docs/completions.md) for Bash, Zsh and Fish.
  Test both `git cinch` and `git-cinch` with the command catalog.
- [x] Compare booking, return, lookup, heartbeat and recovery messages
  on terminals and with redirected output.
- [x] Compare pool management reports on terminals, including partial
  success and unhealthy rooms.
- [x] Verify and [display GitHub names](docs/booking.md) in `room` without
  exposing private URL components or contacting the server.
- [x] Support [local repository paths and file URLs](docs/pool-creation.md#local-file-urls)
  for creation, expansion, probes, synchronization and recovery.
- [x] Compare [network sources](docs/pool-creation.md#network-sources) with
  HTTP, HTTPS and native Git servers on loopback. Check offline recovery,
  explicit probes and the absence of private addresses in output.
- [x] Verify [SSH sources](docs/pool-creation.md#ssh-sources) with an
  isolated SSH agent and known host. Exercise both address formats,
  failed authentication and recovery on booking and return.
- [x] Run every row in the [compatibility table](docs/compatibility.md)
  against both clients with [Git subcommands](comparison/test_public.py).
  Check generated instructions and completions use `git cinch` throughout.

### 6. Qualify on-disk compatibility

- [x] Test copies of [schema 1–5 fixtures](docs/schema.md). Verify migrations preserve
  reservations, history, remote bindings and policies. Reject unsupported
  schemas without modifying them. Rehearse backup and restore.
- [x] Use disposable pools to check both directions of [handoff](docs/handoff.md), including
  session binding, marker identity, lock contention, blocked operations
  and recovery. Race both binaries for one room and interrupt each client
  during Git work. Check database integrity and event order after each run.
- [x] [Document which versions](docs/handoff.md#locking-and-migration-review) can exchange a pool and whether simultaneous
  access is supported. Keep shared use unsupported until these tests pass
  and the locking and migration behavior has been reviewed.

### 7. Publish the comparison and first release

- [x] Add [reproducible build, runtime and source measurements](docs/benchmarks.md)
  with a CI check of the native measurement protocol.
- [x] [Compare the native binaries](docs/comparison.md) on the same Linux host with equivalent
  fixtures. Report cold and incremental build times, peak memory, binary
  size, and median and 95th percentile latency for booking, return and
  status at 1, 6 and 24 rooms. Measure Git fetch time separately.
- [x] Publish the [commands](docs/benchmarks.md), tool versions, run counts and [raw results](comparison/results).
  Count implementation and proof lines separately. Compare proof coverage,
  counterexamples, integration failures and time spent resolving them.
  Report agent usage only where comparable records exist.
- [x] Ship [installation and removal instructions](docs/installation.md),
  [agent examples](docs/installation.md#agent-example), [recovery](docs/recovery.md)
  and [compatibility notes](docs/handoff.md), [release binaries and checksums](https://github.com/bazer/the-cinch-inn/releases/tag/v0.1.0).
  [Verify a clean install and uninstall](tests/release.py) leave the
  existing `git inn` working.

### 8. Reduce compile time and shorten the development cycle

- [x] **8A.** [Measure native builds](docs/compiler-study.md) with cold and warm
  caches, unchanged sources and one edited help heading. Profile driver
  phases, modules and declarations independently of the timed series.
- [x] **8B.** Compare Cargo dev and release builds of the pinned seed.
  Measure setup cost and peak memory, estimate the number of edits to
  break even and [support both profiles](docs/development.md#choose-the-seed-compiler).
- [x] **8C.** [Test focused changes](docs/compiler-study.md#stage-8c-reducing-the-work-per-build)
  based on measured compiler costs.
  Keep changes that improve whole builds and preserve behavior and proofs.
- [x] **8D.** [Evaluate cache reuse and a fast local test target](docs/compiler-study.md#stage-8d-local-tests).
  Check invalidation after edits, dependency changes and failed builds.
- [x] **8E.** [Repeat measurements and run the complete verification suite](docs/compiler-study.md#stage-8e-build-test-and-ci-times).
  Publish results and separate time to first feedback from full CI time.

### 9. Reduce end-to-end Linux CI latency

Target a complete warm PR run under 60 seconds with the existing checks.
Measure cold setup separately and include queue time on first attempts.

- [x] **9A.** Prepare the missing Linux tools on a cache miss and reuse them
  with the pinned compiler, reference client and strict base library.
- [x] **9B.** Separate the client build from proof and model verification.
  Run independent checks concurrently and preserve the counterexamples.
- [x] **9C.** Keep independent Git fixtures, cache the empty SSH image and
  distribute all comparison cases across workers.
- [x] **9D.** [Minimize transfers and measure the complete workflow](docs/compiler-study.md#stage-9-linux-ci)
  with cold and warm caches on the same revision. With warm tools, the
  run took 73 s when compiling the client and 49 s when reusing it.

### 10. Reuse compiler work across builds

- [x] **10A.** Retain a [prebuilt release seed](docs/development.md#prebuilt-release-seed)
  independently of the Linux tools cache. Verify its origin, version and
  digest and keep the pinned source bootstrap available.
- [x] **10B.** [Measure instantiation reuse](docs/compiler-study.md#stage-10-compiler-reuse)
  after a source edit. Check that the executable and manifest match a
  fresh build. Restore only compiler objects on a partial client cache hit.
- [x] **10C.** [Measure complete PR runs after source edits](docs/compiler-study.md#10c-complete-pr-runs-after-source-edits)
  and work toward 60 seconds with the full set of checks. The final
  schedule took 68 s and 67 s. The one-minute target remains open.

## Evidence required for each stage

Run the relevant checks in CI, review the diff and retain a regression
case for each defect. Reject deferred proofs with `--deny-todo` and review
declared axioms. Run `cinch model inspect` with `--model-fail-on-capped`.
Record the state bounds, fairness assumptions and explored states.

A completed finite search covers the modeled inputs. Use independent
process tests for actual Git, SQLite, filesystem and crash behavior.
Publish remaining differences before claiming compatibility.

[release]: https://github.com/bazer/the-git-inn/releases/tag/v0.8.0
[baseline]: https://github.com/bazer/the-git-inn/tree/831357f7cad778ad6e586af0617261400cd78b6c
[automation]: https://github.com/bazer/the-git-inn/blob/v0.8.0/docs/automation.md
[architecture]: https://github.com/bazer/the-git-inn/blob/v0.8.0/docs/architecture.md
[laws]: https://github.com/bazer/the-git-inn/blob/v0.8.0/proofs/LAWS.bend
[compare]: https://github.com/bazer/the-git-inn/blob/v0.8.0/tests/compare.sh
[pools]: https://github.com/bazer/the-git-inn/blob/v0.8.0/docs/pools.md
[maintenance]: https://github.com/bazer/the-git-inn/blob/v0.8.0/docs/maintenance.md
[cinch]: https://github.com/iand675/cinch
[machine]: https://github.com/iand675/cinch/blob/main/learn/23-state-machines-and-model-checking.md
