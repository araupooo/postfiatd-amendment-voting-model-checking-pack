#!/bin/bash
# Run the full model-checking pipeline end to end:
#   explorer (count sweep, both BFS runs, flapping simulation, harness
#   trace, UNL scenario, hypothesis check, unsupported-amendment
#   assertions) -> unedited log saved to outputs/exploration.log ->
#   regenerate both SHA-256 manifests -> verify both manifests ->
#   mutation tests (deliberately broken implementations must FAIL).
# Usage: bash scripts/run_all.sh   (run from the pack directory)
# Exit code is non-zero if any step fails. The explorer itself exits
# non-zero on any property, formula, or scenario failure (fail closed:
# a passing exit means the properties passed, not merely that the
# explorer ran), and this script fails fast on that exit code instead
# of announcing success. The flapping / harness-trace expectation
# mismatches are recorded diagnostics about the pinned tree's test
# expectations (finding F1), not model property failures, and do not
# affect the exit code.
#
# The whole run is also written to outputs/run_all_console.txt (excluded
# from both manifests -- it contains the run's own output) and printed to
# the terminal. The transcript is produced by piping main() through tee
# (not by exec + process substitution, which can hang the shell at exit
# waiting for the tee process).
#
# Determinism note: every generated file is deterministic (no timestamps,
# no randomness, no absolute paths in output; PYTHONHASHSEED=0 below and
# sorted iteration everywhere), so the manifests verify both before and
# after a run.
set -euo pipefail

# Never write interpreter bytecode into the repo; fix hash seed so
# output does not depend on interpreter hash randomisation.
export PYTHONDONTWRITEBYTECODE=1
export PYTHONHASHSEED=0

PACK="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PACK"

mkdir -p outputs/traces

main() {
    echo "=== postfiatd amendment voting model-checking pack ==="
    echo "pack: . (relative path; absolute paths are never printed)"
    echo "python: $(python3 --version)"
    echo ""

    echo "--- 1. clear stale counterexample traces ---"
    rm -f outputs/traces/*.txt
    echo "cleared"
    echo ""

    echo "--- 2. run the explorer (unedited log -> outputs/exploration.log) ---"
    # Fail fast on the explorer's exit code: it exits non-zero on any
    # property, formula, or scenario failure. Capture it explicitly
    # (set -e would otherwise abort before the log is printed).
    set +e
    PYTHONHASHSEED=0 python3 model/explorer.py outputs > outputs/exploration.log 2>&1
    EXPLORER_EXIT=$?
    set -e
    echo "explorer exit code: $EXPLORER_EXIT"
    cat outputs/exploration.log
    if [ "$EXPLORER_EXIT" -ne 0 ]; then
        echo "explorer FAILED (exit $EXPLORER_EXIT); failing fast --"
        echo "no manifests regenerated, no success announced"
        return 1
    fi
    echo ""

    echo "--- 3. regenerate both manifests ---"
    bash "$PACK/scripts/make_manifests.sh"
    echo ""

    echo "--- 4. verify digests (root manifest + per-outputs manifest) ---"
    bash "$PACK/scripts/verify_digests.sh"
    echo ""

    echo "--- 5. mutation tests (broken implementations must FAIL) ---"
    PYTHONHASHSEED=0 python3 "$PACK/scripts/mutation_tests.py"
    echo ""
    echo "=== run_all.sh: ALL STEPS PASSED ==="
}

main "$@" 2>&1 | tee outputs/run_all_console.txt
