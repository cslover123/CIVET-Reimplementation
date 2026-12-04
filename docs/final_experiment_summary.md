# Final experiment summary

This repository is a partial functional reproduction of CIVET. Production certified pruning was not enabled. The runs do not reproduce the paper's end-to-end speed advantage. Algorithm 2 is not implemented. The formal-run approval records use SINGLE_OWNER with independent human review NOT_PERFORMED; this is the historical gate status. The AR(1) study has three paired seeds. The local machine, language, data scale, and disabled pruning path differ from the paper.

All numbers below were read from `results/formal` through `scripts/make_figures.py`. The committed tables are `figures/summary_stats.csv` and `figures/run_inventory.csv`.

## Definitions

For every query, take the median across repeats. Then summarize those query medians by their median and full range. `overall_median_ratio` is the ratio of the two query-level medians. `paired_ratio_median` is the median of the per-query ratios. A ratio above 1 means the indexed call was faster on that summary. It does not mean candidates were pruned. E2 and E3 also store an exploratory nearest-rank p95 because they have 20 queries; that p95 is not a stable tail estimate. Runs with 10 queries have no p95.

## Correctness and resources

Eighteen successful formal runs and six E9 bind failures are on disk. Every successful query row has `status=ok`, `correctness_status=pass`, `is_exact=true`, `exact_evaluated=total_candidates`, and all five prune counters at 0. `runtime_certified_at_start=false`. Indexed Match.key values match the exhaustive reference in each run.

Successful query rows: E2 360, E3 240, E6 200, E9 360, E4 120, E5 80, E10 4, total 1364. Match rows: E2 360, E3 2400, E6 200, E9 360, E4 120, E5 80, E10 20, total 3540. The six `bind_failed` directories are not included in these totals.

At the end of the completed E10 schedule, the cumulative ledger was 1388.248 seconds of 14400. About 13011.8 seconds remain. The E6, E9, and E10 reserves have been released. No reserve remains.

Run identities stay with the checkpoint that produced them: E2/E3 `96505de`, E6 `1634b71`, E9 `33bdda8`, and E4/E5/E10 `8a8b162`. The E4/E5/E10 source-tree hash equals the E9 hash because `src/civet` was not edited for those runs. Search, distance, bound, and index modules are unchanged since `96505de`.

## Findings used for the report

E2 indexed methods are slower than exhaustive at the median. E6 GAP envelope and USI have lower overall median latency (ratios 1.463 and 1.514), while their prune counters remain zero. On SYN 5k, Envelope and USI logical payloads are 138464 and 148304 bytes versus 496000 for Block: 72.1% and 70.1% lower, respectively, not RSS reductions. Both results are kept. Repeat-to-repeat build times sometimes differ by several seconds, and the absolute query level also differs across checkpoints. The available logs do not identify a single cause for that level shift.

E4 query and USI build times increase from N=1000 to 5000 to 20000. USI logical index bytes are 31614, 148304, and 586783. The 5k exhaustive query range is wide, so these three points do not support a precise complexity exponent.

E5 moves from 84337 candidates at [32,48] to 163449 at [32,64]. Both query time and USI index bytes increase. Two of the ten shared queries have source lengths outside [32,48]; their arrays were not edited.

E9, judged on three seeds: rho=0.95 widens Block and Envelope means, raises the median of sqrt(LB2) from 0 to about 0.28–0.32, and leaves the median exact distance of the same sampled candidates near 1.41. These aggregate medians support an improvement in bound tightness rather than an explanation based solely on a shrinking denominator; they do not establish a sample-wise causal decomposition. The true nearest-neighbor distance does fall. The fraction of samples with LB2=0 falls from about 0.74–0.77 to about 0.09–0.11. Formal search still evaluates all 163449 candidates.

E10 Top-5 is the table in `docs/experiments/real_query_case.md`. None of the five matches is an exact copy of the source window [277, 323). Rank 1 overlaps that window by 45 samples, and Rank 2 overlaps it by 42 samples. Ranks 3–5 do not overlap it.

## Figures

| Figure ID (Final Report number) | Files | Statistic |
|---|---|---|
| F1 | `figures/f1_core_latency.png`, `.pdf` | E2/E3 query medians and min/max across 20 queries |
| F2 | `figures/f2_scalability.png`, `.pdf` | E4 query time and USI build time versus N |
| F3 | `figures/f3_length_range.png`, `.pdf` | E5 query time for the two length ranges |
| F4 | `figures/f4_index_cost.png`, `.pdf` | E6 logical bytes and median build time |
| F5 | `figures/f5_ablation.png`, `.pdf` | E6 five-method query time |
| F6 | `figures/f6_correctness.png`, `.pdf` | exact_evaluated/C and the five prune counters |
| F7 | `figures/f7_distribution.png`, `.pdf` | Three-seed paired widths, distances, LB, and zero-LB fraction |
| F8 | `figures/f8_real_query.png`, `.pdf` | E10 z-normalized Top-5 shapes |

`figures/provenance.json` records the input paths, SHA256 values, and the statistic for each figure. File hashes for every formal CSV are in `figures/run_inventory.csv`.

Report Figure 1 is the architecture diagram. The experimental file IDs F1–F8 correspond to report Figures 2–9 in order.

## Limitations

The reproduction covers the functional exact path only. Certified pruning, Algorithm 2, rho=0.7, the USI distribution matrix, N=50k, and length range [32,96] were not run. Three seeds are the independent units of E9. Ten-query ranges are descriptive. Hardware, Python, Numba, the local SYN prefix, and the 5k GAP prefix differ from the paper's reported setting.
