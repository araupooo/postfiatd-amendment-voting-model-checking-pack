# Claim-to-evidence index

Every substantive claim in this pack carries one label:

- **PROVEN** -- established by exhaustive exploration within stated bounds
  (the bound is part of the claim), or by direct source reading where the
  claim is about what the source says.
- **MODEL-CHECKED** -- established by the executable model and explorer
  within stated bounds, where the bound is material to the claim (e.g. a
  horizon, a validator count, or a parameter choice).
- **UNTESTABLE** -- cannot be established from source plus model alone;
  stated so that nobody mistakes it for a result.

Evidence is cited as file + log lines where the log is stable
(`outputs/exploration.log` section numbers; `outputs/quorum_table.txt`;
`outputs/explorer_summary.json` keys). Log line numbers are not cited
because the log is regenerated on each run; section numbers are stable.

## PROVEN

| # | Claim | Evidence |
| --- | --- | --- |
| P-01 | Post-fix majority rule: threshold `max(1, floor(N * 67 / 100))`, pass iff `votes > threshold` (N >= 2); single validator uses `>=`; pre-fix rule `max(1, floor(N * 204 / 256))` with `>=`. | Source: `CITATIONS.md` C3-C5. Count sweep: `outputs/quorum_table.txt`; `outputs/exploration.log` section 1 (32 boundaries, 0 failures). |
| P-02 | Post-fix minimum passing votes: N=2 -> 2/2, N=3 -> 3/3, N=4 -> 3/4, N=10 -> 7/10, N=16 -> 11/16. | `outputs/quorum_table.txt`; `outputs/explorer_summary.json` `count_sweep`. |
| P-03 | Zero votes never pass, even when the threshold is 1. | Source: C4. Count sweep: k=0 fails for every (N, fix). |
| P-04 | `enabled` is a one-way switch; no code path removes an amendment from `sfAmendments`; an enable pseudo-transaction is the only ledger-side enable path for post-genesis runtime activation. (At genesis, `getDesired()` enables supported, un-vetoed amendments directly -- a separate path, out of scope for the explorer.) | Source: C1, C32, C45. Ledger BFS: `outputs/exploration.log` section 3 (0 violations; enabled set never shrinks). |
| P-05 | A vote for an already-enabled amendment is rejected twice over: skipped in `doVoting`, `tefALREADY` in `applyAmendment`; and the amendment never appears in the node's validation `sfAmendments`. | Source: C15, C17, C27. BFS: `outputs/exploration.log` section 2 (INV-NO-VOTE-AFTER-ENABLE and INV-VALIDATION-EXCLUDES-ENABLED, 0 violations; `do_validation` called with the enabled set every round). Ledger BFS section 3 (64 actions on enabled amendments, all `tefALREADY`). |
| P-06 | A duplicate `tfGotMajority` is rejected and does not reset the recorded majority CloseTime; a `tfLostMajority` without a recorded majority is rejected; both flags set is rejected. | Source: C28-C30. Ledger BFS: `outputs/exploration.log` section 3 (78 + 70 + 148 rejections, 0 violations). |
| P-07 | Losing a majority removes exactly that amendment's entry; when the last majority is lost the `sfMajorities` field is removed. Enabling an amendment also removes its recorded majority entry. | Source: C30, C32-C33. Ledger BFS: `outputs/exploration.log` section 3 (0 violations; INV-ENABLE-CLEARS-MAJORITY). |
| P-09 | The test harness's vote encoding: validator `i` (1-based) votes yes iff `nVotes >= i` (fix enabled) else `nVotes > i`. | Source: C48. Replicated in `model/explorer.py` `_harness_do_round`. |
| P-10 | Amendment IDs are `sha512Half(name)`; `PF_AccountExclusion` = `56857392beadce1e4b0d754a91b73f1d053657af4fdd585455d4ffbcd5307be0`, `PF_ValidatorVoteTracking` = `213d9785ef1c34bc0f99bf190299b814ae0563e047dc457c9cb53b6fc02d4b70`. | Source: C22. Computed with `hashlib.sha512` (see `CITATIONS.md` header). |

## MODEL-CHECKED

| # | Claim | Bound / scope | Evidence |
| --- | --- | --- | --- |
| M-01 | Quorum enforcement (P1): no `tfGotMajority` unless `passes()` held; no action below quorum. | Single-amendment BFS: N 1..4, fix on/off, quorum 1/N, 8 weekly rounds, hold 2 rounds; count sweep N 1..16. | `outputs/exploration.log` sections 1-2; `outputs/explorer_summary.json` `count_sweep`, `bfs_single` (0 violations). |
| M-02 | Veto correctness (P2): in-window veto blocks gotMajority/enable proposals; too-late veto changes nothing; veto does not clear a recorded majority; veto does not block lost-majority proposals. | Same BFS bounds as M-01. | `outputs/exploration.log` section 2; `bfs_single` (0 violations). |
| M-03 | Double-activation impossibility (P3). | BFS bounds as M-01; ledger BFS 2 amendments, depth <= 5, visited key includes depth. | `outputs/exploration.log` sections 2-3; `bfs_single`, `ledger_bfs` (0 violations). |
| M-04 | Rollback safety (P4), including enable removing the recorded majority entry. | Ledger BFS 2 amendments, depth <= 5, visited key includes depth. | `outputs/exploration.log` section 3; `ledger_bfs` (0 violations). |
| M-05 | Liveness, sustained supermajority (P5): when majority is recorded, hold expired, tally passes, local vote up, AND the quorum gate is met (`doVoting` runs), the round enables. Per-round response only; eventual activation additionally needs future quorum-eligible rounds, which the finite BFS does not prove. | BFS bounds as M-01. | `outputs/exploration.log` section 2; `bfs_single` (0 violations). |
| M-06 | Liveness, vetoed never activates (P6), including the obsolete case. | BFS bounds as M-01; restricted BFS (unVeto forbidden) for the vetoed-throughout case. | `outputs/exploration.log` section 2; `bfs_single` (0 violations). |
| M-07 | No vote counted after close/enable (P7). | BFS bounds as M-01; ledger BFS depth <= 5. `do_validation` is called with the enabled set and asserted on every BFS round. | `outputs/exploration.log` sections 2-3. |
| M-08 | Hold measured from first majority; no enable before t0 + hold (negative check); lost-beats-enable in the expiry round; hold restarts on re-gain (P8). | BFS bounds as M-01; UNL scenario B. The no-early-enable check is regression-guarded by the mutation tests. | `outputs/exploration.log` sections 2 and 6; `bfs_single`, `unl_change`. |
| M-09 | The recorded majority CloseTime is unchanged across a UNL shrink and across a negative-UNL round mid-hold. | UNL scenario A (negative-UNL round 2; UNL 5 -> 3 at the expiry round 3, majority CloseTime still week 1 entering that round). | `outputs/exploration.log` section 6; `unl_change`. |
| M-10 | A validator excluded for one round supplies no fresh validation that round; its cached vote still counts until its 24h record expires. With weekly rounds the record has expired by the next round, so the tally is exactly the reduced set. | UNL scenario A round 2 (tally reads 4 trusted / 3 up; the excluded validator's cached vote expired) and round 3 (3/3 up enables). | `outputs/exploration.log` section 6; `unl_change`. |
| M-11 | Flapping boundary (23h vs 25h): under the source's post-fix rule, 25h flapping does NOT break the majority (8/10 still passes), so the amendment enables at hour 169; 23h flapping enables as the test expects. | Hourly simulation, 11 validators, 191 hours, fix on/off. The fix-off 25h pass (51 mismatches) is an extra diagnostic: the source test skips fix-off. | `outputs/exploration.log` section 4; `flapping_sim` (fix-enabled: 23h 0 mismatches; 25h 51 mismatches). |
| M-12 | The fix-enabled pass of `testDetectMajority` fails 5 rounds (8 failed Boolean expectations) under the source formula (majority at 11/16 actual support, enable at week 13; pre-fix first majority at loop k=13, actual support 12/16); the pre-fix pass fails 0 rounds. | Harness replica (Python re-implementation of the C++ harness logic); the C++ suite was NOT built or run. | `outputs/exploration.log` section 5; `harness_trace`. |
| M-13 | The fix-enabled pass of `testLostMajority` fails 2 rounds (2 failed Boolean expectations) under the source formula (majority held at 12/16 and 11/16); the pre-fix pass fails 0 rounds. | As M-12. | `outputs/exploration.log` section 5; `harness_trace`. |
| M-14 | Unsupported-majority warning and unsupported-enable blocking: a got majority for an unsupported amendment warns; enabling one blocks and removes its recorded majority entry. | Executed assertions (explorer section 8), not model code alone. | `outputs/exploration.log` section 8; `explorer_summary.json` `unsupported_checks`. |
| M-15 | `firstUnsupportedExpected_` is recomputed from scratch on each `doValidatedLedger` invocation as the earliest majority CloseTime among unenabled, unsupported amendments, plus the hold; enabled and supported amendments do not contribute. | Executed assertions (explorer section 8). Narrowed to each `doValidatedLedger` invocation (the source processes selected validated ledgers via `needValidatedLedger`). | `outputs/exploration.log` section 8; `explorer_summary.json` `unsupported_checks`. |
| M-16 | The fix-enabled harness replicas show 0 mismatches under a hypothetical strict-80% rule, consistent with the tests' documented strict-80% intent ("13/16 = 0.8125 => > 80%"). The finite replicas do not uniquely identify the rule for general N (a strict-81% rule also gives 0 mismatches on the same replicas). | Finite harness replicas: `testDetectMajority`, `testLostMajority`, flapping 23h/25h, fix-enabled. | `outputs/exploration.log` section 7 (0 mismatches under the hypothetical rule) and sections 4-5 (51 flapping mismatch messages; 5 failed detect-majority rounds, 8 Boolean expectations; 2 failed lost-majority rounds, 2 Boolean expectations); `outputs/explorer_summary.json` `hypothesis_strict_80`, `flapping_sim`, `harness_trace`. See finding F1. |

## UNTESTABLE (from source plus model alone)

| # | Claim | Why it is untestable here |
| --- | --- | --- |
| U-01 | Whether the C++ unit-test suite passes or fails in the pinned tree. | Requires building and running the full suite; not done in this pack. F1 is a traced result from the harness replica (M-12/M-13), falsifiable by a suite run. |
| U-02 | The live majority/enabled state of any amendment on any network. | Only the validated ledger's `Amendments` object says so; requires a live ledger read. |
| U-03 | The actual `[amendment_majority_time]` in force on any given node. | A local config value, not exposed by any RPC. Activation-time statements in this pack are conditional on the stated hold. |
| U-04 | The real validator set, quorum, and per-validator votes on any live network. | Trust is local to each node; per-validator votes are observable only via the validations stream matched against the node's own validator list. |
| U-05 | Timing behaviour on a live network (actual close cadence, real flag-ledger intervals in wall time, how often quorum fails). | Close cadence is emergent from consensus rounds; no close-interval constant exists in this tree. |
| U-06 | The contents of `wallet.db` on any real node (persisted vetoes). | A node's actual vote intent is local state, not ledger state. |
| U-07 | Any property requiring N >= 5 interacting validators with distinct identities beyond the count abstraction, or a horizon beyond 8 rounds. | Outside the explorer's bounds; stated as a limitation, not a result. |
| U-08 | Multi-proposer races (two nodes proposing different pseudo-transactions for the same amendment in the same flag round). | The model is single-proposer by design; the ledger layer accepts any pseudo-transaction, but no multi-proposer schedule was explored. |
| U-09 | Validation-staleness behaviour at the minutes scale (whether a late validation reaches the tally). | The explorer feeds only on-sequence validations by construction; the staleness parameters are documented (C40), not exercised. |
