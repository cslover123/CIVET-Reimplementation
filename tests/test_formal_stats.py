"""Repeat aggregation, paired ratios, and scale projection."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("formal_stats", ROOT / "scripts" / "formal_stats.py")
stats = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(stats)


def _rows():
    return [
        {"method": "exhaustive", "query_id": "1", "status": "ok", "query_ms": "10"},
        {"method": "exhaustive", "query_id": "1", "status": "ok", "query_ms": "30"},
        {"method": "exhaustive", "query_id": "2", "status": "ok", "query_ms": "20"},
        {"method": "exhaustive", "query_id": "2", "status": "ok", "query_ms": "20"},
        {"method": "usi", "query_id": "1", "status": "ok", "query_ms": "40"},
        {"method": "usi", "query_id": "1", "status": "ok", "query_ms": "20"},
        {"method": "usi", "query_id": "2", "status": "ok", "query_ms": "10"},
        {"method": "usi", "query_id": "2", "status": "ok", "query_ms": "10"},
        {"method": "usi", "query_id": "3", "status": "timeout", "query_ms": "1"},
    ]


def test_repeat_median_precedes_query_summary():
    medians = stats.per_query_median(_rows(), "exhaustive", "query_ms")
    assert medians == {"1": 20.0, "2": 20.0}
    summary = stats.summarize(medians)
    assert summary["n"] == 2
    assert summary["median"] == 20.0
    assert stats.exploratory_p95(medians) is None


def test_paired_ratio_is_not_the_ratio_of_medians():
    base = stats.per_query_median(_rows(), "exhaustive", "query_ms")
    other = stats.per_query_median(_rows(), "usi", "query_ms")
    assert other == {"1": 30.0, "2": 10.0}
    paired = stats.paired_ratios(base, other)
    assert paired == {"1": 20.0 / 30.0, "2": 2.0}
    assert stats.summarize(paired)["median"] == 1.3333333333333333
    assert stats.overall_median_ratio(base, other) == 20.0 / 20.0


def test_p95_uses_nearest_rank_only_for_twenty_queries():
    values = list(range(1, 21))
    assert stats.exploratory_p95(values) == 19.0
    assert stats.exploratory_p95(values[:10]) is None


def test_squared_bound_is_converted_before_a_ratio():
    assert stats.sqrt_lb(4.0) == 2.0
    assert stats.sqrt_lb(-1.0) is None
    assert stats.zero_fraction([0.0, 0.0, 2.0]) == 2.0 / 3.0


def test_source_overlap_uses_half_open_intersection():
    relation = stats.source_window_relation
    exact = relation(1, 277, 46, 1, 277, 46)
    assert exact == {"exact_source_match": True, "source_overlap": True, "source_overlap_points": 46}
    rank1 = relation(1, 278, 46, 1, 277, 46)
    assert rank1["exact_source_match"] is False
    assert rank1["source_overlap"] is True
    assert rank1["source_overlap_points"] == 45
    rank2 = relation(1, 273, 46, 1, 277, 46)
    assert rank2["source_overlap_points"] == 42
    adjacent = relation(1, 323, 10, 1, 277, 46)
    assert adjacent == {"exact_source_match": False, "source_overlap": False, "source_overlap_points": 0}
    other_series = relation(2, 277, 46, 1, 277, 46)
    assert other_series["source_overlap"] is False
    assert other_series["source_overlap_points"] == 0


def test_scale_projection_applies_the_safety_factor():
    assert stats.project_scale(10.0, 658449 / 163449, 2.0) == 10.0 * (658449 / 163449) * 2.0
