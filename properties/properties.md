# Properties checked

Each property states precisely what was checked, how, and what the
evidence is. "Result" is one of:

- **HOLDS** -- no violation found within the stated bounds.
- **FAILS** -- a violation was found; a complete counterexample trace is
  preserved (see the evidence file).
- **HYPOTHESIS** -- a statement about the pinned tree's unit-test
  expectations, resolved by executing the harness replica (see F1).

Bounds (applies to every HOLDS result): the single-amendment BFS explores
weekly flag-ledger rounds, horizon 8 rounds, hold 2 rounds, N in {1,2,3,4}
trusted validators, fix on/off, quorum in {1, N}, supported yes/no,
initial local vote up/down/obsolete, every present-count, every up-vote
count, and every local veto/unVeto action per round -- 96 configuration
executions (84 distinct parameter tuples; quorum=1 repeats at N=1, so
state/transition totals are sums over executions). The ledger BFS
explores all pseudo-transaction sequences of length up to 5 over two
amendments, with the visited key (ledger state, depth), so every timed
sequence to depth 5 is covered. The count sweep covers N = 1..16
exhaustively and every vote count k = 0..N. The flapping simulation
replicates the unit-test harness hour by hour for 191 hours. Anything
outside these bounds is stated in the claim index as MODEL-CHECKED or
UNTESTABLE, never as PROVEN.

## P1 -- Quorum enforcement

**Statement.** A `tfGotMajority` pseudo-transaction is emitted only if,
over trusted, full, non-stale validations for the voting ledger, the
amendment's vote count satisfies `passes()`: post-fix (2+ trusted
validations) `votes > floor(N * 67 / 100)`; pre-fix or single validator
`votes >= threshold`; and only if the number of trusted validations for
that ledger is at least `quorum()`. Zero votes never pass.

**Check.** (a) Count sweep: for every N in 1..16, both fix states, every
k in 0..N, compute threshold and `passes()` and compare the minimum
passing k against the formula prediction; check monotonicity. (b) BFS:
INV-QUORUM (no gotMajority unless `passes()` held that round) and INV-GATE
(no action in a round below quorum) on every explored transition.

**Result: HOLDS.** Count sweep: 32 boundaries, 0 formula failures
(`outputs/quorum_table.txt`). BFS: 6,176 states, 81,600 transitions over
96 configuration executions (84 distinct tuples), 0 violations
(`outputs/exploration.log`, section 2).

**Evidence.** `outputs/quorum_table.txt`,
`outputs/exploration.log` (sections 1-2),
`outputs/explorer_summary.json` (`count_sweep`, `bfs_single`).

**Boundary values (post-fix):** N=2 needs 2/2, N=3 needs 3/3, N=4 needs
3/4, N=10 needs 7/10, N=16 needs 11/16. Single validator: 1/1 passes
(the deliberate exception, AmendmentTable.cpp:368-371).

## P2 -- Veto correctness

**Statement.** (a) In-window veto: if the local vote is down during a
round, this node emits neither `tfGotMajority` nor enable for the
amendment in that round, even if the validator majority favours it.
(b) Too-late veto: vetoing after the amendment is enabled changes
nothing -- the amendment stays enabled and no action is emitted for it.
(c) Veto after a majority is recorded does NOT clear the ledger majority:
the lost-majority branch is driven by the validator tally, not the local
vote, so the majority stands until validators drop below threshold; the
veto only withholds this node's own proposals. (d) The veto does not
block clearing: a vetoing node still proposes `tfLostMajority` when the
network majority disappears (the lost branch has no vote check).

**Check.** BFS INV-VETO-BLOCKS on every transition (effective local vote
during the round); INV-NO-VOTE-AFTER-ENABLE after enable; the lost branch
is exercised in the BFS whenever the tally fails with a recorded majority
(INV-HOLD-LOST-BEATS-ENABLE covers the expiry round; non-expiry rounds
are covered by the same branch logic and the UNL scenario).

**Result: HOLDS** (parts a, b, d); part (c) is confirmed behaviour, see
finding O1 in the verification report -- it is the implementation's
documented semantics, not a violation.

**Evidence.** `outputs/exploration.log` (sections 2 and 6),
`outputs/explorer_summary.json` (`bfs_single`, `unl_change`).

## P3 -- Double-activation impossibility

**Statement.** An amendment is enabled at most once: the enable action
is emitted at most once, the enabled state is terminal, and a second
enable pseudo-transaction is rejected with `tefALREADY`.

**Check.** BFS INV-DOUBLE-ACTIVATION and INV-NO-VOTE-AFTER-ENABLE on every
transition; ledger BFS: enable-twice sequences (32 transitions) and
actions on already-enabled amendments (64 transitions).

**Result: HOLDS.** BFS: 0 violations. Ledger BFS: 0 violations; all 32
second-enable attempts returned `tefALREADY`; all 64 actions on enabled
amendments returned `tefALREADY`.

**Evidence.** `outputs/exploration.log` (sections 2-3),
`outputs/explorer_summary.json` (`bfs_single`, `ledger_bfs.checks`).

## P4 -- Rollback safety

**Statement.** (a) The enabled set only grows: no code path removes an
entry from `sfAmendments`. (b) A duplicate `tfGotMajority` is rejected
(`tefALREADY`) and does not duplicate the entry or reset its CloseTime --
the CloseTime stays pinned to the FIRST majority round. (c) A
`tfLostMajority` for an amendment with no recorded majority is rejected.
(d) Losing a majority removes exactly that amendment's entry and leaves
all other majorities untouched; when the last majority is lost, the
`sfMajorities` field is removed entirely. (e) Both flags set on one
pseudo-transaction is rejected (`temINVALID_FLAG`, or `tefALREADY` when
the amendment is already enabled, since the enabled check comes first).
(f) Enabling an amendment removes its recorded majority entry: the
majority array is rebuilt omitting the matching amendment, and if it was
the last entry the `sfMajorities` field is removed entirely.

**Check.** Ledger BFS over all pseudo-transaction sequences up to depth 5
for two amendments, checking every transition against (a)-(f), including
INV-ENABLE-CLEARS-MAJORITY (a successful enable must leave no majority
entry for the amendment behind).

**Result: HOLDS.** 118 layered states (44 distinct ledger states), 592
transitions, 0 violations. Exercised: 78 duplicate-got rejections, 70
lost-without-majority rejections, 148 both-flags rejections, 32
second-enable rejections, 64 actions on enabled amendments rejected.

**Evidence.** `outputs/exploration.log` (section 3),
`outputs/explorer_summary.json` (`ledger_bfs`).

## P5 -- Liveness: sustained supermajority eventually activates

**Statement (checkable form).** In any round where the majority is
recorded, the hold has expired (`majorityTime + hold <= closeTime`), the
validator tally still passes, the local vote is up, AND the quorum gate
is met (`doVoting` runs -- trusted validations number at least
`quorum()`), the action MUST be enable. (The "eventually" follows
because flag-ledger rounds recur: whenever these conditions hold in a
round, that round enables.)

**Check.** BFS INV-LIVENESS on every transition, in all 96
configuration executions (84 distinct tuples).

**Result: HOLDS.** 0 violations over 81,600 transitions.

**Evidence.** `outputs/exploration.log` (section 2),
`outputs/explorer_summary.json` (`bfs_single`).

**Scope note.** The property is conditioned on the tally still passing in
the enabling round, the local vote being up, and the quorum gate being
met. If the tally fails in the expiry round, the majority is lost
instead (P8) or held without enabling (veto case, P2). An obsolete
amendment never enables by design (P6b). This is a per-round response
property: eventual activation additionally needs future quorum-eligible
rounds with the tally still passing and the local vote still up, a
scheduling assumption the finite BFS does not prove.

## P6 -- Liveness: a vetoed amendment never activates

**Statement.** (a) If the local vote is down in a round, no enable action
is emitted that round. (b) On any path where the local vote is down in
every round, the enabled state is unreachable. (c) An obsolete amendment
never receives a gotMajority or enable proposal from this node, and can
therefore never enable through this node.

**Check.** (a) BFS INV-VETO-BLOCKS. (b) Restricted BFS with unVeto
forbidden, N in 1..4, fix on/off, horizon 8 rounds. (c) BFS
INV-OBSOLETE-NEVER in every configuration with initial vote obsolete.

**Result: HOLDS.** 0 violations in all three checks.

**Evidence.** `outputs/exploration.log` (section 2),
`outputs/explorer_summary.json` (`bfs_single`).

## P7 -- No vote counted after an amendment closes (is enabled)

**Statement.** Once an amendment is in a ledger's `sfAmendments`, (a) no
subsequent `doVoting` round produces any action for it, (b) no
`ttAMENDMENT` pseudo-transaction for it can apply (rejected with
`tefALREADY`), and (c) no validation vote for it can change any ledger
state -- in fact the amendment never appears in this node's validation
`sfAmendments` at all, since `doValidation` excludes enabled amendments.

**Check.** BFS INV-NO-VOTE-AFTER-ENABLE on every post-enable transition;
ledger BFS actions-on-enabled (64 transitions, all `tefALREADY`); the
validation-exclusion is checked in the BFS on every transition:
`do_validation` is called with the post-round enabled set and asserted
never to emit an enabled amendment (INV-VALIDATION-EXCLUDES-ENABLED),
and asserted to emit an up-voted, supported, unenabled amendment, so
the check is not vacuous.

**Result: HOLDS.**

**Evidence.** `outputs/exploration.log` (sections 2-3),
`outputs/explorer_summary.json` (`bfs_single`, `ledger_bfs`).

## P8 -- Majority hold is measured from the first majority, and activation requires the majority to survive the enabling round

**Statement.** (a) If an amendment gains majority at CloseTime t0, the
earliest enabling flag ledger is the first flag ledger with parent close
time >= t0 + hold, provided the quorum gate is met and the validator
tally still passes in that round -- and no enable may happen in any
earlier round, even if the tally passes. (b) The amendment must still
pass the validator-majority check in that round; if it does not, the
majority is LOST (not enabled) and the hold restarts from scratch on the
next majority gain. (c) The recorded CloseTime is never refreshed while
the majority is held.

**Check.** (a) BFS INV-LIVENESS (enable exactly when the hold has expired
and the tally passes) plus the negative check INV-NO-EARLY-ENABLE (no
enable before t0 + hold). (b) BFS INV-HOLD-LOST-BEATS-ENABLE plus the UNL
scenario B (2/3 up in the expiry round loses the majority; re-gain at
week 4 carries the new CloseTime). (c) BFS INV-ROLLBACK (CloseTime
unchanged across rounds while held) and ledger BFS CloseTime-pinning
checks.

**Result: HOLDS.** 0 violations in the BFS, including the negative
no-early-enable check (a hold-ignoring implementation is caught by the
mutation tests in `scripts/mutation_tests.py`); UNL scenario B behaves
exactly as specified (see `outputs/exploration.log`, section 6).

**Evidence.** `outputs/exploration.log` (sections 2 and 6),
`outputs/explorer_summary.json` (`bfs_single`, `ledger_bfs`,
`unl_change`).

## Regression checks (unit-test harness replicas)

These are not properties of the implementation; they execute the pinned
tree's own unit-test harness logic in Python and compare its expectations
against the model (which implements the source formula). They resolve the
open question of the 13/16 vs 11/16 boundary.

### R1 -- testDetectMajority (16 validators, 2-week hold)

- Pre-fix pass: 0 failed rounds (first majority at loop k=13, actual
  support 12/16; enable at week 15 -- exactly as the test expects).
- Fix-enabled pass: **5 failed rounds (8 failed Boolean expectations)**
  (k=11, 12: majority gained early; k=13, 14, 15: enabled early). Under
  the source's post-fix formula the boundary is 11/16 (threshold 10,
  strict `>`), not 13/16.
- Evidence: `outputs/exploration.log` (section 5),
  `outputs/explorer_summary.json` (`harness_trace`).

### R2 -- testLostMajority (16 validators, 8-week hold)

- Pre-fix pass: 0 failed rounds.
- Fix-enabled pass: **2 failed rounds (2 failed Boolean expectations)**
  (i=4, 5: votes 12/16 and 11/16 still hold the majority under the
  post-fix rule; the test expects it lost at 12/16).
- Evidence: same as R1.

### R3 -- testValidatorFlapping (11 validators, 23h vs 25h flap)

- 23h flapping: 0 mismatches in both fix states (amendment enables).
- 25h flapping, fix-enabled pass: **51 mismatches**. The majority is
  never lost (8/10 still passes: threshold 6, 8 > 6), so the amendment
  enables at hour 169; the test expects it never to enable and the
  majority to be absent at the cache-expiry hours (26, 52, 78, 104, 130,
  156) and after week 1. The fix-off 25h pass also shows 51 mismatches,
  but it is an extra diagnostic only: the source test skips the fix-off
  pass (`AmendmentTable_test.cpp:1146-1148`), so it is not a C++ test
  execution.
- Evidence: `outputs/exploration.log` (section 4),
  `outputs/explorer_summary.json` (`flapping_sim`).

### R4 -- Hypothesis: which rule do the test expectations encode?

Re-running the fix-enabled replicas with a hypothetical strict->80%
rule (threshold `floor(N * 80 / 100)`, strict `>`) gives **0 mismatches
everywhere** (flapping 23h/25h, testDetectMajority, testLostMajority).
The test expectations in the pinned tree are therefore consistent with
a strict-80% rule, matching the tests' documented 80% intent
("13/16 = 0.8125 => > 80%") -- but the finite replicas do not uniquely
identify the rule for general N: a strict-81% rule also gives 0
mismatches on the same replicas. See finding F1 in the verification
report.

- Evidence: `outputs/exploration.log` (section 7),
  `outputs/explorer_summary.json` (`hypothesis_strict_80`).

### R5 -- UNL change mid-hold (targeted scenario)

- Scenario A: a one-round negative-UNL exclusion mid-hold (round 2,
  before activation) reads exactly the reduced-set tally (4 trusted, 3
  up -- the excluded validator's cached vote expired with its 24h
  record); the recorded majority CloseTime is unchanged; at the expiry
  round (round 3) the UNL shrinks 5 -> 3 with 3/3 voting up and the
  amendment enables, its majority entry removed on enable.
- Scenario B: 2/3 up in the expiry round loses the majority (2 > 2 is
  false); re-gain carries the new CloseTime (week 4); the hold restarts.
- Evidence: `outputs/exploration.log` (section 6),
  `outputs/explorer_summary.json` (`unl_change`).

### R6 -- Unsupported-amendment signals and firstUnsupportedExpected_ (explorer section 8)

Five direct executable assertions, all PASS: a got majority for an
unsupported amendment succeeds and raises the warning signal; enabling
an unsupported amendment succeeds, raises the block signal, and removes
its recorded majority entry; `firstUnsupportedExpected_` is recomputed
on each `doValidatedLedger` invocation as the earliest majority
CloseTime among unenabled, unsupported amendments plus the hold; an
enabled amendment does not contribute to it; a supported amendment does
not contribute to it.

- Evidence: `outputs/exploration.log` (section 8),
  `outputs/explorer_summary.json` (`unsupported_checks`).
