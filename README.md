# CIVET Reimplementation: Exact Variable-Length Subsequence Matching, Compact Indexing, and Autocorrelation Analysis

DSC5003 — Storing and Retrieving Data | Track 2: Research Paper Replication

A partial functional reimplementation of [CIVET](https://doi.org/10.14778/3665844.3665845) (Xiong et al., PVLDB 2024) using Python, NumPy, and Numba. The project implements exact variable-length subsequence matching under normalized Euclidean distance, evaluates compact index structures, and studies the relationship between autocorrelation, envelope width, and lower-bound tightness.

## Course deliverables

- [Final Report](report/submission/CIVET_report_final.pdf)
- [Presentation Slides](report/submission/CIVET_presentation.pptx)
- [Presentation Video](https://meeting.tencent.com/crm/2YgVk56o0a)
- [Final release tag: v1.0-course-submission](https://github.com/cslover123/CIVET-Reimplementation/tree/v1.0-course-submission)
- [Team contributions and AI assistance](docs/contributions.md)

The final report is the authoritative description of the course evaluation and findings. The historical development notes record the status at earlier checkpoints.

## Main findings

- **Exactness:** all 1,364 query records and 3,540 match records across 18 successful formal runs agree with the canonical exhaustive reference. All formal methods evaluate every candidate; the five production prune counters are zero. Six earlier E9 bind failures are retained and excluded from the successful totals. These are records, not independent queries or a proof for all inputs.
- **Compactness:** on SYN 5k (E6), Envelope and USI store 138,464 and 148,304 logical bytes, respectively, compared with 496,000 for Block (reductions of 72.1% and 70.1%). Logical index payload is not process RSS.
- **Latency:** the indexed methods are slower than exhaustive at the E2 median. In E6 GAP, Envelope and USI have lower median latency (overall median ratios 1.463 and 1.514), with zero pruning. These measurements do not reproduce the paper's end-to-end pruning acceleration.
- **Scale and length range:** E4 uses SYN prefixes of 1k, 5k and 20k; E5 compares [32,48] and [32,64] on the same GAP 5k queries. No formal 50k experiment was run.
- **Autocorrelation:** in E9, increasing rho from 0 to 0.95 widens real-valued Block and pre-quantization Envelope summaries in all three paired seeds, while improving offline decoded-envelope lower-bound tightness. The median sampled exact distance remains near 1.41; the median bound rises. This supports a tightness improvement, not a sample-wise causal decomposition or reduced formal search work.

See [the final experimental summary](docs/final_experiment_summary.md) and [the experiment notes](docs/experiments/README.md) for details.

![System architecture](docs/design/architecture.svg)

## Implementation scope

Implemented: ceiling-index scaling, population z-normalization, length-normalized Euclidean distance, integer UPAA, Block partitions, invSAX envelope groups, static in-memory USI, deterministic Top-K seed and refinement, canonical exhaustive reference, and the benchmark harness.

The formal scope is `FUNCTIONAL_NO_PRUNING`. Conditional lower-bound and pruning code is tested, but `environment_certified()` remains false in production. Algorithm 2, DTW, approximate search, dynamic insertion, and a disk-resident USI are outside the implemented scope. The paper's C++ implementation, original GAP 10M data, external baselines, and end-to-end speedups are not reproduced.

## Repository layout

| Path | Contents |
|---|---|
| `src/civet/` | Core implementation and benchmark harness |
| `tests/` | Correctness and harness tests |
| `configs/` | Smoke and formal configurations |
| `scripts/` | Data preparation, verification, and plotting |
| `data/` | Dataset manifests, shipped prefixes and fixed query arrays |
| [`report/submission/`](report/submission/) | Final report, slides and source material |
| [`docs/`](docs/README.md) | Technical documentation and historical records |
| [`figures/`](figures/) | F1–F8 and machine-readable statistics/provenance |
| `CIVET_experiment_evidence.zip` | Redacted raw formal results |
| `results/formal/` | Local raw formal outputs (gitignored) |

## Tested environment

Windows 11 (build 10.0.26300), Intel Core i7-12700H, 32 GB RAM, Python 3.11.9, NumPy 1.26.4, Numba 0.60.0, matplotlib 3.9.2. Formal timing uses one worker and one thread per numerical library, with Numba `fastmath=False`. Dependency versions are recorded in `requirements-lock.txt`.

## Installation

From the repository root in PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe -m pip install -e . --no-deps
```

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

The reported full-suite result is **409 passed, 0 failed, 1 skipped, 1 warning**, recorded on commit `b13d7fd5762976db23b2ee96aabc5af55c417117`. See [release checkpoint](docs/reproducibility/release_checkpoint.md) for the command and explanations. The smoke run is not a formal benchmark.

## Data and queries

The synthetic random-walk prefixes, the six AR(1) series, the tiny fixtures, the fixed query arrays, and the small UCI household-power prefixes are in this tree. Verify them before trusting a checkout:

```powershell
.\.venv\Scripts\python.exe scripts/verify_shipped_data.py
```

Each manifest records `processed_sha256`, and `load_store` checks every series file. The household-power arrays are chronological prefixes of Hebrail and Berard, UCI, CC BY 4.0. See `data/processed/gap_uci/ATTRIBUTION.md`. They are not the paper's GAP 10M file. The raw UCI zip is about 20 MB and is not included.

Do not run `scripts/generate_queries.py --preset all` on this tree. The published workloads are already present, and the generator stops with `existing file differs` instead of replacing them. That command can rebuild a 1,000-point prefix from `data/raw/gap_uci` only when the shipped prefix is absent. It is not a byte-for-byte replay of the frozen query files. `scripts/generate_synthetic.py` and `scripts/fetch_gap.py` remain available for a checkout that is missing those inputs. `scripts/prepare_data.py` reads a raw file and is not required when the processed prefixes are already present.

## Formal evidence and reproducibility

Formal results were produced under `FUNCTIONAL_NO_PRUNING`; the raw output directory is gitignored. The published redacted archive `CIVET_experiment_evidence.zip` includes successful runs and the six E9 bind failures. The recorded archive SHA256 is `e0329c2804aca4b9aaaa6cb34544768899ae5462f7775fafbf98f1515984b290`.

```powershell
Expand-Archive -Path CIVET_experiment_evidence.zip -DestinationPath evidence
```

The archive replaces absolute local checkout paths; numeric results are unchanged according to the release record. Redacted files may not match the hashes of their original unredacted counterparts. See [release checkpoint](docs/reproducibility/release_checkpoint.md) and [report evidence map](docs/reproducibility/report_evidence.md).

The formal approval gate binds the approval to the original commit, source, dependency and config hashes. It is not portable authorization to run formal benchmarks from a new checkout. For new formal runs, consult the [formal release checklist](docs/reproducibility/formal_release_checklist.md). Existing results do not need to be rerun to read or reproduce the published figures.

## Figures

With `results/formal` present, including the E9 width and tightness CSVs under `results/formal/extension/`:

```powershell
.\.venv\Scripts\python.exe scripts/make_figures.py
```

This rewrites `figures/f1` through `figures/f8` as PNG and PDF, plus `figures/summary_stats.csv`, `figures/run_inventory.csv`, `figures/provenance.json`, and the E10 case files. It does not start a benchmark.

## Data, licenses, and references

- Paper: Xiong et al., PVLDB 2024, CC BY-NC-ND 4.0. The local PDF is gitignored.
- Author repository `https://github.com/CIVET-TS/CIVET` returned HTTP 404 when checked. `https://github.com/hrxiong/CIVET` exposes a GPL-2 `LICENSE` and C/C++ sources. Those sources were not copied or built here.
- UCI Individual Household Electric Power Consumption, Hebrail and Berard, DOI [10.24432/C58K54](https://doi.org/10.24432/C58K54), CC BY 4.0. This project uses a local prefix, not the paper's GAP 10M file.
- NumPy, Numba, SciPy, matplotlib, psutil, pytest, and Hypothesis are pinned in `requirements-lock.txt`. License fields recorded at install time are in `docs/sources.md`.

## Limitations

Correctness is established on the reported workloads, not all possible inputs. Runtime certification is incomplete, and production pruning stays disabled. The AR(1) independent unit is three paired seeds. Logical index bytes are not RSS; timing ranges are descriptive and not confidence intervals. Local Python timings cannot be compared directly with the paper's C++ timings. See Final Report §§6.8–7 for threats to validity and future work.
