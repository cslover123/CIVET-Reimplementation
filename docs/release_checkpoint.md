# Local release checkpoint

Date: 2026-11-29. This is a local checkpoint. No remote repository was created and nothing was pushed.

## Tests

Command:

```powershell
$env:OMP_NUM_THREADS='1'
$env:MKL_NUM_THREADS='1'
$env:OPENBLAS_NUM_THREADS='1'
$env:NUMBA_NUM_THREADS='1'
.\.venv\Scripts\python.exe -m pytest -o addopts= -q -rs --tb=line
```

Result on this source: 2 failed, 407 passed, 1 skipped, 1 warning, 177.76 seconds.

- Skipped: `tests/test_data.py:422`, WinError 1314, symlink privilege.
- Warning: `tests/test_real_data.py` deliberately writes a duplicate zip member.
- Failed: `tests/test_bench.py::test_formal_gate_rejects_missing_and_mismatched_approval` and `tests/test_bench.py::test_formal_gate_stays_closed`.
- Those two tests call the formal gate on this checkout. They expect no Git HEAD and no `docs/formal_release_approval.json`. This checkout has a HEAD, and the approval file is present on disk but is not part of the release commit. The approval still names commit `8a8b162826ac975579e402906cb14d152e8a6b65`.
- Search, distance, and index tests in the same run passed. This does not replace the earlier 397-passed record from 2026-11-28.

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

The original `results/formal` directory was not modified. No email address was found in those results. The zip does not contain `Users/HP`.

## GitHub

This checkpoint is not a course submission. Member names, the course identifier, the repository URL, and the video URL are still blank. Do not push until the owner creates the remote.
