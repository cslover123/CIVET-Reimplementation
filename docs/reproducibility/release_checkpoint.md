# Local release checkpoint

Date: 2026-11-29. This is a historical local checkpoint, before the later public course release. Statements about tests, local approval and publishing describe that date.

## Tests

Command:

```powershell
$env:OMP_NUM_THREADS='1'
$env:MKL_NUM_THREADS='1'
$env:OPENBLAS_NUM_THREADS='1'
$env:NUMBA_NUM_THREADS='1'
.\.venv\Scripts\python.exe -m pytest -o addopts= -q -rs --tb=line
```

Result on commit `b13d7fd5762976db23b2ee96aabc5af55c417117`: 0 failed, 409 passed, 1 skipped, 1 warning, 295.53 seconds. Exit code 0.

- Skipped: `tests/test_data.py:422`, WinError 1314, symlink privilege.
- Warning: `tests/test_real_data.py` deliberately writes a duplicate zip member.
- `tests/test_bench.py::test_formal_gate_rejects_missing_and_mismatched_approval` and `tests/test_bench.py::test_formal_gate_stays_closed` now construct a temporary Git repository. They check refusal when that repository has no HEAD, when it has a HEAD but no approval file, and when the approval commit does not match. They do not read or delete this checkout's HEAD or `docs/formal_release_approval.json`.
- The approval file remains on disk and is still not part of the release commit. It still names commit `8a8b162826ac975579e402906cb14d152e8a6b65`.
- The 2026-11-28 count of 397 passed is an earlier checkpoint. The earlier 2 failed / 407 passed run was the live-repository check before this isolation.

## Smoke

`python -m civet.cli validate --config configs/smoke.json` printed `status=ok candidate_count=692 queries=6`.

`python -m civet.cli bench --config configs/smoke.json --out results/pilot` printed `status=ok exit=0`. The new pilot directory is `results/pilot/20261129T100443Z_c569dac9_c3f7ef12`. It is not a formal run.

## Data

`python scripts/verify_shipped_data.py` checked 16 manifests, 0 failures. That includes SYN 1k/5k/20k/50k, GAP 1k/5k/20k/50k, six AR(1) series, and the tiny stores. GAP arrays are shipped with `data/processed/gap_uci/ATTRIBUTION.md` under CC BY 4.0. The raw zip remains ignored.

`python scripts/generate_queries.py --preset all` stops with `existing file differs` for `data/queries/syn_core/workload.json`. The published query files were not modified. That command is not a replay of the frozen workloads.

## Evidence zip

`CIVET_experiment_evidence.zip` is the redacted copy of `results/formal`.

- Files from `results/formal`: 568, plus `REDACTION.txt`.
- Local checkout paths redacted in 128 files.
- Size: 1,268,761 bytes.
- SHA256: `e0329c2804aca4b9aaaa6cb34544768899ae5462f7775fafbf98f1515984b290`.

The original `results/formal` directory was not modified. No email address was found in those results. The zip does not contain `Users/HP`. Redaction can change file bytes, so a hash inside the original provenance is not the hash of the redacted copy. Obtain the zip from the repository root and unpack it with `Expand-Archive -Path CIVET_experiment_evidence.zip -DestinationPath evidence`.

The Git commit metadata contains an author email. A public remote would show that address. The address is not copied into this note, and the history was not rewritten.

## GitHub

This November 29 checkpoint predates the final course deliverables. The later [Final Report](../../report/submission/CIVET_report_final.pdf) identifies DSC5003, team members, the public repository, release tag and presentation video. The test and experiment identities above remain historical and unchanged.

## Commit roles

- Historical formal experiment commits: E2/E3 `96505de01cafc7e00123e9df540972a986b4bb61`, E6 `1634b710ff41bc549937db09b0db4c0f862c4051`, E9 `33bdda8ee59ebefa10b6a3b140cb5bd0ee0e9e0d`, E4/E5/E10 `8a8b162826ac975579e402906cb14d152e8a6b65`.
- Full-test commit: `b13d7fd5762976db23b2ee96aabc5af55c417117`, with 0 failed, 409 passed, 1 skipped, and 1 warning.
- Previously published release: `6f79c9b564422df58105b3d275861ce332059740`.
- The commit that adds this section is a documentation-only organization checkpoint. It does not replace the formal-run commits or the full-test commit, and it does not rebind `docs/formal_release_approval.json`.
