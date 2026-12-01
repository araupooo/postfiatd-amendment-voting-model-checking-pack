# Property-verification report: postfiatd amendment voting state machine

Pinned source: postfiatd commit
`0085a1ff885d6a446369cf73a4430f75af22be55`
(local checkout verified with `git rev-parse HEAD` at build time; see
the README for the re-verification command).

Model: `model/amendment_model.py` -- an executable model of the amendment
lifecycle (proposal, vote collection, quorum, activation, veto, rollback)
in Python 3 standard library only, with every transition mapped to a
grep-verified file:line citation (`CITATIONS.md`).

Explorer: `model/explorer.py` -- exhaustive stdlib-only state-space
explorer. All results below come from its unedited log
(`outputs/exploration.log`) and its machine-readable summary
(`outputs/explorer_summary.json`).

## Summary

All eight properties (P1-P8) **hold** within the explored bounds: the
single-amendment BFS explored 6,176 states and 81,600 transitions across
96 configuration executions (84 distinct parameter tuples) with 0
violations, and the ledger-layer BFS explored 118 layered states (44
distinct ledger states) and 592 transitions with 0 violations. The
quorum count sweep checked 32 (N, fix) boundaries with 0 formula
failures. The explorer exits non-zero on any property, formula, or
scenario failure (fail closed), and `scripts/mutation_tests.py` proves
it: four deliberately broken implementations (hold ignored, validation
exclusion broken, enable keeping the majority, threshold off by one)
each fail the pipeline with exit 1.

The explorer's one substantive finding is **F1**: the pinned tree's own
unit-test expectations for the amendment majority boundary encode a
threshold rule that exists nowhere in the tree's code. The finding is
about the test suite in the pinned tree, not about the implementation's
runtime behaviour: the model implements the source formula (post-fix
boundary 11/16), and the tests expect 13/16. The C++ test suite was not
built or run in this pack, so F1 is stated as a traced result, with the
exact executable evidence that supports it.

## Findings

### F1 -- HIGH -- Unit-test expectations encode a threshold rule that matches neither the pre-fix nor the post-fix rule in the tree

**What.** In the pinned tree, `testDetectMajority`,
`testLostMajority`, and `testValidatorFlapping` all carry expectations
that are consistent with a **strict-greater-than-80%** majority rule
(threshold `floor(N * 80 / 100)`, pass iff `votes > threshold`), and
inconsistent with both rules actually present in the code:

- Pre-fix rule (`AmendmentTable.cpp:327-333, 372-374`): threshold
  `floor(N * 204 / 256)`, pass iff `votes >= threshold`.
- Post-fix rule (`AmendmentTable.cpp:334-340, 376`): threshold
  `floor(N * 67 / 100)`, pass iff `votes > threshold`.

**Evidence (executed, not asserted).** The explorer re-implements the
test harness (`doRound` vote encoding, the `doVoting` branches, and the
tests' own `BEAST_EXPECT` conditions) in Python and runs it:

- `testDetectMajority`, fix-enabled pass: 5 failed rounds (8 failed
  Boolean expectations) -- majority first at 11/16 actual support,
  enable at week 13; the test expects majority at 13/16 and enable at
  week 15. Pre-fix pass: 0 failed rounds (first majority at loop k=13,
  actual support 12/16).
- `testLostMajority`, fix-enabled pass: 2 failed rounds (2 failed
  Boolean expectations) -- majority still held at 12/16 and 11/16; the
  test expects it lost at 12/16. Pre-fix pass: 0 failed rounds.
- `testValidatorFlapping`, fix-enabled pass, 25h flapping: 51 mismatches
  (the majority is never lost -- 8/10 still passes, threshold 6, 8 > 6 --
  so the amendment enables at hour 169; the test expects it never to
  enable). 23h flapping: 0 mismatches. The fix-off 25h pass also shows
  51 mismatches, but it is an extra diagnostic only: the source test
  skips the fix-off pass, so it is not a C++ test execution.
- Hypothesis check: re-running the same replicas with a hypothetical
  strict-80% rule gives **0 mismatches everywhere** -- flapping 23h/25h,
  `testDetectMajority`, `testLostMajority`. That shows the expectations
  are consistent with the tests' documented strict-80% intent; the
  finite replicas do not uniquely identify the rule for general N (a
  strict-81% rule also gives 0 mismatches on the same replicas).

**Why it matters.** The 13/16 figure in the test comments ("13/16 =
0.8125 => > 80%") is the value a reader of the test suite would take
away as the majority boundary. The implementation's actual post-fix
boundary is 11/16. Any operator, auditor, or downstream model that takes
the test's 13/16 as the rule would over-estimate the support an amendment
needs by 2 of 16 validators, and would wrongly predict that 25h validator
flapping breaks a majority. The implementation is the authority here: the
model follows the source formula, and the test expectations are stale
with respect to it.

**What was NOT established.** Whether the C++ test suite actually fails
in this tree: building and running the suite requires a full `rippled`
build, which was not done in this pack. The finding is therefore stated
as: *the fix-enabled pass of these three tests, as written in the pinned
tree, is inconsistent with the post-fix formula in the same tree*, with
the executable harness replica as evidence. If the suite is built and run
and the fix-enabled pass of these tests passes, that would contradict
this trace and must be reported -- the trace is falsifiable in exactly
that way.

**Severity rationale.** HIGH because it is a concrete, executable
inconsistency between the tree's tests and its implementation on the
exact quantity this pack exists to pin down (the majority boundary), and
because the wrong boundary (13/16) is the one written down in the test
comments. It is not CRITICAL because it affects the test suite's
expectations, not the runtime behaviour of the amendment machine itself
-- all runtime properties P1-P8 hold.

### O1 -- INFO -- A veto after a majority is recorded does not clear the majority (confirmed behaviour)

**What.** If the local operator vetoes an amendment after a ledger
majority for it has been recorded, the local node stops proposing
anything for it (no enable, since enable requires local `up`), but the
ledger majority stands until validators drop below threshold. The veto
only withholds this node's proposal; it cannot unilaterally cancel a
recorded majority. Conversely, un-vetoing after the hold has expired does
not retroactively enable: enable requires the majority to still be
recorded AND the local vote up IN THE SAME flag round.

**Evidence.** Source: the lost-majority branch has no local-vote check
(`AmendmentTable.cpp:910-917`); the got-majority and enable branches
require `vote == up` (`:900-908`, `:918-924`). Model: BFS
INV-VETO-BLOCKS plus the branch logic exercised in every configuration.

**Why it is an observation, not a violation.** This is the
implementation's stated semantics. It matters for operators: veto is a
local refusal to propose, not a network-wide cancellation. A node that
vetoes late must wait for the validator tally to drop (or for another
node's lost-majority proposal) before the majority clears.

### O2 -- INFO -- The single-validator exception is deliberate, not a boundary error

**What.** With exactly one trusted validation, `passes()` uses `>=`
instead of strict `>`, so 1/1 passes (threshold `max(1, 0) = 1`). A naive
"always strict >" model would flag this as a violation; it is an explicit
exception in the source ("One validator is an exception, otherwise it is
not possible to gain majority", `AmendmentTable.cpp:368-371`).

**Evidence.** Count sweep: N=1, both fix states, min passing k = 1
(`outputs/quorum_table.txt`). The model implements the exception as an
explicit case.

### O3 -- INFO -- Obsolete amendments can gain and lose majority forever without ever enabling

**What.** An obsolete amendment's vote can never change, and the
got-majority/enable branches require `vote == up`, which an obsolete
amendment never has -- so this node never proposes either for it. But
other validators can still vote for it, so the ledger can record a
majority for it, and the lost-majority branch (no vote check) can clear
it. Net effect: an obsolete amendment can oscillate between ABSENT and
MAJORITY on the ledger forever without ever enabling. "Majority implies
eventual enable" is false for this case.

**Evidence.** Source: `AmendmentTable.cpp:655-657` (the DB re-read guard:
an obsolete amendment's vote can never be changed) and `:741-755`
(veto/unVeto succeed only from up/down respectively, so an obsolete
vote has no transition out); `:900-924` (branch conditions). Model: BFS
INV-OBSOLETE-NEVER in every configuration with initial vote obsolete.

### O4 -- INFO -- Vote records expire lazily, at round boundaries

**What.** The 24h `TrustedVotes` expiry is evaluated inside `recordVotes`
on each voting round, against the round's close time -- not on a timer.
A model with continuous-time expiry would differ from the implementation
at round boundaries. The flapping simulation reproduces the boundary
exactly: a validator absent for 23h keeps its cached vote (timeout =
lastSeen + 24h, closeTime not yet past it); at 25h of absence the record
is cleared in that round's `recordVotes`.

**Evidence.** Source: `AmendmentTable.cpp:172-174, 221-256`. Model:
`flapping_sim` (hourly rounds, 191 hours); the expiry-hour mismatches
in the 25h case land exactly on the hours the test predicts (26, 52, 78,
104, 130, 156) -- the test's timing is right, its tally is what differs
(see F1).

## What was checked, and how much

| Section | Scope | Size | Result |
| --- | --- | --- | --- |
| 1. Count sweep | N = 1..16, fix on/off, k = 0..N | 32 boundaries | 0 formula failures |
| 2. Single-amendment BFS | 96 configuration executions (84 distinct tuples: N 1..4, fix on/off, quorum 1/N, supported yes/no, initial vote up/down/obsolete); horizon 8 weekly rounds, hold 2 rounds | 6,176 states, 81,600 transitions | 0 violations |
| 3. Ledger-layer BFS | 2 amendments, all pseudo-tx sequences to depth 5, visited key (state, depth) | 118 layered states (44 distinct), 592 transitions | 0 violations |
| 4. Flapping simulation | 11 validators, hourly rounds, 191 hours, 23h/25h flap, fix on/off | 4 runs | 23h: 0 mismatches; fix-enabled 25h: 51 mismatches (F1); fix-off 25h: 51 mismatches, extra diagnostic only (source skips fix-off) |
| 5. Harness trace | testDetectMajority + testLostMajority, fix on/off | 4 runs | pre-fix: 0 failed rounds; fix-enabled: 5 failed rounds (8 Boolean expectations) + 2 failed rounds (2 Boolean expectations) (F1) |
| 6. UNL scenario | Negative-UNL exclusion mid-hold (round 2, before activation) with reduced-set tally assertion; UNL shrink at the expiry round + enable; lost-in-expiry-round + hold restart | 2 scenarios | 0 violations |
| 7. Hypothesis check | Same replicas under a hypothetical strict-80% rule | 4 runs | 0 mismatches (consistent with the tests' documented 80% intent; does not uniquely identify the rule) |
| 8. Unsupported-amendment assertions | Warning/block signals and `firstUnsupportedExpected_` recomputation | 5 assertions | 0 failures |

## Honest limitations

1. **The C++ test suite was not built or run.** Building the postfiatd
   suite requires a full `rippled` build (hours, tens of GB). F1 is a
   traced result from a faithful Python re-implementation of the harness
   logic, not a run of the compiled suite. The trace is falsifiable: if
   the suite is built and the fix-enabled pass of these three tests
   passes, F1's trace is wrong and must be withdrawn.
2. **Bounded exploration, not unbounded proof.** The BFS is exhaustive
   within its bounds (N <= 4 for the full machine, horizon 8 rounds, hold
   2 rounds) and the count sweep is exhaustive for N <= 16. Larger
   validator sets are covered only through the count abstraction (the
   tally depends on counts, not identities) and through the N=16 harness
   replicas. A violation requiring N >= 5 interacting validators with
   distinct identities (beyond the count abstraction) would not be found
   by this explorer.
3. **Single-proposer model.** The explorer models one node's proposals
   (the flag-ledger proposer). What other nodes propose is out of scope
   except where the ledger layer is exercised directly. In particular,
   the enable branch requires the *proposing* node's local vote to be up;
   the model states this explicitly and does not claim anything about a
   multi-proposer race.
4. **Validation staleness (minutes scale) is not modelled.** The explorer
   feeds only validations for the round's own ledger sequence, matching
   `getTrustedForLedger`'s `v.seq() == seq` filter. A validation that
   arrives too late for its round is excluded by construction; the
   minutes-scale staleness parameters (`Validations.h:40-120`) are
   documented, not exercised.
5. **The 24h expiry is modelled; the wall-clock close cadence is not.**
   Rounds are flag ledgers with a parameterised spacing (1 week in the
   BFS, 1 hour in the flapping simulation). Real close cadence is
   emergent from consensus rounds; no close-interval constant exists in
   this tree, so no claim is made about wall-clock activation times.
6. **Hold value is a parameter.** The hold is a per-node config
   (`[amendment_majority_time]`, floor 15 minutes, default 2 weeks) and
   is not observable over RPC. The pack fixes the default 2-week hold for
   the BFS and 1 week for the flapping replica (matching the unit tests),
   and says so; all activation-time statements are conditional on it.
7. **Genesis is out of scope for the explorer.** On a fresh chain,
   `getDesired()` enables every supported, un-vetoed amendment at genesis
   (`Application.cpp:1769-1772`). The explorer starts from a ledger where
   the subject amendment is unenabled, so the voting lifecycle is
   exercised. A fresh-chain model would have the subject already enabled
   (for DefaultYes amendments) and nothing to vote on.
8. **`firstUnsupportedExpected_` / warning path.** The model tracks it
   (`do_validated_ledger`) and the explorer asserts it directly (section
   8): the unsupported-majority warning, the unsupported-enable block
   signal, and the `firstUnsupportedExpected_` recomputation on each
   `doValidatedLedger` invocation are all executed assertions, not
   model-code readings.
9. **Live network state is not verified.** Nothing in this pack states
   the live majority/enabled state of any amendment on any network, the
   real validator set, or any node's actual `[amendment_majority_time]`.
   Those require a live ledger read and are out of scope for a
   source-and-model pack.
