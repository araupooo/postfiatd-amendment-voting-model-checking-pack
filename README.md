# Postfiatd amendment voting model-checking pack

An executable model of the postfiatd amendment lifecycle -- proposal,
vote collection, quorum, activation, veto, and rollback -- pinned to
postfiatd commit `0085a1ff885d6a446369cf73a4430f75af22be55`, with an
exhaustive state-space explorer that checks the safety and liveness
properties of the amendment voting state machine.

## Results in brief

- **All eight properties hold** (quorum enforcement, veto correctness,
  double-activation impossibility, rollback safety, both liveness
  properties, no vote counted after close/enable, majority-hold semantics)
  within the explored bounds: 6,176 states and 81,600 transitions in the
  single-amendment BFS (96 configuration executions, 84 distinct
  parameter tuples), 118 layered states (44 distinct ledger states) and
  592 transitions in the ledger-layer BFS, 0 violations. The explorer
  fails closed (non-zero exit on any property, formula, or scenario
  failure), and `scripts/mutation_tests.py` proves it with four
  deliberately broken implementations, each failing the pipeline.
- **One finding (HIGH): the pinned tree's own unit-test expectations
  encode a threshold rule that exists nowhere in the tree's code.**
  The tests expect a 13/16 majority boundary; the implementation's
  post-fix rule gives 11/16. Re-running the test-harness logic under a
  hypothetical strict-80% rule gives 0 mismatches, showing the
  expectations are consistent with the tests' documented 80% intent --
  though the finite replicas do not uniquely identify the rule for
  general N (a strict-81% rule also gives 0 mismatches). See finding F1
  in `reports/property-verification-report.md`.
- **Post-fix majority boundary: 11/16** (threshold `floor(16 * 67 / 100)
  = 10`, strict `>`). N=2 needs 2/2, N=3 needs 3/3, N=4 needs 3/4, N=10
  needs 7/10. Single validator: 1/1 passes (deliberate exception).
- Quorum count sweep: 32 boundaries, 0 formula failures.

## Environment

- Python 3.12 (any Python >= 3.10 works; developed and verified on 3.12.3)
- Standard library only -- no third-party packages, no network access,
  no build step.

## Reproduction

From the pack directory:

```sh
# Full pipeline: explorer -> unedited log -> both manifests -> verify -> mutation tests
bash scripts/run_all.sh

# Verify both SHA-256 manifests only
sh scripts/verify_digests.sh

# Clean-room proof: fresh temp copy, wiped outputs, byte-identical
# re-run, plus the manifest check WITH a .git present
bash scripts/clean_reproduce.sh

# Mutation tests: deliberately broken implementations must FAIL the
# pipeline (each exits non-zero); run on their own or as part of run_all.sh
python3 scripts/mutation_tests.py

# Regenerate both manifests only
bash scripts/make_manifests.sh

# Run just the explorer (writes outputs/exploration.log,
# outputs/quorum_table.txt, outputs/explorer_summary.json)
PYTHONHASHSEED=0 python3 model/explorer.py outputs
```

Expected: every script exits 0. `run_all.sh` prints the full explorer
log; `clean_reproduce.sh` prints `REPRODUCIBLE — all outputs
byte-identical`.

## Layout

| Path | Contents |
| --- | --- |
| `model/amendment_model.py` | Executable model of the amendment lifecycle (stdlib only). Every transition cites its source lines. |
| `model/explorer.py` | Exhaustive state-space explorer: count sweep, single-amendment BFS, ledger-layer BFS, flapping simulation, harness trace, UNL scenario, hypothesis check, unsupported-amendment assertions. |
| `CITATIONS.md` | Every file:line citation, verified with `grep -n` on the local checkout of the pinned commit. |
| `properties/properties.md` | Each property stated precisely, with its check, result, and evidence file. |
| `reports/property-verification-report.md` | Findings with severity, honest limitations. |
| `reports/claim-index.md` | Claim-to-evidence index separating PROVEN, MODEL-CHECKED, and UNTESTABLE claims. |
| `outputs/exploration.log` | Unedited explorer output (stdout/stderr), full hashes. |
| `outputs/quorum_table.txt` | Threshold boundary table for N = 1..16, both fix states. |
| `outputs/explorer_summary.json` | Machine-readable explorer summary (counts, violations, traces). |
| `outputs/traces/` | Complete counterexample traces for any violation found (empty: no model-checking violation was found). |
| `outputs/SHA256SUMS` | Per-outputs SHA-256 manifest. |
| `SHA256SUMS` | Repo-root SHA-256 manifest (full 64-char hashes). |
| `docs/index.html` | Rendered findings page (readable summary of model, properties, results, findings, claims). |
| `scripts/` | `run_all.sh`, `clean_reproduce.sh`, `verify_digests.sh`, `make_manifests.sh`, `mutation_tests.py`. |
| `.github/workflows/reproduce.yml` | CI: fresh clone, re-run explorer, re-verify both manifests. |

## Pinned source

Postfiatd commit `0085a1ff885d6a446369cf73a4430f75af22be55`.

Re-verify against any checkout of that commit:

```sh
git rev-parse HEAD   # must print 0085a1ff885d6a446369cf73a4430f75af22be55
grep -n "passes(uint256" src/xrpld/app/misc/detail/AmendmentTable.cpp
grep -n "tfGotMajority" include/xrpl/protocol/TxFlags.h
sed -n '837,905p' src/test/app/AmendmentTable_test.cpp
```

## Model scope and abstractions

- One model round is one flag ledger (every 256th ledger); non-flag
  ledgers never change amendment state, so they are not separate steps.
  Round spacing is a parameter (1 week in the BFS, 1 hour in the
  flapping simulation). Time is integer Ripple-epoch seconds.
- Single-proposer: the pseudo-transactions emitted by `doVoting` are the
  modelled node's proposals. The enable branch requires the proposer's
  own local vote to be up.
- The 24h trusted-vote expiry IS modelled; minutes-scale validation
  staleness is out of scope (only on-sequence validations are fed in,
  matching `getTrustedForLedger`).
- Negative-UNL filtering is modelled as per-round exclusion from the
  validation set fed to `doVoting`: an excluded validator supplies no
  fresh validation that round, but its cached vote still counts until
  its 24h record expires. With weekly rounds the record has expired by
  the next round, so the tally is exactly the reduced set.
- The hold is a parameter: default 2 weeks in the BFS (matching the
  default), 1 week in the flapping replica (matching the unit test).
  Genesis behaviour (fresh-chain enable of supported, un-vetoed
  amendments) is out of scope for the explorer: it starts from a ledger
  where the subject amendment is unenabled.
- Subject amendments: `PF_AccountExclusion` and
  `PF_ValidatorVoteTracking` (both `DefaultNo` in this tree). Their IDs
  are computed by `sha512Half(name)`, not copied from a secondary source.

See `reports/property-verification-report.md` (Honest limitations) and
`reports/claim-index.md` (UNTESTABLE) for what this pack does not claim.

## License

MIT -- see `LICENSE`.
