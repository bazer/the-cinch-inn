# Stage 2B evidence

Run `make verify` for the domain tests, proof checks and phase model.
`make test` includes them locally. CI runs `make verify` on every build.
The reference is
[Git Inn 0.8.0](https://github.com/bazer/the-git-inn/tree/v0.8.0/proofs).
Cinch uses hyphens in place of underscores in the names below.

**Proved** means the pinned seed compiler accepted a named `proof` with
`--deny-todo`. The statements quantify over the indicated inputs and use
case analysis, rewriting or structural induction. They live alongside
the decision functions so they can refer to private helpers. Proofs erase
before execution. The build manifest lists the domain modules and only
standard library primitives as declared assumptions. The compiler checks
proof terms during compilation. The manifest is not a list of theorems.

**Model-checked** means the checker exhausted the specified finite model.
**Tested** means the native executable checked concrete examples. **Open**
means the property still needs evidence.

## Reservation laws

Of the [24 laws](https://github.com/bazer/the-git-inn/blob/v0.8.0/proofs/LAWS.bend),
23 are [proved](../src/domain/reservation.cinch) and one is model-checked.

| Reference law | Evidence | Scope |
| --- | --- | --- |
| `no_takeover` | proved | Any held room rejects any competing claim, regardless of timestamp. |
| `rejection_preserves_state` | proved | A rejected decision preserves the entire prior state. |
| `wrong_owner` | proved | An owner mismatch denies every action. |
| `wrong_token` | proved | A token mismatch denies every action for either owner comparison result. |
| `heartbeat_only_refreshes_time` | proved | A matching key preserves lease and phase and updates the heartbeat. |
| `start_claim` | proved | A valid ready claim starts pending at the supplied start time. |
| `unready_cannot_start` | proved | A valid unready claim fails with NotReady. |
| `claim_succeeds` | proved | A matching successful claim becomes claimed. |
| `begin_release` | proved | The owner can start a release from any held phase. |
| `release_succeeds` | proved | A matching successful release frees the room. |
| `failure_retains_lease` | proved | Either matching failure blocks the operation and preserves the lease. |
| `resume_after_crash` | proved | An authorized, ready retry with the same task resumes a pending claim. |
| `resume_after_failure` | proved | The same retry resumes a blocked claim. |
| `wrong_task` | proved | A different task cannot resume an authorized claim. |
| `lease_lifetime` | proved | Across all actions, only an authorized successful pending release removes the lease. |
| `auto_skips_unavailable` | proved | A valid search skips any prefix of busy and unready candidates by induction. |
| `auto_exhausted` | proved | Such a prefix with no remaining candidates yields NoCheckout. |
| `auto_stops_at_first_ready` | proved | A valid claim takes a ready free head for any suffix. |
| `phase_roundtrip` | model-checked | All five encoded phases decode to their original values. |
| `free_rejects_actions` | proved | Every action on a free room is denied. |
| `invalid_lease_rejected` | proved | A free room rejects invalid leases for either readiness value. |
| `wrong_completion_rejected` | proved | An opposite operation cannot complete a pending one. |
| `blocked_needs_retry` | proved | A blocked operation rejects every completion. |
| `duplicate_completion_rejected` | proved | A claimed room rejects every completion. |

[PhaseCodec](../src/phase-codec.cinch) enumerates the initial claimed phase
and the pending and blocked variants of both operations. It checks the
actual string encoder and decoder. There are five reachable states and
20 edges, a 4,096-state cap, no fairness assumptions and no liveness
claim. The edges only enumerate values. The [native tests](../src/domain-tests.cinch)
also check the schema 5 spellings and malformed pairs. Encoding a blocked
claim as a blocked release in a temporary copy produced a counterexample
after one `block-claim` step.

## Sessions

The [session module](../src/domain/session.cinch) works from a saved binding
and a fresh registry snapshot. Some reference results use several lemmas
in combination.

| Reference law | Evidence | Scope |
| --- | --- | --- |
| `no_second_search` | proved | The repeat decision never selects Search. |
| `saved_stops_booking` | proved | A saved snapshot routes to the repeat decision for all comparison results. |
| `identical_booking` | proved | A verified identical claimed booking is reused. |
| `foreign_session` | proved | Another session cannot dispatch commands. |
| `stale_reservation` | proved | Failed verification denies every command. |
| `binding_lifetime` | proved | Held decisions preserve the binding. See also rejected-keeps-binding and release-clears-binding. |
| `completion` | proved | An unchanged verified binding commits the result of finishing against live state. |
| `reuse_claimed` | proved | A saved verified claimed room with matching repository and task returns Reuse. |
| `foreign_completion` | proved | A changed binding commits a rejection. The stale-completion lemma covers failed verification. |
| `wrong_pool` | proved | A different pool fails the session check. |
| `different_name` | proved | A name mismatch dominates either pool comparison result. |
| `wrong_session_name` | proved | A different session name fails the session check. |

## Git snapshots

[Readiness decisions](../src/domain/readiness.cinch) assume accurate input
observations. The cases in `wrong-base` and `wrong-tip` include the
reference helper lemmas `reject_base` and `reject_tip`.

| Reference law | Evidence | Scope |
| --- | --- | --- |
| `local_problem` | proved | A local problem wins over tracking or branch results. |
| `tracking_problem` | proved | A tracking problem wins when the local check passed. |
| `wrong_branch` | proved | A branch mismatch fails an otherwise clean preflight. |
| `wrong_revision` | proved | A mismatched HEAD fails verification after preflight. |
| `wrong_base` | proved | A mismatched base fails for either HEAD comparison. |
| `wrong_tip` | proved | A mismatched tracking tip fails for all HEAD and base comparisons. |
| `incomplete` | proved | A failed ahead/behind check prevents successful synchronization. |

## Boundaries and additional checks

- The theorems take the results of string comparisons and lease validation
  as premises. For example, successful owner actions require `matches` to
  be true. The primitive string implementation, the correspondence between
  fields and comparisons, and the conversion of a binding change to an
  optional row are tested. No equality axiom is added. `wrong-id` also
  denies a stale reservation ID when owner and token match.
- `act-on-held` connects `act` to the guarded decision used by
  `lease-lifetime`. Its two Boolean inputs range over all key and task
  comparison results. The test with a replacement booking exercises this
  through `complete`.
- `accepted-event` and `no-rejected-event` prove the decision projections.
  The claim laws pin the start event. The retry, claim, release and failure
  journal lemmas pin events for retries and completions. A temporary
  change from Reserved to NotReady on takeover failed compilation.
- Public status and history projections are **tested**. The
  [view tests](../comparison/test_views.py) include a live token in a
  task, error, branch and filename and check that it stays private.
  The [query builders](../src/storage/views.cinch) use explicit JSON
  fields. A formal proof of these projections remains open.
- The [Stage 3B tests](booking.md) cover Git, the stored
  session slot, transaction rollback and stale completions.
  The [Stage 3C tests](recovery.md) cover process death. The [Stage 2C models](concurrency.md) check
  concurrent interleavings over finite inputs.
