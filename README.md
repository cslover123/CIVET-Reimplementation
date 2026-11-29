# CIVET course reimplementation

Partial functional reimplementation of exact variable-length subsequence matching from Xiong et al., CIVET, *Proceedings of the VLDB Endowment* 17(9):2123–2135, 2024, DOI [10.14778/3665844.3665845](https://doi.org/10.14778/3665844.3665845).

This repository implements the Euclidean-distance path in Python, NumPy, and Numba. It builds an in-memory static index and checks Top-K results against a canonical exhaustive reference. It does not reproduce the authors' C++ system, their reported speedups, or a certified production pruning path.

This is a partial functional reimplementation. Production certified pruning is disabled. Algorithm 2 is not implemented. The formal record has 1364 successful query rows and 3540 match rows. The latest full test run is 409 passed, 0 failed, 1 skipped, 1 warning, on commit `b13d7fd5762976db23b2ee96aabc5af55c417117`. AI assistance and the actual contribution record remain in `docs/contributions.md`. Independent human review was not performed. SYN 20k was used for E4. The 50k prefixes stay because the published manifests and workload compatibility tables name them.

## How to read this repository

| Section | Start here |
|---|---|
| Project overview and implementation scope | This file, then `docs/final_experiment_summary.md` |
| Quick start and correctness validation | Installation and First run below. Audits: `docs/validation/correctness_audit.md`, `docs/validation/runtime_certification.md` |
| Technical documentation | `docs/README.md` |
| Experimental results | `docs/final_experiment_summary.md`, `docs/experiments/distribution_study_results.md`, `figures/` |
| Reproducibility and evidence | `CIVET_experiment_evidence.zip` and the Formal experiments section below |
| Historical development records | `docs/development/` and `docs/drafts/` |

`docs/drafts/` holds historical report and video drafts. It is not the final course report, slides, or video. The owner delivers those separately. Paths inside `docs/development/` are the paths used when those notes were written. `docs/README.md` lists the current locations.

## Scope

Implemented:

- Uniform scaling by the ceiling-index rule, population z-normalization, and length-normalized Euclidean distance.
- Integer UPAA segmentation and conservative lower-bound code used by tests.
- Block partitions, invSAX envelope groups, and a static USI prefix tree.
- Deterministic Top-K search with seed search and refinement.
- Synthetic random-walk data, a UCI household-power prefix, fixed query manifests, and a benchmark harness.
- Formal runs E2–E6, E9, E10, and E4/E5 under `FUNCTIONAL_NO_PRUNING`.

Not supported or not enabled:

- Production certified pruning. `environment_certified()` stays false, and the formal runs evaluate every candidate.
- Algorithm 2, the enhanced start-position filter.
- DTW, approximate search, and a disk-resident index.
- The authors' GAP 10M file, the paper's full hardware setting, and a direct timing comparison with their C++ binary.
- A portable formal-release approval. The local approval file is bound to one checkout and one commit.

## Repository layout

| Path | Contents |
|---|---|
| `src/civet/` | Distance, UPAA, bounds, blocks, envelopes, USI, search, data, and the benchmark harness |
| `tests/` | Correctness and harness tests |
| `configs/` | Smoke and formal experiment configs |
| `scripts/` | Data preparation, query generation, figure generation |
| `data/manifests/` | Dataset identity files |
| `data/processed/syn_rw/` | Published synthetic prefixes that are small enough to keep |
| `data/queries/` | Fixed query arrays and workload manifests |
| `docs/` | Index, final summary, contributions, and software sources |
| `docs/design/` | Specification notes, architecture, and index, data, and search contracts |
| `docs/experiments/` | E2–E6, E9, and E10 result notes |
| `docs/validation/` | Correctness, numerical, runtime, and resource audits |
| `docs/reproducibility/` | Release checklist, checkpoint, and evidence map |
| `docs/development/` | Archived specification, decisions, progress log, and experiment plan |
| `docs/drafts/` | Historical report, video script, and submission checklist |
| `figures/` | F1–F8 figures and their provenance |
| `results/formal/` | Raw formal CSVs. This directory is gitignored |

## Tested environment

The recorded host is a Windows 11 machine (build 10.0.26300) with an Intel Core i7-12700H and 32 GB RAM, as stated in the project specification and the runtime audit. Formal timing used one worker and these variables set to `1`: `OMP_NUM_THREADS`, `MKL_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, and `NUMBA_NUM_THREADS`. Numba uses `fastmath=False`.

Locked versions in `requirements-lock.txt` include Python 3.11.9, NumPy 1.26.4, Numba 0.60.0, SciPy 1.13.1, matplotlib 3.9.2, psutil 6.0.0, pytest 8.3.3, and Hypothesis 6.112.0.

## Installation

From the repository root in PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe -m pip install -e . --no-deps
```

The lock file was frozen against the Aliyun PyPI mirror recorded in its header. Another index can resolve the same pins, but this README does not claim that a different index was tested.

## First run

```powershell
$env:OMP_NUM_THREADS='1'
$env:MKL_NUM_THREADS='1'
$env:OPENBLAS_NUM_THREADS='1'
$env:NUMBA_NUM_THREADS='1'
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m civet.cli validate --config configs/smoke.json
.\.venv\Scripts\python.exe -m civet.cli bench --config configs/smoke.json --out results/pilot
```

`validate` checks the config, data identity, and a tiny oracle comparison. `bench` writes a new directory under the given output path. `results/pilot` is not a formal run. The CLI has only `validate` and `bench`, each with `--config`. `bench` also requires `--out`.

The full suite run for this release, with the thread variables above, was:

```powershell
.\.venv\Scripts\python.exe -m pytest -o addopts= -q -rs --tb=line
```

Result on commit `b13d7fd5762976db23b2ee96aabc5af55c417117`: 0 failed, 409 passed, 1 skipped, 1 warning, 295.53 seconds. The skip is the Windows symlink privilege check in `tests/test_data.py` (WinError 1314). The warning is the duplicate zip-member warning raised on purpose by `tests/test_real_data.py`. The formal-gate tests build a temporary Git repository for three refusals: no HEAD, no approval file, and an approval whose commit does not match that temporary repository. They do not delete this checkout's HEAD or approval file. The 2026-11-28 count of 397 passed is an earlier checkpoint.

## Data and queries

The synthetic random-walk prefixes, the six AR(1) series, the tiny fixtures, the fixed query arrays, and the small UCI household-power prefixes are in this tree. Verify them before trusting a checkout:

```powershell
.\.venv\Scripts\python.exe scripts/verify_shipped_data.py
```

Each manifest records `processed_sha256`, and `load_store` checks every series file. The household-power arrays are chronological prefixes of Hebrail and Berard, UCI, CC BY 4.0. See `data/processed/gap_uci/ATTRIBUTION.md`. They are not the paper's GAP 10M file. The raw UCI zip is about 20 MB and is not included.

Do not run `scripts/generate_queries.py --preset all` on this tree. The published workloads are already present, and the generator stops with `existing file differs` instead of replacing them. That command can rebuild a 1,000-point prefix from `data/raw/gap_uci` only when the shipped prefix is absent. It is not a byte-for-byte replay of the frozen query files. `scripts/generate_synthetic.py` and `scripts/fetch_gap.py` remain available for a checkout that is missing those inputs. `scripts/prepare_data.py` reads a raw file and is not required when the processed prefixes are already present.

## Formal experiments

Formal output goes to `results/formal`. That directory is gitignored. The shareable copy is already tracked at the repository root as `CIVET_experiment_evidence.zip`: 1,268,761 bytes, SHA256 `e0329c2804aca4b9aaaa6cb34544768899ae5462f7775fafbf98f1515984b290`. It contains the same run files, including the six E9 bind failures. After cloning, unpack it into an empty directory:

```powershell
Expand-Archive -Path CIVET_experiment_evidence.zip -DestinationPath evidence
```

Absolute local checkout paths in that zip are replaced with `REDACTED_LOCAL_CHECKOUT`. The original `results/formal` directory was not edited, and the numeric results were not changed. `REDACTION.txt` inside the zip states that. A redacted file can have different bytes from the original, so its SHA256 can differ from the hash recorded in the original provenance. Do not describe an original provenance hash as the hash of the redacted copy. Rebuild the zip with `scripts/pack_experiment_evidence.py` only on the machine that still has the original directory.

Publishing this Git history will also publish the author email stored in the commits. That address is not repeated here, and the history has not been rewritten. Confirm that exposure before creating a public remote.

A formal `bench` command checks `docs/formal_release_approval.json` against the current Git commit, the `src/civet` tree hash, the lock file, and the requested config hashes. The approval used for the completed runs belongs to this checkout and to commit `8a8b162826ac975579e402906cb14d152e8a6b65` for E4, E5, and E10. Copying that file to another machine does not authorize a new run. The result documents are at checkpoint `509ec13`. Independent human review remains `NOT_PERFORMED`.

Do not rerun the completed formal matrix to refresh the report. The successful runs, their configs, and the result notes are listed in `docs/final_experiment_summary.md`.

## Figures

With `results/formal` present, including the E9 width and tightness CSVs under `results/formal/extension/`:

```powershell
.\.venv\Scripts\python.exe scripts/make_figures.py
```

This rewrites `figures/f1` through `figures/f8` as PNG and PDF, plus `figures/summary_stats.csv`, `figures/run_inventory.csv`, `figures/provenance.json`, and the E10 case files. It does not start a benchmark.

## Main findings

Across 18 successful runs there are 1364 query rows and 3540 match rows. Every successful row matches the canonical exhaustive key. Production prune counters are zero. Six earlier E9 bind failures remain on disk and are not part of that success count.

On the E2 core workload the indexed methods are slower than exhaustive at the median. On the later E6 GAP run, envelope and USI query medians are lower than exhaustive, still with zero pruning. The two results are both retained. Envelope and USI logical payloads are smaller than the Block payload; that reduction is not a reduction in process RSS.

The three-seed AR(1) study does not support the expectation that higher autocorrelation would narrow the real envelopes or reduce the number of candidates evaluated. Details are in `docs/experiments/distribution_study_results.md`.

## Data, licenses, and references

- Paper: Xiong et al., PVLDB 2024, CC BY-NC-ND 4.0. The local PDF is gitignored.
- Author repository `https://github.com/CIVET-TS/CIVET` returned HTTP 404 when checked. `https://github.com/hrxiong/CIVET` exposes a GPL-2 `LICENSE` and C/C++ sources. Those sources were not copied or built here.
- UCI Individual Household Electric Power Consumption, Hebrail and Berard, DOI [10.24432/C58K54](https://doi.org/10.24432/C58K54), CC BY 4.0. This project uses a local prefix, not the paper's GAP 10M file.
- NumPy, Numba, SciPy, matplotlib, psutil, pytest, and Hypothesis are pinned in `requirements-lock.txt`. License fields recorded at install time are in `docs/sources.md`.

## Known limitations

The implementation is a partial functional reproduction. Certified pruning and Algorithm 2 are absent. Formal absolute times are local Python measurements and are not comparable to the paper's C++ times. The AR(1) conclusion uses three paired seeds. Group names, the course identifier, and the video URL are not filled in. The historical draft is `docs/drafts/report.md`.
