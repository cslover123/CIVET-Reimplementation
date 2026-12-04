# Video recording steps

> Superseded historical draft. Do not use its placeholders, recording status or submission instructions as current facts. The [Final Report](../../report/submission/CIVET_report_final.pdf) and [final slides](../../report/submission/CIVET_presentation.pptx) supersede it.

Do not record a formal benchmark. The smoke command below is the only live run. If the machine is busy, play a previously saved smoke terminal and say that the clip was recorded earlier. Do not type a result that the command did not print.

## Before recording

1. Close mail, chat, and any window that shows an account name or a local path you do not want in the video.
2. Set the terminal font large enough to read at 1080p.
3. In PowerShell, from the repository root:

```powershell
$env:OMP_NUM_THREADS='1'
$env:MKL_NUM_THREADS='1'
$env:OPENBLAS_NUM_THREADS='1'
$env:NUMBA_NUM_THREADS='1'
```

4. Open these files in tabs, in this order: `docs/design/architecture.svg`, `docs/drafts/report.md`, `src/civet/distance.py`, `src/civet/search.py`, `figures/f1_core_latency.png`, `figures/f6_correctness.png`, `figures/f4_index_cost.png`, `figures/f2_scalability.png`, `figures/f3_length_range.png`, `figures/f5_ablation.png`, `figures/f7_distribution.png`, `figures/f8_real_query.png`.

## Shot list

| Time | Show | Do | Say |
|---|---|---|---|
| 0:00 | Title slide or `README.md` opening | Stay on the citation | Script section 0:00 |
| 0:20 | `docs/design/architecture.svg` | Point along the boxes from data to Top-K | Name the four research questions |
| 0:45 | `docs/drafts/report.md` distance formulas | Scroll only to the scaling and distance display math | Script section 0:45 |
| 1:35 | Architecture diagram again | Point at Block, Envelope, and Static USI | Script section 1:35 |
| 2:35 | `src/civet/search.py` | Show the file header. Do not scroll through a long function | Explain the heap and that formal pruning is off |
| 2:55 | Terminal | Run `.\.venv\Scripts\python.exe -m civet.cli validate --config configs/smoke.json` | Read the printed `status=ok` line only if it appears |
| 3:20 | `figures/f6_correctness.png` | Point at the bars at 1 and the red marks at 0 | 1,364 successful query rows; prune count is zero |
| 3:45 | `figures/f1_core_latency.png` | Point at the exhaustive bars being shorter than the indexed bars | E2 indexed methods are slower |
| 4:30 | `figures/f4_index_cost.png` | Point at the Block bar versus Envelope and USI | Logical bytes, not RSS |
| 4:50 | `figures/f2_scalability.png` | Point at N = 1,000, 5,000, and 20,000 | Time grows; no fitted exponent |
| 5:05 | `figures/f3_length_range.png` | Point at the two candidate counts in the tick labels | Same ten queries, two indexes |
| 5:20 | `figures/f7_distribution.png` | Trace one seed from rho 0 to 0.95 | Width up, tightness up, search still exact and unpruned |
| 6:20 | `figures/f8_real_query.png` | Stay on Rank 1, then mention Rank 2 | Overlap of 45 and 42 samples; not an exact source match |
| 6:40 | `README.md` limitations | Do not show a repository or video URL | Those links are still blank |

## Commands that must not be run on camera

- Any config whose name starts with `e2`, `e3`, `e4`, `e5`, `e6`, `e9`, or `e10`.
- `scripts/make_figures.py` if `results/formal` is missing. The figures are already generated.
- Author `test.sh`, dataset deletion, or a fresh formal approval.
