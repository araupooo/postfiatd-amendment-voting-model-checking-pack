"""Exhaustive stdlib-only state-space explorer for the amendment model.

Checks, over the model in amendment_model.py (which mirrors the pinned
postfiatd source line by line -- see CITATIONS.md):

  1. count_sweep  -- quorum/threshold boundary table for N = 1..16, both
     fix states, every vote count k = 0..N. Verifies the pass/fail boundary
     against the source formula and records the exact minimum passing k.
  2. bfs_single   -- exhaustive BFS over the single-amendment machine
     (weekly flag-ledger rounds, horizon 8 rounds, hold 2 rounds):
     N in {1,2,3,4}, fix on/off, quorum in {1, N}, supported yes/no,
     initial local vote up/down/obsolete. Nondeterministic choices per
     round: how many validators validate (present count), how many of
     them vote up, and the local veto/unVeto action. Validators are
     symmetric (passes() depends only on counts; records are symmetric
     under permutation), so the count abstraction is exact for this
     machine -- see the symmetry note in bfs_single. Identity-sensitive
     behaviour (one validator flapping) is covered separately in
     flapping_sim, where validator identity is explicit.
  3. ledger_bfs   -- exhaustive BFS over Change::applyAmendment for two
     amendments, all pseudo-transaction sequences up to depth 5. The
     visited key is (ledger state, depth), so the same ledger state
     reached at different depths -- with different CloseTimes for future
     majorities -- is expanded separately; every timed sequence to depth
     5 is covered.
  4. flapping_sim -- faithful re-implementation of the unit-test harness
     testValidatorFlapping (hourly rounds, 11 validators, 23h/25h flap).
  5. harness_trace -- faithful re-implementation of testDetectMajority and
     testLostMajority, both fix states, checking the test's own
     expectations against the model (which implements the source formula).
     Failures are counted two ways: failed rounds (one per loop iteration
     whose expected/got tuple differs) and failed Boolean expectations
     (one per individual expected/got Boolean that differs).
  6. unl_change   -- targeted scenario: negative-UNL exclusion mid-hold
     (round 2, before activation) with an explicit reduced-set tally
     assertion, then a UNL shrink at the hold-expiry round (round 3)
     followed by enable; plus a lost-in-expiry-round scenario (B).
     An excluded validator's cached vote still counts until its 24h
     record expires, so the scenario states the cache condition
     explicitly: with weekly rounds the record has expired by the next
     round and the tally is exactly the reduced set.
  7. hypothesis_strict_80 -- see section 7 below.
  8. unsupported_checks -- direct executable assertions for the
     unsupported-majority warning signal, the unsupported-enable block
     signal, and the firstUnsupportedExpected_ recomputation on each
     doValidatedLedger invocation.

Invariants checked in bfs_single (per transition, with the state before
and after the round):
  INV-QUORUM:    no gotMajority action unless passes() held that round.
  INV-GATE:      no action at all in a round whose validation count is
                 below quorum (doVoting is not called -- RCLConsensus).
  INV-NO-VOTE-AFTER-ENABLE: once enabled, no action for the amendment in
                 any later round, and doValidation never emits it.
  INV-DOUBLE-ACTIVATION: an enable action is emitted at most once; the
                 enabled state is terminal (never leaves the enabled set).
  INV-ROLLBACK:  the recorded majority CloseTime is set exactly once (on
                 gotMajority) and never reset while the majority is held.
  INV-VETO-BLOCKS: in a round where the local vote is down, this node
                 emits neither gotMajority nor enable for the amendment.
  INV-LIVENESS:  in a round where the majority is recorded, the hold has
                 expired (t >= t0 + hold), the validator tally passes, the
                 local vote is up, AND the quorum gate is met (doVoting
                 runs), the action MUST be enable. Per-round response only:
                 eventual activation additionally needs future
                 quorum-eligible rounds with the tally still passing and
                 the local vote still up, which the finite BFS does not
                 prove.
  INV-NO-EARLY-ENABLE: no enable action in any round before t0 + hold,
                 even if the tally passes (the negative half of P8a).
  INV-VALIDATION-EXCLUDES-ENABLED: doValidation, called with the
                 post-round enabled set, never emits an enabled amendment;
                 and an up-voted, supported, unenabled amendment IS
                 emitted (so the check is not vacuous).
  INV-HOLD-LOST-BEATS-ENABLE: in a round where the hold has expired but
                 the tally fails, the action MUST be lostMajority.
  INV-VETOED-NEVER: no enable action on any path where the local vote is
                 down in every round (checked by a restricted BFS).
  INV-OBSOLETE-NEVER: no gotMajority/enable action on any path where the
                 local vote is obsolete.
  INV-LOCAL-LEDGER-AGREE: after each round, the local enabled flag agrees
                 with the ledger enabled set (both set from the same
                 validated-ledger event, by different code paths).

Any violation writes a complete counterexample trace (initial state, every
round's choices and actions, the violated invariant) under outputs/traces/
and is reported in the log. A run with zero violations reports the exact
state/transition counts explored.

Determinism: all iteration over sets is sorted; no wall-clock time, no
randomness, no absolute paths appear in output. Set PYTHONHASHSEED=0 in
the runner scripts as well, so byte-identical reproduction does not
depend on interpreter hash randomisation.
"""

from __future__ import annotations

import itertools
import json
import sys
from collections import deque

sys.path.insert(0, __file__.rsplit("/", 1)[0])

from amendment_model import (  # noqa: E402
    AMENDMENT_PF_ACCOUNT_EXCLUSION,
    AMENDMENT_PF_VALIDATOR_VOTE_TRACKING,
    TF_GOT_MAJORITY,
    TF_LOST_MAJORITY,
    TES_SUCCESS,
    TEF_ALREADY,
    TEM_INVALID_FLAG,
    VOTE_DOWN,
    VOTE_OBSOLETE,
    VOTE_UP,
    WEEK_SECONDS,
    AmendmentTable,
    LedgerAmendments,
    apply_amendment,
    compute_threshold,
    passes,
    run_round,
)

SUBJECT = AMENDMENT_PF_ACCOUNT_EXCLUSION
SUBJECT2 = AMENDMENT_PF_VALIDATOR_VOTE_TRACKING

# ---------------------------------------------------------------------------
# 1. Quorum / threshold count sweep
# ---------------------------------------------------------------------------

def count_sweep() -> dict:
    """For N = 1..16, fix on/off, every k = 0..N: threshold and passes().

    Returns the boundary table and a list of formula-conformance failures
    (empty when the implementation matches the stated formula exactly).
    """
    rows = []
    failures = []
    for fix in (False, True):
        for n in range(1, 17):
            thr = compute_threshold(n, fix)
            passing = [k for k in range(0, n + 1) if passes(k, n, fix)]
            min_pass = min(passing) if passing else None
            # Formula prediction of the minimum passing k (k = 0 can never
            # pass: passes() is False when the amendment has no votes).
            if fix and n >= 2:
                predicted = thr + 1  # strict >
            else:
                predicted = thr  # >= ; and k = 0 excluded by the no-votes rule
            if predicted == 0:
                predicted = 1
            rows.append(
                {
                    "fix_enabled": fix,
                    "n_trusted": n,
                    "threshold": thr,
                    "min_passing_k": min_pass,
                    "predicted_min_passing_k": predicted,
                }
            )
            if min_pass != predicted:
                failures.append(
                    f"fix={fix} N={n}: min passing k {min_pass} != "
                    f"formula prediction {predicted} (threshold {thr})"
                )
            # Monotonicity: if k passes, every k' > k must pass too.
            for k in range(0, n):
                if passes(k, n, fix) and not passes(k + 1, n, fix):
                    failures.append(
                        f"fix={fix} N={n}: non-monotone at k={k}"
                    )
    return {"rows": rows, "failures": failures}


def write_quorum_table(result: dict, path: str) -> None:
    lines = []
    lines.append("Quorum / threshold boundary table")
    lines.append("Source formula: AmendmentTable.cpp:326-341, 360-376;")
    lines.append("ratios SystemParameters.h:83,85 (pre-fix 204/256, post-fix 67/100).")
    lines.append("passes() is False when the amendment has zero votes, even if")
    lines.append("the threshold is 1 (AmendmentTable.cpp:365-367).")
    lines.append("")
    lines.append("fix_enabled  N_trusted  threshold  min_passing_k  rule")
    for row in result["rows"]:
        if row["fix_enabled"] and row["n_trusted"] >= 2:
            rule = "votes > threshold (strict)"
        else:
            rule = "votes >= threshold"
        lines.append(
            f"{str(row['fix_enabled']):>11}  {row['n_trusted']:>9}  "
            f"{row['threshold']:>9}  {str(row['min_passing_k']):>13}  {rule}"
        )
    lines.append("")
    lines.append("Boundary cases of interest (post-fix, N >= 2):")
    for n, want in ((2, 2), (3, 3), (4, 3), (10, 7), (16, 11), (100, 68)):
        if n <= 16:
            row = next(
                r for r in result["rows"]
                if r["fix_enabled"] and r["n_trusted"] == n
            )
            lines.append(
                f"  N={n}: threshold {row['threshold']}, need "
                f"{row['min_passing_k']}/{n} (expected {want}/{n})"
            )
    lines.append("  N=100 (computed, not swept): threshold 67, need 68/100.")
    lines.append("")
    if result["failures"]:
        lines.append("FORMULA FAILURES:")
        lines.extend(f"  {f}" for f in result["failures"])
    else:
        lines.append("Formula conformance: all 32 (N, fix) boundaries match the")
        lines.append("source formula exactly; monotonicity holds everywhere.")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")


# ---------------------------------------------------------------------------
# 2. Exhaustive BFS over the single-amendment machine
# ---------------------------------------------------------------------------

# State: (round, local_vote, ledger, local_enabled)
#   ledger: ("absent",) | ("majority", t0_round) | ("enabled",)
# The trusted-vote records need no separate state: with weekly rounds,
# any record older than the current round has expired (24h expiry), so the
# live tally in a round is exactly the present validators' fresh votes.
# This is a property of the model parameters (step 1 week > 24h expiry),
# not an extra assumption; flapping_sim covers the sub-24h regime with
# explicit per-validator records.
STEP_ROUNDS = 1      # one round = one week
HOLD_ROUNDS = 2      # majority hold = 2 weeks (default)
HORIZON = 8          # rounds explored per configuration


def _bfs_config(n_validators, fix_enabled, quorum, supported, initial_vote):
    """Run one BFS configuration. Returns (n_states, n_transitions, violations).

    A violation is (invariant, trace) where trace is a list of human-readable
    steps from the initial state to the violating transition.
    """
    start = (0, initial_vote, ("absent",), False)
    seen = {start}
    queue = deque([start])
    # parent[(state)] = (prev_state, description of the round choices)
    parent: dict = {}
    violations: list = []
    n_transitions = 0

    def check_transition(prev, choices, actions, new_state, node, ledger):
        """Invariant checks on one round transition. Appends violations.

        The local veto/unVeto action for the round is applied BEFORE
        doVoting (an operator action takes effect when issued, and only
        its position relative to the round matters), so every check that
        reads the local vote uses the EFFECTIVE vote during the round
        (new_vote), not the vote at the start of the round. When the
        quorum gate blocks the round (present < quorum), doVoting is not
        called at all, so the liveness / lost-beats-enable checks -- which
        are about the branch doVoting takes -- do not apply; only INV-GATE
        (no actions) applies.
        """
        rnd, local_vote, ledger_state, _local_enabled = prev
        present, up_k, local_action = choices
        effective_vote = local_vote
        if local_action == "veto":
            effective_vote = VOTE_DOWN
        elif local_action == "unveto":
            effective_vote = VOTE_UP
        # Recompute the tally facts for this round from the choices.
        n_trusted = present  # weekly step: only present validators are live
        has_val_majority = passes(
            up_k if up_k > 0 else None, n_trusted, fix_enabled
        )
        # INV-GATE: no actions when below quorum.
        if present < quorum and actions:
            violations.append(
                ("INV-GATE", prev, choices, actions,
                 f"actions {actions} emitted with {present} validations "
                 f"below quorum {quorum}")
            )
        # INV-QUORUM: gotMajority only when the tally passes.
        if SUBJECT in actions and actions[SUBJECT] == TF_GOT_MAJORITY \
                and not has_val_majority:
            violations.append(
                ("INV-QUORUM", prev, choices, actions,
                 f"gotMajority with {up_k}/{n_trusted} votes "
                 f"(threshold {compute_threshold(n_trusted, fix_enabled)}, "
                 f"fix={fix_enabled})")
            )
        # INV-NO-VOTE-AFTER-ENABLE: no action once enabled.
        if ledger_state == ("enabled",) and SUBJECT in actions:
            violations.append(
                ("INV-NO-VOTE-AFTER-ENABLE", prev, choices, actions,
                 "action emitted for an already-enabled amendment")
            )
        # INV-DOUBLE-ACTIVATION: enable emitted at most once (the skip guard
        # plus terminal state make a second enable impossible; check the
        # guard directly).
        if ledger_state == ("enabled",) and SUBJECT in actions \
                and actions[SUBJECT] == 0:
            violations.append(
                ("INV-DOUBLE-ACTIVATION", prev, choices, actions,
                 "second enable action for an enabled amendment")
            )
        # INV-VETO-BLOCKS / INV-OBSOLETE-NEVER: local vote down/obsolete
        # blocks gotMajority and enable proposals from this node.
        if effective_vote in (VOTE_DOWN, VOTE_OBSOLETE) \
                and SUBJECT in actions \
                and actions[SUBJECT] in (TF_GOT_MAJORITY, 0):
            inv = ("INV-VETO-BLOCKS" if effective_vote == VOTE_DOWN
                   else "INV-OBSOLETE-NEVER")
            violations.append(
                (inv, prev, choices, actions,
                 f"action {actions[SUBJECT]} proposed with local vote "
                 f"{effective_vote}")
            )
        # INV-LIVENESS / INV-HOLD-LOST-BEATS-ENABLE: when the majority is
        # recorded and the hold has expired, the branch taken is decided by
        # the tally alone -- enable if it passes, lostMajority if it fails.
        # These checks only apply when doVoting actually ran (quorum met).
        if ledger_state[0] == "majority" and present >= quorum:
            t0 = ledger_state[1]
            if rnd + 1 >= t0 + HOLD_ROUNDS:
                # Close time of the round just run is (rnd+1) weeks; the
                # enable condition is majorityTime + hold <= closeTime.
                if has_val_majority and effective_vote == VOTE_UP:
                    if actions.get(SUBJECT) != 0:
                        violations.append(
                            ("INV-LIVENESS", prev, choices, actions,
                             f"majority from round {t0}, hold expired at "
                             f"round {t0 + HOLD_ROUNDS}, tally passes "
                             f"({up_k}/{n_trusted}), local vote up, but "
                             f"action was {actions.get(SUBJECT)} not enable")
                        )
                elif not has_val_majority:
                    if actions.get(SUBJECT) != TF_LOST_MAJORITY:
                        violations.append(
                            ("INV-HOLD-LOST-BEATS-ENABLE", prev, choices,
                             actions,
                             f"majority from round {t0}, hold expired at "
                             f"round {t0 + HOLD_ROUNDS}, tally fails "
                             f"({up_k}/{n_trusted}), but action was "
                             f"{actions.get(SUBJECT)} not lostMajority")
                        )
        # INV-NO-EARLY-ENABLE (P8a, negative): no enable before t0+hold,
        # even if the tally passes. Applies whether or not the quorum gate
        # was met -- an enable action can only be emitted when doVoting
        # ran, so a below-quorum round cannot trip it.
        if ledger_state[0] == "majority":
            t0 = ledger_state[1]
            if rnd + 1 < t0 + HOLD_ROUNDS and actions.get(SUBJECT) == 0:
                violations.append(
                    ("INV-NO-EARLY-ENABLE", prev, choices, actions,
                     f"enable emitted in round {rnd + 1} before hold "
                     f"expiry at round {t0 + HOLD_ROUNDS} "
                     f"(majority from round {t0})")
                )
        # INV-ROLLBACK: the recorded majority CloseTime never changes while
        # the majority is held (it is set once, on gotMajority).
        if ledger_state[0] == "majority" and new_state[2][0] == "majority":
            if new_state[2][1] != ledger_state[1]:
                violations.append(
                    ("INV-ROLLBACK", prev, choices, actions,
                     f"majority CloseTime moved {ledger_state[1]} -> "
                     f"{new_state[2][1]} without a lost/got cycle")
                )
        # INV-LOCAL-LEDGER-AGREE: local enabled flag agrees with ledger.
        if new_state[3] != (new_state[2] == ("enabled",)):
            violations.append(
                ("INV-LOCAL-LEDGER-AGREE", prev, choices, actions,
                 f"local enabled={new_state[3]} but ledger state "
                 f"{new_state[2]}")
            )
        # INV-VALIDATION-EXCLUDES-ENABLED (P7c): doValidation is called
        # with the post-round enabled set on every transition and must
        # never emit an enabled amendment; an up-voted, supported,
        # unenabled amendment must be emitted, so the check is not
        # vacuous. `supported` is the enclosing configuration's flag.
        emitted = node.do_validation(set(ledger.enabled))
        if SUBJECT in emitted and SUBJECT in ledger.enabled:
            violations.append(
                ("INV-VALIDATION-EXCLUDES-ENABLED", prev, choices, actions,
                 "doValidation emitted an already-enabled amendment")
            )
        if (SUBJECT not in ledger.enabled and supported
                and effective_vote == VOTE_UP and SUBJECT not in emitted):
            violations.append(
                ("INV-VALIDATION-EXCLUDES-ENABLED", prev, choices, actions,
                 "doValidation did not emit an up-voted, supported, "
                 "unenabled amendment")
            )

    while queue:
        state = queue.popleft()
        rnd, local_vote, ledger_state, local_enabled = state
        if rnd >= HORIZON:
            continue
        for present in range(0, n_validators + 1):
            for up_k in range(0, present + 1):
                for local_action in ("none", "veto", "unveto"):
                    # Local-action guards (veto/unVeto, :736-759).
                    if local_action == "veto" and local_vote != VOTE_UP:
                        continue
                    if local_action == "unveto" and local_vote != VOTE_DOWN:
                        continue
                    new_vote = local_vote
                    if local_action == "veto":
                        new_vote = VOTE_DOWN
                    elif local_action == "unveto":
                        new_vote = VOTE_UP
                    # Build the node state for this round and run it.
                    node = AmendmentTable(
                        [f"v{i}" for i in range(n_validators)],
                        fix_enabled=fix_enabled,
                        majority_time=HOLD_ROUNDS * 7 * 24 * 3600,
                        quorum=quorum,
                    )
                    node.register(
                        SUBJECT, "PF_AccountExclusion", supported, new_vote
                    )
                    # Local enabled flag must be carried into the round.
                    if local_enabled:
                        node.table[SUBJECT].enabled = True
                    ledger = LedgerAmendments()
                    if ledger_state == ("enabled",):
                        ledger.enabled.add(SUBJECT)
                    majority_in = {}
                    if ledger_state[0] == "majority":
                        majority_in[SUBJECT] = (
                            ledger_state[1] * 7 * 24 * 3600
                        )
                        ledger.majorities[SUBJECT] = majority_in[SUBJECT]
                    # Validations: `present` validators validate; `up_k` of
                    # them vote up. (Validators are symmetric, so which ones
                    # is irrelevant; only the counts enter the tally.)
                    validations = [
                        (f"v{i}",
                         frozenset({SUBJECT}) if i < up_k else frozenset())
                        for i in range(present)
                    ]
                    close_time = (rnd + 1) * 7 * 24 * 3600
                    # Quorum gate (RCLConsensus.cpp:364-376): below quorum,
                    # doVoting is not called at all.
                    if present < quorum:
                        actions = {}
                        new_ledger_state = ledger_state
                        new_local_enabled = local_enabled
                    else:
                        actions = node.do_voting(
                            close_time,
                            set(ledger.enabled),
                            dict(ledger.majorities),
                            validations,
                        )
                        # Apply each action through the ledger layer.
                        for amendment, action in sorted(actions.items()):
                            apply_amendment(
                                ledger, amendment, action, close_time,
                                supported,
                            )
                        node.do_validated_ledger(
                            set(ledger.enabled), dict(ledger.majorities)
                        )
                        if SUBJECT in ledger.enabled:
                            new_ledger_state = ("enabled",)
                        elif SUBJECT in ledger.majorities:
                            # Majority CloseTime in rounds (first majority
                            # only: apply_amendment never resets it).
                            new_ledger_state = (
                                "majority",
                                ledger.majorities[SUBJECT] // (7 * 24 * 3600),
                            )
                        else:
                            new_ledger_state = ("absent",)
                        new_local_enabled = node.table[SUBJECT].enabled
                    n_transitions += 1
                    choices = (present, up_k, local_action)
                    new_state = (
                        rnd + 1, new_vote, new_ledger_state,
                        new_local_enabled,
                    )
                    check_transition(
                        state, choices, actions, new_state, node, ledger
                    )
                    if new_state not in seen:
                        seen.add(new_state)
                        parent[new_state] = (state, choices, actions)
                        queue.append(new_state)
    return len(seen), n_transitions, violations, parent, start


def _reconstruct_trace(parent, start, violation_state, choices, actions):
    """Rebuild the path from the initial state to a violating transition."""
    steps = []
    state = violation_state
    while state != start:
        prev, ch, act = parent[state]
        steps.append((prev, ch, act, state))
        state = prev
    steps.reverse()
    lines = ["initial state: round 0, vote/ledger as configured, absent"]
    for prev, ch, act, new_state in steps:
        lines.append(
            f"  round {prev[0]} -> {new_state[0]}: present={ch[0]} "
            f"up_votes={ch[1]} local_action={ch[2]} actions={act} "
            f"new_state={new_state}"
        )
    lines.append(
        f"  VIOLATING round: present={choices[0]} up_votes={choices[1]} "
        f"local_action={choices[2]} actions={actions}"
    )
    return "\n".join(lines) + "\n"


def bfs_single(trace_dir: str) -> dict:
    """Exhaustive BFS over all configurations. Returns summary + violations.

    The loop runs 96 configuration executions, but only 84 distinct
    parameter tuples: at N=1 the quorum loop (1, n_validators) repeats
    quorum=1, so 12 tuples run twice. States/transitions are summed over
    executions (including the 12 duplicate runs), and both counts are
    reported so the sum is not mistaken for distinct-state coverage.
    """
    total_states = 0
    total_transitions = 0
    all_violations = []
    configs = 0
    distinct_configs: set = set()
    for n_validators in (1, 2, 3, 4):
        for fix_enabled in (False, True):
            for quorum in (1, n_validators):
                for supported in (True, False):
                    for initial_vote in (VOTE_UP, VOTE_DOWN, VOTE_OBSOLETE):
                        configs += 1
                        distinct_configs.add(
                            (n_validators, fix_enabled, quorum, supported,
                             initial_vote)
                        )
                        n_states, n_tr, violations, parent, start = (
                            _bfs_config(
                                n_validators, fix_enabled, quorum,
                                supported, initial_vote,
                            )
                        )
                        total_states += n_states
                        total_transitions += n_tr
                        for inv, state, choices, actions, detail in violations:
                            trace = _reconstruct_trace(
                                parent, start, state, choices, actions
                            )
                            fname = (
                                f"{inv}-N{n_validators}-fix{int(fix_enabled)}"
                                f"-q{quorum}-sup{int(supported)}"
                                f"-init{initial_vote}.txt"
                            )
                            with open(f"{trace_dir}/{fname}", "w") as f:
                                f.write(
                                    f"invariant: {inv}\n"
                                    f"config: N={n_validators} "
                                    f"fix_enabled={fix_enabled} "
                                    f"quorum={quorum} "
                                    f"supported={supported} "
                                    f"initial_vote={initial_vote}\n"
                                    f"detail: {detail}\n"
                                    f"violating state: {state}\n"
                                    f"choices: present={choices[0]} "
                                    f"up_votes={choices[1]} "
                                    f"local_action={choices[2]}\n"
                                    f"actions: {actions}\n"
                                    f"trace:\n{trace}"
                                )
                            all_violations.append(
                                {
                                    "invariant": inv,
                                    "config": {
                                        "n_validators": n_validators,
                                        "fix_enabled": fix_enabled,
                                        "quorum": quorum,
                                        "supported": supported,
                                        "initial_vote": initial_vote,
                                    },
                                    "detail": detail,
                                    "trace_file": f"traces/{fname}",
                                }
                            )
    # INV-VETOED-NEVER: restricted BFS -- local vote down in every round
    # (unVeto forbidden), from initial down, supported, fix on/off, N=1..4.
    vetoed_never_violations = []
    for n_validators in (1, 2, 3, 4):
        for fix_enabled in (False, True):
            # Reuse _bfs_config but the plain BFS allows unVeto; instead
            # check directly: an enable action requires vote==up in the
            # enabling round (doVoting :918-924), and the vote can only
            # become up via unVeto. With unVeto forbidden the vote stays
            # down, so no enable is reachable. Verify by re-running the
            # transition logic with actions restricted to none/veto.
            start = (0, VOTE_DOWN, ("absent",), False)
            seen = {start}
            queue = deque([start])
            while queue:
                state = queue.popleft()
                rnd, _vote, ledger_state, local_enabled = state
                if rnd >= HORIZON:
                    continue
                if ledger_state == ("enabled",):
                    vetoed_never_violations.append(
                        {
                            "invariant": "INV-VETOED-NEVER",
                            "config": {
                                "n_validators": n_validators,
                                "fix_enabled": fix_enabled,
                            },
                            "detail": "enabled state reachable with the "
                            "local vote down in every round",
                            "trace_file": None,
                        }
                    )
                    break
                for present in range(0, n_validators + 1):
                    for up_k in range(0, present + 1):
                        # Quorum gate: with no validations, doVoting is not
                        # called at all (RCLConsensus.cpp:364-376).
                        if present < 1:
                            new_state = (rnd + 1, VOTE_DOWN, ledger_state,
                                         False)
                            if new_state not in seen:
                                seen.add(new_state)
                                queue.append(new_state)
                            continue
                        node = AmendmentTable(
                            [f"v{i}" for i in range(n_validators)],
                            fix_enabled=fix_enabled,
                            majority_time=HOLD_ROUNDS * 7 * 24 * 3600,
                            quorum=1,
                        )
                        node.register(
                            SUBJECT, "PF_AccountExclusion", True, VOTE_DOWN
                        )
                        ledger = LedgerAmendments()
                        if ledger_state[0] == "majority":
                            ledger.majorities[SUBJECT] = (
                                ledger_state[1] * 7 * 24 * 3600
                            )
                        validations = [
                            (f"v{i}",
                             frozenset({SUBJECT})
                             if i < up_k else frozenset())
                            for i in range(present)
                        ]
                        close_time = (rnd + 1) * 7 * 24 * 3600
                        actions = node.do_voting(
                            close_time, set(), dict(ledger.majorities),
                            validations,
                        )
                        for amendment, action in sorted(actions.items()):
                            apply_amendment(
                                ledger, amendment, action, close_time, True
                            )
                        if SUBJECT in ledger.enabled:
                            new_ledger = ("enabled",)
                        elif SUBJECT in ledger.majorities:
                            new_ledger = (
                                "majority",
                                ledger.majorities[SUBJECT] // (7 * 24 * 3600),
                            )
                        else:
                            new_ledger = ("absent",)
                        new_state = (rnd + 1, VOTE_DOWN, new_ledger, False)
                        if new_state not in seen:
                            seen.add(new_state)
                            queue.append(new_state)
    all_violations.extend(vetoed_never_violations)
    return {
        "configurations": configs,
        "distinct_configurations": len(distinct_configs),
        "states_explored": total_states,
        "transitions_explored": total_transitions,
        "violations": all_violations,
    }


# ---------------------------------------------------------------------------
# 3. Exhaustive BFS over the ledger layer (Change::applyAmendment)
# ---------------------------------------------------------------------------

def ledger_bfs(trace_dir: str) -> dict:
    """All pseudo-transaction sequences up to depth 5, two amendments.

    Ledger state: (enabled frozenset, majorities tuple sorted by
    (amendment, closeTime-round)). Time advances one round per step, so a
    majority CloseTime pins the round it was first recorded in. The
    visited key is (ledger state, depth): the same ledger state reached
    at different depths is expanded separately, because a future got
    majority records the CloseTime of the step it is applied on -- so two
    paths that agree on (enabled, majorities) but differ in depth can
    still diverge. `states_explored` counts layered (state, depth)
    pairs; `distinct_states` counts ledger states ignoring depth.
    """
    amendments = [SUBJECT, SUBJECT2]
    start = (frozenset(), ())
    seen = {(start, 0)}
    queue = deque([(start, [])])
    violations = []
    n_transitions = 0
    checked = {
        "duplicate_got_rejected": 0,
        "lost_without_majority_rejected": 0,
        "both_flags_rejected": 0,
        "enable_twice_rejected": 0,
        "action_on_enabled_rejected": 0,
    }
    while queue:
        (enabled, majorities), path = queue.popleft()
        if len(path) >= 5:
            continue
        maj = dict(majorities)
        for amendment in amendments:
            for action_name, flags in (
                ("got", TF_GOT_MAJORITY),
                ("lost", TF_LOST_MAJORITY),
                ("enable", 0),
                ("both", TF_GOT_MAJORITY | TF_LOST_MAJORITY),
            ):
                n_transitions += 1
                ledger = LedgerAmendments(
                    set(enabled), dict(maj)
                )
                before_enabled = set(enabled)
                before_maj = dict(maj)
                result, signals = apply_amendment(
                    ledger, amendment, flags, len(path), True
                )
                after_enabled = set(ledger.enabled)
                after_maj = dict(ledger.majorities)
                # I4 checks.
                if action_name == "got" and amendment in before_maj:
                    checked["duplicate_got_rejected"] += 1
                    if result != TEF_ALREADY or after_maj != before_maj:
                        violations.append(
                            ("INV-MAJORITY-IDEMPOTENT", path + [(amendment, action_name)],
                             f"duplicate gotMajority for {amendment}: "
                             f"result {result}, majorities changed "
                             f"{before_maj} -> {after_maj}")
                        )
                if action_name == "lost" and amendment not in before_maj:
                    checked["lost_without_majority_rejected"] += 1
                    if result != TEF_ALREADY or after_maj != before_maj:
                        violations.append(
                            ("INV-MAJORITY-IDEMPOTENT", path + [(amendment, action_name)],
                             f"lostMajority without majority for {amendment}: "
                             f"result {result}")
                        )
                if action_name == "both":
                    checked["both_flags_rejected"] += 1
                    # The already-enabled check (Change.cpp:303-306) comes
                    # BEFORE the both-flags check (:311-313), so a both-flags
                    # pseudo-transaction for an already-enabled amendment
                    # correctly returns tefALREADY; otherwise temINVALID_FLAG.
                    # Either way the state must be unchanged.
                    expected = (
                        TEF_ALREADY if amendment in before_enabled
                        else TEM_INVALID_FLAG
                    )
                    if result != expected \
                            or after_maj != before_maj \
                            or after_enabled != before_enabled:
                        violations.append(
                            ("INV-BOTH-FLAGS", path + [(amendment, action_name)],
                             f"both flags: result {result}, expected "
                             f"{expected}; state changed: "
                             f"{before_maj} -> {after_maj}, "
                             f"{before_enabled} -> {after_enabled}")
                        )
                if action_name == "enable" and amendment in before_enabled:
                    checked["enable_twice_rejected"] += 1
                    if result != TEF_ALREADY:
                        violations.append(
                            ("INV-DOUBLE-ACTIVATION", path + [(amendment, action_name)],
                             f"second enable: result {result}")
                        )
                if amendment in before_enabled and action_name in ("got", "lost"):
                    checked["action_on_enabled_rejected"] += 1
                    if result != TEF_ALREADY:
                        violations.append(
                            ("INV-NO-VOTE-AFTER-ENABLE",
                             path + [(amendment, action_name)],
                             f"action on enabled amendment: result {result}")
                        )
                # Rollback: a lost majority removes exactly that entry.
                if (action_name == "lost" and amendment in before_maj
                        and result == TES_SUCCESS):
                    expect = dict(before_maj)
                    del expect[amendment]
                    if after_maj != expect:
                        violations.append(
                            ("INV-ROLLBACK", path + [(amendment, action_name)],
                             f"lost majority removed more than the entry: "
                             f"{before_maj} -> {after_maj}")
                        )
                # Enable only appends; nothing ever leaves the enabled set.
                if not before_enabled <= after_enabled:
                    violations.append(
                        ("INV-ROLLBACK", path + [(amendment, action_name)],
                         "enabled set shrank")
                    )
                # Enable removes the recorded majority (Change.cpp:315-333
                # rebuild omits the matching amendment; :374-377 stores
                # the rebuilt array). A successful enable must leave no
                # majority entry for the amendment behind.
                if (action_name == "enable" and result == TES_SUCCESS
                        and amendment in after_maj):
                    violations.append(
                        ("INV-ENABLE-CLEARS-MAJORITY",
                         path + [(amendment, action_name)],
                         f"enable left a recorded majority for "
                         f"{amendment}: {before_maj} -> {after_maj}")
                    )
                # Majority CloseTime pinned to first got: a surviving
                # majority keeps its original CloseTime.
                for a, t in before_maj.items():
                    if a in after_maj and after_maj[a] != t:
                        violations.append(
                            ("INV-ROLLBACK", path + [(amendment, action_name)],
                             f"majority CloseTime for {a} moved {t} -> "
                             f"{after_maj[a]}")
                        )
                # Empty majorities after the last loss == field absent.
                if not after_maj and before_maj and action_name == "lost":
                    pass  # field-absent equivalent; represented by {} here.
                new_state = (
                    frozenset(after_enabled),
                    tuple(sorted(after_maj.items())),
                )
                new_path = path + [(amendment, action_name)]
                if (new_state, len(new_path)) not in seen:
                    seen.add((new_state, len(new_path)))
                    queue.append((new_state, new_path))
    for inv, path, detail in violations:
        fname = f"{inv}-ledger.txt"
        with open(f"{trace_dir}/{fname}", "w") as f:
            f.write(f"invariant: {inv}\ndetail: {detail}\npath: {path}\n")
    return {
        "states_explored": len(seen),
        "distinct_states": len({state for state, _depth in seen}),
        "transitions_explored": n_transitions,
        "max_depth": 5,
        "checks": checked,
        "violations": [
            {"invariant": inv, "path": [list(p) for p in path],
             "detail": detail, "trace_file": f"traces/{inv}-ledger.txt"}
            for inv, path, detail in violations
        ],
    }


# ---------------------------------------------------------------------------
# 4. Flapping simulation (faithful re-implementation of testValidatorFlapping)
# ---------------------------------------------------------------------------

def _harness_do_round(node, rules_fix, hour, validators, n_votes, enabled,
                      majority):
    """One harness round (AmendmentTable_test.cpp:520-610, doRound).

    validators: ordered list of validator ids present this round.
    n_votes: the harness's nVotes parameter. Vote encoding (:548-553):
    validator i (1-based) votes yes iff (fix ? nVotes >= i : nVotes > i).
    Returns (our_votes, actions). Applies actions to enabled/majority
    exactly as the harness switch does (:580-606).
    """
    validations = []
    for idx, validator in enumerate(validators):
        i = idx + 1
        up = (n_votes >= i) if rules_fix else (n_votes > i)
        validations.append(
            (validator, frozenset({SUBJECT}) if up else frozenset())
        )
    our_votes = node.do_validation(set(enabled))
    round_time = hour * 3600
    actions = node.do_voting(
        round_time, set(enabled), dict(majority), validations
    )
    for amendment, action in sorted(actions.items()):
        if action == 0:
            if amendment in enabled:
                raise AssertionError("enabling already enabled")
            if amendment not in majority:
                raise AssertionError("enabling without majority")
            enabled.add(amendment)
            del majority[amendment]
        elif action == TF_GOT_MAJORITY:
            if amendment in majority:
                raise AssertionError("got majority while having majority")
            majority[amendment] = round_time
        elif action == TF_LOST_MAJORITY:
            if amendment not in majority:
                raise AssertionError("lost majority without majority")
            del majority[amendment]
        else:
            raise AssertionError("unknown action")
    return our_votes, actions


def flapping_sim() -> dict:
    """Replicate testValidatorFlapping (AmendmentTable_test.cpp:1146-1245).

    11 validators; one flaps off/on every 23h or 25h; hold 1 week; hourly
    rounds for 1 week + 1 day. The test only runs with the fix enabled
    (:1146-1147); the fix-off pass is run here as an extra diagnostic and
    labelled as such. Expectations are the test's own BEAST_EXPECTs.
    """
    results = {}
    for fix in (True, False):
        for flap in (23, 25):
            node = AmendmentTable(
                [f"v{i}" for i in range(11)],
                fix_enabled=fix,
                majority_time=7 * 24 * 3600,
                quorum=1,
            )
            node.register(SUBJECT, "validatorFlapping", True, VOTE_UP)
            all_validators = [f"v{i}" for i in range(11)]
            most_validators = all_validators[1:]
            enabled: set = set()
            majority: dict = {}
            mismatches = []
            harness_errors = []
            delay = flap
            for hour in range(1, 24 * 8):
                this_validators = (
                    most_validators if delay < flap else all_validators
                )
                delay = 0 if delay == flap else delay + 1
                n_votes = len(this_validators) - 2
                try:
                    _harness_do_round(
                        node, fix, hour, this_validators, n_votes,
                        enabled, majority,
                    )
                except AssertionError as exc:
                    harness_errors.append(f"hour {hour}: {exc}")
                    break
                if hour <= 24 * 7 or flap > 24:
                    if enabled:
                        mismatches.append(
                            f"hour {hour}: expected not enabled, enabled "
                            f"non-empty (flap {flap}h)"
                        )
                    expect_majority = (
                        True if delay <= 24
                        else this_validators is all_validators
                    )
                    if bool(majority) != expect_majority:
                        mismatches.append(
                            f"hour {hour}: majority present={bool(majority)} "
                            f"but test expects {expect_majority} "
                            f"(delay={delay}, validators="
                            f"{'all' if this_validators is all_validators else 'most'})"
                        )
                else:
                    if not enabled or majority:
                        mismatches.append(
                            f"hour {hour}: expected enabled and no majority, "
                            f"got enabled={bool(enabled)} "
                            f"majority={bool(majority)}"
                        )
            results[f"fix_{int(fix)}_flap_{flap}h"] = {
                "mismatches": mismatches,
                "n_mismatches": len(mismatches),
                "harness_errors": harness_errors,
                "enabled_at_end": bool(enabled),
                "majority_at_end": bool(majority),
            }
    return results


# ---------------------------------------------------------------------------
# 5. Harness trace: testDetectMajority + testLostMajority expectations
# ---------------------------------------------------------------------------

def harness_trace() -> dict:
    """Replicate testDetectMajority (:837-905) and testLostMajority
    (:905-983), both fix states, checking the tests' own expectations
    against the model (which implements the source formula).

    The C++ suite was NOT built or run in this pack; this is a faithful
    re-implementation of the harness logic (doRound vote encoding + the
    doVoting branches + the BEAST_EXPECT conditions), so the trace is
    executable evidence about what the test expects vs what the source
    formula produces.
    """
    out = {}

    # --- testDetectMajority ---
    for fix in (False, True):
        node = AmendmentTable(
            [f"v{i}" for i in range(16)],
            fix_enabled=fix,
            majority_time=2 * 7 * 24 * 3600,
            quorum=1,
        )
        node.register(SUBJECT, "detectMajority", True, VOTE_UP)
        validators = [f"v{i}" for i in range(16)]
        enabled: set = set()
        majority: dict = {}
        failures = []
        timeline = []
        for k in range(0, 18):
            n_votes = k if 0 < k < 17 else None
            if n_votes is None:
                # No votes entry: no validator votes for the amendment.
                # doRound with an empty votes list means every validation
                # carries no sfAmendments field.
                validations = [(v, frozenset()) for v in validators]
                our_votes = node.do_validation(set(enabled))
                actions = node.do_voting(
                    k * 7 * 24 * 3600, set(enabled), dict(majority),
                    validations,
                )
                for amendment, action in sorted(actions.items()):
                    if action == 0:
                        enabled.add(amendment)
                        del majority[amendment]
                    elif action == TF_GOT_MAJORITY:
                        majority[amendment] = k * 7 * 24 * 3600
                    elif action == TF_LOST_MAJORITY:
                        del majority[amendment]
            else:
                our_votes, _actions = _harness_do_round(
                    node, fix, k * 7 * 24, validators, n_votes, enabled,
                    majority,
                )
            timeline.append(
                {
                    "k": k,
                    "yes_votes": (min(n_votes, 16) if fix and n_votes is not None
                                  else (max(n_votes - 1, 0) if n_votes is not None else 0)),
                    "our_votes_nonempty": bool(our_votes),
                    "enabled_nonempty": bool(enabled),
                    "majority_nonempty": bool(majority),
                }
            )
            # The test's expectations (:874-902).
            if k < 13:
                expect = (True, False, False)  # voting, not enabled, no majority
            elif k < 15:
                expect = (True, False, True)   # voting, not enabled, majority
            elif k == 15:
                expect = (True, True, False)   # enable this round
            else:
                expect = (False, True, False)  # done, enabled, not voting
            got = (
                bool(our_votes),
                bool(enabled),
                bool(majority),
            )
            if got != expect:
                failures.append(
                    {
                        "k": k,
                        "expected": {
                            "our_votes_nonempty": expect[0],
                            "enabled_nonempty": expect[1],
                            "majority_nonempty": expect[2],
                        },
                        "got": {
                            "our_votes_nonempty": got[0],
                            "enabled_nonempty": got[1],
                            "majority_nonempty": got[2],
                        },
                    }
                )
        out[f"testDetectMajority_fix_{int(fix)}"] = {
            "failures": failures,
            "n_failures": len(failures),
            "n_boolean_failures": sum(
                1
                for failure in failures
                for key in failure["expected"]
                if failure["expected"][key] != failure["got"][key]
            ),
            "timeline": timeline,
        }

    # --- testLostMajority ---
    for fix in (False, True):
        node = AmendmentTable(
            [f"v{i}" for i in range(16)],
            fix_enabled=fix,
            majority_time=8 * 7 * 24 * 3600,
            quorum=1,
        )
        node.register(SUBJECT, "lostMajority", True, VOTE_UP)
        validators = [f"v{i}" for i in range(16)]
        enabled: set = set()
        majority: dict = {}
        failures = []
        # Establish majority at week 1 with 16/16 votes.
        _harness_do_round(
            node, fix, 1 * 7 * 24, validators, 16, enabled, majority
        )
        if enabled or not majority:
            failures.append(
                {"phase": "establish",
                 "expected": "enabled empty, majority non-empty",
                 "got": f"enabled={bool(enabled)} majority={bool(majority)}"}
            )
        for i in range(1, 8):
            _harness_do_round(
                node, fix, (i + 1) * 7 * 24, validators, 16 - i,
                enabled, majority,
            )
            if i < 4:
                expect = (True, False, True)
            else:
                expect = (True, False, False)
            got = (
                bool(node.do_validation(set(enabled))),
                bool(enabled),
                bool(majority),
            )
            if got != expect:
                failures.append(
                    {
                        "i": i,
                        "votes": 16 - i,
                        "expected": {
                            "our_votes_nonempty": expect[0],
                            "enabled_nonempty": expect[1],
                            "majority_nonempty": expect[2],
                        },
                        "got": {
                            "our_votes_nonempty": got[0],
                            "enabled_nonempty": got[1],
                            "majority_nonempty": got[2],
                        },
                    }
                )
        out[f"testLostMajority_fix_{int(fix)}"] = {
            "failures": failures,
            "n_failures": len(failures),
            # The establish-phase failure (if any) carries string
            # expected/got, not Boolean tuples; only tuple failures
            # contribute Boolean counts.
            "n_boolean_failures": sum(
                1
                for failure in failures
                if isinstance(failure.get("expected"), dict)
                for key in failure["expected"]
                if failure["expected"][key] != failure["got"][key]
            ),
        }
    return out


# ---------------------------------------------------------------------------
# 6. UNL change mid-hold + negative-UNL round (targeted scenario)
# ---------------------------------------------------------------------------

def unl_change() -> dict:
    """UNL shrink and negative-UNL exclusion (targeted scenario).

    Cache condition, stated explicitly: an excluded validator supplies
    no fresh validation for the round, but its CACHED vote still counts
    until its 24h record expires (recordVotes reuses unexpired cached
    votes; getVotes counts every record whose timeout is set --
    AmendmentTable.cpp:240-258, 267-284). With weekly rounds the record
    has expired by the next round, so the tally in the following round is
    exactly the reduced set; the scenario asserts the actual tally
    (trusted count and up-vote count from doVoting's lastVote snapshot)
    so a live cached vote would show up as a different count.

    Scenario A -- negative-UNL exclusion BEFORE activation, then UNL
    shrink at the expiry round, then enable. Majority is established at
    week 1 (4/5 up; threshold 3, 4 > 3). At week 2 (mid-hold) v0 is
    excluded for one round by the negative UNL: the remaining four
    validators validate, 3 up / 1 down. The tally must read exactly the
    reduced set (4 trusted, 3 up -- v0's cached up-vote from week 1 has
    expired: its record timeout is week 1 + 24h, before the week-2 close
    time), the majority must be held, and its CloseTime must be
    UNCHANGED. At week 3 (hold expiry) the UNL shrinks 5 -> 3 with all
    3 remaining validators voting up (3/3 passes: threshold 2, 3 > 2):
    the majority CloseTime entering the round must still be week 1, and
    the amendment must ENABLE (action 0x0). Enabling also removes the
    recorded majority entry (Change.cpp:315-333, :374-377).

    Scenario B -- majority lost in the expiry round, hold restarts.
    Majority at week 1 (4/5 up). At week 3 (hold expiry) only 2/3 vote
    up: threshold 2, 2 > 2 is FALSE, so the lost-majority branch wins
    over enable (branch order, :910-924) and the majority is lost, not
    enabled. At week 4 all 3 vote up again: the majority is re-gained
    with a NEW CloseTime (week 4), and the hold restarts from there.

    Returns {"findings": [...], "violations": [...]}. Every failed
    assertion appends a "VIOLATION: ..." finding AND a violations entry;
    main() exits non-zero when the violations list is non-empty.
    """
    findings = []
    violations = []
    week = 7 * 24 * 3600

    def check(condition: bool, violation: str) -> None:
        if not condition:
            findings.append(violation)
            violations.append(violation)

    # --- Scenario A ---
    node = AmendmentTable(
        [f"v{i}" for i in range(5)],
        fix_enabled=True,
        majority_time=2 * 7 * 24 * 3600,
        quorum=1,
    )
    node.register(SUBJECT, "PF_AccountExclusion", True, VOTE_UP)
    ledger = LedgerAmendments()
    validations = [
        (f"v{i}", frozenset({SUBJECT}) if i < 4 else frozenset())
        for i in range(5)
    ]
    result = run_round(node, ledger, 1 * week, validations)
    findings.append(
        f"A round 1: actions="
        f"{ {a: hex(b) for a, b in result.actions.items()} }"
        f" majority={ledger.majorities}"
    )
    majority_t0 = ledger.majorities.get(SUBJECT)
    check(
        majority_t0 == 1 * week,
        f"A VIOLATION: majority CloseTime {majority_t0}, expected {week}",
    )
    # Round 2 (mid-hold): v0 excluded by the negative UNL for this round.
    # Remaining validators v1..v4 validate; v1, v2, v3 up, v4 down.
    # v0's cached up-vote from round 1 expired (timeout week 1 + 24h <
    # week-2 close time), so the tally must be exactly the reduced set.
    node.trusted_votes.trust_changed(["v1", "v2", "v3", "v4"])
    node.trusted_validators = ["v1", "v2", "v3", "v4"]
    validations = [
        ("v1", frozenset({SUBJECT})),
        ("v2", frozenset({SUBJECT})),
        ("v3", frozenset({SUBJECT})),
        ("v4", frozenset()),
    ]
    result = run_round(node, ledger, 2 * week, validations)
    tally = node.last_vote or {}
    findings.append(
        f"A round 2 (v0 negative-UNL excluded, mid-hold): actions="
        f"{ {a: hex(b) for a, b in result.actions.items()} } "
        f"tally trusted={tally.get('trusted')} up={tally.get('counts', {}).get(SUBJECT)} "
        f"majority={ledger.majorities}"
    )
    check(
        tally.get("trusted") == 4
        and tally.get("counts", {}).get(SUBJECT) == 3,
        "A VIOLATION: round-2 tally is not the reduced set "
        f"(expected 4 trusted / 3 up, got {tally}) -- an excluded "
        "validator's cached vote is still being counted",
    )
    check(
        result.actions == {},
        f"A VIOLATION: round-2 actions {result.actions}, expected no "
        "action (majority held, hold not yet expired)",
    )
    check(
        ledger.majorities.get(SUBJECT) == majority_t0,
        "A VIOLATION: majority CloseTime changed in the negative-UNL "
        f"round: {majority_t0} -> {ledger.majorities.get(SUBJECT)}",
    )
    if ledger.majorities.get(SUBJECT) == majority_t0:
        findings.append(
            "A majority CloseTime unchanged across the negative-UNL round "
            "(as required)"
        )
    # Round 3 (hold expiry): UNL shrinks 5 -> 3; all 3 vote up.
    node.trusted_votes.trust_changed(["v0", "v1", "v2"])
    node.trusted_validators = ["v0", "v1", "v2"]
    pre_round_majority = dict(ledger.majorities)
    validations = [(f"v{i}", frozenset({SUBJECT})) for i in range(3)]
    result = run_round(node, ledger, 3 * week, validations)
    findings.append(
        f"A round 3 (UNL 5->3, 3/3 up, hold expired): actions="
        f"{ {a: hex(b) for a, b in result.actions.items()} } "
        f"majority={ledger.majorities} enabled={sorted(ledger.enabled)}"
    )
    check(
        pre_round_majority.get(SUBJECT) == majority_t0,
        "A VIOLATION: majority CloseTime changed across the UNL shrink: "
        f"{majority_t0} -> {pre_round_majority.get(SUBJECT)}",
    )
    check(
        result.actions.get(SUBJECT) == 0 and SUBJECT in ledger.enabled,
        "A VIOLATION: amendment did not enable in the expiry round "
        f"with a passing tally and local vote up (actions "
        f"{result.actions})",
    )
    check(
        SUBJECT not in ledger.majorities,
        "A VIOLATION: enabling did not remove the recorded majority "
        f"entry: {ledger.majorities}",
    )
    if (result.actions.get(SUBJECT) == 0 and SUBJECT in ledger.enabled
            and SUBJECT not in ledger.majorities):
        findings.append(
            "A amendment enabled in the expiry round on the reduced-set "
            "tally; the recorded majority entry was removed on enable "
            "(as Change.cpp requires)"
        )

    # --- Scenario B ---
    node_b = AmendmentTable(
        [f"v{i}" for i in range(5)],
        fix_enabled=True,
        majority_time=2 * 7 * 24 * 3600,
        quorum=1,
    )
    node_b.register(SUBJECT, "PF_AccountExclusion", True, VOTE_UP)
    ledger_b = LedgerAmendments()
    for rnd in (1, 2):
        validations = [
            (f"v{i}", frozenset({SUBJECT}) if i < 4 else frozenset())
            for i in range(5)
        ]
        run_round(node_b, ledger_b, rnd * week, validations)
    findings.append(
        f"B round 2: majority={ledger_b.majorities} (CloseTime week 1)"
    )
    node_b.trusted_votes.trust_changed(["v0", "v1", "v2"])
    node_b.trusted_validators = ["v0", "v1", "v2"]
    validations = [
        ("v0", frozenset({SUBJECT})),
        ("v1", frozenset({SUBJECT})),
        ("v2", frozenset()),
    ]
    result = run_round(node_b, ledger_b, 3 * week, validations)
    findings.append(
        f"B round 3 (UNL 5->3, 2/3 up, hold expires this round): actions="
        f"{ {a: hex(b) for a, b in result.actions.items()} } "
        f"majority={ledger_b.majorities} enabled={sorted(ledger_b.enabled)}"
    )
    check(
        not ledger_b.majorities and SUBJECT not in ledger_b.enabled,
        "B VIOLATION: expected the majority to be LOST (not enabled) "
        "in the expiry round with a failing tally",
    )
    if not ledger_b.majorities and SUBJECT not in ledger_b.enabled:
        findings.append(
            "B majority lost (not enabled) in the expiry round, as the "
            "branch order requires; hold restarts from scratch"
        )
    validations = [(f"v{i}", frozenset({SUBJECT})) for i in range(3)]
    result = run_round(node_b, ledger_b, 4 * week, validations)
    findings.append(
        f"B round 4 (3/3 up again): actions="
        f"{ {a: hex(b) for a, b in result.actions.items()} } "
        f"majority={ledger_b.majorities}"
    )
    check(
        ledger_b.majorities.get(SUBJECT) == 4 * week,
        "B VIOLATION: re-gained majority CloseTime is not week 4: "
        f"{ledger_b.majorities.get(SUBJECT)}",
    )
    if ledger_b.majorities.get(SUBJECT) == 4 * week:
        findings.append(
            "B re-gained majority carries the new CloseTime (week 4); "
            "the hold restarts from the second majority"
        )
    return {"findings": findings, "violations": violations}


# ---------------------------------------------------------------------------
# 7. Hypothesis check: which threshold rule do the test expectations encode?
# ---------------------------------------------------------------------------

def hypothesis_strict_80() -> dict:
    """Check which threshold rule the test expectations are consistent with.

    The test expectations in AmendmentTable_test.cpp (13/16 majority in
    testDetectMajority, loss at 12/16 in testLostMajority, 25h flapping
    breaking the majority in testValidatorFlapping) match NEITHER the
    pre-fix rule (204/256, >=) NOR the post-fix rule (67/100, strict >)
    in this tree. They are consistent with a strict->80% rule. This check
    temporarily replaces the threshold ratio with 80/100 (strict > when
    the fix is enabled) and re-runs the fix-enabled harness replicas; a
    zero mismatch count under that rule shows consistency with the tests'
    documented 80% intent -- it does NOT uniquely identify the rule for
    general N (a strict-81% rule also gives zero mismatches on these same
    replicas). The implementation's rule is NOT changed: the model keeps
    the source 67/100 rule everywhere else in this run.
    """
    import amendment_model

    original = amendment_model.compute_threshold
    try:
        amendment_model.compute_threshold = (
            lambda n, fix: (max(1, (n * 80) // 100) if fix
                            else original(n, fix))
        )
        flap = flapping_sim()
        harness = harness_trace()
    finally:
        amendment_model.compute_threshold = original
    return {
        "flapping_fix_1_flap_23h_mismatches":
            flap["fix_1_flap_23h"]["n_mismatches"],
        "flapping_fix_1_flap_25h_mismatches":
            flap["fix_1_flap_25h"]["n_mismatches"],
        "testDetectMajority_fix_1_failures":
            harness["testDetectMajority_fix_1"]["n_failures"],
        "testLostMajority_fix_1_failures":
            harness["testLostMajority_fix_1"]["n_failures"],
    }


# ---------------------------------------------------------------------------
# 8. Unsupported-amendment signals + firstUnsupportedExpected_ assertions
# ---------------------------------------------------------------------------

def unsupported_checks() -> dict:
    """Direct executable assertions for the unsupported-amendment path.

    (a) A got majority for an unsupported amendment succeeds but raises
    the warning signal (Change.cpp:347-351). (b) Enabling an unsupported
    amendment succeeds, removes its recorded majority entry (the enable
    rebuild, Change.cpp:315-333), and raises the block signal
    (:366-370). (c) doValidatedLedger recomputes firstUnsupportedExpected_
    from scratch on each invocation as the earliest majority CloseTime
    among unenabled, unsupported amendments, plus the local hold
    (AmendmentTable.cpp:955-990); an enabled amendment, or a supported
    one, does not contribute. Each assertion is executed here, not merely
    read from the model code.
    """
    failures = []
    results = {}

    ledger = LedgerAmendments()
    result, signals = apply_amendment(
        ledger, SUBJECT, TF_GOT_MAJORITY, 100, False
    )
    results["unsupported_got_majority_warns"] = (
        result == TES_SUCCESS
        and signals.get("warn_unsupported_majority") is True
    )
    if not results["unsupported_got_majority_warns"]:
        failures.append(
            "unsupported got majority did not warn: "
            f"result={result} signals={signals}"
        )
    result, signals = apply_amendment(ledger, SUBJECT, 0, 200, False)
    results["unsupported_enable_blocked"] = (
        result == TES_SUCCESS
        and signals.get("blocked_unsupported_enable") is True
        and SUBJECT in ledger.enabled
        and SUBJECT not in ledger.majorities
    )
    if not results["unsupported_enable_blocked"]:
        failures.append(
            "unsupported enable did not block/remove-majority: "
            f"result={result} signals={signals} "
            f"enabled={SUBJECT in ledger.enabled} "
            f"majority_present={SUBJECT in ledger.majorities}"
        )

    hold = 2 * WEEK_SECONDS
    node = AmendmentTable(
        ["v0", "v1"], fix_enabled=True, majority_time=hold, quorum=1
    )
    node.register(SUBJECT, "unsupported", False, VOTE_UP)
    node.do_validated_ledger(set(), {SUBJECT: 1000})
    results["first_unsupported_expected"] = (
        node.first_unsupported_expected == 1000 + hold
    )
    if not results["first_unsupported_expected"]:
        failures.append(
            "firstUnsupportedExpected_ != t0 + hold: "
            f"{node.first_unsupported_expected} != {1000 + hold}"
        )
    node.do_validated_ledger({SUBJECT}, {SUBJECT: 1000})
    results["first_unsupported_expected_excludes_enabled"] = (
        node.first_unsupported_expected is None
    )
    if not results["first_unsupported_expected_excludes_enabled"]:
        failures.append(
            "enabled amendment still contributed to "
            f"firstUnsupportedExpected_: {node.first_unsupported_expected}"
        )
    node2 = AmendmentTable(
        ["v0", "v1"], fix_enabled=True, majority_time=hold, quorum=1
    )
    node2.register(SUBJECT, "supported", True, VOTE_UP)
    node2.do_validated_ledger(set(), {SUBJECT: 1000})
    results["first_unsupported_expected_excludes_supported"] = (
        node2.first_unsupported_expected is None
    )
    if not results["first_unsupported_expected_excludes_supported"]:
        failures.append(
            "supported amendment contributed to "
            f"firstUnsupportedExpected_: {node2.first_unsupported_expected}"
        )
    return {"results": results, "failures": failures}


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def main() -> int:
    import os

    out_dir = sys.argv[1] if len(sys.argv) > 1 else "outputs"
    trace_dir = os.path.join(out_dir, "traces")
    os.makedirs(trace_dir, exist_ok=True)

    print("postfiatd amendment voting model -- exhaustive explorer")
    print("model: model/amendment_model.py (stdlib only)")
    print("pinned source: see CITATIONS.md")
    print()

    print("== 1. quorum / threshold count sweep (N=1..16, fix on/off) ==")
    sweep = count_sweep()
    write_quorum_table(sweep, os.path.join(out_dir, "quorum_table.txt"))
    print(f"boundaries checked: {len(sweep['rows'])}")
    print(f"formula failures: {len(sweep['failures'])}")
    for failure in sweep["failures"]:
        print(f"  FAILURE: {failure}")
    print("post-fix minimum passing votes: N=2 -> 2/2, N=3 -> 3/3, "
          "N=4 -> 3/4, N=10 -> 7/10, N=16 -> 11/16")
    print("single-validator exception: N=1, 1/1 passes (>= rule)")
    print()

    print("== 2. exhaustive BFS, single-amendment machine ==")
    bfs = bfs_single(trace_dir)
    print(f"configurations (executions): {bfs['configurations']} "
          f"({bfs['distinct_configurations']} distinct parameter tuples; "
          f"quorum=1 repeats at N=1; N in 1..4, fix on/off, quorum in 1/N, "
          f"supported yes/no, initial vote up/down/obsolete; horizon "
          f"{HORIZON} weekly rounds, hold {HOLD_ROUNDS} rounds)")
    print(f"states explored (summed over configuration executions): "
          f"{bfs['states_explored']}")
    print(f"transitions explored: {bfs['transitions_explored']}")
    print(f"violations: {len(bfs['violations'])}")
    for violation in bfs["violations"]:
        print(f"  VIOLATION: {violation['invariant']} "
              f"{violation['config']} -- {violation['detail']} "
              f"(trace: {violation.get('trace_file')})")
    print()

    print("== 3. exhaustive BFS, ledger layer (2 amendments, depth <= 5) ==")
    ledger_result = ledger_bfs(trace_dir)
    print(f"states explored (layered by depth): "
          f"{ledger_result['states_explored']} "
          f"({ledger_result['distinct_states']} distinct ledger states)")
    print(f"transitions explored: {ledger_result['transitions_explored']}")
    for check, count in sorted(ledger_result["checks"].items()):
        print(f"  {check}: {count} transitions exercised")
    print(f"violations: {len(ledger_result['violations'])}")
    for violation in ledger_result["violations"]:
        print(f"  VIOLATION: {violation['invariant']} "
              f"path={violation['path']} -- {violation['detail']}")
    print()

    print("== 4. validator-flapping simulation "
          "(testValidatorFlapping replica) ==")
    flap = flapping_sim()
    for key in sorted(flap):
        entry = flap[key]
        print(f"{key}: mismatches vs test expectations: "
              f"{entry['n_mismatches']}; harness errors: "
              f"{len(entry['harness_errors'])}; enabled at end: "
              f"{entry['enabled_at_end']}")
        for mismatch in entry["mismatches"][:6]:
            print(f"  MISMATCH: {mismatch}")
        if entry["n_mismatches"] > 6:
            print(f"  ... and {entry['n_mismatches'] - 6} more "
                  f"(full list in explorer_summary.json)")
        for error in entry["harness_errors"]:
            print(f"  HARNESS ERROR: {error}")
    print()

    print("== 5. harness trace (testDetectMajority / testLostMajority) ==")
    harness = harness_trace()
    for key in sorted(harness):
        entry = harness[key]
        print(f"{key}: failed rounds: {entry['n_failures']} "
              f"({entry['n_boolean_failures']} failed Boolean expectations)")
        for failure in entry["failures"]:
            print(f"  EXPECTATION FAILURE: {failure}")
        if "timeline" in entry:
            for step in entry["timeline"]:
                print(
                    f"    k={step['k']:>2} yes_votes={step['yes_votes']:>2} "
                    f"our_votes={int(step['our_votes_nonempty'])} "
                    f"enabled={int(step['enabled_nonempty'])} "
                    f"majority={int(step['majority_nonempty'])}"
                )
    print()

    print("== 6. UNL change mid-hold + negative-UNL round ==")
    unl = unl_change()
    for line in unl["findings"]:
        print(f"  {line}")
    print(f"scenario violations: {len(unl['violations'])}")
    print()

    print("== 7. hypothesis check: strict-80% threshold rule ==")
    hypo = hypothesis_strict_80()
    print("Under a hypothetical strict->80% rule (threshold "
          "floor(N*80/100), strict >), the fix-enabled harness replicas "
          "show:")
    for key in sorted(hypo):
        print(f"  {key}: {hypo[key]}")
    print("Zero mismatches under this rule show the test expectations are")
    print("consistent with the tests' documented strict-80% intent; the")
    print("finite replicas do not uniquely identify the rule for general")
    print("N (a strict-81% rule also gives zero mismatches here).")
    print()

    print("== 8. unsupported-amendment signals + "
          "firstUnsupportedExpected_ assertions ==")
    unsupported = unsupported_checks()
    for name, passed in sorted(unsupported["results"].items()):
        print(f"  {name}: {'PASS' if passed else 'FAIL'}")
    for failure in unsupported["failures"]:
        print(f"  FAILURE: {failure}")
    print(f"unsupported-check failures: {len(unsupported['failures'])}")
    print()

    summary = {
        "count_sweep": {
            "boundaries_checked": len(sweep["rows"]),
            "failures": sweep["failures"],
        },
        "bfs_single": {
            "configurations": bfs["configurations"],
            "distinct_configurations": bfs["distinct_configurations"],
            "states_explored": bfs["states_explored"],
            "transitions_explored": bfs["transitions_explored"],
            "violations": bfs["violations"],
        },
        "ledger_bfs": {
            "states_explored": ledger_result["states_explored"],
            "distinct_states": ledger_result["distinct_states"],
            "transitions_explored": ledger_result["transitions_explored"],
            "checks": ledger_result["checks"],
            "violations": ledger_result["violations"],
        },
        "flapping_sim": flap,
        "harness_trace": harness,
        "unl_change": unl,
        "hypothesis_strict_80": hypo,
        "unsupported_checks": unsupported,
    }
    with open(os.path.join(out_dir, "explorer_summary.json"), "w") as f:
        json.dump(summary, f, indent=2, sort_keys=True)
        f.write("\n")
    total_violations = (
        len(bfs["violations"]) + len(ledger_result["violations"])
    )
    print(f"model-checking violations (BFS sections 2-3): {total_violations}")
    print("summary written to outputs/explorer_summary.json")
    # Fail closed: any property, formula, or scenario failure exits
    # non-zero, so a passing pipeline exit means the properties passed.
    # The flapping / harness-trace expectation mismatches are recorded
    # diagnostics about the pinned tree's test expectations (finding F1),
    # not model property failures, and do not affect the exit code.
    property_failures = (
        len(sweep["failures"])
        + len(bfs["violations"])
        + len(ledger_result["violations"])
        + len(unl["violations"])
        + len(unsupported["failures"])
    )
    if property_failures:
        print(f"PROPERTY/FORMULA/SCENARIO FAILURES: {property_failures} "
              f"-- exit 1")
        return 1
    print("all property, formula, and scenario checks passed -- exit 0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
