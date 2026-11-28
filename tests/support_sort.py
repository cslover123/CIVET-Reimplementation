"""Independent canonical full-sort and near-tie ranking checks.

The exhaustive baseline must not import this module. Ranking tolerances are
diagnostics only. They do not change production order and they do not use
``guard_d2``.
"""

from __future__ import annotations

from fractions import Fraction

import numpy as np

from civet.distance import distance_ed
from civet.types import LengthRange, Match, SeriesStore

ATOL = 1e-10
RTOL = 1e-10
DIAG = {
    "oracle_candidates": 0,
    "oracle_pairs": 0,
    "explained_reversals": 0,
}


def canonical_full_sort(
    store: SeriesStore,
    query: np.ndarray,
    lengths: LengthRange,
    k: int,
) -> tuple[Match, ...]:
    """Rank every legal window with ``distance_ed`` and ``Match.key``.

    Enumeration is length-major inside each series: every admissible length,
    then every start. The baseline uses the same length-major order inside a
    tile. This helper is not that tiled search.
    """
    found: list[Match] = []
    for record in store:
        series_length = len(record.values)
        for width in range(lengths.lo, lengths.hi + 1):
            for start in range(series_length - width + 1):
                window = record.values[start : start + width]
                distance = distance_ed(query, window)
                found.append(Match(distance, record.id, start, width))
    found.sort(key=lambda item: item.key)
    return tuple(found[:k])


def _assert_strict_keys(matches: tuple[Match, ...] | list[Match]) -> None:
    previous = None
    for item in matches:
        if previous is not None and not item.key > previous:
            raise AssertionError("matches must be strictly increasing by Match.key")
        previous = item.key


def _close(actual: float, expected: float) -> bool:
    return abs(actual - expected) <= ATOL + RTOL * abs(expected)


def _fraction(value: float) -> Fraction:
    return Fraction.from_float(float(value))


def _sign(left: float, right: float) -> int:
    first = _fraction(left)
    second = _fraction(right)
    if first < second:
        return -1
    if first > second:
        return 1
    return 0


def _gaps_within_error(oracle_a: float, oracle_b: float, canonical_a: float, canonical_b: float) -> bool:
    """True when both observed gaps fit inside the two absolute float errors."""
    oracle_left = _fraction(oracle_a)
    oracle_right = _fraction(oracle_b)
    canonical_left = _fraction(canonical_a)
    canonical_right = _fraction(canonical_b)
    error = abs(oracle_left - canonical_left) + abs(oracle_right - canonical_right)
    return abs(oracle_left - oracle_right) <= error and abs(canonical_left - canonical_right) <= error


def assert_rankings(
    oracle_full: tuple[Match, ...] | list[Match],
    canonical_full: tuple[Match, ...] | list[Match],
    k: int,
) -> None:
    """Check ids, key order, per-candidate error, explained reversals, ties, and Top-K.

    Both sequences must already be strictly increasing by ``Match.key``.
    The absolute-error explanation of a reversal is a diagnostic, not a
    floating-point theorem.
    """
    _assert_strict_keys(oracle_full)
    _assert_strict_keys(canonical_full)
    oracle_ids = [item.candidate_id().as_tuple() for item in oracle_full]
    canonical_ids = [item.candidate_id().as_tuple() for item in canonical_full]
    assert len(oracle_ids) == len(set(oracle_ids))
    assert len(canonical_ids) == len(set(canonical_ids))
    assert set(oracle_ids) == set(canonical_ids)
    by_oracle = {item.candidate_id().as_tuple(): float(item.distance) for item in oracle_full}
    by_canonical = {item.candidate_id().as_tuple(): float(item.distance) for item in canonical_full}
    DIAG["oracle_candidates"] += len(by_oracle)
    unexplained: list[tuple[object, ...]] = []
    for index, left in enumerate(oracle_ids):
        assert _close(by_oracle[left], by_canonical[left])
        for right in oracle_ids[index + 1 :]:
            DIAG["oracle_pairs"] += 1
            oracle_left = by_oracle[left]
            oracle_right = by_oracle[right]
            canonical_left = by_canonical[left]
            canonical_right = by_canonical[right]
            oracle_sign = _sign(oracle_left, oracle_right)
            canonical_sign = _sign(canonical_left, canonical_right)
            if oracle_sign != canonical_sign:
                if _gaps_within_error(oracle_left, oracle_right, canonical_left, canonical_right):
                    DIAG["explained_reversals"] += 1
                else:
                    unexplained.append(
                        (left, right, oracle_left, oracle_right, canonical_left, canonical_right)
                    )
            if oracle_left == oracle_right and canonical_left == canonical_right:
                oracle_before = oracle_ids.index(left) < oracle_ids.index(right)
                canonical_before = canonical_ids.index(left) < canonical_ids.index(right)
                assert oracle_before == canonical_before
    assert unexplained == []
    limit = k if k < len(oracle_ids) else len(oracle_ids)
    oracle_top = set(oracle_ids[:limit])
    canonical_top = set(canonical_ids[:limit])
    if oracle_top != canonical_top:
        for dropped in oracle_top - canonical_top:
            for added in canonical_top - oracle_top:
                assert _sign(by_oracle[dropped], by_oracle[added]) != _sign(
                    by_canonical[dropped], by_canonical[added]
                )
                assert _gaps_within_error(
                    by_oracle[dropped],
                    by_oracle[added],
                    by_canonical[dropped],
                    by_canonical[added],
                )
