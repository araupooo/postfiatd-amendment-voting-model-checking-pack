"""Executable model of the postfiatd amendment lifecycle.

Faithful re-implementation, in Python 3 standard library only, of the
amendment state machine as implemented in postfiatd at the pinned commit
(see CITATIONS.md for every file:line mapping, all verified with grep -n
on the local checkout of the pinned commit).

Modelled layers
---------------
1. The per-node AmendmentTable: local vote intent (up / down / obsolete),
   supported flag, one-way enabled flag, and the trusted-vote tally
   (TrustedVotes + AmendmentSet).
2. The consensus layer: votes ride on validations as an up-vote list only;
   doVoting runs once per flag ledger and only when trusted validations
   number at least quorum(); it emits at most one ttAMENDMENT
   pseudo-transaction per amendment per round.
3. The ledger Amendments object: the recorded majority array (with the
   CloseTime of first majority) and the enabled set. Applied by
   Change::applyAmendment.

Abstractions (stated, not hidden)
---------------------------------
* Time is discrete and measured in integer Ripple-epoch seconds (seconds
  since 2000-01-01 00:00:00 UTC). One model round is one flag ledger;
  non-flag ledgers never change amendment state (needValidatedLedger), so
  they are not modelled as separate steps. A round's close time is the
  parent close time of the flag ledger, i.e. the voting ledger's close
  time -- exactly the value the implementation uses as the recorded
  majority CloseTime.
* The flag-ledger cadence (every 256th ledger) is abstracted to "one round
  per flag ledger"; the round spacing in seconds is a parameter
  (default 1 week, matching the unit-test harness's weekly rounds).
* The model is single-proposer: the pseudo-transactions emitted by
  doVoting are the proposals of the modelled node (the flag-ledger
  proposer). The enable branch requires the proposer's own local vote to
  be up. What other nodes propose is out of scope except where the ledger
  layer is exercised directly (ledger_bfs in explorer.py), where any
  pseudo-transaction may be applied to the ledger object.
* Validation staleness (ValidationParms, minutes-scale) is out of scope:
  the explorer feeds only validations for the round's own ledger sequence,
  matching getTrustedForLedger's v.seq() == seq filter. The 24h
  TrustedVotes expiry IS modelled, because it changes tallies.
* Negative-UNL filtering is modelled as per-round exclusion from the
  validation set fed to doVoting: an excluded validator supplies no fresh
  validation that round. Its CACHED vote still counts until its 24h
  record expires (recordVotes reuses unexpired cached votes, and getVotes
  counts every record whose timeout is set -- AmendmentTable.cpp:240-258,
  267-284), so exclusion takes full effect only once the record has
  expired. With weekly rounds the record has expired by the next round,
  so the tally is exactly the reduced set; with sub-24h rounds a cached
  vote would still count. The filter itself is applied at the call site
  before doVoting (RCLConsensus.cpp:367-370).
* firstUnsupportedExpected_ / the server_info warning path is tracked in
  the model (do_validated_ledger) but no property depends on the warning
  text; the warning path is reported as MODEL-CHECKED in the claim index.
* Genesis behaviour (getDesired enables supported, un-vetoed amendments
  on a fresh chain) is NOT the explorer's start state: the explorer starts
  from a ledger where the subject amendment is unenabled, so the voting
  lifecycle is exercised. Genesis is documented as a scope note in the
  claim index.

Every transition in this file names the source lines it implements.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Constants (source: include/xrpl/protocol/SystemParameters.h:83-88)
# ---------------------------------------------------------------------------

RIPPLE_EPOCH_OFFSET = 946684800  # seconds; chrono.h:47-59
WEEK_SECONDS = 7 * 24 * 3600
DAY_SECONDS = 24 * 3600
HOUR_SECONDS = 3600
VOTE_EXPIRY_SECONDS = 24 * HOUR_SECONDS  # AmendmentTable.cpp:172-174
DEFAULT_HOLD_SECONDS = 2 * WEEK_SECONDS  # SystemParameters.h:88
MIN_HOLD_SECONDS = 15 * 60  # Config.cpp:897-899 (values below 15 min rejected)
FLAG_LEDGER_INTERVAL = 256  # Ledger.h:426

# Pseudo-transaction flags (TxFlags.h:128-129)
TF_GOT_MAJORITY = 0x00010000
TF_LOST_MAJORITY = 0x00020000

# applyAmendment result codes (Change.cpp:286-380)
TES_SUCCESS = "tesSUCCESS"
TEF_ALREADY = "tefALREADY"
TEM_INVALID_FLAG = "temINVALID_FLAG"

# Local vote values (Wallet.h:150: obsolete = -1, up = 0, down = 1)
VOTE_OBSOLETE = "obsolete"
VOTE_UP = "up"
VOTE_DOWN = "down"


def sha512_half(name: str) -> str:
    """Amendment ID = first 32 bytes of SHA-512 over the ASCII name.

    Source: Feature.cpp:250-266 (registerFeature; sha512Half at :266).
    """
    return hashlib.sha512(name.encode("ascii")).digest()[:32].hex()


# Amendment IDs of the two PostFiat amendments in this tree, computed by
# sha512_half (features.macro:45-46; both Supported::yes, DefaultNo).
AMENDMENT_PF_ACCOUNT_EXCLUSION = sha512_half("PF_AccountExclusion")
AMENDMENT_PF_VALIDATOR_VOTE_TRACKING = sha512_half("PF_ValidatorVoteTracking")
# The fix amendment (features.macro:104; DefaultYes).
AMENDMENT_MAJORITY_CALC = sha512_half("AmendmentMajorityCalc")


# ---------------------------------------------------------------------------
# Quorum / threshold (AmendmentTable.cpp:326-341 computeThreshold, :360-376)
# ---------------------------------------------------------------------------

def compute_threshold(n_trusted: int, fix_enabled: bool) -> int:
    """Threshold = max(1, floor(N * ratio)).

    Pre-fix ratio 204/256, post-fix ratio 67/100 (SystemParameters.h:83,85).
    Integer arithmetic, truncating -- exactly as in the C++ code.
    """
    if fix_enabled:
        return max(1, (n_trusted * 67) // 100)
    return max(1, (n_trusted * 204) // 256)


def passes(votes: int | None, n_trusted: int, fix_enabled: bool) -> bool:
    """AmendmentSet::passes (AmendmentTable.cpp:360-376).

    votes is None when the amendment has no recorded votes at all (the
    amendment is absent from the votes map) -- passes() returns False even
    if the threshold is 1 (:365-367). Otherwise, pre-fix or single
    validator: votes >= threshold; post-fix with 2+ trusted validations:
    votes > threshold (strictly greater).
    """
    if votes is None:
        return False
    threshold = compute_threshold(n_trusted, fix_enabled)
    if (not fix_enabled) or n_trusted == 1:
        return votes >= threshold
    return votes > threshold


# ---------------------------------------------------------------------------
# TrustedVotes (AmendmentTable.cpp:78-290)
# ---------------------------------------------------------------------------

@dataclass
class ValidatorRecord:
    """One trusted validator's cached votes (AmendmentTable.cpp:104-118)."""

    up_votes: frozenset = frozenset()
    timeout: int | None = None  # Ripple-epoch seconds; None = no record


class TrustedVotes:
    """Recorded votes of trusted validators, with 24h expiry.

    recordVotes (:221-256): a validation's votes REPLACE the stored votes
    for that validator, but only if the signer is trusted (:245-249);
    untrusted validations are ignored. Afterwards, any record whose
    timeout has passed (closeTime > timeout) is cleared. A validation
    with no sfAmendments field clears that validator's stored up-votes
    (:236-244) -- absence of a vote is a vote-down, not missing data.
    """

    def __init__(self, trusted: list[str]):
        self.records: dict[str, ValidatorRecord] = {
            v: ValidatorRecord() for v in trusted
        }

    def trust_changed(self, new_trusted: list[str]) -> None:
        """trustChanged (:137-165): rebuild the record set, preserving the
        stored votes of validators that remain trusted and dropping the
        votes of validators that leave the trust set; new validators start
        with no votes."""
        self.records = {
            v: self.records.get(v, ValidatorRecord())
            for v in new_trusted
        }

    def record_votes(
        self,
        validations: list[tuple[str, frozenset]],
        close_time: int,
    ) -> None:
        new_timeout = close_time + VOTE_EXPIRY_SECONDS
        for validator, up_votes in validations:
            rec = self.records.get(validator)
            if rec is None:
                continue  # untrusted validation: ignored (:245-249)
            self.records[validator] = ValidatorRecord(
                up_votes=frozenset(up_votes), timeout=new_timeout
            )
        for validator, rec in list(self.records.items()):
            if rec.timeout is not None and close_time > rec.timeout:
                self.records[validator] = ValidatorRecord()

    def get_votes(self) -> tuple[int, dict[str, int]]:
        """getVotes (:259-283): (trusted validations with a live record,
        per-amendment up-vote counts). A validator counts toward the
        denominator only while its timeout is set."""
        available = 0
        counts: dict[str, int] = {}
        for rec in self.records.values():
            if rec.timeout is not None:
                available += 1
            for amendment in rec.up_votes:
                counts[amendment] = counts.get(amendment, 0) + 1
        return available, counts


# ---------------------------------------------------------------------------
# Local amendment state (AmendmentTable.cpp:292-312)
# ---------------------------------------------------------------------------

@dataclass
class AmendmentState:
    """One entry of AmendmentTableImpl::amendmentMap_.

    vote: up / down / obsolete (default down, :294). enabled: one-way
    switch, "once an amendment is enabled it can never be disabled, but
    it can be superseded by a subsequent amendment" (:303-312).
    supported: this build has code support. There is NO explicit "vetoed"
    boolean and NO explicit "majority" state in the local table: veto is
    vote == down, and majority is ledger state.
    """

    vote: str = VOTE_DOWN
    enabled: bool = False
    supported: bool = False
    name: str = ""


# ---------------------------------------------------------------------------
# Ledger Amendments object (Change.cpp:286-380; View.cpp:1000-1037)
# ---------------------------------------------------------------------------

@dataclass
class LedgerAmendments:
    """The ledger Amendments object (keylet::amendments()).

    enabled: sfAmendments field. majorities: amendment -> CloseTime of
    first majority (sfMajorities array entries carry sfAmendment and
    sfCloseTime). The CloseTime recorded is the parent close time of the
    flag ledger (Change.cpp:344-346), i.e. the voting ledger's close time.
    """

    enabled: set = field(default_factory=set)
    majorities: dict = field(default_factory=dict)  # amendment -> closeTime

    def copy(self) -> "LedgerAmendments":
        return LedgerAmendments(set(self.enabled), dict(self.majorities))


def apply_amendment(
    ledger: LedgerAmendments,
    amendment: str,
    flags: int,
    parent_close_time: int,
    is_supported: bool,
) -> tuple[str, dict]:
    """Change::applyAmendment (Change.cpp:286-380).

    Returns (result_code, signals) where signals may contain
    "warn_unsupported_majority" (:347-351) and "blocked_unsupported_enable"
    (:366-370). The ledger object is mutated in place on success.
    """
    if amendment in ledger.enabled:
        return TEF_ALREADY, {}  # :303-306
    got = bool(flags & TF_GOT_MAJORITY)
    lost = bool(flags & TF_LOST_MAJORITY)
    if got and lost:
        return TEM_INVALID_FLAG, {}  # :311-313
    signals: dict = {}
    if got:
        if amendment in ledger.majorities:
            return TEF_ALREADY, {}  # :326 (duplicate got majority)
        ledger.majorities[amendment] = parent_close_time  # :340-351
        if not is_supported:
            signals["warn_unsupported_majority"] = True  # :347-351
        return TES_SUCCESS, signals
    if lost:
        if amendment not in ledger.majorities:
            return TEF_ALREADY, {}  # :336-338 (lost without majority)
        del ledger.majorities[amendment]  # :315-338 rebuild, entry dropped
        return TES_SUCCESS, signals
    # No flags: enable (:352-371). The majority array is rebuilt omitting
    # the matching amendment (:315-333) and stored (:374-377), so enabling
    # REMOVES that amendment's recorded majority entry; if it was the last
    # one, the sfMajorities field is removed entirely (:374-375). No code
    # path removes an entry from sfAmendments itself; enable only appends.
    ledger.enabled.add(amendment)
    ledger.majorities.pop(amendment, None)
    if not is_supported:
        signals["blocked_unsupported_enable"] = True  # :366-370
    return TES_SUCCESS, signals


# ---------------------------------------------------------------------------
# The node: AmendmentTableImpl (AmendmentTable.cpp:847-942 doVoting, etc.)
# ---------------------------------------------------------------------------

class AmendmentTable:
    """The modelled node.

    Parameters:
      fix_enabled: whether AmendmentMajorityCalc is enabled (features.macro:104,
        DefaultYes, so True on a fresh chain).
      majority_time: the per-node hold (default 2 weeks, SystemParameters.h:88;
        floor 15 minutes, Config.cpp:897-899).
      quorum: minimum number of trusted validations for the voting ledger
        below which doVoting is not called at all (RCLConsensus.cpp:371).
        The wrapper's quorum gate lives in RCLConsensus, not in the table;
        the explorer enforces it at the call site (round()).
    """

    def __init__(
        self,
        trusted_validators: list[str],
        fix_enabled: bool = True,
        majority_time: int = DEFAULT_HOLD_SECONDS,
        quorum: int = 1,
    ):
        self.fix_enabled = fix_enabled
        self.majority_time = majority_time
        self.quorum = quorum
        self.table: dict[str, AmendmentState] = {}
        self.trusted_votes = TrustedVotes(trusted_validators)
        self.trusted_validators = list(trusted_validators)
        self.unsupported_enabled = False  # :771-778
        self.first_unsupported_expected: int | None = None  # :971-988
        self.last_vote: dict | None = None  # :939 (stale-by-construction snapshot)

    # -- registration / local vote transitions ---------------------------
    def register(self, amendment: str, name: str, supported: bool,
                 vote: str) -> None:
        """Registration (Feature.cpp:250-266; constructor :537-640).
        A supported amendment may be up-voted; DefaultYes -> up,
        DefaultNo -> down, Obsolete -> obsolete."""
        self.table[amendment] = AmendmentState(
            vote=vote, enabled=False, supported=supported, name=name
        )

    def veto(self, amendment: str) -> bool:
        """veto (:736-746): succeeds only if current vote is up; sets down
        and persists. Returns False otherwise (already down, or obsolete)."""
        state = self.table.setdefault(amendment, AmendmentState())
        if state.vote != VOTE_UP:
            return False
        state.vote = VOTE_DOWN
        return True

    def unveto(self, amendment: str) -> bool:
        """unVeto (:749-759): succeeds only if the entry exists and the
        current vote is down; sets up. Returns False otherwise."""
        state = self.table.get(amendment)
        if state is None or state.vote != VOTE_DOWN:
            return False
        state.vote = VOTE_UP
        return True

    def enable_local(self, amendment: str) -> bool:
        """enable (:762-780): False if already enabled; otherwise sets
        enabled = True. Enabling an unsupported amendment sets
        unsupportedEnabled_ (:771-778)."""
        state = self.table.setdefault(amendment, AmendmentState())
        if state.enabled:
            return False
        state.enabled = True
        if not state.supported:
            self.unsupported_enabled = True
        return True

    # -- vote emission ----------------------------------------------------
    def do_validation(self, enabled: set) -> list[str]:
        """doValidation (:813-838): sorted list of amendments that are
        supported AND voted up AND not already enabled. Attached to the
        node's validation as sfAmendments only on voting ledgers
        (RCLConsensus.cpp:900-914). A validation carries no explicit
        'vote down': absence means 'not voting for it'."""
        out = [
            a for a, s in self.table.items()
            if s.supported and s.vote == VOTE_UP and a not in enabled
        ]
        return sorted(out)

    def get_desired(self) -> list[str]:
        """getDesired (:840-845): same as doValidation({}); used only for
        the genesis ledger (Application.cpp:1769-1772)."""
        return self.do_validation(set())

    # -- the voting round ---------------------------------------------------
    def do_voting(
        self,
        close_time: int,
        enabled: set,
        majority: dict,
        validations: list[tuple[str, frozenset]],
    ) -> dict[str, int]:
        """doVoting (:847-942). Returns {amendment: action} where action is
        0 (enable), TF_GOT_MAJORITY, or TF_LOST_MAJORITY. Exactly one
        action per amendment per round. Branch order is load-bearing
        (:900-924): got-majority, then lost-majority, then enable. The
        lost-majority branch is checked FIRST, so a majority lost in the
        very flag round where the hold expires is lost, not enabled.
        The caller (round()) enforces the quorum gate: this method is only
        invoked when len(validations) >= quorum (RCLConsensus.cpp:364-376).
        """
        self.trusted_votes.record_votes(validations, close_time)
        n_trusted, counts = self.trusted_votes.get_votes()
        actions: dict[str, int] = {}
        for amendment, state in self.table.items():
            if amendment in enabled:
                continue  # :874-879: enabled amendments are never re-voted on
            has_val_majority = passes(
                counts.get(amendment), n_trusted, self.fix_enabled
            )
            majority_time = majority.get(amendment)
            has_ledger_majority = majority_time is not None
            if (
                has_val_majority
                and not has_ledger_majority
                and state.vote == VOTE_UP
            ):
                actions[amendment] = TF_GOT_MAJORITY  # :900-908
            elif not has_val_majority and has_ledger_majority:
                # No local-vote check here: a vetoing node still proposes
                # lost-majority when the network majority disappears.
                actions[amendment] = TF_LOST_MAJORITY  # :910-917
            elif (
                has_ledger_majority
                and (majority_time + self.majority_time <= close_time)
                and state.vote == VOTE_UP
            ):
                actions[amendment] = 0  # :918-924 enable
            # Otherwise: holding majority and waiting, or no majority.
        # Stash for reporting (:939); stale by construction between flag
        # ledgers -- never a live vote count.
        self.last_vote = {
            "trusted": n_trusted,
            "threshold": compute_threshold(n_trusted, self.fix_enabled),
            "counts": dict(counts),
        }
        return actions

    def do_validated_ledger(
        self, enabled: set, majority: dict
    ) -> None:
        """doValidatedLedger (:955-990). Enables every amendment in the
        validated ledger's enabled set, then recomputes
        firstUnsupportedExpected_ from scratch: the earliest majority
        CloseTime among amendments that are not enabled and not supported,
        plus the local hold (:971-988)."""
        for amendment in enabled:
            self.enable_local(amendment)
        self.first_unsupported_expected = None
        for amendment, when in majority.items():
            state = self.table.setdefault(amendment, AmendmentState())
            if state.enabled:
                continue
            if not state.supported:
                if (
                    self.first_unsupported_expected is None
                    or self.first_unsupported_expected > when
                ):
                    self.first_unsupported_expected = when
        if self.first_unsupported_expected is not None:
            self.first_unsupported_expected += self.majority_time


# ---------------------------------------------------------------------------
# One flag-ledger round, wiring the three layers together
# ---------------------------------------------------------------------------

@dataclass
class RoundResult:
    close_time: int
    quorum_met: bool
    actions: dict  # amendment -> action flag
    apply_results: dict  # amendment -> (result code, signals)
    validation_votes: list  # this node's emitted sfAmendments list


def run_round(
    node: AmendmentTable,
    ledger: LedgerAmendments,
    close_time: int,
    validations: list[tuple[str, frozenset]],
) -> RoundResult:
    """One flag-ledger round, as wired by RCLConsensus + the wrappers.

    1. Quorum gate (RCLConsensus.cpp:364-376): doVoting runs only when
       trusted validations for the voting ledger number at least quorum().
       The validations fed in are already negative-UNL-filtered
       (:367-370) and are for exactly this ledger sequence
       (getTrustedForLedger, Validations.h:1059-1075).
    2. doVoting (AmendmentTable.h:148-190 wrapper) emits at most one
       pseudo-transaction per amendment, injected into the next ledger's
       transaction set with sfFlags set to the action (omitted for enable).
    3. Each pseudo-transaction applies via Change::applyAmendment against
       the ledger Amendments object; the recorded majority CloseTime is the
       parent close time of the flag ledger (view().parentCloseTime(),
       Change.cpp:344-346) -- here, the round's close time.
    4. The validated flag ledger is then processed by doValidatedLedger
       (AmendmentTable.cpp:955-990), which enables locally and recomputes
       the unsupported-majority warning time.
    """
    our_votes = node.do_validation(set(ledger.enabled))
    if len(validations) < node.quorum:
        return RoundResult(close_time, False, {}, {}, our_votes)
    actions = node.do_voting(
        close_time, set(ledger.enabled), dict(ledger.majorities), validations
    )
    apply_results: dict[str, tuple] = {}
    for amendment, action in actions.items():
        state = node.table.get(amendment)
        supported = bool(state and state.supported)
        result = apply_amendment(
            ledger, amendment, action, close_time, supported
        )
        apply_results[amendment] = result
    node.do_validated_ledger(set(ledger.enabled), dict(ledger.majorities))
    return RoundResult(close_time, True, actions, apply_results, our_votes)


def quorum_gate_validations(n_trusted_validations: int, quorum: int) -> bool:
    """The RCLConsensus gate (RCLConsensus.cpp:371): the amendment round
    runs only if trusted validations number at least quorum()."""
    return n_trusted_validations >= quorum
