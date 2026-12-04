# Partial Functional Reimplementation and Evaluation of CIVET for Variable-Length Time-Series Subsequence Matching

> Superseded historical draft. Do not use its placeholders, recording status or submission instructions as current facts. The [Final Report](../../report/submission/CIVET_report_final.pdf) and [final slides](../../report/submission/CIVET_presentation.pptx) supersede it.

Draft for course review. This is not the submitted PDF. Names, the course identifier, repository URL, and video URL are intentionally blank.

## 1. Group Information

| Field | Value |
|---|---|
| Course identifier | TO_BE_FILLED |
| Member name | TO_BE_FILLED |
| Undergraduate major | TO_BE_FILLED |

Add one row for each person who is actually on the submission. Do not invent names or majors. The implementation and experiments recorded in this repository were carried out under single-owner execution. Independent human review was not performed.

## 2. Contribution Statement

`docs/contributions.md` is the source for this section. It records environment setup, mathematical contracts, indexing, search, data publication, the benchmark harness, and the formal runs. Those entries name files, commits, and test commands. They do not assign percentages, and this draft does not add any.

No second project member has signed the paper reading, the numerical audit, or the formal results. The report and video materials in this phase are drafts. The video has not been recorded.

AI-assisted editing was used during development. The course policy on that assistance is TO_BE_CONFIRMED by the owner. The disclosure below should be replaced with the wording the owner accepts:

> TO_BE_CONFIRMED: which tools were used, for which tasks, and what the owner personally checked.

## 3. Project Overview

Variable-length subsequence matching asks for the closest windows of a long series when the window length is not fixed in advance. A short query may correspond to a longer or shorter event. Comparing the raw samples directly mixes amplitude with shape, so the query is scaled to the candidate length and both sequences are normalized before the distance is computed [1].

CIVET studies this problem for Euclidean distance and for dynamic time warping. Its indexing idea is to avoid storing every window. Nearby windows share a block. Similar blocks are summarized by an envelope, and a hierarchical index orders those envelopes so that search can skip groups whose lower bound is already worse than the current Top-K [1]. This project reimplements the Euclidean-distance side of that pipeline in Python. It does not implement DTW.

The experiments address four questions that match the code that was actually run.

- RQ1. Does the current implementation return the same exact matches as exhaustive search?
- RQ2. What storage, build time, and query time do the compact index structures cost when pruning is disabled?
- RQ3. How do series length, candidate length range, and K change those costs?
- RQ4. How does autocorrelation change envelope width and lower-bound tightness?

The local answers are limited to the datasets and the unpruned path described below. They are not a reproduction of the paper's end-to-end performance.

## 4. Technical Design

The implemented flow is shown in `docs/design/architecture.svg`.

Data and manifests identify each series by hash. Query preparation loads a fixed array and records the source window separately from the candidate length range. Distance and UPAA turn a candidate into a normalized shape and a short vector of segment means. Block construction packs legal windows into disjoint rectangles. Envelope grouping sorts those blocks by invSAX and stores a symbolic summary. The static USI is a prefix tree over those summaries. Search maintains a Top-K heap, may visit a seed set, and then refines. The benchmark writes query, build, and match rows and compares every indexed match key with the exhaustive key.

The system is an in-memory Python, NumPy, and Numba program. It is not the authors' C++ binary. The tree is static: it is built once for a published series and is not a disk-resident or dynamically updated index. Formal search evaluates every candidate. Lower-bound code exists and is tested, but the production switch stays off because the runtime environment was not certified.

| Original CIVET | Our implementation | Evidence | Impact |
|---|---|---|---|
| C++ experiments reported in the paper [1] | Python, NumPy, Numba, one worker | `pyproject.toml`, `docs/validation/runtime_certification.md` | Absolute times are not comparable to the paper |
| Author repository build | Not compiled. One public URL returned 404; another tree has no `CMakeLists.txt` matching its README | `docs/sources.md` | Paper-only reimplementation |
| Dynamic or disk index, as a full system goal | Static in-memory tree | `src/civet/usi.py` | No disk-I/O claim |
| Safe pruning when the lower bound cannot hold the current Top-K | Pruning code is gated off | `environment_certified()` is false; formal prune fields are 0 | No measured pruning speedup |
| Algorithm 2 enhanced scan | Not implemented | no module implements Eq. 23–26 as a search pass | That filter is absent |
| Author GAP and other large series | Gaussian random walk and a 5,000-point UCI prefix | manifests under `data/manifests/` | Smaller, local data |

The floating-point policy is part of the design. Mathematical bounds are statements about real numbers. A floating-point prune is allowed in tests only when the conservative squared bound exceeds the current threshold plus a fixed guard of `1e-8`. If the environment cannot support that argument, pruning is disabled for the query. The formal runs used that disabled path on purpose.

## 5. Algorithm and System Implementation

### 5.1 Scaling, normalization, and distance

Let the query be \(Q=(q_1,\ldots,q_n)\) and the target length be \(p\). The scaled query copies existing samples by the ceiling-index rule [1]:

\[
q_i^{p}=q_{\lceil i n/p\rceil},\qquad i=1,\ldots,p.
\]

The code uses the integer form \(((i)\cdot n+p-1)//p-1\) with zero-based indexes. It does not interpolate, and it does not scale the stored series. For \(Q=(0,10,20)\), length 5 yields \((0,10,10,20,20)\) and length 2 yields \((10,20)\).

Population z-normalization of a length-\(l\) vector \(X\) is

\[
\mu_X=\frac1l\sum_{i=1}^{l}x_i,\quad
\sigma_X=\sqrt{\frac1l\sum_i(x_i-\mu_X)^2},\quad
\hat x_i=(x_i-\mu_X)/\sigma_X.
\]

A constant vector, including values that differ only by signed zero, becomes the zero vector. Near-constant vectors are not snapped to zero. The length-normalized distance is

\[
D(Q,S)=\frac{1}{\sqrt{|S|}}\,D_{ed}\big(\widehat{Q^{|S|}},\hat S\big).
\]

The order is fixed: scale the query, normalize the scaled query, normalize the candidate independently, then divide the Euclidean distance by \(\sqrt{|S|}\). The same kernel is used by exhaustive search and by every indexed method.

### 5.2 UPAA

For \(m\) segments on a length-\(l\) vector, the cuts are \(r_j=\lfloor jl/m\rfloor\). Segment \(j\) is the half-open span \((r_{j-1},r_j]\), and its feature is the mean of that span. The example \(l=10,m=3\) gives edges \((0,3,6,10)\). This is not ordinary equal-width PAA with a discarded tail.

On real numbers, the segment means lower-bound the equal-length Euclidean distance. For the normalized and length-scaled distance, the pair bound used by the project is

\[
LB_{pair}^{2}(Q,S)=\frac{\lfloor l/m\rfloor}{l}\sum_j\big(u_j(\widehat{Q^l})-u_j(\hat S)\big)^2.
\]

The production comparison uses outward interval gaps rather than raw point differences, so a floating-point bound stays conservative. A direct distance between unnormalized UPAA vectors is not a legal pruning bound.

### 5.3 Blocks, envelopes, and the static tree

A block is a rectangle of starts and lengths. With width \(W\) and height \(H\), each legal candidate belongs to exactly one block after boundary clipping. Empty rectangles are not stored. The block box is the coordinate-wise minimum and maximum of its members' UPAA features.

Envelopes sort blocks by invSAX and take non-overlapping groups of width \(w_s\). The last group may be short. The stored envelope keeps the outward symbolic endpoints of its group, not a copy of every window. The envelope lower bound uses the gap between the query box and the decoded symbol interval, multiplied by the paper's \(\eta/m\) factor, where \(\eta=t/(t+1)\) and \(t=\lfloor l_{E,\min}/m\rfloor\).

The static USI groups envelopes by shared iSAX prefixes. A node bound must cover every descendant envelope. Seed search orders nodes by that bound. If the visit limit is reached before the proof allows stopping, the run is not labeled exact unless refinement scans the remaining candidates. In the formal configuration, refinement does scan them.

### 5.4 Top-K and what the formal path actually does

A match key is \((\text{distance},\text{series id},\text{start},\text{length})\), compared lexicographically. Equal distances are ordered by identity, not by a tolerance. The heap holds the current best \(K\) keys. A group may be skipped only when its conservative squared bound is strictly worse than the worst key in a full heap. Equality is not enough, because an equal distance can still have a smaller identity.

The formal pseudo-code is the unpruned special case:

```text
for each legal candidate exactly once:
    compute the canonical distance
    insert the full key into the Top-K heap
return the heap in key order
```

That loop is what the successful formal rows executed. The lower-bound tests are a separate, conditional path. Passing those tests does not mean the formal tables contain pruning. Algorithm 2 is not in this loop. DTW, approximate early stopping, and a disk index are not provided.

## 6. Evaluation and Results

### 6.1 Environment and datasets

The recorded machine is the user-supplied Windows 11 host, build 10.0.26300, with an Intel Core i7-12700H and 32 GB RAM. Formal jobs set the OpenMP, MKL, OpenBLAS, and Numba thread variables to 1. The interpreter was Python 3.11.9 with NumPy 1.26.4, Numba 0.60.0, and matplotlib 3.9.2.

The synthetic series are Gaussian random walks from NumPy's PCG64 generator, seed 20261125. The 1,000-point series is a prefix of the 5,000-point series, which is a prefix of the 20,000-point series. The real series is the first contiguous 5,000 samples of UCI Individual Household Electric Power Consumption, channel Global active power [2]. It is not the authors' GAP 10M file. The manifest records a one-minute grid and no timestamp gap inside that prefix.

Core queries are fixed arrays. A remolded query is a scaled and noised source window, with noise ratio 0.05. The source window is provenance. It does not have to lie inside the candidate length range, and the noisy query is not equal to the raw window. The AR(1) queries come from an innovation stream that is independent of the searched series.

### 6.2 Protocol and correctness

Each formal config names a dataset hash, a workload hash, methods, lengths, \(K\), and a repeat count. The harness builds a canonical exhaustive reference and compares the full match key. Distance equality uses the exact hex of the float, not a rounded tolerance. Query time is the search call. Build time and logical index bytes are recorded separately. Exhaustive search has no persistent index, so its index cell is empty and its build time is zero.

The summary used throughout this section takes the median of repeats for each query, then reports the median and the full range of those query medians. Error bars in F1–F5 are that minimum and maximum. They are not confidence intervals. Two speedup numbers are kept apart. The overall median ratio divides the exhaustive median by the other method's median. The paired ratio median is the median of the per-query ratios. A value below one means the indexed call was slower on that summary.

The last full `pytest` written into the progress log is from 2026-11-28, before the later experiment and figure commits: 397 passed, 1 skipped, and 1 warning. This draft does not reuse that count as the result of the current tree. Later targeted tests cover the extension workload and the summary helpers, including the overlap predicate added for the case study.

Eighteen successful formal runs contain 1,364 query rows and 3,540 match rows. Every successful row has status ok, matches the exhaustive key, evaluates every candidate, and has all five prune counters at zero. Runtime certification at the start of each run was false. Six E9 directories failed while binding a dataset that was missing from the workload compatibility table. They remain on disk and are excluded from the success totals. The cumulative formal wall clock is 1,388.248 seconds.

Zero mismatches on these rows are evidence for the executed workloads. They are not a proof for every possible input.

### 6.3 Core search and Top-K

Figure `figures/f1_core_latency.png` summarizes E2 and E3. E2 uses \(K=1\) and three repeats on 20 queries. E3 uses \(K=10\) on the same data family.

On E2 SYN, the query medians are 203.05 ms for exhaustive search, 273.03 ms for envelope search, and 275.14 ms for USI. The overall median ratios are 0.744 and 0.738. On E2 GAP, exhaustive search is 198.44 ms, envelope search is 252.57 ms, and USI is 243.37 ms, with overall ratios 0.786 and 0.815. The indexed methods are slower at the median. Some individual GAP queries have a paired ratio slightly above one. The median still favors exhaustive search.

E3 is more expensive. SYN medians are 363.62 ms and 596.66 ms. GAP medians are 412.11 ms and 630.45 ms. The overall ratios are 0.609 and 0.654. The E3 Top-1 keys agree with the E2 exhaustive Top-1 keys for the same dataset and query. The extra cost is the larger heap, not a different answer at rank 1.

The exploratory nearest-rank p95 values in `figures/summary_stats.csv` use 20 queries. They are descriptive. They are not a stable tail estimate.

### 6.4 Scalability and length range

Figure `figures/f2_scalability.png` uses one shared list of ten synthetic queries at \(N=1000\), \(5000\), and \(20000\). Candidate counts are 31,449, 163,449, and 658,449. Exhaustive medians are 38.53 ms, 405.79 ms, and 1,809.09 ms. USI medians are 124.60 ms, 608.27 ms, and 2,572.22 ms. USI build medians are 1,690.96 ms, 8,775.90 ms, and 36,351.78 ms. Logical USI sizes are 31,614, 148,304, and 586,783 bytes.

Only queries 1 and 6 have source windows inside the 1,000-point prefix. The other eight queries are still the same arrays; their self-match flag is false on that prefix because the source window is absent. The 5,000-point exhaustive range, 125.96–464.31 ms, is wide, so these three sizes do not justify a fitted complexity exponent. The 20,000-point run was started only after the 5,000-point measurements projected, with a safety factor of two, under the configured build and query gates. No 50,000-point run was executed.

Figure `figures/f3_length_range.png` uses the same ten GAP queries at length ranges [32, 48] and [32, 64]. Candidate counts are 84,337 and 163,449. Exhaustive medians are 198.01 ms and 433.78 ms. USI medians are 310.63 ms and 655.88 ms. USI logical sizes are 90,506 and 148,499 bytes. Queries 5 and 8 have source lengths 60 and 54, outside [32, 48]. Their arrays were not edited. Each range has its own index and its own reference. The range [32, 96] was not run.

### 6.5 Index cost and ablation

Figure `figures/f4_index_cost.png` and `figures/f5_ablation.png` use the five-method E6 runs. On SYN at 5,000 points, logical payloads are 496,000 bytes for Block, 138,464 bytes for Envelope, and 148,304 bytes for USI. Relative to Block, Envelope stores about 72.1 percent fewer logical bytes and USI about 70.1 percent fewer. The pair structure records 0 logical bytes. These percentages are not process-RSS reductions. Worker RSS peaks in the summary table stay near 155–157 MB for every method, because the series, the query cache, and the interpreter dominate the small index payload.

E6 query medians on SYN are 425.81 ms exhaustive, 446.54 ms pair, 489.60 ms block, 384.48 ms envelope, and 417.27 ms USI. On GAP they are 283.40, 297.97, 377.54, 193.69, and 187.21 ms. The GAP envelope and USI overall median ratios are 1.463 and 1.514, so those two medians are lower than exhaustive search. Figure `figures/f6_correctness.png` shows that every formal run, including these, still evaluates all candidates and records zero pruning. A shorter bar is lower latency of the unpruned implementation, not a pruning rate.

E2 and E6 disagree about whether the indexed call is slower. Both tables are kept. The runs use different commits, different query counts, and different repeat counts, and some build repeats differ by seconds. The available logs do not identify a single cause. Nothing was rerun to replace the slower rows.

### 6.6 AR(1) distribution study

Figure `figures/f7_distribution.png` is an independent empirical study. It does not propose a new index. The design compares \(\rho=0\) with \(\rho=0.95\) on seeds 101, 102, and 103. Each pair reuses innovations. The series drops a burn-in of 256 samples. Queries come from a separate stream. Offline width and tightness use the same 1,000 candidate ranks at each seed and are outside the timed search. The independent unit is the seed, not the sample.

The expectation before the runs was that stronger autocorrelation could narrow the real envelopes. The three seeds show the opposite for width. Block mean width increases by 0.200, 0.180, and 0.180. Envelope mean width increases by 0.510, 0.485, and 0.465.

On the same sampled candidates, the median of \(\sqrt{LB^2}\) rises from 0 to 0.319, 0.281, and 0.313. The median exact distance of those candidates stays near 1.41, with paired changes of about \(-0.001\), \(-0.011\), and \(+0.014\). Tightness, \(\sqrt{LB^2}/D\), therefore rises because the numerator rises. Its sample medians move from 0 to 0.233, 0.211, and 0.238. The fraction of samples with \(LB^2=0\) falls from 0.767, 0.768, and 0.744 to 0.092, 0.114, and 0.104. “Sharply” here describes that drop. It is not a significance test.

The nearest-neighbor distance falls on all three seeds, by 0.366, 0.325, and 0.414. Formal query times do not fall consistently, and every successful E9 query still evaluates 163,449 candidates. Higher autocorrelation widened the measured envelopes, improved the offline bound on a fixed sample, and did not reduce search work.

### 6.7 A real retrieval case

Figure `figures/f8_real_query.png` uses the first query in the GAP core manifest, not a query selected after looking at the matches. \(K=5\), the length range is [32, 64], and both exhaustive search and USI return the same five keys on both repeats.

| Rank | Start | Length | Distance | Exact source | Overlap points |
|---:|---:|---:|---:|---|---:|
| 1 | 278 | 46 | 0.277081 | no | 45 |
| 2 | 273 | 46 | 0.726881 | no | 42 |
| 3 | 1080 | 40 | 0.738883 | no | 0 |
| 4 | 4499 | 33 | 0.740031 | no | 0 |
| 5 | 1334 | 40 | 0.740915 | no | 0 |

The recorded source window is series 1, start 277, length 46, the half-open interval [277, 323). Rank 1 overlaps it by 45 samples. Rank 2 overlaps it by 42. Neither is the source window. Ranks 3–5 do not intersect it. The plotted curves are the scaled, z-normalized query and the z-normalized candidate. They are not invented waveforms. Because the first two matches overlap the source, the five rows are not five independent events.

### 6.8 Comparison with the paper and threats to validity

The paper studies larger collections, a C++ implementation, and a pruning search [1]. This project studies at most 20,000 synthetic points and one 5,000-point UCI prefix, in Python, with pruning disabled. A Python millisecond therefore cannot be placed next to a C++ millisecond and called a speedup or a slowdown relative to the paper.

Internal validity is stronger for correctness than for timing. Match keys were compared exactly, but only on the published workloads. Timing varies across repeats and across commits. The E2 and E6 contrast is reported rather than explained away. External validity is limited by the data scale, by three AR(1) seeds, and by the absence of Algorithm 2. Construct validity of the envelope comparison is limited to logical bytes and to offline width. It does not measure a pruning benefit that the formal path refused to take.

## 7. Challenges and Lessons Learned

The paper's definitions are precise about scaling and normalization, and easy to implement in the wrong order. Scaling after normalization, dividing by \(l\) instead of \(\sqrt{l}\), or using ordinary PAA cuts changes the distance or the bound. The tests pin the ceiling-index examples and the integer segment edges.

Floating-point bounds were the longest design argument. A lower bound that is true for real numbers can exceed a floating-point distance. The project keeps the mathematical inequality, a conservative guard, and a fail-closed switch. Certification of the host arithmetic did not reach the required review state, so the formal path never closes that switch. That decision protects correctness and gives up the paper's main speed mechanism.

Top-K ties cannot use an approximate distance comparison. Two different windows can have distances that look equal after rounding and still have a required order. The key includes identity, and the formal comparison uses the hex of the computed float.

The static tree was a scope choice. A dynamic or disk index would have copied more of the paper's system and more of the unverified author tree. The static prefix tree is enough to store node bounds and to exercise seed search, while refinement keeps the answer exact.

The household series is not one uninterrupted file in the sense the first parser expected. Missing values and time breaks split the UCI text into contiguous pieces. The published prefix is one piece, and its manifest records the gap count. Treating the raw file as a single series would have mixed separate intervals.

Memory limits ruled out materializing every window. The candidate counts already reach hundreds of thousands at 20,000 points. The implementation stores features and identities, not a window matrix.

Reproducible runs needed more than a config name. Each formal directory records the Git commit, the source-tree hash, the lock hash, and the dataset and workload hashes. Later documentation commits do not rewrite those identities.

The first E9 schedule failed because the new series was not declared in the workload compatibility table. Six bind-failure directories were kept. The repair added an explicit compatibility role and did not change the old core workload hashes. The successful matrix was run after that repair.

Disabling production pruning was a scientific choice, not only a missing feature. The measured index can be smaller and still be slower, as in E2, or smaller and sometimes faster, as in part of E6, without skipping a candidate. Those outcomes would be easy to hide by rerunning until the indexed method wins. The logs were left as they are.

The AR(1) result is useful because it does not confirm the simple story. Higher autocorrelation widened the envelopes on every seed. Tightness still improved because the lower bound rose on a sample whose exact distances barely moved. Search work did not shrink. A future study can add certified pruning, Algorithm 2, more than three seeds, and larger series. Those items are not results of this draft.

## 8. References

[1] H. Xiong, H. Zhang, Z. Wang, Z. He, P. Wang, and X. S. Wang, “CIVET: Exploring Compact Index for Variable-Length Subsequence Matching on Time Series,” *Proceedings of the VLDB Endowment*, vol. 17, no. 9, pp. 2123–2135, 2024. DOI: 10.14778/3665844.3665845. The local PDF is CC BY-NC-ND 4.0 and is not redistributed in Git.

[2] G. Hebrail and A. Berard, “Individual Household Electric Power Consumption,” UCI Machine Learning Repository. DOI: 10.24432/C58K54. License: CC BY 4.0. This project uses a local prefix, not the GAP 10M file used by [1].

[3] J. Lin, E. Keogh, S. Lonardi, and B. Chiu, “A symbolic representation of time series, with implications for streaming algorithms,” in *Proc. ACM SIGMOD Workshop on Research Issues in Data Mining and Knowledge Discovery*, 2003. Cited by [1] as reference [24]. The full paper was not re-read for this draft.

[4] J. Shieh and E. Keogh, “iSAX: indexing and mining terabyte sized time series,” in *Proc. ACM SIGKDD*, 2008. Cited by [1] as reference [34]. The full paper was not re-read for this draft.

[5] M. Linardi and T. Palpanas, “ULISSE: ULtra compact Index for variable-length similarity SEarch in data series,” *Proceedings of the VLDB Endowment*, vol. 11, no. 13, 2018. Cited by [1] as reference [25]. The full paper was not re-read for this draft.

The author code was inspected only at the repository-metadata level recorded in `docs/sources.md`. `https://github.com/CIVET-TS/CIVET` returned HTTP 404. `https://github.com/hrxiong/CIVET` exposes C/C++ sources and a GPL-2 license file. No author source file was copied into `src/`.

Software used to run the experiments is pinned in `requirements-lock.txt`. The license fields observed at install time for NumPy, Numba, SciPy, matplotlib, psutil, pytest, and Hypothesis are listed in `docs/sources.md`.

## 9. Links to Deliverables

| Item | Link |
|---|---|
| Repository URL | TO_BE_FILLED |
| Final release commit or tag | TO_BE_FILLED |
| Video URL | TO_BE_FILLED |

These cells stay blank until the owner publishes the repository, chooses the submitted commit, uploads the video, and opens each link outside the account that created it. This draft has not been submitted.
