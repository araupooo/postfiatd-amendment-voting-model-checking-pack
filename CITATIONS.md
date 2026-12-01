# Source citations (grep-verified)

Every file:line citation in this pack was verified with `grep -n` (or a
direct read of the indicated range) on a local checkout of the pinned
postfiatd commit. No line number in this pack comes from a web fetch of a
raw file: raw-file fetches can serve different content than the pinned
commit, so they are never used as evidence for a line number.

Pinned commit: `0085a1ff885d6a446369cf73a4430f75af22be55`
Checked out at: `~/workspace/postfiatd-pin-0085a1f` (build-time verification;
see the pack README for the re-verification command)
Verification method: `git rev-parse HEAD` plus `grep -n` per citation below.

Amendment IDs in this pack are computed, not copied: an amendment ID is
`sha512Half(name)`, the first 32 bytes of SHA-512 over the ASCII name
(`src/libxrpl/protocol/Feature.cpp:266`). Verified in Python:
`hashlib.sha512(b"PF_AccountExclusion").hexdigest()[:64]` =
`56857392beadce1e4b0d754a91b73f1d053657af4fdd585455d4ffbcd5307be0`,
and `PF_ValidatorVoteTracking` =
`213d9785ef1c34bc0f99bf190299b814ae0563e047dc457c9cb53b6fc02d4b70`.

## The local table (AmendmentTable)

| # | Claim | Citation |
| --- | --- | --- |
| C1 | `AmendmentState`: vote defaults to `down`; `enabled` is a one-way switch ("once an amendment is enabled it can never be disabled"); `supported` flag; `name` possibly empty. No explicit "vetoed" boolean and no explicit "majority" state in the local table. | `src/xrpld/app/misc/detail/AmendmentTable.cpp:292-312` (struct at :292; vote :295; enabled :302; supported :305; name :308) |
| C2 | `AmendmentSet`: per-amendment vote counts, trusted-validation count, threshold. | `src/xrpld/app/misc/detail/AmendmentTable.cpp:314-323` |
| C3 | `computeThreshold`: pre-fix `max(1, floor(N * 204 / 256))`, post-fix `max(1, floor(N * 67 / 100))`, integer arithmetic, truncating. | `src/xrpld/app/misc/detail/AmendmentTable.cpp:326-341` |
| C4 | `passes()`: False when the amendment has no votes at all; pre-fix or single validator: `votes >= threshold`; post-fix with 2+ trusted validations: `votes > threshold` (strictly greater). Single-validator exception is deliberate ("otherwise it is not possible to gain majority"). | `src/xrpld/app/misc/detail/AmendmentTable.cpp:360-376` |
| C5 | Threshold ratios: pre-fix 204/256, post-fix 67/100. | `include/xrpl/protocol/SystemParameters.h:83,85` |
| C6 | Default majority hold is 2 weeks. | `include/xrpl/protocol/SystemParameters.h:88` |
| C7 | Vote records expire 24h after the validator's last validation (`expiresAfter = 24h`); expiry is evaluated lazily inside `recordVotes`, against the round's close time. | `src/xrpld/app/misc/detail/AmendmentTable.cpp:172-174` |
| C8 | `TrustedVotes::trustChanged`: rebuilds the record set, preserving stored votes of validators that remain trusted, dropping votes of validators that leave; new validators start with no votes. | `src/xrpld/app/misc/detail/AmendmentTable.cpp:120-165` |
| C9 | `TrustedVotes::recordVotes`: a validation's votes REPLACE the stored votes for that validator, only if the signer is trusted; untrusted validations are ignored; a validation with no `sfAmendments` field clears that validator's stored up-votes; expired records (closeTime > timeout) are cleared. | `src/xrpld/app/misc/detail/AmendmentTable.cpp:153-256` |
| C10 | `getVotes`: a validator counts toward the denominator only while its timeout is set; votes are summed from live records only. | `src/xrpld/app/misc/detail/AmendmentTable.cpp:267-283` |
| C11 | Constructor: `[amendments]` / `[veto_amendments]` config sections are parsed and persisted to `wallet.db` only on first run; if the `FeatureVotes` table already exists, config sections are ignored in favour of the DB; persisted votes are then re-read from the DB, and a persisted vote never changes an obsolete amendment's vote (`:655-657` down-vote branch, `:668-669` up-vote branch). | `src/xrpld/app/misc/detail/AmendmentTable.cpp:537-673` (config-ignored branch :587-603; DB re-read :622-640; obsolete guards :655-657, :668-669) |
| C12 | `veto()`: succeeds only if current vote is `up`; sets `down` and persists. Returns False otherwise. | `src/xrpld/app/misc/detail/AmendmentTable.cpp:736-746` |
| C13 | `unVeto()`: succeeds only if the entry exists and current vote is `down`; sets `up` and persists. | `src/xrpld/app/misc/detail/AmendmentTable.cpp:749-759` |
| C14 | `enable()`: False if already enabled; otherwise sets `enabled = true`; enabling an unsupported amendment logs an error and sets `unsupportedEnabled_ = true`. | `src/xrpld/app/misc/detail/AmendmentTable.cpp:762-780` |
| C15 | `doValidation`: returns the sorted list of amendments that are supported AND voted up AND not already enabled. | `src/xrpld/app/misc/detail/AmendmentTable.cpp:813-838` |
| C16 | `getDesired`: same as `doValidation({})`. | `src/xrpld/app/misc/detail/AmendmentTable.cpp:840-845` |
| C17 | `doVoting`: one action per amendment per round; skips already-enabled amendments; got-majority branch, then lost-majority branch, then enable branch (branch order is load-bearing: lost-majority is checked before enable). Enable requires ledger majority AND `majorityTime + majorityTime_ <= closeTime` AND local vote `up`. Stashes `lastVote_` for RPC reporting. | `src/xrpld/app/misc/detail/AmendmentTable.cpp:847-942` (skip :874-879; got :900-908; lost :910-917; enable :918-924; `lastVote_` :939) |
| C18 | `needValidatedLedger`: the table only processes validated ledgers that cross a 256-boundary. | `src/xrpld/app/misc/detail/AmendmentTable.cpp:944-951` |
| C19 | `doValidatedLedger`: enables every amendment in the validated ledger's enabled set; recomputes `firstUnsupportedExpected_` from scratch as the earliest majority CloseTime among unenabled, unsupported amendments, plus the local hold. | `src/xrpld/app/misc/detail/AmendmentTable.cpp:955-990` |
| C20 | `persistVote` (vote persistence to `wallet.db`). | `src/xrpld/app/misc/detail/AmendmentTable.cpp:723-733` |
| C21 | `doVoting` wrapper: passes `parentCloseTime()`, the enabled set and majority map from the last closed ledger; injects one `ttAMENDMENT` pseudo-transaction per action into the next ledger's transaction set, with `sfFlags` set to the action (omitted for enable). | `src/xrpld/app/misc/AmendmentTable.h:148-190` |

## Registration and features

| # | Claim | Citation |
| --- | --- | --- |
| C22 | `registerFeature`: an amendment ID is `sha512Half(name)`; a supported amendment may be up-voted ("Must be supported to be up-voted"). | `src/libxrpl/protocol/Feature.cpp:250-266` |
| C23 | All registrations come from `features.macro`, included at `Feature.cpp:440`. | `src/libxrpl/protocol/Feature.cpp:440` |
| C24 | `PF_AccountExclusion` and `PF_ValidatorVoteTracking`: both `Supported::yes, VoteBehavior::DefaultNo`. | `include/xrpl/protocol/detail/features.macro:45-46` |
| C25 | `AmendmentMajorityCalc` (the fix amendment): `Supported::yes, VoteBehavior::DefaultYes`. | `include/xrpl/protocol/detail/features.macro:104` |
| C26 | `AmendmentVote` enum: `obsolete = -1, up = 0, down = 1` (unintuitive by design, "for historical reasons"). | `src/xrpld/app/rdb/Wallet.h:150` |

## The ledger layer (Change)

| # | Claim | Citation |
| --- | --- | --- |
| C27 | `applyAmendment`: a pseudo-transaction for an already-enabled amendment returns `tefALREADY`. | `src/xrpld/app/tx/detail/Change.cpp:303-306` |
| C28 | Both flags set returns `temINVALID_FLAG`. | `src/xrpld/app/tx/detail/Change.cpp:311-313` |
| C29 | Duplicate `tfGotMajority` (already in `Majorities`) returns `tefALREADY` and does not duplicate the entry or reset its CloseTime. The majority array is rebuilt from the old array, passing through every entry except the matching amendment (`:315-333`). | `src/xrpld/app/tx/detail/Change.cpp:315-326` |
| C30 | `tfLostMajority` for an amendment with no recorded majority returns `tefALREADY`; otherwise removes exactly that amendment's entry from the rebuilt majority array. | `src/xrpld/app/tx/detail/Change.cpp:315-338` |
| C31 | `tfGotMajority` (new): appends `{Amendment, CloseTime = parentCloseTime}` to `Majorities`; an unsupported majority only logs a warning. | `src/xrpld/app/tx/detail/Change.cpp:340-351` |
| C32 | No flags (enable): appends the amendment to `sfAmendments`, calls `AmendmentTable::enable()`, and blocks the node if unsupported. The rebuilt majority array omits the matching amendment, so enabling REMOVES that amendment's recorded majority entry; if the array becomes empty the `sfMajorities` field is removed. No code path removes an entry from `sfAmendments` itself. | `src/xrpld/app/tx/detail/Change.cpp:352-377` (enable :352-371; rebuild omits the match :315-333; empty-array field removal :374-375) |
| C33 | When the majority array becomes empty, the `sfMajorities` field is removed entirely. | `src/xrpld/app/tx/detail/Change.cpp:374-377` |
| C34 | `tfGotMajority = 0x00010000`, `tfLostMajority = 0x00020000`. | `include/xrpl/protocol/TxFlags.h:128-129` |

## Consensus, ledgers, and clocks

| # | Claim | Citation |
| --- | --- | --- |
| C35 | `FLAG_LEDGER_INTERVAL = 256`. | `src/xrpld/app/ledger/Ledger.h:426` |
| C36 | `isFlagLedger()`: `seq % 256 == 0`; `isVotingLedger()`: `(seq + 1) % 256 == 0`. | `src/xrpld/app/ledger/Ledger.cpp:970-985` |
| C37 | Quorum gate: the amendment round runs only when the previous ledger is a flag ledger AND the trusted validations for it number at least `quorum()`; validations are negative-UNL-filtered first. | `src/xrpld/app/consensus/RCLConsensus.cpp:364-376` |
| C38 | Votes are attached to validations as `sfAmendments` only on voting ledgers, from `doValidation`. | `src/xrpld/app/consensus/RCLConsensus.cpp:900-914` |
| C39 | `getTrustedForLedger` returns only validations that are trusted, full, and for exactly that ledger sequence (`v.seq() == seq`). | `src/xrpld/consensus/Validations.h:1059-1075` |
| C40 | Validation staleness parameters: current 5 min after the ledger's close time (wall), 3 min after first observed (local), acceptable 3 min before close (early); a validation set expires after 10 min; freshness threshold 20 s. | `src/xrpld/consensus/Validations.h:40-120` (`validationCURRENT_WALL` :56, `validationCURRENT_LOCAL` :64, `validationCURRENT_EARLY` :71, `validationSET_EXPIRES` :79, `validationFRESHNESS` :89) |
| C41 | `getEnabledAmendments`: the `sfAmendments` field of the ledger `Amendments` object. | `src/libxrpl/ledger/View.cpp:1000-1014` |
| C42 | `getMajorityAmendments`: the `sfMajorities` array as amendment -> CloseTime. | `src/libxrpl/ledger/View.cpp:1017-1037`; type `include/xrpl/ledger/View.h:492` |
| C43 | Hold config `[amendment_majority_time]`: units `minutes|hours|days|weeks`; values below 15 minutes are rejected. | `src/xrpld/core/detail/Config.cpp:872-899` (floor :897-899); default `src/xrpld/core/Config.h:248` |
| C44 | On a validated ledger whose enabled set contains an unsupported amendment, the node enters the amendment-blocked state. | `src/xrpld/app/ledger/detail/LedgerMaster.cpp:311-317` |
| C45 | Genesis: on a fresh chain, `getDesired()` is enabled (every supported, un-vetoed amendment). | `src/xrpld/app/main/Application.cpp:1769-1772` |
| C46 | Ripple epoch offset is 946684800 seconds (2000-01-01 vs 1970-01-01). | `include/xrpl/basics/chrono.h:47-59` (static_assert :59) |
| C47 | `quorum()`: minimum number of validations for a ledger to be fully validated. | `src/xrpld/app/misc/ValidatorList.h:506-511` |

## Unit-test harness (traced, not built)

| # | Claim | Citation |
| --- | --- | --- |
| C48 | `doRound` vote encoding: validator `i` (1-based) votes yes iff `nVotes >= i` when the fix is enabled, else `nVotes > i`. | `src/test/app/AmendmentTable_test.cpp:520-610` (encoding :548-553; action application :580-606) |
| C49 | `testDetectMajority`: 16 validators, 2-week hold, majority expected first at `i = 13` ("13/16 = 0.8125 => > 80%"), enable at week 15. | `src/test/app/AmendmentTable_test.cpp:837-905` |
| C50 | `testLostMajority`: 16 validators, 8-week hold, majority held while votes are 13/16 or more, lost at 12/16 ("13/16 = 0.8125 => > 80%", "12/16 = 0.75 => < 80%"). | `src/test/app/AmendmentTable_test.cpp:905-983` |
| C51 | `testChangedUNL`: UNL change mid-vote; only runs with the fix enabled. | `src/test/app/AmendmentTable_test.cpp:985-1146` |
| C52 | `testValidatorFlapping`: 11 validators, one flapping every 23h vs 25h; 23h flapping lets the amendment go live, 25h does not; only runs with the fix enabled. | `src/test/app/AmendmentTable_test.cpp:1146-1245` |
| C53 | `run()`: every feature test runs twice -- once without the fix (`all - fixMajorityCalc`) and once with it (`all`) -- with the SAME expectations. | `src/test/app/AmendmentTable_test.cpp:1288-1304` |

## How to re-verify any citation

```sh
cd ~/workspace/postfiatd-pin-0085a1f   # or any checkout of the pinned commit
git rev-parse HEAD   # must print 0085a1ff885d6a446369cf73a4430f75af22be55
grep -n "passes(uint256" src/xrpld/app/misc/detail/AmendmentTable.cpp
grep -n "tfGotMajority" include/xrpl/protocol/TxFlags.h
sed -n '837,905p' src/test/app/AmendmentTable_test.cpp
```
