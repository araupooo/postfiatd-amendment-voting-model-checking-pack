"""Mutation tests: deliberately broken implementations must FAIL the pipeline.

Each test monkey-patches one behaviour in the explorer, runs
``explorer.main()`` into a fresh temp directory, and asserts the pipeline
exits non-zero with the expected invariant/failure marker in its log. A
mutation that still exits 0 means the fail-closed wiring is broken, and
this script exits non-zero.

Mutations (each targets one of the repaired checks):
  1. hold_ignored -- the node hold is forced to zero, so enable is
     emitted before t0 + hold. Must trip INV-NO-EARLY-ENABLE.
  2. validation_exclusion_broken -- doValidation ignores the enabled set
     and keeps emitting an enabled amendment. Must trip
     INV-VALIDATION-EXCLUDES-ENABLED.
  3. enable_keeps_majority -- the old (pre-repair) enable behaviour that
     leaves the recorded majority in place. Must trip
     INV-ENABLE-CLEARS-MAJORITY.
  4. threshold_wrong -- computeThreshold is off by one, so the count
     sweep disagrees with the source formula. Must produce formula
     failures.

Usage: python3 scripts/mutation_tests.py   (run from the pack directory)
Writes nothing into the pack; every explorer run goes to a temp dir that
is removed afterwards. Exit 0 iff every mutation is detected (non-zero
pipeline exit with the expected marker); exit 1 otherwise.
"""

from __future__ import annotations

import contextlib
import io
import shutil
import sys
import tempfile
from pathlib import Path

# Never write interpreter bytecode into the pack, including when this
# script is run standalone (run_all.sh also exports PYTHONDONTWRITEBYTECODE).
sys.dont_write_bytecode = True

PACK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACK / "model"))

import explorer  # noqa: E402
from amendment_model import TES_SUCCESS, VOTE_UP  # noqa: E402


def _run_main_mutated() -> tuple[int, str]:
    """Run explorer.main() into a fresh temp dir; return (exit code, log)."""
    tmp = tempfile.mkdtemp(prefix="amendment-model-mutation.")
    try:
        old_argv = sys.argv
        sys.argv = ["explorer.py", tmp]
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = explorer.main()
        finally:
            sys.argv = old_argv
        return rc, buf.getvalue()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _test_hold_ignored() -> tuple[int, str]:
    """Force the node hold to zero (enable ignores the hold)."""
    orig = explorer.AmendmentTable

    class ZeroHoldTable(orig):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.majority_time = 0

    explorer.AmendmentTable = ZeroHoldTable
    try:
        return _run_main_mutated()
    finally:
        explorer.AmendmentTable = orig


def _test_validation_exclusion_broken() -> tuple[int, str]:
    """doValidation keeps emitting enabled amendments."""
    orig = explorer.AmendmentTable

    class NoExclusionTable(orig):
        def do_validation(self, enabled):
            # Broken: ignore the enabled set entirely.
            return sorted(
                a for a, s in self.table.items()
                if s.supported and s.vote == VOTE_UP
            )

    explorer.AmendmentTable = NoExclusionTable
    try:
        return _run_main_mutated()
    finally:
        explorer.AmendmentTable = orig


def _test_enable_keeps_majority() -> tuple[int, str]:
    """Restore the old (pre-repair) enable behaviour: the recorded
    majority entry survives the enable."""
    orig_apply = explorer.apply_amendment

    def broken_apply(ledger, amendment, flags, parent_close_time,
                     is_supported):
        result, signals = orig_apply(
            ledger, amendment, flags, parent_close_time, is_supported
        )
        if flags == 0 and result == TES_SUCCESS:
            # Old buggy behaviour: leave a majority entry in place.
            ledger.majorities.setdefault(amendment, parent_close_time)
        return result, signals

    explorer.apply_amendment = broken_apply
    try:
        return _run_main_mutated()
    finally:
        explorer.apply_amendment = orig_apply


def _test_threshold_wrong() -> tuple[int, str]:
    """computeThreshold off by one: the count sweep must fail."""
    orig = explorer.compute_threshold
    explorer.compute_threshold = lambda n, fix: orig(n, fix) + 1
    try:
        return _run_main_mutated()
    finally:
        explorer.compute_threshold = orig


TESTS = [
    ("hold_ignored (INV-NO-EARLY-ENABLE)", _test_hold_ignored,
     "INV-NO-EARLY-ENABLE"),
    ("validation_exclusion_broken (INV-VALIDATION-EXCLUDES-ENABLED)",
     _test_validation_exclusion_broken,
     "INV-VALIDATION-EXCLUDES-ENABLED"),
    ("enable_keeps_majority (INV-ENABLE-CLEARS-MAJORITY)",
     _test_enable_keeps_majority, "INV-ENABLE-CLEARS-MAJORITY"),
    ("threshold_wrong (count-sweep formula failure)", _test_threshold_wrong,
     "FAILURE: "),
]


def main() -> int:
    print("mutation tests: each broken implementation must FAIL the pipeline")
    failures = 0
    for name, fn, marker in TESTS:
        rc, log = fn()
        detected = rc != 0 and marker in log
        print(f"  {name}: pipeline exit={rc} "
              f"marker {'found' if marker in log else 'MISSING'} "
              f"-> {'DETECTED' if detected else 'NOT DETECTED (FAIL)'}")
        if not detected:
            failures += 1
    if failures:
        print(f"mutation tests: FAILED -- {failures} mutation(s) not detected")
        return 1
    print("mutation tests: PASSED -- all 4 broken implementations fail "
          "the pipeline (non-zero exit)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
