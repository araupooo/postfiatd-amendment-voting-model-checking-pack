#!/bin/bash
# Prove reproducibility: copy the pack to a fresh temp directory, wipe
# all generated outputs there, re-run the whole pipeline, and compare
# every regenerated file byte-for-byte against the originals.
#
# Phase 1b proves the fail-closed fix: the copied (committed) manifests
# are verified against the copied files BEFORE any output is wiped or
# regenerated, so a drifted committed state cannot acquire new matching
# digests and pass.
#
# Phase 2 proves the manifest carry-forward fix: the temp copy is made
# into a git checkout (git init) WITH a .git directory present, and the
# regenerated root manifest is diffed against the committed one. If
# make_manifests.sh leaked ./.git/* entries into the manifest (as a
# previous pack's did: +73 entries), this phase fails.
#
# Usage: bash scripts/clean_reproduce.sh   (run from the pack directory)
# The report is written to outputs/clean_reproduce.log (excluded from both
# manifests) and printed to the terminal. Exits non-zero on any mismatch.
# The temp copy is removed on exit.
set -euo pipefail

export PYTHONDONTWRITEBYTECODE=1
export PYTHONHASHSEED=0

PACK="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PACK"

main() {
    FAIL=0
    TMP="$(mktemp -d /tmp/amendment-model-repro.XXXXXX)"
    trap 'rm -rf "$TMP"' EXIT
    COPY="$TMP/pack"

    echo "=== clean_reproduce.sh: fresh-temp-copy reproducibility proof ==="
    echo "pack: . (relative path; absolute paths are never printed)"
    echo "temp copy: <mktemp dir>/pack"
    echo ""
    echo "--- 1. copy pack to temp dir ---"
    cp -r "$PACK" "$COPY"
    echo "copied"
    echo ""

    echo "--- 1b. verify the COMMITTED manifests before any regeneration ---"
    echo "The copied manifests must match the copied files as committed;"
    echo "a mismatch here means the committed state itself is inconsistent,"
    echo "and no regeneration may paper over it."
    if (cd "$COPY" && sh scripts/verify_digests.sh > /dev/null 2>&1); then
        echo "committed manifests verify (before regeneration)"
    else
        echo "FAILED: committed manifests do NOT verify before regeneration"
        FAIL=1
    fi
    echo ""

    echo "--- 2. wipe generated outputs in the temp copy ---"
    rm -f "$COPY/outputs/exploration.log" "$COPY/outputs/quorum_table.txt" \
          "$COPY/outputs/explorer_summary.json" \
          "$COPY/outputs/SHA256SUMS" "$COPY/outputs/run_all_console.txt" \
          "$COPY/outputs/clean_reproduce.log"
    rm -f "$COPY/outputs/traces/"*.txt
    rm -f "$COPY/SHA256SUMS"
    echo "wiped outputs/*, outputs/traces/*.txt, SHA256SUMS"
    echo ""

    echo "--- 3. re-run the whole pipeline in the temp copy ---"
    if (cd "$COPY" && bash scripts/run_all.sh > /dev/null 2>&1); then
        echo "run_all.sh in temp copy: exit 0"
    else
        echo "run_all.sh in temp copy: FAILED (non-zero exit)"
        FAIL=1
    fi
    echo ""

    echo "--- 4. byte-compare regenerated files against the originals ---"
    compare() {
        local rel="$1"
        if cmp -s "$PACK/$rel" "$COPY/$rel"; then
            echo "IDENTICAL $rel"
            echo "  SHA-256: $(sha256sum "$PACK/$rel" | awk '{print $1}')"
        else
            echo "MISMATCH $rel"
            FAIL=1
        fi
    }
    compare outputs/exploration.log
    compare outputs/quorum_table.txt
    compare outputs/explorer_summary.json
    for f in "$PACK/outputs/traces/"*.txt; do
        [ -e "$f" ] || continue
        compare "outputs/traces/$(basename "$f")"
    done
    echo ""

    echo "--- 5. regenerate the root manifest in the temp copy and diff ---"
    (cd "$COPY" && bash scripts/make_manifests.sh > /dev/null 2>&1)
    if cmp -s "$PACK/SHA256SUMS" "$COPY/SHA256SUMS"; then
        echo "IDENTICAL SHA256SUMS (root manifest)"
    else
        echo "MISMATCH SHA256SUMS (root manifest)"
        diff "$PACK/SHA256SUMS" "$COPY/SHA256SUMS" || true
        FAIL=1
    fi
    if cmp -s "$PACK/outputs/SHA256SUMS" "$COPY/outputs/SHA256SUMS"; then
        echo "IDENTICAL outputs/SHA256SUMS (per-outputs manifest)"
    else
        echo "MISMATCH outputs/SHA256SUMS (per-outputs manifest)"
        diff "$PACK/outputs/SHA256SUMS" "$COPY/outputs/SHA256SUMS" || true
        FAIL=1
    fi
    echo ""

    echo "--- 6. manifest check WITH a .git present (carry-forward fix) ---"
    (cd "$COPY" && git init -q . && git add -A && git -c user.email=repro@example.invalid -c user.name=repro commit -qm "repro snapshot")
    echo "temp copy is now a git checkout (.git present, committed)"
    (cd "$COPY" && bash scripts/make_manifests.sh > /dev/null 2>&1)
    if cmp -s "$PACK/SHA256SUMS" "$COPY/SHA256SUMS"; then
        echo "IDENTICAL SHA256SUMS with .git present (no .git entries leaked)"
    else
        echo "MISMATCH SHA256SUMS with .git present (.git entries leaked)"
        diff "$PACK/SHA256SUMS" "$COPY/SHA256SUMS" | head -20 || true
        FAIL=1
    fi
    if grep -q '^\.git\| \./\.git/' "$COPY/SHA256SUMS"; then
        echo "FAIL: regenerated manifest contains .git paths"
        FAIL=1
    else
        echo "no .git paths in regenerated manifest"
    fi
    if (cd "$COPY" && bash scripts/verify_digests.sh > /dev/null 2>&1); then
        echo "verify_digests.sh passes in the git checkout"
    else
        echo "FAILED: verify_digests.sh fails in the git checkout"
        FAIL=1
    fi
    echo ""

    if [ "$FAIL" -eq 0 ]; then
        echo "=== clean_reproduce.sh: REPRODUCIBLE — all outputs byte-identical ==="
    else
        echo "=== clean_reproduce.sh: FAILED — see MISMATCH lines above ==="
        return 1
    fi
}

main "$@" 2>&1 | tee outputs/clean_reproduce.log
