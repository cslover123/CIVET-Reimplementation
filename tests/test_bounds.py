"""Fraction checks for downward bounds, upper_d2, and fail-closed pruning.

The heap objects here are test doubles. ``environment_certified()`` remains
false; a double with ``certified=True`` only exercises the decision rule.
"""

from __future__ import annotations

import math
from fractions import Fraction

import numpy as np
import pytest
from hypothesis import given, seed, settings
from hypothesis import strategies as st
from numba import get_num_threads

import civet.bounds as bounds_module
from civet.bounds import (
    GUARD_D2,
    box_lb2,
    can_prune,
    environment_certified,
    gap_interval,
    pair_lb2,
    proven_absolute_error,
)
from civet.data import get_slice, iter_candidates
from civet.distance import distance_ed, distance_from_z, normalize, upper_d2
from civet.types import (
    BoundBox,
    CandidateID,
    IndexConfig,
    LengthRange,
    Match,
    QueryCache,
    SeriesRecord,
    SeriesStore,
)
from civet.upaa import prepare_query, upaa_interval

DIAG = {
    "pair_checks": 0,
    "pair_overshoot": 0,
    "box_members": 0,
    "block_members": 0,
    "envelope_members": 0,
    "node_members": 0,
    "upper_checks": 0,
    "upper_violations": 0,
    "upper_inf": 0,
    "upper_max_excess": 0.0,
    "guard_checks": 0,
    "guard_max_error": 0.0,
    "guard_worst": "",
    "prune_decisions": 0,
    "pruned_members": 0,
    "positive_prune": 0,
    "hypothesis_gaps": 0,
    "hand_reverse_pair": None,
    "hand_set": None,
}
CI = settings(derandomize=True, max_examples=100, deadline=None)
E_EXACT = Fraction(1, 2**30) + Fraction(1, 2**37) + Fraction(1, 2**39)


class DecisionDouble:
    """Read-only stand-in. ``threshold2`` scans; it is not an O(1) TopK cache."""

    def __init__(self, uppers: list[float], capacity: int, certified: bool) -> None:
        self.uppers = list(uppers)
        self.capacity = capacity
        self.certified = certified

    def threshold2(self) -> float:
        if len(self.uppers) < self.capacity:
            return math.inf
        return max(self.uppers)


def _fraction_gap(a: float, b: float, c: float, d: float) -> Fraction:
    return max(
        Fraction(0),
        Fraction.from_float(float(a)) - Fraction.from_float(float(d)),
        Fraction.from_float(float(c)) - Fraction.from_float(float(b)),
    )


def _real_d2(left: np.ndarray, right: np.ndarray) -> Fraction:
    total = Fraction(0)
    for first, second in zip(left, right, strict=True):
        diff = Fraction.from_float(float(first)) - Fraction.from_float(float(second))
        total += diff * diff
    return total / len(left)


def _exact_expression(left_box: BoundBox, right_box: BoundBox, numerator: int, denominator: int) -> Fraction:
    total = Fraction(0)
    for index in range(left_box.lower.shape[0]):
        gap = _fraction_gap(
            left_box.lower[index],
            left_box.upper[index],
            right_box.lower[index],
            right_box.upper[index],
        )
        total += gap * gap
    return Fraction(numerator, denominator) * total


def _assert_pair(left: np.ndarray, right: np.ndarray, segments: int) -> None:
    qbox = upaa_interval(left, segments)
    sbox = upaa_interval(right, segments)
    bound = pair_lb2(qbox, sbox, int(left.shape[0]), segments)
    exact = _exact_expression(qbox, sbox, int(left.shape[0]) // segments, int(left.shape[0]))
    real = _real_d2(left, right)
    returned = Fraction.from_float(float(bound))
    if not returned <= exact <= real:
        DIAG["pair_overshoot"] += 1
        raise AssertionError(
            f"pair overshoot l={left.shape[0]} m={segments} lb={bound!r} "
            f"left={[float(v).hex() for v in left[:8]]}"
        )
    DIAG["pair_checks"] += 1
    distance = distance_from_z(left, right)
    error = abs(Fraction.from_float(float(distance)) ** 2 - real)
    if error > E_EXACT:
        raise AssertionError(f"guard audit exceeded E: {float(error)!r}")
    DIAG["guard_checks"] += 1
    if float(error) >= DIAG["guard_max_error"]:
        DIAG["guard_max_error"] = float(error)
        DIAG["guard_worst"] = f"l={left.shape[0]} m={segments}"
    _assert_upper(left, right)


def _assert_upper(left: np.ndarray, right: np.ndarray) -> None:
    upper = upper_d2(left, right)
    DIAG["upper_checks"] += 1
    if math.isinf(upper):
        DIAG["upper_inf"] += 1
        return
    real = _real_d2(left, right)
    got = Fraction.from_float(float(upper))
    if got < real:
        DIAG["upper_violations"] += 1
        raise AssertionError(f"upper_d2 underestimated {upper!r}")
    excess = float(got - real)
    if excess > DIAG["upper_max_excess"]:
        DIAG["upper_max_excess"] = excess


def _vector(rng: np.random.Generator, length: int, kind: str) -> np.ndarray:
    if kind == "constant":
        return np.full(length, 1.25, dtype=np.float64)
    if kind == "near":
        values = np.full(length, 1.0, dtype=np.float64)
        values[-1] = np.nextafter(1.0, 2.0)
        return values
    if kind == "boundary":
        values = rng.uniform(-32.0, 32.0, size=length)
        values[0] = 32.0
        values[1] = -32.0
        return values.astype(np.float64)
    if kind == "normalized":
        raw = rng.normal(size=length)
        raw[0] = 1e6
        raw[1] = -1e6
        return normalize(raw)
    if kind == "subnormal":
        values = np.zeros(length, dtype=np.float64)
        values[0] = np.nextafter(0.0, 1.0)
        values[-1] = -np.nextafter(0.0, 1.0)
        return values
    return rng.uniform(-32.0, 32.0, size=length).astype(np.float64)


@pytest.mark.parametrize(
    ("a", "b", "c", "d", "gap"),
    [
        (0.0, 1.0, 2.0, 3.0, 1.0),
        (-2.0, 0.0, 1.0, 3.0, 1.0),
        (0.0, 2.0, 1.0, 3.0, 0.0),
        (0.0, 1.0, 1.0, 2.0, 0.0),
        (-3.0, -2.0, -1.0, 0.0, 1.0),
        (2.0, 2.0, 5.0, 5.0, 3.0),
    ],
)
def test_group_a_gap_hand_fixtures(a: float, b: float, c: float, d: float, gap: float) -> None:
    forward = gap_interval(a, b, c, d)
    backward = gap_interval(c, d, a, b)
    exact = _fraction_gap(a, b, c, d)
    assert forward == backward
    assert forward >= 0.0
    assert Fraction.from_float(forward) <= exact
    assert exact == Fraction(gap)
    if gap > 0.0:
        assert forward > 0.0


def test_group_b_gap_edges_overflow_and_invalid_order() -> None:
    assert gap_interval(-0.0, 0.0, -0.0, 0.0) == 0.0
    assert gap_interval(0.0, 1.0, 0.5, 0.75) == 0.0
    tiny = np.nextafter(0.0, 1.0)
    small = gap_interval(0.0, 0.0, tiny, tiny)
    assert Fraction.from_float(small) <= _fraction_gap(0.0, 0.0, tiny, tiny)
    assert gap_interval(float("nan"), 0.0, 1.0, 2.0) == 0.0
    assert gap_interval(0.0, 0.0, math.inf, math.inf) == 0.0
    assert gap_interval(-1e308, -1e308, 1e308, 1e308) == 0.0
    wide = gap_interval(0.0, 0.0, 1e300, 1e300)
    assert wide > 0.0
    assert Fraction.from_float(wide) <= _fraction_gap(0.0, 0.0, 1e300, 1e300)
    with pytest.raises(ValueError):
        gap_interval(1.0, 0.0, 0.0, 1.0)
    with pytest.raises(ValueError):
        gap_interval(True, 1.0, 2.0, 3.0)


@seed(20261125)
@CI
@given(
    a=st.floats(-32, 32, allow_nan=False, allow_infinity=False, width=64),
    b=st.floats(-32, 32, allow_nan=False, allow_infinity=False, width=64),
    c=st.floats(-32, 32, allow_nan=False, allow_infinity=False, width=64),
    d=st.floats(-32, 32, allow_nan=False, allow_infinity=False, width=64),
)
def test_group_b_random_ordered_gaps_stay_below_the_exact_gap(a: float, b: float, c: float, d: float) -> None:
    left_lo, left_hi = (a, b) if a <= b else (b, a)
    right_lo, right_hi = (c, d) if c <= d else (d, c)
    got = gap_interval(left_lo, left_hi, right_lo, right_hi)
    assert got >= 0.0
    assert Fraction.from_float(got) <= _fraction_gap(left_lo, left_hi, right_lo, right_hi)
    DIAG["hypothesis_gaps"] += 1


def test_group_c_hand_pair_and_set_values() -> None:
    query = np.array([1.0, 2.0], dtype=np.float64)
    same = np.array([4.0, 4.0, 7.0, 7.0], dtype=np.float64)
    flipped = np.array([7.0, 7.0, 4.0, 4.0], dtype=np.float64)
    assert distance_ed(query, same) == 0.0
    assert distance_ed(query, flipped) == 2.0
    zero_query = normalize(query)
    zero_same = normalize(same)
    zero_flip = normalize(flipped)
    # The length-2 query is scaled by distance_ed. Compare the scaled z directly.
    from civet.distance import prepare_scaled

    scaled_same = prepare_scaled(query, LengthRange(4, 4))[0]
    assert pair_lb2(upaa_interval(scaled_same, 4), upaa_interval(zero_same, 4), 4, 4) == 0.0
    reverse = pair_lb2(upaa_interval(scaled_same, 4), upaa_interval(zero_flip, 4), 4, 4)
    real_reverse = _real_d2(scaled_same, zero_flip)
    assert Fraction.from_float(reverse) <= real_reverse
    assert reverse > 3.0
    DIAG["hand_reverse_pair"] = reverse
    left = normalize(np.array([0.0, 0.0, 0.0, 1.0, 1.0], dtype=np.float64))
    right = normalize(np.array([1.0, 1.0, 1.0, 0.0, 0.0], dtype=np.float64))
    cache = prepare_query(np.array([0.0, 0.0, 0.0, 1.0, 1.0], dtype=np.float64), IndexConfig(LengthRange(5, 5), m=3))
    member = upaa_interval(right, 3)
    pair = pair_lb2(upaa_interval(cache.z_by_length[0], 3), member, 5, 3)
    boxed = box_lb2(cache, member, 5, 3)
    assert Fraction.from_float(pair) <= _real_d2(cache.z_by_length[0], right)
    assert Fraction.from_float(boxed) <= _real_d2(cache.z_by_length[0], right)
    assert pair > 0.0 and boxed > 0.0
    DIAG["hand_reverse_pair"] = reverse
    DIAG["hand_set"] = (pair, boxed)
    assert left.shape == (5,)


def test_group_d_g_h_thousand_pair_upper_and_guard_checks() -> None:
    rng = np.random.Generator(np.random.PCG64(20261125))
    kinds = ("uniform", "constant", "near", "boundary", "normalized", "subnormal")
    for index in range(1000):
        if index < 10:
            length = 2
        elif index < 20:
            length = 512
        elif index % 29 == 0:
            length = 511
        else:
            length = 3 + (index % 28)
        kind = kinds[index % len(kinds)]
        other = kinds[(index + 2) % len(kinds)]
        if kind == "normalized" and length > 64:
            kind = "uniform"
        if other == "normalized" and length > 64:
            other = "boundary"
        left = _vector(rng, length, kind)
        right = _vector(rng, length, other)
        if index % 5 == 0:
            segments = 1
        elif index % 5 == 1:
            segments = length
        else:
            segments = 1 + (index % (length - 1))
        _assert_pair(left, right, segments)
    assert DIAG["pair_checks"] >= 1000
    assert DIAG["pair_overshoot"] == 0
    assert DIAG["upper_checks"] >= 1000
    assert DIAG["upper_violations"] == 0
    assert DIAG["guard_checks"] >= 1000
    assert DIAG["guard_max_error"] <= float(E_EXACT)
    assert 2.0 * proven_absolute_error() < GUARD_D2


def test_group_g_adversarial_upper_bounds() -> None:
    samples = [
        (np.array([0.0, -0.0]), np.array([0.0, 0.0])),
        (np.array([1.0, np.nextafter(1.0, 2.0)]), np.array([1.0, 1.0])),
        (np.array([np.nextafter(0.0, 1.0), 0.0]), np.array([0.0, -np.nextafter(0.0, 1.0)])),
        (np.array([32.0, -32.0, 32.0, -32.0]), np.array([-32.0, 32.0, -32.0, 32.0])),
        (np.full(512, 32.0), np.linspace(-32.0, 32.0, 512)),
    ]
    before = DIAG["upper_violations"]
    for left, right in samples:
        _assert_upper(np.asarray(left, dtype=np.float64), np.asarray(right, dtype=np.float64))
    huge = np.array([1e308, 1e308], dtype=np.float64)
    other = np.array([-1e308, 0.0], dtype=np.float64)
    assert math.isinf(upper_d2(huge, other))
    DIAG["upper_checks"] += 1
    DIAG["upper_inf"] += 1
    assert DIAG["upper_violations"] == before


def _cover_box(parts: list[BoundBox]) -> BoundBox:
    lower = np.vstack([part.lower for part in parts]).min(axis=0)
    upper = np.vstack([part.upper for part in parts]).max(axis=0)
    return BoundBox(lower, upper)


def _members(length: int, lo: int, hi: int, w: int, h: int) -> list[list[tuple[int, int]]]:
    blocks: list[list[tuple[int, int]]] = []
    for start0 in range(0, length - lo + 1, w):
        for length0 in range(lo, hi + 1, h):
            group: list[tuple[int, int]] = []
            for start in range(start0, min(start0 + w, length - lo + 1)):
                for width in range(length0, min(length0 + h, hi + 1)):
                    if start + width <= length:
                        group.append((start, width))
            if group:
                blocks.append(group)
    return blocks


def test_group_e_and_f_virtual_layers_cover_every_member() -> None:
    rng = np.random.Generator(np.random.PCG64(20261125))
    series = rng.normal(size=200)
    record = SeriesRecord(7, series)
    store = SeriesStore((record,))
    lengths = LengthRange(4, 12)
    segments = 2
    cache = prepare_query(rng.normal(size=6), IndexConfig(lengths, m=segments))
    blocks = _members(len(series), lengths.lo, lengths.hi, 2, 2)
    windows: dict[tuple[int, int], tuple[np.ndarray, BoundBox]] = {}
    for group in blocks:
        for start, width in group:
            assert (start, width) not in windows
            z = normalize(get_slice(store, CandidateID(7, start, width)))
            windows[(start, width)] = (z, upaa_interval(z, segments))
    small = [windows[item] for item in blocks[0]]
    _check_layer(cache, small, min(blocks[0], key=lambda item: item[1])[1], "box_members")
    envelopes = []
    for offset in range(0, len(blocks), 4):
        merged: list[tuple[int, int]] = []
        for group in blocks[offset : offset + 4]:
            merged.extend(group)
        envelopes.append(merged)
    for group in blocks:
        rows = [windows[item] for item in group]
        _check_layer(cache, rows, min(item[1] for item in group), "block_members")
    for group in envelopes:
        rows = [windows[item] for item in group]
        _check_layer(cache, rows, min(item[1] for item in group), "envelope_members")
    node_rows = [windows[item] for group in blocks for item in group]
    _check_layer(cache, node_rows, lengths.lo, "node_members")
    assert len(windows) >= 1000
    assert DIAG["box_members"] >= 1
    assert DIAG["block_members"] == len(windows)
    assert DIAG["envelope_members"] == len(windows)
    assert DIAG["node_members"] == len(windows)
    _check_layer(cache, small, lengths.lo, "box_members")
    lied = box_lb2(cache, _cover_box([row[1] for row in node_rows]), lengths.hi, segments)
    assert can_prune(lied, DecisionDouble([0.0], 1, certified=False)) is False
    assert environment_certified() is False


def _check_layer(cache, rows: list[tuple[np.ndarray, BoundBox]], min_length: int, bucket: str) -> None:
    covered = _cover_box([row[1] for row in rows])
    bound = box_lb2(cache, covered, min_length, int(cache.lower_by_length.shape[1]))
    exact = _exact_expression(
        cache.box,
        covered,
        min_length // int(cache.lower_by_length.shape[1]),
        int(cache.lower_by_length.shape[1]) * (min_length // int(cache.lower_by_length.shape[1]) + 1),
    )
    assert Fraction.from_float(float(bound)) <= exact
    for vector, _box in rows:
        offset = int(vector.shape[0]) - cache.lengths.lo
        real = _real_d2(cache.z_by_length[offset], vector)
        assert exact <= real
        DIAG[bucket] += 1


def test_group_i_and_j_threshold_is_the_max_upper_and_strict() -> None:
    assert environment_certified() is False
    empty = DecisionDouble([], 2, True)
    partial = DecisionDouble([0.2], 2, True)
    assert can_prune(100.0, empty) is False
    assert can_prune(100.0, partial) is False
    assert can_prune(100.0, DecisionDouble([0.2, 0.3], 2, False)) is False
    missing = DecisionDouble([0.2], 1, True)
    del missing.certified
    assert can_prune(100.0, missing) is False
    assert can_prune(1.0, DecisionDouble([math.inf], 1, True)) is False
    assert can_prune(1.0, DecisionDouble([math.nan], 1, True)) is False
    assert can_prune(1.0, DecisionDouble([-0.1], 1, True)) is False
    assert can_prune(math.nan, DecisionDouble([1.0], 1, True)) is False
    assert can_prune(math.inf, DecisionDouble([1.0], 1, True)) is False
    assert can_prune(-1.0, DecisionDouble([1.0], 1, True)) is False
    safe = math.nextafter(1.0 + GUARD_D2, math.inf)
    full = DecisionDouble([1.0], 1, True)
    assert can_prune(safe, full) is False
    assert can_prune(math.nextafter(safe, -math.inf), full) is False
    assert can_prune(math.nextafter(safe, math.inf), full) is True
    # The worst Match is not the largest upper_d2.
    contract = DecisionDouble([0.1, 5.0], 2, True)
    kth_only = DecisionDouble([0.1], 1, True)
    assert can_prune(1.0, contract) is False
    assert can_prune(1.0, kth_only) is True


def test_group_k_near_tie_and_zero_distance_are_not_pruned() -> None:
    query = np.array([0.0, 0.0], dtype=np.float64)
    first = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    second = np.array([0.0, 1.0, 2.0], dtype=np.float64)
    assert distance_ed(query, first) == 1.0
    assert distance_ed(query, second) == 0.9999999999999999
    cache = prepare_query(query, IndexConfig(LengthRange(3, 3), m=1))
    z0 = normalize(first)
    z1 = normalize(second)
    upper0 = upper_d2(cache.z_by_length[0], z0)
    upper1 = upper_d2(cache.z_by_length[0], z1)
    lb0 = pair_lb2(upaa_interval(cache.z_by_length[0], 1), upaa_interval(z0, 1), 3, 1)
    lb1 = pair_lb2(upaa_interval(cache.z_by_length[0], 1), upaa_interval(z1, 1), 3, 1)
    assert can_prune(lb1, DecisionDouble([upper0], 1, True)) is False
    assert can_prune(lb0, DecisionDouble([upper1], 1, True)) is False
    zero = upper_d2(z0, z0)
    assert zero == 0.0
    assert can_prune(0.0, DecisionDouble([0.0], 1, True)) is False
    low = Match(0.0, 1, 0, 2)
    high = Match(0.0, 2, 0, 2)
    assert low.key < high.key


def test_group_l_untrusted_cache_cannot_authorize_pruning() -> None:
    cache = QueryCache(
        (np.array([-1.0, 1.0], dtype=np.float64),),
        np.array([[3.0, 3.0]], dtype=np.float64),
        np.array([[3.0, 3.0]], dtype=np.float64),
        BoundBox(np.array([3.0, 3.0]), np.array([3.0, 3.0])),
        LengthRange(2, 2),
    )
    qz = np.array([-1.0, 1.0], dtype=np.float64)
    sz = np.array([-1.0, 1.0], dtype=np.float64)
    real_interval = upaa_interval(sz, 2)
    mean = Fraction.from_float(-1.0)
    stored = Fraction.from_float(float(cache.lower_by_length[0, 0]))
    assert not stored <= mean <= Fraction.from_float(float(cache.upper_by_length[0, 0]))
    bogus = pair_lb2(cache.box, real_interval, 2, 2)
    assert bogus > 0.0
    assert distance_from_z(qz, sz) == 0.0
    assert Fraction.from_float(bogus) > Fraction(0)
    assert can_prune(bogus, DecisionDouble([0.0], 1, certified=False)) is False
    assert can_prune(bogus, DecisionDouble([0.0], 1, certified=True)) is True
    assert environment_certified() is False
    DIAG["untrusted_positive_lb2"] = float(bogus)


def test_group_m_positive_prune_and_simulated_workloads() -> None:
    query = np.ones(4, dtype=np.float64)
    other = np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64)
    cache = prepare_query(query, IndexConfig(LengthRange(4, 4), m=4))
    same = normalize(query)
    foreign = normalize(other)
    assert upper_d2(cache.z_by_length[0], same) == 0.0
    bound = pair_lb2(upaa_interval(cache.z_by_length[0], 4), upaa_interval(foreign, 4), 4, 4)
    assert bound > 0.5
    assert can_prune(bound, DecisionDouble([0.0], 1, True)) is True
    DIAG["positive_prune"] += 1
    DIAG["prune_decisions"] += 1
    DIAG["pruned_members"] += 1
    rng = np.random.Generator(np.random.PCG64(20261125))
    covered: set[tuple[int, bool]] = set()
    fixed = SeriesStore(
        (
            SeriesRecord(1, np.array([0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 2.0, 3.0])),
            SeriesRecord(4, np.ones(8)),
        )
    )
    for order in ("forward", "reverse", "shuffle"):
        decisions, pruned = _simulate(fixed, np.ones(4), LengthRange(4, 4), 3, order, True, rng)
        DIAG["prune_decisions"] += decisions
        DIAG["pruned_members"] += pruned
    for index in range(100):
        width = 8 + (index % 4)
        left = np.ones(width) if index % 11 == 0 else rng.normal(size=width)
        right = np.array(left) if index % 13 == 0 else rng.normal(size=width)
        store = SeriesStore((SeriesRecord(1, left), SeriesRecord(3, right)))
        raw = np.ones(4) if index % 11 == 0 else rng.normal(size=5)
        lengths = LengthRange(4, 4 + (index % 3))
        k = (1, 3, 10, 100)[index % 4]
        certified = (index // 4) % 2 == 0
        order = ("forward", "reverse", "shuffle")[index % 3]
        covered.add((k, certified))
        decisions, pruned = _simulate(store, raw, lengths, k, order, certified, rng)
        DIAG["prune_decisions"] += decisions
        DIAG["pruned_members"] += pruned
        if not certified:
            assert pruned == 0
    assert (3, True) in covered
    assert (100, True) in covered
    for value in (1, 3, 10):
        assert (value, True) in covered
        assert (value, False) in covered
    assert DIAG["positive_prune"] >= 1
    assert DIAG["pruned_members"] >= 1


def _simulate(store, query, lengths, k, order, certified, rng) -> tuple[int, int]:
    segments = 2
    cache = prepare_query(np.asarray(query, dtype=np.float64), IndexConfig(lengths, m=segments))
    candidates = list(iter_candidates(store, lengths))
    if order == "reverse":
        candidates.reverse()
    elif order == "shuffle":
        rng.shuffle(candidates)
    reference: list[Match] = []
    for ident in iter_candidates(store, lengths):
        reference.append(
            Match(distance_ed(query, get_slice(store, ident)), ident.series_id, ident.start, ident.length)
        )
    reference.sort(key=lambda item: item.key)
    retained: list[tuple[Match, float]] = []
    decisions = 0
    pruned = 0
    for ident in candidates:
        window = get_slice(store, ident)
        z_query = cache.z_by_length[ident.length - lengths.lo]
        z_window = normalize(window)
        bound = pair_lb2(
            upaa_interval(z_query, segments),
            upaa_interval(z_window, segments),
            ident.length,
            segments,
        )
        view = DecisionDouble([upper for _match, upper in retained], k, certified)
        decisions += 1
        if can_prune(bound, view):
            distance = distance_ed(query, window)
            assert retained
            assert all(distance > kept.distance for kept, _upper in retained)
            pruned += 1
            continue
        distance = distance_ed(query, window)
        upper = upper_d2(z_query, z_window)
        retained.append((Match(distance, ident.series_id, ident.start, ident.length), upper))
        retained.sort(key=lambda item: item[0].key)
        del retained[k:]
    got = tuple(item[0].key for item in retained)
    expected = tuple(item.key for item in reference[:k])
    assert got == expected
    return decisions, pruned


def test_group_n_runtime_probes_and_compiled_signatures() -> None:
    info = np.finfo(np.float64)
    assert info.nmant == 52
    assert info.eps == 2.0**-52
    assert info.tiny == 2.0**-1022
    assert np.nextafter(0.0, 1.0) == 2.0**-1074
    half = np.array([2.0**-53], dtype=np.float64)[0]
    base = np.array([1.0], dtype=np.float64)[0]
    added, product, upward, downward = bounds_module._rounding_probe(base, half)
    assert added == 1.0
    assert product == half
    assert upward > base > downward
    tiny = np.array([info.tiny], dtype=np.float64)[0]
    smallest = np.array([np.nextafter(0.0, 1.0)], dtype=np.float64)[0]
    _added, preserved, _up, _down = bounds_module._rounding_probe(smallest, np.array([1.0])[0])
    assert preserved == smallest
    sub_add, _sub_mul, _up, _down = bounds_module._rounding_probe(smallest, smallest)
    assert sub_add == smallest * 2.0
    assert (tiny / np.array([2.0], dtype=np.float64)[0]) != 0.0
    assert (smallest / np.array([2.0], dtype=np.float64)[0]) == 0.0
    pair_lb2(
        BoundBox(np.zeros(2), np.ones(2)),
        BoundBox(np.array([2.0, 2.0]), np.array([3.0, 3.0])),
        2,
        2,
    )
    for kernel in (bounds_module._down_sum_gap_squares, bounds_module._rounding_probe):
        assert kernel.targetoptions["fastmath"] is False
        assert kernel.targetoptions.get("parallel", False) is False
        kernel_signatures = getattr(kernel, "nopython_signatures", ())
        assert len(kernel_signatures) >= 1
    assert get_num_threads() == 1
    assert environment_certified() is False
    assert GUARD_D2 == 1e-8
    text = "\n".join(bounds_module._down_sum_gap_squares.inspect_llvm().values())
    DIAG["llvm_unsafe"] = 'unsafe-fp-math"="true' in text
    assert DIAG["llvm_unsafe"] is False


def test_gap_interval_rejects_integers_that_float64_cannot_hold() -> None:
    with pytest.raises(ValueError):
        gap_interval(2**53 + 1, 2**53 + 1, 2**53 + 2, 2**53 + 2)
    exact = gap_interval(0.0, 1.0, 2.0, 3.0)
    assert exact == gap_interval(np.float64(0.0), np.float64(1.0), np.float64(2.0), np.float64(3.0))
    widened = gap_interval(np.float32(0.0), np.float32(0.0), np.float32(1.0), np.float32(1.0))
    assert widened == gap_interval(0.0, 0.0, 1.0, 1.0)
    assert gap_interval(2**53, 2**53, 2**53 + 2, 2**53 + 2) == math.nextafter(2.0, -math.inf)
    with pytest.raises(ValueError):
        gap_interval(np.bool_(True), 0.0, 1.0, 1.0)


def test_can_prune_does_not_leak_scalar_overflow() -> None:
    class Heap:
        certified = True

        def threshold2(self) -> float:
            return 0.0

    class Exploding:
        certified = True

        def threshold2(self) -> float:
            raise RuntimeError("threshold failed")

    class HugeThreshold:
        certified = True

        def threshold2(self) -> int:
            return 10**1000

    assert can_prune(10**1000, Heap()) is False
    assert can_prune(2**53 + 1, Heap()) is False
    assert can_prune(float("nan"), Heap()) is False
    assert can_prune(float("inf"), Heap()) is False
    assert can_prune(-1.0, Heap()) is False
    assert can_prune(True, Heap()) is False
    assert can_prune(np.bool_(False), Heap()) is False
    assert can_prune(1.0, Exploding()) is False
    assert can_prune(1.0, HugeThreshold()) is False
    assert can_prune(1.0, Heap()) is True
    assert environment_certified() is False


def test_mutated_box_is_rejected_before_the_kernel(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> float:
        raise AssertionError("kernel must not see a broken box")

    monkeypatch.setattr(bounds_module, "_down_sum_gap_squares", refuse)
    left = BoundBox(np.array([0.0, 0.0]), np.array([1.0, 1.0]))
    right = BoundBox(np.array([2.0, 3.0, 4.0]), np.array([3.0, 4.0, 5.0]))
    object.__setattr__(right, "lower", np.array([2.0, 3.0, 4.0], dtype=np.float64)[::-1])
    with pytest.raises(ValueError):
        pair_lb2(left, right, 2, 2)
    cache = prepare_query(np.array([0.0, 1.0, 2.0, 3.0]), IndexConfig(LengthRange(2, 4), m=2))
    member = upaa_interval(normalize(np.array([1.0, 0.0])), 2)
    scrambled = np.asfortranarray(np.array(cache.lower_by_length, dtype=np.float64))
    assert not scrambled.flags.c_contiguous
    object.__setattr__(cache, "lower_by_length", scrambled)
    with pytest.raises(ValueError):
        box_lb2(cache, member, 2, 2)


def test_public_bounds_reject_illegal_structure_and_do_not_search() -> None:
    box = BoundBox(np.array([0.0, 0.0]), np.array([1.0, 1.0]))
    with pytest.raises(ValueError):
        pair_lb2(box, box, True, 1)
    with pytest.raises(ValueError):
        pair_lb2(box, box, 4, 5)
    with pytest.raises(ValueError):
        pair_lb2(box, box, 1, 1)
    cache = prepare_query(np.array([0.0, 1.0, 2.0]), IndexConfig(LengthRange(2, 3), m=2))
    with pytest.raises(ValueError):
        box_lb2(cache, box, 4, 2)
    with pytest.raises(ValueError):
        box_lb2(cache, box, 2, 1)


def test_extended_gap_keeps_only_finite_inner_differences() -> None:
    assert gap_interval(1.0, 2.0, -math.inf, 0.0) == math.nextafter(1.0, -math.inf)
    assert gap_interval(1.0, 2.0, 3.0, math.inf) == math.nextafter(1.0, -math.inf)
    assert gap_interval(1.0, 2.0, -math.inf, math.inf) == 0.0
    assert gap_interval(1.0, 2.0, 0.0, math.inf) == 0.0
    assert gap_interval(1.0, 2.0, -math.inf, 1.0) == 0.0
    assert gap_interval(-math.inf, 0.0, 2.0, math.inf) == math.nextafter(2.0, -math.inf)
    assert gap_interval(-math.inf, 0.0, -math.inf, 3.0) == 0.0
    assert gap_interval(0.0, math.inf, 2.0, math.inf) == 0.0
    separated = gap_interval(1.0, 2.0, 4.0, math.inf)
    assert Fraction(0) < Fraction.from_float(separated) <= Fraction(2)
    assert gap_interval(math.inf, math.inf, 0.0, 1.0) == 0.0
