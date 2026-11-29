"""Repeat-aware summaries for formal CSV rows.

The independent unit is the query after the repeat median, except where a
caller explicitly asks for seed-level pairs. Sample rows inside one dataset
are not counted as extra datasets.
"""

from __future__ import annotations

import math
from collections import defaultdict

import numpy as np


def _finite(text: str) -> float | None:
    if text is None or text == "":
        return None
    value = float(text)
    if not math.isfinite(value):
        return None
    return value


def per_query_median(rows: list[dict[str, str]], method: str, field: str) -> dict[str, float]:
    """Median of successful repeats for one method and field, keyed by query id."""
    grouped: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        if row.get("method") != method or row.get("status") != "ok":
            continue
        value = _finite(row.get(field, ""))
        if value is None:
            continue
        grouped[str(row["query_id"])].append(value)
    return {key: float(np.median(np.asarray(values, dtype=np.float64))) for key, values in grouped.items()}


def summarize(values: dict[str, float] | list[float]) -> dict[str, float | int] | None:
    """Median, mean, and full range across distinct units."""
    raw = list(values.values()) if isinstance(values, dict) else list(values)
    if not raw:
        return None
    array = np.asarray(raw, dtype=np.float64)
    return {
        "n": int(array.size),
        "median": float(np.median(array)),
        "mean": float(np.mean(array)),
        "min": float(np.min(array)),
        "max": float(np.max(array)),
    }


def exploratory_p95(values: dict[str, float] | list[float]) -> float | None:
    """Nearest-rank 95th percentile. n below 20 has no stable tail estimate."""
    raw = list(values.values()) if isinstance(values, dict) else list(values)
    if len(raw) < 20:
        return None
    ordered = np.sort(np.asarray(raw, dtype=np.float64))
    index = math.ceil(0.95 * ordered.size) - 1
    return float(ordered[index])


def overall_median_ratio(baseline: dict[str, float], other: dict[str, float]) -> float | None:
    """Ratio of the two query-level medians. This is not a paired speedup."""
    left = summarize(baseline)
    right = summarize(other)
    if left is None or right is None or float(right["median"]) == 0.0:
        return None
    return float(left["median"]) / float(right["median"])


def paired_ratios(baseline: dict[str, float], other: dict[str, float]) -> dict[str, float]:
    """Per-query baseline/other after each side has already taken its repeat median."""
    ratios = {}
    for key, base in baseline.items():
        if key in other and other[key] != 0.0:
            ratios[key] = base / other[key]
    return ratios


def sqrt_lb(lb2: float) -> float | None:
    """Convert a squared lower bound into the distance unit. Negative values stay unavailable."""
    if not math.isfinite(lb2) or lb2 < 0.0:
        return None
    return math.sqrt(lb2)


def zero_fraction(values: list[float]) -> float | None:
    if not values:
        return None
    return float(sum(value == 0.0 for value in values) / len(values))


def source_window_relation(
    series_id: int,
    start: int,
    length: int,
    source_series_id: int,
    source_start: int,
    source_length: int,
) -> dict[str, bool | int]:
    """Compare a match window with the recorded query source window.

    Both windows are half-open. ``source_overlap`` is true when the same series
    has a positive-length intersection. ``exact_source_match`` additionally
    requires the same start and length.
    """
    if min(length, source_length) < 0:
        raise ValueError("window length is negative")
    exact = series_id == source_series_id and start == source_start and length == source_length
    if series_id != source_series_id:
        points = 0
    else:
        points = max(0, min(start + length, source_start + source_length) - max(start, source_start))
    return {
        "exact_source_match": exact,
        "source_overlap": points > 0,
        "source_overlap_points": points,
    }


def project_scale(measured_s: float, candidate_ratio: float, safety: float = 2.0) -> float:
    """Linear extrapolation with the required safety factor. The result is seconds."""
    if measured_s < 0.0 or candidate_ratio < 0.0 or safety < 1.0:
        raise ValueError("projection inputs are invalid")
    return measured_s * candidate_ratio * safety
