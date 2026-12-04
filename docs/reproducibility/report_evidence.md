# Report evidence map

This map connects [the Final Report](../../report/submission/CIVET_report_final.pdf) and [its source](../../report/submission/source/report.md) to existing experimental and implementation evidence. It does not add experiments. Historical draft claims are superseded.

## Formulas

| Claim | Source |
|---|---|
| Ceiling-index scaling, population z-normalization, length-normalized ED | `docs/development/CIVET_PROJECT_SPEC.md` §7.2, attributed to paper Definitions 4–6. Code: `src/civet/distance.py` |
| Example \((0,10,20)\) to lengths 5 and 2 | Spec §7.2. Covered by `tests/test_distance.py` |
| Integer UPAA edges and the pair bound | Spec §7.4. Code: `src/civet/upaa.py`, `src/civet/bounds.py` |
| Block rectangle, envelope group, \(\eta=t/(t+1)\) | Spec §7.5, paper Eqs. 10–16 and 22 as used by the spec. Code: `src/civet/blocks.py`, `src/civet/envelopes.py`, `src/civet/usi.py` |
| Top-K key and the rule that equal distance does not prune | Spec §7.7. Code: `src/civet/search.py` |
| Guard \(10^{-8}\) and fail-closed certification | Spec §7.3. `docs/validation/runtime_certification.md`. `environment_certified()` returns false |
| Algorithm 2 absent | Spec §7.6. No search pass implements it |

The report does not copy the paper PDF. Page-level formula checks used the local file recorded in `docs/sources.md` during earlier tasks. This map does not add new page transcriptions.

## Result numbers

Timing, logical bytes and RSS summaries are in `figures/summary_stats.csv`; E9 offline diagnostics and E10 match coordinates use their separate sources below. The original formal CSVs are in the published evidence archive and the local `results/formal` directory.

| Report topic | Run or file |
|---|---|
| E2 SYN / GAP | `20261128T140209Z_8b1c2588_cd11d4bb`, `20261128T140408Z_9e35e963_2bb7ab8d` |
| E3 SYN / GAP | `20261128T140628Z_9daf2644_7a038541`, `20261128T140828Z_2de49a1e_2c628dfe` |
| E4 | `20261128T180934Z_df605dbd_5f78fd52`, `20261128T181002Z_9c867da6_6cb7124a`, `20261128T181142Z_d49788e7_b8a7e661` |
| E5 | `20261128T181521Z_5ba0c16d_de8671a2`, `20261128T181601Z_c5c2a367_d5d7fdec` |
| E6 | `20261128T172136Z_12527a30_769ce404`, `20261128T172341Z_51c8b9ea_f3c9f6e4` |
| E9 | six successful run ids in `figures/run_inventory.csv`; six `bind_failed` rows in the same file |
| E10 | `20261128T181703Z_c7708769_0f746cc3`, `figures/e10_matches.csv` |
| 1,364 query rows and 3,540 match rows | Count of successful formal rows stated in `docs/final_experiment_summary.md` |
| Wall clock 1,388.248 s | `results/formal/budget_ledger.json` after E10 |
| Figures F1–F8 (report Figures 2–9) | `figures/provenance.json`; corresponding report source PDFs are identical to the published figure PDFs |
| Report Figure 1 | `report/submission/source/figures/architecture.svg` and `architecture.pdf` |

## Statistic rules

- Repeat median, then median and min/max across queries: `scripts/formal_stats.py`.
- Overall median ratio and paired-ratio median are different columns in `figures/summary_stats.csv`. The report names which one it uses.
- Whiskers are min and max, not standard errors or confidence intervals. The figure script sets the error from `median-min` and `max-median`.
- E2/E3 exploratory p95 is nearest-rank and only stored when there are at least 20 query medians. The report calls it descriptive.
- Final Report §6.3 uses overall median ratios; E2/E3 result notes also retain paired-ratio medians.
- E2 indexed methods slower than exhaustive: overall median ratios below 1 in the E2 rows.
- E6 GAP envelope and USI faster at the median: overall median ratios above 1, while prune fields in the raw query CSV are zero.
- Envelope and USI byte reductions use \((496000-138464)/496000\) and \((496000-148304)/496000\). The report says these are logical bytes, not RSS.
- E10 overlap uses half-open intersection in `source_window_relation`. Rank, distance, start, and length still come from the formal match CSV. The formal CSV itself was not edited.

## AR(1)

Width, nearest-neighbor distance, and zero-bound fractions come from `results/formal/extension/widths.csv` and `tightness.csv`. The report does not treat 6,000 samples as 6,000 independent trials. The median absolute bound rises while the median sampled exact distance stays near 1.41. These aggregate medians support the tightness interpretation but do not establish a sample-wise causal decomposition.

## Claims the report does not make

- No production pruning effect.
- No proof that zero mismatches cover every input.
- No fitted complexity exponent.
- No comparison of these Python times with the paper's C++ times.
- No completed optional runs at 50,000 points, 100,000 points, or length range [32, 96].
- Historical 397 passed is dated 2026-11-28 and is not described as the latest full-suite result.
