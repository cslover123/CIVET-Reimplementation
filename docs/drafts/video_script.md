# English video script

> Superseded historical draft. Do not use its placeholders, recording status or submission instructions as current facts. The [Final Report](../../report/submission/CIVET_report_final.pdf) and [final slides](../../report/submission/CIVET_presentation.pptx) supersede it.

Target spoken length: about 6 minutes 30 seconds to 7 minutes 15 seconds. The draft below is about 860 words. The owner should time a real read-through before recording. This file is a script only. No video has been recorded.

## 0:00–0:45 Opening

On screen: title slide, paper citation, `docs/design/architecture.svg`.

We reimplemented part of CIVET for exact variable-length subsequence matching. The problem is to find the closest pieces of a long series when those pieces can have different lengths. A short query and a longer window can still describe the same shape. Before distances are compared, the query is scaled to the candidate length and both sequences are normalized. Our questions are whether the implementation returns the same matches as exhaustive search, what the compact index costs, how those costs change with data size and length range, and whether autocorrelation changes envelope width and lower-bound tightness.

## 0:45–1:35 Distance

On screen: a short numeric example from the project notes, then the distance formula in `docs/drafts/report.md`.

We scale only the query. The ceiling-index rule repeats existing samples. It does not interpolate. For a query of three values scaled to length five, the result is the first value, the second value twice, and the third value twice. Each sequence is then population z-normalized, and the Euclidean distance is divided by the square root of the candidate length. A constant sequence becomes zeros. The distance is not symmetric, because the stored series is never scaled.

## 1:35–2:35 Index

On screen: architecture diagram, then a Block and Envelope description.

UPAA replaces each window by segment means. The cuts are integer positions, so every sample belongs to one segment. Nearby windows are packed into blocks. Blocks with similar symbolic shapes are grouped into envelopes. The envelope stores a short symbolic summary instead of every window. A static prefix tree routes those envelopes. This is an in-memory Python structure, not the authors' C++ index and not a disk index.

## 2:35–3:30 Code and a small search

On screen: `src/civet/search.py` header, then a pre-recorded or live smoke command.

The search keeps a deterministic Top-K heap. Ties use the series, start, and length, not a distance tolerance. The code can compute lower bounds, but the formal path does not prune. Every candidate is evaluated, and the result is compared with the exhaustive key. Algorithm 2 is not implemented. For the recording, run the smoke validation rather than a formal benchmark. The smoke check only confirms the tiny config and its reference. It is not one of the formal timing runs.

## 3:30–4:30 Correctness and core timing

On screen: `figures/f1_core_latency.png` and `figures/f6_correctness.png`.

Eighteen successful formal runs produced 1,364 query rows and 3,540 match rows. All of them matched the canonical exhaustive result. Prune counters stayed at zero. On the first core workload, the indexed methods were slower than exhaustive. That is a real negative result. Raising K from 1 to 10 increased query time, and the Top-1 keys stayed consistent with the K equals 1 reference. Six failed E9 binds are kept separately and are not counted as successes.

## 4:30–5:20 Storage, scale, and length

On screen: `figures/f4_index_cost.png`, `figures/f2_scalability.png`, and `figures/f3_length_range.png`.

On the five-thousand-point synthetic series, the Block payload is 496,000 bytes. The Envelope payload is 138,464 bytes, and the USI payload is 148,304 bytes. Those are logical index bytes, not process memory. Query time grows from one thousand to twenty thousand points, and it also grows when the candidate length range widens from 32–48 to 32–64. We do not fit a complexity exponent to three points. A later ablation shows some indexed calls with lower median latency than exhaustive, still with zero pruning. The logs do not identify one cause for the change between runs.

## 5:20–6:20 AR(1) study

On screen: `figures/f7_distribution.png`.

This is a separate empirical study, not a new index. We compared autocorrelation 0 and 0.95 on three paired seeds. The same innovations were reused, the series burn-in was discarded, and the queries came from an independent stream. Higher autocorrelation widened both the Block and Envelope means. The absolute lower bound rose, while the median distance of the same sampled candidates stayed near 1.4. Tightness therefore rose because the numerator rose. The nearest-neighbor distance fell, and the fraction of zero bounds dropped sharply in this sample. Formal search still visited every candidate, and query time did not fall consistently. Three seeds are the independent units. Six thousand samples are not six thousand experiments.

## 6:20–7:00 Case, limits, close

On screen: `figures/f8_real_query.png` and the Top-5 table.

The case uses the first fixed household-power query, not a query chosen for a pretty match. The best distance is about 0.277. Its window overlaps the recorded source window by 45 samples, and the second match overlaps it by 42. Neither match is the source window itself. The last three matches do not overlap it, so the five rows should not be described as five unrelated events. We did not recover the paper's C++ speed advantage, and these Python times should not be lined up against the authors' C++ times. Certified pruning and Algorithm 2 remain future work. The useful result of this project is an audited exact path, a compact in-memory index, and a record of where the measured behavior does not match the hoped-for speedup.
