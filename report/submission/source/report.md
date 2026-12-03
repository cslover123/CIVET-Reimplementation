---
title: "CIVET Reimplementation: Exact Variable-Length Subsequence Matching, Compact Indexing, and Autocorrelation Analysis"
subtitle: "DSC5003 Storing and Retrieving Data | Track 2: Research Paper Replication"
author: "Zhu Jiqing, Fu Xiaoting, Jiang Zhenni, Chen Yuwei, Li Xinyang"
abstract: |
  This project partially reimplements CIVET for exact variable-length subsequence matching under normalized Euclidean distance. The implementation combines uniform scaling, UPAA features, block and symbolic envelope summaries, a static USI tree, and deterministic Top-K retrieval. Across 18 successful formal runs, all 1,364 query records and 3,540 match records agree with a canonical exhaustive reference. Production pruning remains disabled because runtime certification was incomplete; the experiments do not reproduce the paper's end-to-end speed advantage. On a 5,000-point synthetic series, the envelope payload is 72.1% smaller than the block payload. A paired AR(1) study across three seeds finds that stronger autocorrelation widens real-valued envelopes yet improves offline lower-bound tightness. The results distinguish exactness, index compactness, and bound behavior from actual pruning acceleration.

  **Keywords:** CIVET, Time Series, Variable-Length Subsequence Matching, Compact Indexing, Lower Bounds, Exact Similarity Search, Autocorrelation.
geometry: margin=21mm
header-includes:
  - \usepackage{float}
  - \floatplacement{figure}{H}
  - \usepackage[section]{placeins}
  - \usepackage{microtype}
  - \usepackage{needspace}
fontsize: 10pt
papersize: a4
colorlinks: true
linkcolor: blue
urlcolor: blue
---

\clearpage

## 1. Group Information

Course: DSC5003 Storing and Retrieving Data. Track 2: Research Paper Replication.

| Member | Name | Undergraduate major |
|---|---|---|
| A | Fu Xiaoting | Mathematics |
| B | Jiang Zhenni | Data Science and Big Data Technology |
| C | Chen Yuwei | Data Science and Big Data Technology |
| D | Zhu Jiqing | Computer Science and Technology |
| E | Li Xinyang | Precision Instrumentation |

## 2. Contribution Statement

The five members' responsibilities are listed below. Member D is the lead experimental evaluator. 

| Member | Responsibilities |
|--------------------|------------------------------------------------------------|
| A — Fu Xiaoting | **Paper analysis and mathematical theory:** analysis of the original CIVET paper; study of core mathematical definitions and formulas; mathematical principles and correctness review of lower bounds. |
| B — Jiang Zhenni | **Index structure design and implementation:** block design; envelope design; USI index structure design and implementation review. |
| C — Chen Yuwei | **Retrieval algorithms and correctness validation:** retrieval algorithms; baseline retrieval algorithm; retrieval result correctness validation and test review. |
| D — Zhu Jiqing | **Lead experimental evaluation and independent research:** dataset preparation and processing; benchmark design and execution; scalability experiments; ablation study; AR(1) autocorrelation study; statistical analysis and interpretation of experimental results. |
| E — Li Xinyang | **Technical documentation and presentation:** technical writing; course report integration; presentation material preparation; final deliverable checks. |

**AI assistance.** All core research decisions, experimental sanity checks, result verification, and the interpretation of findings were completed and confirmed by human team members. ChatGPT and Cursor served only for supporting tasks including code drafting, text composition and debugging guidance; they were not relied upon to validate algorithm correctness or draw research conclusions.

\clearpage

## 3. Project Overview

The selected paper is *CIVET: Exploring Compact Index for Variable-Length Subsequence Matching on Time Series*, by Haoran Xiong, Hang Zhang, Zeyu Wang, Zhenying He, Peng Wang and X. Sean Wang, published in *Proceedings of the VLDB Endowment* (PVLDB), volume 17, issue 9, in 2024 [1]. It was selected because it combines a fundamental database retrieval problem with compact indexing, lower-bound reasoning and an experimentally testable search pipeline.

Variable-length subsequence matching asks for the closest windows of a long series when the window length is not fixed in advance. A short query may correspond to a longer or shorter event. Comparing the raw samples directly mixes amplitude with shape, so the query is scaled to the candidate length and both sequences are normalized before the distance is computed [1].

CIVET studies this problem for Euclidean distance and for dynamic time warping. Its indexing idea is to avoid storing every window. Nearby windows share a block. Similar blocks are summarized by an envelope, and a hierarchical index orders those envelopes so that search can skip groups whose lower bound is already worse than the current Top-K [1]. This project reimplements the Euclidean-distance side of that pipeline in Python. It does not implement DTW.

The experiments address four questions that match the code that was actually run.

- RQ1. Does the current implementation return the same exact matches as exhaustive search?
- RQ2. What storage, build time, and query time do the compact index structures cost when pruning is disabled?
- RQ3. How do series length, candidate length range, and K change those costs?
- RQ4. How does autocorrelation change envelope width and lower-bound tightness?

The local answers are limited to the datasets and the unpruned path described below. They are not a reproduction of the paper's end-to-end performance.

## 4. Technical Design

The implemented flow separates index construction from query processing (Figure 1).

![System architecture: build and query paths, with canonical validation. The diagram is an original representation of the local implementation.](figures/architecture.pdf){width=80%}

Data and manifests identify each series by hash. Query preparation loads a fixed array and records the source window separately from the candidate length range. Distance and UPAA turn a candidate into a normalized shape and a short vector of segment means. Block construction packs legal windows into disjoint rectangles. Envelope grouping sorts those blocks by invSAX and stores a symbolic summary. The static USI is a prefix tree over those summaries. Search maintains a Top-K heap, may visit a seed set, and then refines. The benchmark writes query, build, and match rows and compares every indexed match key with the exhaustive key.

The system is an in-memory Python, NumPy, and Numba program. It is not the authors' C++ binary. The tree is static: it is built once for a published series and is not a disk-resident or dynamically updated index. Formal search evaluates every candidate. Lower-bound code exists and is tested, but the production switch stays off because the runtime environment was not certified.

| Paper component [1] | Local implementation and impact |
|---|---|
| C++ evaluation | Python/NumPy/Numba, single-threaded; absolute times are not directly comparable. |
| Author repository | Not built; one reported URL returned 404 and the alternate tree lacked the CMake file referenced by its README. This is a paper-based implementation. |
| Incremental envelope insertion (Sec. 4.3) | Static bulk-built in-memory prefix tree; no dynamic-update or disk-I/O evaluation. |
| Certified lower-bound pruning | Conditional code and tests exist, but the production gate is disabled; no measured pruning benefit. |
| Enhanced scan and DTW | Algorithm 2 and DTW are not implemented. |
| Large GAP and SYN series | Local UCI household-power prefix and Gaussian random-walk prefixes; different scale and data identity. |


The floating-point policy is part of the design. Mathematical bounds are statements about real numbers. Conditional tests permit pruning only when the conservative squared bound exceeds an outward-rounded upper bound for the current retained Top-K plus a guard of $10^{-8}$ in squared-distance units, with a full heap and the relevant certification conditions satisfied. If the environment cannot support that argument, pruning is disabled for the query. The formal runs used that disabled path on purpose.

## 5. Algorithm/System Implementation

### 5.1 Scaling, normalization, and distance

Let the query be $Q=(q_1,\ldots,q_n)$ and the target length be $p$. The scaled query copies existing samples by the ceiling-index rule [1]:

$$
q_i^{p}=q_{\lceil i n/p\rceil},\qquad i=1,\ldots,p.
$$

For output index $i=1,\ldots,p$, the integer expression `(i*n+p-1)//p-1` gives the zero-based input index. It does not interpolate, and it does not scale the stored series. For $Q=(0,10,20)$, length 5 yields $(0,10,10,20,20)$ and length 2 yields $(10,20)$.

Population z-normalization of a length-$l$ vector $X$ is

$$
\mu_X=\frac1l\sum_{i=1}^{l}x_i,\quad
\sigma_X=\sqrt{\frac1l\sum_i(x_i-\mu_X)^2},\quad
\hat x_i=(x_i-\mu_X)/\sigma_X.
$$

A constant vector, including values that differ only by signed zero, becomes the zero vector. Near-constant vectors are not snapped to zero. The length-normalized distance is

$$
D(Q,S)=\frac{1}{\sqrt{|S|}}\,D_{ed}\big(\widehat{Q^{|S|}},\hat S\big).
$$

The order is fixed: scale the query, normalize the scaled query, normalize the candidate independently, then divide the Euclidean distance by $\sqrt{|S|}$. The same kernel is used by exhaustive search and by every indexed method.

### 5.2 UPAA

For $m$ segments on a length-$l$ vector, the cuts are $r_j=\lfloor jl/m\rfloor$. Segment $j$ contains one-based samples $r_{j-1}+1,\ldots,r_j$ (the zero-based slice $[r_{j-1},r_j)$). Its feature is the arithmetic mean of these samples. The example $l=10,m=3$ gives edges $(0,3,6,10)$. This is not ordinary equal-width PAA with a discarded tail.

On real numbers, the segment means lower-bound the equal-length Euclidean distance. For the normalized and length-scaled distance, the pair bound used by the project is

$$
LB_{pair}^{2}(Q,S)=\frac{\lfloor l/m\rfloor}{l}\sum_j\big(u_j(\widehat{Q^l})-u_j(\hat S)\big)^2.
$$

The inequality follows by applying Cauchy–Schwarz within each segment and using its minimum possible size $\lfloor l/m\rfloor$. The implemented conditional bound uses outward interval gaps rather than raw point differences. A direct distance between unnormalized UPAA vectors is not a legal pruning bound.

### 5.3 Blocks, envelopes, and the static tree

A block is a rectangle of starts and lengths. With width $W$ and height $H$, each legal candidate belongs to exactly one block after boundary clipping. Empty rectangles are not stored. The block box is the coordinate-wise minimum and maximum of its members' UPAA features.

Envelopes sort blocks by invSAX (a sortable interleaving of the endpoint symbols; the SAX/iSAX and ULISSE foundations are discussed in [1, 3–5]) and take non-overlapping groups of width $w_s$. The last group may be short. The stored envelope keeps the outward symbolic endpoints of its group, not a copy of every window. The squared envelope bound uses the sum of squared gaps between the query box and decoded symbol intervals, scaled by the paper's $\eta/m$ factor, where $\eta=t/(t+1)$ and $t=\lfloor l_{E,\min}/m\rfloor$.

For any two closed intervals $[a,b]$ and $[c,d]$, define their separation as $g=\max(0,c-b,a-d)$. Let $A_j$ be the union interval of query UPAA features over all allowed candidate lengths and $B_j$ be the corresponding interval for a candidate group. The squared group bound is

$$
LB_{G}^{2}=\frac{t}{m(t+1)}\sum_{j=1}^{m}g(A_j,B_j)^2,\qquad t=\lfloor l_{G,\min}/m\rfloor.
$$

For any member of length $l$, $t/(m(t+1))\leq\lfloor l/m\rfloor/l$. Each interval gap is at most the corresponding feature difference, so the group expression is no greater than the member's squared distance in real arithmetic. Block bounds use real boxes; envelope bounds use decoded outward SAX endpoints (paper Eqs. 15–16). Node bounds use decoded iSAX endpoints covering all descendant envelopes and conservatively use the global minimum length (paper Eq. 22). Symbolic quantization can weaken, but does not strengthen, a containing box bound. The static USI groups envelopes by shared lower-symbol prefixes, retaining upper-prefix information to cover the descendants. The tree is constructed once; it is not dynamically updated. A leaf can contain multiple envelopes. The seed traversal uses node bounds as priorities even when pruning is disabled.

### 5.4 Top-K and what the formal path actually does

A match key is $(\text{distance},\text{series id},\text{start},\text{length})$, compared lexicographically. Equal distances are ordered by identity, not by a tolerance. The heap holds the current best $K$ keys. A group may be skipped only when its conservative squared bound is strictly worse than the worst key in a full heap. Equality is not enough, because an equal distance can still have a smaller identity.

The following pseudocode summarizes the actual unpruned USI path (adapted from the implementation of seed search and refinement, rather than copied from Algorithm 1 of [1]). The leaf budget limits only the seed stage.

\Needspace{20\baselineskip}

```text
H = empty Top-K max-heap
F = min-heap containing (0, root)
processed = empty set
while F is nonempty and visited_leaves < max_visit:
    node = pop_min(F)
    if node is internal:
        push children with advisory node bounds into F
    else:
        for each envelope in node:
            score all its candidates into H
            mark envelope processed
        visited_leaves += 1
for each envelope not in processed:
    score all its candidates into H
return H sorted by the full match key
```

The actual code uses bounded tiles, a shared canonical scoring kernel, and envelope terminal states. All formal methods evaluate the full candidate set; seed search changes the order of evaluation, not its coverage. The accounting invariant is $C=C_{exact}+C_{pruned}$; the exact count is the sum of seed and refinement counts. For a series of length $N$ and candidate range $[a,b]$, the number of legal windows is $C=\sum_{l=a}^{\min(b,N)}(N-l+1)$. Full scoring has work proportional to the sum of candidate lengths, apart from heap, preparation and traversal overheads.

The conditional numerical argument uses binary64 round-to-nearest arithmetic, gradual underflow, bounded normalized values (absolute value at most 32), lengths at most 512, and a squared-distance error bound $E=2^{-30}+2^{-37}+2^{-39}$, for which $2E<10^{-8}$. The outward-rounded threshold and strict comparison protect canonical ordering under those assumptions. Runtime probes did not establish every required condition, notably FTZ/DAZ state and correctly rounded square root. Thus `environment_certified()` remains false. Algorithm 2, DTW and approximate final answers are outside the implemented scope.

## 6. Evaluation and Results

### 6.1 Environment and datasets

The recorded machine is the user-supplied Windows 11 host, build 10.0.26300, with an Intel Core i7-12700H and 32 GB RAM. Formal jobs set the OpenMP, MKL, OpenBLAS, and Numba thread variables to 1. The interpreter was Python 3.11.9 with NumPy 1.26.4, Numba 0.60.0, and matplotlib 3.9.2.

The synthetic series are Gaussian random walks from NumPy's PCG64 generator, seed 20261125. The 1,000-point series is a prefix of the 5,000-point series, which is a prefix of the 20,000-point series. The real series is the first contiguous 5,000 samples of UCI Individual Household Electric Power Consumption, channel Global active power [2]. It is not the authors' GAP 10M file. The manifest records a one-minute grid and no timestamp gap inside that prefix.

Core queries are fixed arrays. Each core query is a source window of length 32–64 scaled to length 48, with independent Gaussian noise whose standard deviation is 0.05 times the original window population standard deviation. The core workload has 20 fixed queries per dataset. The source window is provenance. It does not have to lie inside the candidate length range, and the noisy query is not equal to the raw window. The AR(1) queries come from an innovation stream that is independent of the searched series.

### 6.2 Protocol and correctness

Each formal config names a dataset hash, a workload hash, methods, lengths, $K$, and a repeat count. The harness builds a canonical exhaustive reference and compares the full match key. Distance equality uses the exact hex of the float, not a rounded tolerance. Query time is the search call. Build time and logical index bytes are recorded separately. Exhaustive search has no persistent index, so its index cell is empty and its build time is zero.

The summary used throughout this section takes the median of repeats for each query, then reports the median and the full range of those query medians. Where shown, latency error bars represent that minimum and maximum. They are not confidence intervals. Two speedup numbers are kept apart. The overall median ratio divides the exhaustive median by the other method's median. The paired ratio median is the median of the per-query ratios. A value below one means the indexed call was slower on that summary.

The validation design includes an independent Fraction/Decimal mathematical oracle, a canonical full-sort reference with separately enumerated candidates, and optimized retrieval paths. A historical audit reported 200 workloads with zero canonical mismatches, 1,000 lower-bound checks per layer (pair, block, envelope and node) with zero overshoots, and 100 additional workloads using test-only certification substitutes. These conditional tests are not production pruning results.

The final reported full `pytest` run resulted in 409 passed, 0 failed, 1 skipped, and 1 warning. This supersedes the historical full-suite count from 2026-11-28. The final replication scope is `FUNCTIONAL_NO_PRUNING`; the test result does not certify production pruning.

Eighteen successful formal runs contain 1,364 query rows and 3,540 match rows. Every successful row has status ok, matches the exhaustive key, evaluates every candidate, and has all five prune counters at zero. Runtime certification at the start of each run was false. Six E9 directories failed while binding a dataset that was missing from the workload compatibility table. They remain on disk and are excluded from the success totals. The cumulative formal wall clock is 1,388.248 seconds.

Zero mismatches on these rows are evidence for the executed workloads. They are not a proof for every possible input.

### 6.3 Core search and Top-K

Figure 2 summarizes E2 and E3. E2 uses $K=1$ and three repeats on 20 queries. E3 uses $K=10$ on the same data family.

![Core Top-1 and Top-10 query latency. Whiskers show the full range of per-query medians, not confidence intervals.](figures/f1_core_latency.pdf){width=95%}

On E2 SYN, the query medians are 203.05 ms for exhaustive search, 273.03 ms for envelope search, and 275.14 ms for USI. The overall median ratios are 0.744 and 0.738. On E2 GAP, exhaustive search is 198.44 ms, envelope search is 252.57 ms, and USI is 243.37 ms, with overall ratios 0.786 and 0.815. The indexed methods are slower at the median. Some individual GAP queries have a paired ratio slightly above one. The median still favors exhaustive search.

E3 is more expensive. SYN medians are 363.62 ms and 596.66 ms. GAP medians are 412.11 ms and 630.45 ms. The overall ratios are 0.609 and 0.654. The E3 Top-1 keys agree with the E2 exhaustive Top-1 keys for the same dataset and query. The higher K increases the retained result set and can alter heap and upper-bound maintenance costs. The measurements do not isolate these costs, but the rank-1 answer is unchanged.

The exploratory nearest-rank p95 values in `figures/summary_stats.csv` use 20 queries. They are descriptive. They are not a stable tail estimate.

### 6.4 Scalability and length range

Figure 3 uses one shared list of ten synthetic queries at $N=1000$, $5000$, and $20000$. Candidate counts are 31,449, 163,449, and 658,449. Exhaustive medians are 38.53 ms, 405.79 ms, and 1,809.09 ms. USI medians are 124.60 ms, 608.27 ms, and 2,572.22 ms. USI build medians are 1,690.96 ms, 8,775.90 ms, and 36,351.78 ms. Logical USI sizes are 31,614, 148,304, and 586,783 bytes.

![SYN scalability: query time and USI construction time with identical queries at three series lengths.](figures/f2_scalability.pdf){width=95%}

Only queries 1 and 6 have source windows inside the 1,000-point prefix. The other eight queries are still the same arrays; their self-match flag is false on that prefix because the source window is absent. The 5,000-point exhaustive range, 125.96–464.31 ms, is wide, so these three sizes do not justify a fitted complexity exponent. The 20,000-point run was started only after the 5,000-point measurements projected, with a safety factor of two, under the configured build and query gates. No 50,000-point run was executed.

Figure 4 uses the same ten GAP queries at length ranges [32, 48] and [32, 64]. Candidate counts are 84,337 and 163,449. Exhaustive medians are 198.01 ms and 433.78 ms. USI medians are 310.63 ms and 655.88 ms. USI logical sizes are 90,506 and 148,499 bytes. Queries 5 and 8 have source lengths 60 and 54, outside [32, 48]. Their arrays were not edited. Each range has its own index and its own reference. The range [32, 96] was not run.

![Query latency at two candidate length ranges on the household-power prefix.](figures/f3_length_range.pdf){width=95%}

### 6.5 Index cost and ablation

Figures 5 and 6 use the five-method E6 runs. On SYN at 5,000 points, logical payloads are 496,000 bytes for Block, 138,464 bytes for Envelope, and 148,304 bytes for USI. Relative to Block, Envelope stores about 72.1 percent fewer logical bytes and USI about 70.1 percent fewer. The pair structure records 0 logical bytes. These percentages are not process-RSS reductions. Worker RSS peaks in the summary table stay near 155–157 MB for every method, The index payload is small relative to the sampled worker RSS; the experiment does not decompose RSS by component.

![Logical index payload and median construction time in E6; logical bytes are not process RSS.](figures/f4_index_cost.pdf){width=95%}

E6 query medians on SYN are 425.81 ms exhaustive, 446.54 ms pair, 489.60 ms block, 384.48 ms envelope, and 417.27 ms USI. On GAP they are 283.40, 297.97, 377.54, 193.69, and 187.21 ms. The GAP envelope and USI overall median ratios are 1.463 and 1.514, so those two medians are lower than exhaustive search. Figure 7 shows that every formal run, including these, still evaluates all candidates and records zero pruning. A shorter bar is lower latency of the unpruned implementation, not a pruning rate.

![Five-method ablation under the unpruned configuration. Whiskers show the full range of query medians.](figures/f5_ablation.pdf){width=95%}

![Candidate accounting for successful formal runs: the exact-evaluation fraction is one and all five production prune counters are zero.](figures/f6_correctness.pdf){width=95%}

E2 and E6 disagree about whether the indexed call is slower. Both tables are kept. The runs use different commits, different query counts, and different repeat counts, and some build repeats differ by seconds. The available logs do not identify a single cause. Nothing was rerun to replace the slower rows.

### 6.6 AR(1) distribution study

Figure 8 presents an independent empirical study. It does not propose a new index. The design compares $\rho=0$ with $\rho=0.95$ on seeds 101, 102, and 103. Each pair reuses innovations. The series drops a burn-in of 256 samples. Queries come from a separate stream. The recurrence is $x_0=\epsilon_0$ and $x_t=\rho x_{t-1}+\sqrt{1-\rho^2}\,\epsilon_t$, where $\epsilon_t\sim N(0,1)$. PCG64(seed) generates 5,256 innovations, of which the first 256 resulting samples are discarded. Each condition retains 5,000 points; PCG64(seed+1000003) generates ten length-48 queries with no query burn-in, paired across conditions but independent of the searched series. All six datasets use [32,64], $m=W=H=8$, $w_s=4$, 8-bit SAX, $K=1$, two repeats and exhaustive, block and envelope methods. Measured lag-1 correlations range from -0.006 to 0.010 for $\rho=0$ and 0.950 to 0.953 (rounded) for $\rho=0.95$. Offline diagnostics sample 100 distinct ranks per query using PCG64(seed+2000003+query ID), paired across conditions. Width is the mean of coordinate-wise upper minus lower endpoints, measured before SAX quantization for envelopes. Tightness is the decoded envelope bound divided by the canonical candidate distance. The 1,000 samples per condition and seed are outside timed search. The independent unit is the seed, not the sample.

![Paired AR(1) results for three seeds: pre-quantization width, lower bounds and distance diagnostics.](figures/f7_distribution.pdf){width=95%}

The expectation before the runs was that stronger autocorrelation could narrow the real envelopes. The three seeds show the opposite for width. Block mean width increases by 0.200, 0.180, and 0.180. Envelope mean width increases by 0.510, 0.485, and 0.465.

On the same sampled candidates, the median of $\sqrt{LB^2}$ rises from 0 to 0.319, 0.281, and 0.313. The median exact distance of those candidates stays near 1.41, with paired changes of about $-0.001$, $-0.011$, and $+0.014$. The simultaneous increase in absolute bound and nearly stable median sampled distance supports an improvement in bound tightness rather than an explanation based solely on a shrinking denominator; these aggregate medians do not establish a sample-wise causal decomposition. Its sample medians move from 0 to 0.233, 0.211, and 0.238. The fraction of samples with $LB^2=0$ falls from 0.767, 0.768, and 0.744 to 0.092, 0.114, and 0.104. “Sharply” here describes that drop. It is not a significance test.

The nearest-neighbor distance falls on all three seeds, by 0.366, 0.325, and 0.414. Formal query times do not fall consistently, and every successful E9 query still evaluates 163,449 candidates. Higher autocorrelation widened the measured envelopes, improved the offline bound on a fixed sample, and did not reduce search work.

### 6.7 A real retrieval case

Figure 9 uses the first query in the GAP core manifest, not a query selected after looking at the matches. $K=5$, the length range is [32, 64], and both exhaustive search and USI return the same five keys on both repeats.

\Needspace{10\baselineskip}

| Rank | Start | Length | Distance | Exact source | Overlap points |
|---:|---:|---:|---:|---|---:|
| 1 | 278 | 46 | 0.277081 | no | 45 |
| 2 | 273 | 46 | 0.726881 | no | 42 |
| 3 | 1080 | 40 | 0.738883 | no | 0 |
| 4 | 4499 | 33 | 0.740031 | no | 0 |
| 5 | 1334 | 40 | 0.740915 | no | 0 |

The recorded source window is series 1, start 277, length 46, the half-open interval [277, 323). Rank 1 overlaps it by 45 samples. Rank 2 overlaps it by 42. Neither is the source window. Ranks 3–5 do not intersect it. The plotted curves are the scaled, z-normalized query and the z-normalized candidate. They are not invented waveforms. Because the first two matches overlap the source, the five rows are not five independent events.

![Five actual household-power matches, showing scaled and independently normalized query and candidate shapes.](figures/f8_real_query.pdf){width=65%}

## 6.8 Comparison with the paper and threats to validity

The paper studies larger collections, a C++ implementation, and a pruning search [1]. Its GAP, CAP and SYN workloads each contain 10 million points with a default length range of [256,512]; it compares against UCR, UCR-US and ULISSE. The local evaluation uses an exhaustive reference and structural variants rather than reproducing those external baselines. The original study reports compact indexing and pruning-based acceleration; our storage results are qualitatively consistent with compactness, but query acceleration is not reproduced. This project studies at most 20,000 synthetic points and one 5,000-point UCI prefix, in Python, with pruning disabled. A Python millisecond therefore cannot be placed next to a C++ millisecond and called a speedup or a slowdown relative to the paper.

Internal validity is stronger for correctness than for timing. Match keys were compared exactly, but only on the published workloads. Timing varies across repeats and across commits. The E2 and E6 contrast is reported rather than explained away. External validity is limited by the data scale, by three AR(1) seeds, and by the absence of Algorithm 2. Construct validity of the envelope comparison is limited to logical bytes and to offline width. It does not measure a pruning benefit that the formal path refused to take.

## 7. Challenges and Lessons Learned

The paper's definitions are precise about scaling and normalization, and easy to implement in the wrong order. Scaling after normalization, dividing by $l$ instead of $\sqrt{l}$, or using ordinary PAA cuts changes the distance or the bound. The tests pin the ceiling-index examples and the integer segment edges.

Floating-point bounds were the longest design argument. A lower bound that is true for real numbers can exceed a floating-point distance. The project keeps the mathematical inequality, a conservative guard, and a fail-closed switch. Certification of the host arithmetic did not reach the required review state, so the formal path never closes that switch. That decision protects correctness and gives up the paper's main speed mechanism.

Top-K ties cannot use an approximate distance comparison. Two different windows can have distances that look equal after rounding and still have a required order. The key includes identity, and the formal comparison uses the hex of the computed float.

The static tree was a scope choice. A dynamic or disk index would have copied more of the paper's system and more of the unverified author tree. The static prefix tree is enough to store node bounds and to exercise seed search, while refinement keeps the answer exact.

The household series is not one uninterrupted file in the sense the first parser expected. Missing values and time breaks split the UCI text into contiguous pieces. The published prefix is one piece, and its manifest records the gap count. Treating the raw file as a single series would have mixed separate intervals.

Memory limits ruled out materializing every window. The candidate counts already reach hundreds of thousands at 20,000 points. The implementation stores features and identities, not a window matrix.

Reproducible runs needed more than a config name. Each formal directory records the Git commit, the source-tree hash, the lock hash, and the dataset and workload hashes. Later documentation commits do not rewrite those identities.

The first E9 schedule failed because the new series was not declared in the workload compatibility table. Six bind-failure directories were kept. The repair added an explicit compatibility role and did not change the old core workload hashes. The successful matrix was run after that repair.

Disabling production pruning was a correctness-preserving scope decision under the available certification evidence. The measured index can be smaller and still be slower, as in E2, or smaller and sometimes faster, as in part of E6, without skipping a candidate. Both sets of measurements were retained, including unfavorable timing results.

The AR(1) result is useful because it does not confirm the simple story. Higher autocorrelation widened the envelopes on every seed. Tightness improved alongside a higher median lower bound and little change in the median sampled exact distance. Search work did not shrink. A future study can add certified pruning, Algorithm 2, more than three seeds, and larger series. Those items are outside the scope of the reported results.

\clearpage

## 8. References

[1] H. Xiong, H. Zhang, Z. Wang, Z. He, P. Wang, and X. S. Wang, “CIVET: Exploring Compact Index for Variable-Length Subsequence Matching on Time Series,” *Proceedings of the VLDB Endowment*, vol. 17, no. 9, pp. 2123–2135, 2024. DOI: 10.14778/3665844.3665845. The local PDF is CC BY-NC-ND 4.0 and is not redistributed in Git.

[2] G. Hebrail and A. Berard, “Individual Household Electric Power Consumption,” UCI Machine Learning Repository. DOI: 10.24432/C58K54. License: CC BY 4.0. This project uses a local prefix, not the GAP 10M file used by [1].

[3] J. Lin, E. Keogh, S. Lonardi, and B. Chiu, “A symbolic representation of time series, with implications for streaming algorithms,” in *Proc. ACM SIGMOD Workshop on Research Issues in Data Mining and Knowledge Discovery*, 2003. Cited by [1] as reference [24]. Bibliographic details follow [1].

[4] J. Shieh and E. Keogh, “iSAX: indexing and mining terabyte sized time series,” in *Proc. ACM SIGKDD*, 2008. Cited by [1] as reference [34]. Bibliographic details follow [1].

[5] M. Linardi and T. Palpanas, “Scalable, variable-length similarity search in data series: The ULISSE approach,” *Proceedings of the VLDB Endowment*, vol. 11, no. 13, pp. 2236–2248, 2018. Cited by [1] as reference [25]. Bibliographic details follow [1].

The author code was inspected only at the repository-metadata level recorded in `docs/sources.md`. `https://github.com/CIVET-TS/CIVET` returned HTTP 404. `https://github.com/hrxiong/CIVET` exposes C/C++ sources and a GPL-2 license file. No author source file was copied into `src/`.

Software used to run the experiments is pinned in `requirements-lock.txt`. The license fields observed at install time for NumPy, Numba, SciPy, matplotlib, psutil, pytest, and Hypothesis are listed in `docs/sources.md`.

## 9. Links to Deliverables

| Item | Link |
|---|---|
| Repository URL | [CIVET GitHub Repository](https://github.com/cslover123/CIVET-Reimplementation) |
| Final release tag | [v1.0-course-submission](https://github.com/cslover123/CIVET-Reimplementation/tree/v1.0-course-submission) |
| Presentation video | [DSC5003 - CIVET](https://meeting.tencent.com/crm/2YgVk56o0a) |


The repository contains the implementation, experiment configurations,evaluation evidence, and course deliverables. The recorded Englishpresentation provides an overview of the system, implementation,experimental results, and independent AR(1) autocorrelation study.