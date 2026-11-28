"""Exact block partition, UPAA containment, and simulated block pruning.

``certified=True`` on a heap double only exercises the decision rule.
``environment_certified()`` stays false, and these tests do not implement search.
"""

from __future__ import annotations

import importlib.util
import math
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given, seed, settings
from hypothesis import strategies as st
from numba import get_num_threads

import civet.blocks as blocks_module
import civet.distance as distance_module
import civet.upaa as upaa_module
from civet.blocks import BlockTable, build_blocks, iter_block_ids
from civet.bounds import box_lb2, can_prune, environment_certified
from civet.data import candidate_count
from civet.distance import distance_ed, normalize, upper_d2
from civet.types import (
    INT64_MAX,
    INT64_MIN,
    BoundBox,
    IndexConfig,
    LengthRange,
    Match,
    MemoryBudgetExceeded,
    NumericalError,
    SeriesRecord,
    SeriesStore,
)

_SUPPORT_NAME = "civet_support_sort"
if _SUPPORT_NAME not in sys.modules:
    _support_path = Path(__file__).with_name("support_sort.py")
    _support_spec = importlib.util.spec_from_file_location(_SUPPORT_NAME, _support_path)
    assert _support_spec is not None and _support_spec.loader is not None
    _support = importlib.util.module_from_spec(_support_spec)
    sys.modules[_SUPPORT_NAME] = _support
    _support_spec.loader.exec_module(_support)
canonical_full_sort = sys.modules[_SUPPORT_NAME].canonical_full_sort
from civet.upaa import prepare_query, upaa_interval

DIAG = {
    "partition_workloads": 0,
    "partition_candidates": 0,
    "partition_blocks": 0,
    "missing": 0,
    "duplicate": 0,
    "invalid": 0,
    "count_mismatch": 0,
    "containment_blocks": 0,
    "containment_members": 0,
    "containment_segments": 0,
    "containment_failures": 0,
    "extrema_failures": 0,
    "bound_checks": 0,
    "bound_overshoot": 0,
    "bound_max": 0.0,
    "positive_block_lb": 0,
    "prune_workloads": 0,
    "prune_decisions": 0,
    "pruned_blocks": 0,
    "pruned_candidates": 0,
    "parity_failures": 0,
    "positive_block_prune": 0,
    "uncertified_pruned": 0,
    "hand_nbytes": 0,
    "diag_c": 0,
    "diag_b": 0,
    "diag_nbytes": 0,
    "diag_first_s": 0.0,
    "diag_warm_s": 0.0,
    "diag_rss": "Not Measured",
    "signatures": "",
    "threads": 0,
}

CI = settings(derandomize=True, max_examples=100, deadline=None)


class DecisionDouble:
    """Test double. ``certified=True`` is not an environment certificate."""

    def __init__(self, uppers: list[float], capacity: int, certified: bool) -> None:
        self.uppers = list(uppers)
        self.capacity = capacity
        self.certified = certified

    def threshold2(self) -> float:
        if len(self.uppers) < self.capacity:
            return math.inf
        return max(self.uppers)


def _store_from(rows: list[tuple[int, np.ndarray]]) -> SeriesStore:
    return SeriesStore(tuple(SeriesRecord(series_id, values) for series_id, values in rows))


def _legal(store: SeriesStore, cfg: IndexConfig) -> list[tuple[int, int, int]]:
    lo = cfg.lengths.lo
    hi = cfg.lengths.hi
    found: list[tuple[int, int, int]] = []
    for record in store:
        series_length = len(record.values)
        for start in range(series_length):
            for length in range(lo, hi + 1):
                if start + length <= series_length:
                    found.append((record.id, start, length))
    return found


def _owner(series_id: int, start: int, length: int, lo: int, width: int, height: int) -> tuple[int, int, int]:
    return (series_id, (start // width) * width, lo + ((length - lo) // height) * height)


def _reference_blocks(store: SeriesStore, cfg: IndexConfig) -> int:
    total = 0
    lo = cfg.lengths.lo
    hi = cfg.lengths.hi
    for record in store:
        series_length = len(record.values)
        for length0 in range(lo, hi + 1, cfg.H):
            span = series_length - length0 + 1
            total += (max(0, span) + cfg.W - 1) // cfg.W
    return total


def _reference_count(series_length: int, start0: int, length0: int, hi: int, width: int, height: int) -> int:
    total = 0
    last = min(length0 + height - 1, hi)
    for length in range(length0, last + 1):
        total += max(0, min(width, series_length - length + 1 - start0))
    return total


def _members(table: BlockTable, store: SeriesStore, block: int) -> list[tuple[int, int, int]]:
    return [item.as_tuple() for item in iter_block_ids(table.refs[block], store, table.cfg)]


def _assert_partition(store: SeriesStore, cfg: IndexConfig) -> BlockTable:
    expected = _legal(store, cfg)
    table = build_blocks(store, cfg)
    actual: list[tuple[int, int, int]] = []
    for block in range(table.refs.shape[0]):
        members = _members(table, store, block)
        assert members == sorted(members)
        assert len(members) == int(table.counts[block])
        series_length = _length_of(store, int(table.refs[block, 0]))
        assert len(members) == _reference_count(
            series_length,
            int(table.refs[block, 1]),
            int(table.refs[block, 2]),
            cfg.lengths.hi,
            cfg.W,
            cfg.H,
        )
        for series_id, start, length in members:
            assert _owner(series_id, start, length, cfg.lengths.lo, cfg.W, cfg.H) == (
                int(table.refs[block, 0]),
                int(table.refs[block, 1]),
                int(table.refs[block, 2]),
            )
            if not (
                series_id == int(table.refs[block, 0])
                and 0 <= start
                and cfg.lengths.lo <= length <= cfg.lengths.hi
                and start + length <= series_length
            ):
                DIAG["invalid"] += 1
        actual.extend(members)
    missing = set(expected) - set(actual)
    duplicate = len(actual) - len(set(actual))
    DIAG["missing"] += len(missing)
    DIAG["duplicate"] += duplicate
    if len(actual) != len(expected) or sum(int(value) for value in table.counts) != len(expected):
        DIAG["count_mismatch"] += 1
    assert not missing
    assert duplicate == 0
    assert set(actual) == set(expected)
    assert sum(int(value) for value in table.counts) == len(expected)
    assert table.refs.shape[0] == _reference_blocks(store, cfg)
    assert len(actual) == candidate_count(store, cfg.lengths)
    return table


def _length_of(store: SeriesStore, series_id: int) -> int:
    for record in store:
        if record.id == series_id:
            return len(record.values)
    raise AssertionError(series_id)


def _record(store: SeriesStore, series_id: int) -> SeriesRecord:
    for record in store:
        if record.id == series_id:
            return record
    raise AssertionError(series_id)


def _segment_means(values: np.ndarray, segments: int) -> list[Fraction]:
    length = len(values)
    means: list[Fraction] = []
    for segment in range(segments):
        start = (segment * length) // segments
        stop = ((segment + 1) * length) // segments
        total = sum((Fraction.from_float(float(values[index])) for index in range(start, stop)), Fraction(0))
        means.append(total / (stop - start))
    return means


def _real_d2(left: np.ndarray, right: np.ndarray) -> Fraction:
    total = Fraction(0)
    for first, second in zip(left, right, strict=True):
        diff = Fraction.from_float(float(first)) - Fraction.from_float(float(second))
        total += diff * diff
    return total / len(left)


def _check_containment(table: BlockTable, store: SeriesStore) -> None:
    segments = table.cfg.m
    for block in range(table.refs.shape[0]):
        DIAG["containment_blocks"] += 1
        expected_lo = None
        expected_hi = None
        for ident in iter_block_ids(table.refs[block], store, table.cfg):
            DIAG["containment_members"] += 1
            window = _record(store, ident.series_id).values[ident.start : ident.start + ident.length]
            normalized = normalize(window)
            means = _segment_means(normalized, segments)
            for segment, mean in enumerate(means):
                DIAG["containment_segments"] += 1
                if not (
                    Fraction.from_float(float(table.lower[block, segment]))
                    <= mean
                    <= Fraction.from_float(float(table.upper[block, segment]))
                ):
                    DIAG["containment_failures"] += 1
            member = upaa_interval(normalized, segments)
            if np.any(table.lower[block] > member.lower) or np.any(table.upper[block] < member.upper):
                DIAG["containment_failures"] += 1
            if expected_lo is None:
                expected_lo = np.array(member.lower, copy=True)
                expected_hi = np.array(member.upper, copy=True)
            else:
                np.minimum(expected_lo, member.lower, out=expected_lo)
                np.maximum(expected_hi, member.upper, out=expected_hi)
        assert expected_lo is not None and expected_hi is not None
        if expected_lo.tobytes() != np.ascontiguousarray(table.lower[block]).tobytes():
            DIAG["extrema_failures"] += 1
        if expected_hi.tobytes() != np.ascontiguousarray(table.upper[block]).tobytes():
            DIAG["extrema_failures"] += 1
    assert DIAG["containment_failures"] == 0
    assert DIAG["extrema_failures"] == 0


def _check_bounds(table: BlockTable, store: SeriesStore, query: np.ndarray) -> None:
    cache = prepare_query(query, table.cfg)
    for block in range(table.refs.shape[0]):
        box = BoundBox(table.lower[block], table.upper[block])
        bound = box_lb2(cache, box, int(table.refs[block, 2]), table.cfg.m)
        if bound > DIAG["bound_max"]:
            DIAG["bound_max"] = float(bound)
        if bound > 0.0:
            DIAG["positive_block_lb"] += 1
        for ident in iter_block_ids(table.refs[block], store, table.cfg):
            window = _record(store, ident.series_id).values[ident.start : ident.start + ident.length]
            z_window = normalize(window)
            z_query = cache.z_by_length[ident.length - table.cfg.lengths.lo]
            real = _real_d2(z_query, z_window)
            DIAG["bound_checks"] += 1
            if not (Fraction(0) <= Fraction.from_float(float(bound)) <= real):
                DIAG["bound_overshoot"] += 1
    assert DIAG["bound_overshoot"] == 0


def _hand_store() -> tuple[SeriesStore, IndexConfig]:
    values = np.arange(7, dtype=np.float64)
    return _store_from([(7, values)]), IndexConfig(LengthRange(3, 5), m=3, W=2, H=2)


def test_group_a_hand_worked_grid() -> None:
    store, cfg = _hand_store()
    assert len(_legal(store, cfg)) == 12
    table = _assert_partition(store, cfg)
    assert table.refs.shape[0] == 5
    assert np.array_equal(
        table.refs,
        np.array([[7, 0, 3], [7, 0, 5], [7, 2, 3], [7, 2, 5], [7, 4, 3]], dtype=np.int64),
    )
    assert np.array_equal(table.counts, np.array([4, 2, 4, 1, 1], dtype=np.int64))
    expected = {
        (7, 0, 3): [(7, 0, 3), (7, 0, 4), (7, 1, 3), (7, 1, 4)],
        (7, 0, 5): [(7, 0, 5), (7, 1, 5)],
        (7, 2, 3): [(7, 2, 3), (7, 2, 4), (7, 3, 3), (7, 3, 4)],
        (7, 2, 5): [(7, 2, 5)],
        (7, 4, 3): [(7, 4, 3)],
    }
    for block in range(5):
        ref = tuple(int(value) for value in table.refs[block])
        assert _members(table, store, block) == expected[ref]
    assert int(table.counts.sum()) == 12
    assert (7, 4, 5) not in {tuple(int(value) for value in row) for row in table.refs}
    payload = table.refs.nbytes + table.counts.nbytes + table.lower.nbytes + table.upper.nbytes
    assert payload == 400
    DIAG["hand_nbytes"] = payload
    DIAG["hand_lower"] = np.array(table.lower).tolist()
    DIAG["hand_upper"] = np.array(table.upper).tolist()
    iterator = iter_block_ids(table.refs[0], store, cfg)
    assert iter(iterator) is iterator
    assert type(iterator).__name__ == "generator"
    _check_containment(table, store)


def test_group_b_boundary_geometry() -> None:
    samples = [
        ("empty", SeriesStore(()), IndexConfig(LengthRange(4, 6), m=2, W=2, H=2)),
        ("shorter", _store_from([(1, np.ones(3))]), IndexConfig(LengthRange(4, 6), m=2, W=2, H=2)),
        ("lo_minus", _store_from([(1, np.ones(3))]), IndexConfig(LengthRange(4, 4), m=2, W=1, H=1)),
        ("equal_lo", _store_from([(1, np.arange(4, dtype=np.float64))]), IndexConfig(LengthRange(4, 6), m=2, W=2, H=2)),
        ("hi_minus", _store_from([(1, np.arange(5, dtype=np.float64))]), IndexConfig(LengthRange(4, 6), m=2, W=2, H=2)),
        ("equal_hi", _store_from([(1, np.arange(6, dtype=np.float64))]), IndexConfig(LengthRange(4, 6), m=2, W=2, H=2)),
        ("longer", _store_from([(1, np.arange(9, dtype=np.float64))]), IndexConfig(LengthRange(4, 6), m=2, W=2, H=2)),
        ("lo_hi", _store_from([(1, np.arange(8, dtype=np.float64))]), IndexConfig(LengthRange(4, 4), m=4, W=3, H=1)),
        ("unit", _store_from([(1, np.arange(6, dtype=np.float64))]), IndexConfig(LengthRange(2, 4), m=2, W=1, H=1)),
        ("wide", _store_from([(1, np.arange(5, dtype=np.float64))]), IndexConfig(LengthRange(2, 3), m=2, W=9, H=1)),
        ("tall", _store_from([(1, np.arange(8, dtype=np.float64))]), IndexConfig(LengthRange(2, 5), m=2, W=2, H=8)),
        ("both_large", _store_from([(1, np.arange(6, dtype=np.float64))]), IndexConfig(LengthRange(2, 4), m=2, W=2**20, H=2**20)),
        ("huge_step", _store_from([(1, np.arange(6, dtype=np.float64))]), IndexConfig(LengthRange(2, 4), m=2, W=2**62, H=2**62)),
        ("tail_w", _store_from([(1, np.arange(7, dtype=np.float64))]), IndexConfig(LengthRange(3, 5), m=3, W=4, H=2)),
        ("tail_h", _store_from([(1, np.arange(7, dtype=np.float64))]), IndexConfig(LengthRange(3, 5), m=3, W=2, H=4)),
        ("m1", _store_from([(1, np.arange(8, dtype=np.float64))]), IndexConfig(LengthRange(2, 5), m=1, W=3, H=2)),
        ("m_lo", _store_from([(1, np.arange(10, dtype=np.float64))]), IndexConfig(LengthRange(4, 7), m=4, W=3, H=2)),
        ("len512", _store_from([(1, np.linspace(-1.0, 1.0, 512))]), IndexConfig(LengthRange(512, 512), m=1, W=1, H=1)),
    ]
    for _name, store, cfg in samples:
        table = _assert_partition(store, cfg)
        if len(store) == 0 or all(len(record.values) < cfg.lengths.lo for record in store):
            assert table.refs.shape == (0, 3)
            assert table.counts.shape == (0,)
            assert table.lower.shape == (0, cfg.m)
            assert table.upper.shape == (0, cfg.m)
            assert table.domain_ok is True
        last = [
            (record.id, start, length)
            for record in store
            for start in range(len(record.values))
            for length in range(cfg.lengths.lo, cfg.lengths.hi + 1)
            if start + length == len(record.values)
        ]
        actual = {
            ident.as_tuple()
            for block in range(table.refs.shape[0])
            for ident in iter_block_ids(table.refs[block], store, cfg)
        }
        assert set(last) <= actual


def test_group_c_multiple_series_keep_distinct_identities() -> None:
    shared = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    store = _store_from(
        [
            (INT64_MIN, np.arange(5, dtype=np.float64)),
            (-3, shared.copy()),
            (4, shared.copy()),
            (8, np.ones(2)),
            (INT64_MAX, np.arange(9, dtype=np.float64)),
        ]
    )
    cfg = IndexConfig(LengthRange(4, 6), m=2, W=3, H=2)
    table = _assert_partition(store, cfg)
    owners = [tuple(int(value) for value in row) for row in table.refs]
    assert owners == sorted(owners)
    assert len(owners) == len(set(owners))
    left = {item for item in _legal(store, cfg) if item[0] == -3}
    right = {item for item in _legal(store, cfg) if item[0] == 4}
    assert left and right
    assert {(start, length) for _series, start, length in left} == {
        (start, length) for _series, start, length in right
    }
    assert left.isdisjoint(right)
    assert not any(item[0] == 8 for item in _legal(store, cfg))


def test_group_d_randomized_exact_partition() -> None:
    rng = np.random.Generator(np.random.PCG64(20261125))
    for index in range(100):
        count = 1 + (index % 3)
        rows = []
        next_id = -5 + index
        for _series in range(count):
            length = 6 + int(rng.integers(0, 10))
            rows.append((next_id, rng.normal(size=length)))
            next_id += 1 + int(rng.integers(1, 4))
        lo = 2 + (index % 3)
        hi = lo + int(rng.integers(0, 3))
        cfg = IndexConfig(
            LengthRange(lo, hi),
            m=1 + (index % lo),
            W=1 + int(rng.integers(0, 4)),
            H=1 + int(rng.integers(0, 4)),
        )
        store = _store_from(rows)
        table = _assert_partition(store, cfg)
        DIAG["partition_workloads"] += 1
        DIAG["partition_candidates"] += len(_legal(store, cfg))
        DIAG["partition_blocks"] += table.refs.shape[0]
    assert DIAG["partition_workloads"] == 100
    assert DIAG["missing"] == 0
    assert DIAG["duplicate"] == 0
    assert DIAG["invalid"] == 0
    assert DIAG["count_mismatch"] == 0


def test_group_e_and_f_feature_containment_and_extrema() -> None:
    checked_members = _containment_delta(_hand_store_table())
    rng = np.random.Generator(np.random.PCG64(20261125))
    round_index = 0
    while checked_members < 1000:
        rows = [(series_id, rng.normal(size=36)) for series_id in (1, 5, 9)]
        store = _store_from(rows)
        cfg = IndexConfig(LengthRange(4, 7), m=1 + (round_index % 4), W=3, H=2)
        checked_members += _containment_delta((build_blocks(store, cfg), store))
        round_index += 1
    assert checked_members >= 1000
    assert DIAG["containment_members"] >= 1000
    assert DIAG["containment_segments"] > DIAG["containment_members"]
    assert DIAG["containment_blocks"] < DIAG["containment_members"]
    assert DIAG["containment_failures"] == 0
    assert DIAG["extrema_failures"] == 0


def _containment_delta(inputs: tuple[BlockTable, SeriesStore]) -> int:
    before = DIAG["containment_members"]
    _check_containment(*inputs)
    return DIAG["containment_members"] - before


def _hand_store_table() -> tuple[BlockTable, SeriesStore]:
    store, cfg = _hand_store()
    return build_blocks(store, cfg), store


def test_group_g_real_block_lower_bounds() -> None:
    store, cfg = _hand_store()
    checked = _bound_delta(build_blocks(store, cfg), store, np.array([1.0, 2.0, 4.0]))
    positive = _store_from([(3, np.array([1.0, 1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 1.0]))])
    positive_cfg = IndexConfig(LengthRange(4, 4), m=2, W=4, H=1)
    checked += _bound_delta(build_blocks(positive, positive_cfg), positive, np.ones(4))
    assert DIAG["positive_block_lb"] >= 1
    rng = np.random.Generator(np.random.PCG64(20261126))
    round_index = 0
    while checked < 1000:
        rows = [(series_id, rng.normal(size=30)) for series_id in (2, 6)]
        varied = _store_from(rows)
        varied_cfg = IndexConfig(LengthRange(4, 8), m=2 + (round_index % 3), W=2, H=3)
        query = np.ones(5) if round_index % 2 == 0 else rng.normal(size=6)
        checked += _bound_delta(build_blocks(varied, varied_cfg), varied, query)
        round_index += 1
    assert checked >= 1000
    assert DIAG["bound_checks"] >= 1000
    assert DIAG["bound_overshoot"] == 0
    assert environment_certified() is False


def test_group_h_simulated_block_pruning() -> None:
    covered: set[tuple[int, bool, str]] = set()
    _run_prune_case(_positive_prune_inputs(), 1, "forward", True, positive=True)
    _run_prune_case(_positive_prune_inputs(), 1, "forward", False, positive=False)
    rng = np.random.Generator(np.random.PCG64(20261125))
    for index in range(30):
        k = (1, 3, 10, 100)[index % 4]
        certified = (index // 4) % 2 == 0
        order = ("forward", "reverse", "shuffle")[index % 3]
        covered.add((k, certified, order))
        if index % 5 == 0:
            values = np.ones(12)
        elif index % 5 == 1:
            values = np.array([0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 2.0, 2.0, 2.0, 3.0])
        else:
            values = rng.normal(size=10 + (index % 4))
        store = _store_from([(1, values), (9, np.array(values) if index % 7 == 0 else rng.normal(size=len(values)))])
        lo = 4
        hi = 4 + (index % 2)
        cfg = IndexConfig(LengthRange(lo, hi), m=2, W=2 + (index % 3), H=1 + (index % 2))
        query = np.ones(4) if index % 5 == 0 else rng.normal(size=5)
        _run_prune_case((store, cfg, query), k, order, certified, rng)
    assert (3, True, "forward") in covered or (3, True, "reverse") in covered or (3, True, "shuffle") in covered
    assert any(k == 3 and certified for k, certified, _order in covered)
    assert any(k == 100 and certified for k, certified, _order in covered)
    for k in (1, 3, 10):
        assert any(item[0] == k and item[1] for item in covered)
        assert any(item[0] == k and not item[1] for item in covered)
    assert "forward" in {item[2] for item in covered}
    assert "reverse" in {item[2] for item in covered}
    assert "shuffle" in {item[2] for item in covered}
    assert DIAG["prune_workloads"] >= 30
    assert DIAG["positive_block_prune"] >= 1
    assert DIAG["pruned_blocks"] >= 1
    assert DIAG["pruned_candidates"] >= 1
    assert DIAG["parity_failures"] == 0
    assert DIAG["uncertified_pruned"] == 0
    assert environment_certified() is False


def _bound_delta(table: BlockTable, store: SeriesStore, query: np.ndarray) -> int:
    before = DIAG["bound_checks"]
    _check_bounds(table, store, query)
    return DIAG["bound_checks"] - before


def _positive_prune_inputs() -> tuple[SeriesStore, IndexConfig, np.ndarray]:
    store = _store_from([(3, np.array([1.0, 1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 1.0]))])
    return store, IndexConfig(LengthRange(4, 4), m=2, W=4, H=1), np.ones(4)


def _run_prune_case(
    inputs: tuple[SeriesStore, IndexConfig, np.ndarray],
    k: int,
    order: str,
    certified: bool,
    rng: np.random.Generator | None = None,
    positive: bool = False,
) -> None:
    store, cfg, query = inputs
    table = build_blocks(store, cfg)
    query_values = np.asarray(query, dtype=np.float64)
    cache = prepare_query(query_values, cfg)
    reference = canonical_full_sort(store, query_values, cfg.lengths, k)
    legal_count = len(_legal(store, cfg))
    order_ids = list(range(table.refs.shape[0]))
    if order == "reverse":
        order_ids.reverse()
    elif order == "shuffle":
        assert rng is not None
        rng.shuffle(order_ids)
    retained: list[tuple[Match, float]] = []
    pruned_blocks = 0
    pruned_candidates = 0
    evaluated = 0
    for block in order_ids:
        box = BoundBox(table.lower[block], table.upper[block])
        bound = box_lb2(cache, box, int(table.refs[block, 2]), cfg.m)
        view = DecisionDouble([upper for _match, upper in retained], k, certified)
        DIAG["prune_decisions"] += 1
        members = list(iter_block_ids(table.refs[block], store, cfg))
        assert members
        if can_prune(bound, view):
            pruned_blocks += 1
            for ident in members:
                window = _record(store, ident.series_id).values[ident.start : ident.start + ident.length]
                distance = distance_ed(query, window)
                assert retained
                assert all(distance > kept.distance for kept, _upper in retained)
                pruned_candidates += 1
            continue
        evaluated += len(members)
        for ident in members:
            window = _record(store, ident.series_id).values[ident.start : ident.start + ident.length]
            distance = distance_ed(query, window)
            z_query = cache.z_by_length[ident.length - cfg.lengths.lo]
            upper = upper_d2(z_query, normalize(window))
            retained.append((Match(distance, ident.series_id, ident.start, ident.length), upper))
            retained.sort(key=lambda item: item[0].key)
            del retained[k:]
    got = tuple(item[0].key for item in retained)
    expected = tuple(item.key for item in reference)
    assert evaluated + pruned_candidates == legal_count
    if got != expected:
        DIAG["parity_failures"] += 1
    assert got == expected
    DIAG["prune_workloads"] += 1
    DIAG["pruned_blocks"] += pruned_blocks
    DIAG["pruned_candidates"] += pruned_candidates
    if not certified:
        DIAG["uncertified_pruned"] += pruned_candidates
        assert pruned_candidates == 0
    if positive:
        assert pruned_blocks >= 1 and pruned_candidates >= 1
        DIAG["positive_block_prune"] += 1


def test_group_i_deterministic_readonly_snapshots() -> None:
    raw = np.arange(7, dtype=np.float64).copy()
    original = raw.tobytes()
    record = SeriesRecord(7, raw)
    stored = record.values.tobytes()
    raw[0] = 99.0
    assert record.values.tobytes() == stored
    assert raw.tobytes() != original
    cfg = IndexConfig(LengthRange(3, 5), m=3, W=2, H=2)
    store = SeriesStore((record,))
    before = {
        "bytes": record.values.tobytes(),
        "shape": record.values.shape,
        "dtype": record.values.dtype,
        "writeable": record.values.flags.writeable,
    }
    first = build_blocks(store, cfg)
    second = build_blocks(store, cfg)
    assert record.values.tobytes() == before["bytes"]
    assert record.values.shape == before["shape"]
    assert record.values.dtype == before["dtype"]
    assert record.values.flags.writeable is before["writeable"] is False
    for name in ("refs", "counts", "lower", "upper"):
        left = getattr(first, name)
        right = getattr(second, name)
        assert left.tobytes() == right.tobytes()
        with pytest.raises(ValueError):
            left.setflags(write=True)
    assert first.content_fingerprint == second.content_fingerprint
    assert first.certified is False
    empty = build_blocks(SeriesStore(()), cfg)
    with pytest.raises(ValueError):
        empty.refs.setflags(write=True)
    assert empty.refs.shape == (0, 3)


def test_group_j_invalid_references_and_structures() -> None:
    store, cfg = _hand_store()
    table = build_blocks(store, cfg)
    rejected = [
        (99, 0, 3),
        (7, -2, 3),
        (7, 1, 3),
        (7, 0, 4),
        (7, 0, 6),
        (7, 4, 5),
        (True, 0, 3),
        (7.0, 0, 3),
        (7, 0),
        None,
    ]
    for ref in rejected:
        with pytest.raises(ValueError):
            list(iter_block_ids(ref, store, cfg))
    with pytest.raises(ValueError):
        list(iter_block_ids(np.array([7.0, 0.0, 3.0]), store, cfg))
    refs = np.array(table.refs)
    counts = np.array(table.counts)
    lower = np.array(table.lower)
    upper = np.array(table.upper)
    bad_counts = counts.copy()
    bad_counts[0] = 0
    bad_lower = lower.copy()
    bad_lower[0, 0] = upper[0, 0] + 1.0
    bad_finite = lower.copy()
    bad_finite[0, 0] = np.nan
    duplicated = refs.copy()
    duplicated[1] = duplicated[0]
    shifted = refs.copy()
    shifted[0, 1] = 1
    cases = [
        (refs.reshape(5, 1, 3), counts, lower, upper, cfg),
        (refs, bad_counts, lower, upper, cfg),
        (refs, counts, bad_lower, upper, cfg),
        (refs, counts, bad_finite, upper, cfg),
        (duplicated, counts, lower, upper, cfg),
        (shifted, counts, lower, upper, cfg),
        (refs, counts, lower[:, :2], upper[:, :2], cfg),
        (refs, counts, lower, upper, IndexConfig(LengthRange(3, 5), m=3, W=4, H=2)),
    ]
    for args in cases:
        with pytest.raises(ValueError):
            BlockTable(*args, table.content_fingerprint, True, 0.0, False)
    with pytest.raises(ValueError):
        BlockTable(refs, counts, lower, upper, cfg, table.content_fingerprint, True, 0.0, True)


def test_group_k_numeric_failure_returns_no_table(monkeypatch: pytest.MonkeyPatch) -> None:
    store, cfg = _hand_store()
    real_normalize = distance_module._normalize_into
    calls = {"n": 0}

    def fail_later(values: np.ndarray, out: np.ndarray) -> int:
        calls["n"] += 1
        if calls["n"] == 3:
            return 1
        return real_normalize(values, out)

    monkeypatch.setattr(distance_module, "_normalize_into", fail_later)
    with pytest.raises(NumericalError):
        build_blocks(store, cfg)
    assert calls["n"] == 3

    def fail_interval(values: np.ndarray, segments: np.int64, lower: np.ndarray, upper: np.ndarray) -> int:
        del values, segments, lower, upper
        return 1

    monkeypatch.setattr(distance_module, "_normalize_into", real_normalize)
    monkeypatch.setattr(upaa_module, "_upaa_interval_into", fail_interval)
    with pytest.raises(NumericalError):
        build_blocks(store, cfg)


def test_group_l_array_payload_and_scratch_policy() -> None:
    store, cfg = _hand_store()
    table = build_blocks(store, cfg)
    blocks = table.refs.shape[0]
    payload = table.refs.nbytes + table.counts.nbytes + table.lower.nbytes + table.upper.nbytes
    assert table.refs.dtype == np.int64 and table.counts.dtype == np.int64
    assert table.lower.dtype == np.float64 and table.upper.dtype == np.float64
    assert table.refs.flags.c_contiguous and not table.refs.flags.writeable
    assert payload == blocks * (32 + 16 * cfg.m)
    assert not hasattr(table, "candidates")
    assert not hasattr(table, "windows")
    text = (__import__("pathlib").Path(__file__).resolve().parents[1] / "src" / "civet" / "blocks.py").read_text(
        encoding="utf-8"
    )
    assert "all_windows" not in text
    assert "all_candidate_z" not in text
    assert table.certified is False
    assert table.domain_ok is True
    assert table.max_abs_z <= 32.0
    assert environment_certified() is False


def test_kernel_bitwise_parity_and_domain_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    windows = [
        np.array([0.0, -0.0, 1.0, 2.0]),
        np.array([3.0, 3.0, 3.0, 3.0]),
        np.array([1.0, 1.0, 1.0, 1.0 + 2.0**-40]),
        np.linspace(-2.0, 2.0, 17),
    ]
    rng = np.random.Generator(np.random.PCG64(20261125))
    windows.extend(rng.normal(size=length) for length in (2, 5, 8, 31))
    for window in windows:
        out = np.empty(len(window), dtype=np.float64)
        assert distance_module._normalize_into(window, out) == 0
        assert out.tobytes() == normalize(window).tobytes()
        segments = 1 if len(window) < 3 else 3
        lower = np.empty(segments, dtype=np.float64)
        upper = np.empty(segments, dtype=np.float64)
        assert upaa_module._upaa_interval_into(out, np.int64(segments), lower, upper) == 0
        box = upaa_interval(out, segments)
        assert lower.tobytes() == box.lower.tobytes()
        assert upper.tobytes() == box.upper.tobytes()
    store, cfg = _hand_store()
    real = distance_module._normalize_into

    def inflate(values: np.ndarray, out: np.ndarray) -> int:
        status = real(values, out)
        if status == 0:
            out[0] = 40.0
        return status

    monkeypatch.setattr(distance_module, "_normalize_into", inflate)
    table = build_blocks(store, cfg)
    assert table.domain_ok is False
    assert table.max_abs_z >= 40.0
    assert table.certified is False
    assert int(table.counts.sum()) == 12
    assert environment_certified() is False


def test_development_diagnostic_is_not_a_benchmark() -> None:
    import time

    rng = np.random.Generator(np.random.PCG64(20261125))
    store = _store_from([(1, rng.normal(size=1000))])
    cfg = IndexConfig(LengthRange(32, 64), m=8, W=8, H=8)
    started = time.perf_counter()
    table = build_blocks(store, cfg)
    first = time.perf_counter() - started
    started = time.perf_counter()
    warm = build_blocks(store, cfg)
    second = time.perf_counter() - started
    payload = table.refs.nbytes + table.counts.nbytes + table.lower.nbytes + table.upper.nbytes
    assert warm.refs.tobytes() == table.refs.tobytes()
    assert int(table.counts.sum()) == candidate_count(store, cfg.lengths)
    assert payload == table.refs.shape[0] * (32 + 16 * cfg.m)
    DIAG["diag_c"] = int(table.counts.sum())
    DIAG["diag_b"] = int(table.refs.shape[0])
    DIAG["diag_nbytes"] = payload
    DIAG["diag_first_s"] = first
    DIAG["diag_warm_s"] = second
    DIAG["threads"] = get_num_threads()
    DIAG["signatures"] = (
        str(distance_module._normalize_into.nopython_signatures),
        str(upaa_module._upaa_interval_into.nopython_signatures),
    )
    assert get_num_threads() == 1
    assert environment_certified() is False


@seed(20261125)
@CI
@given(
    length=st.integers(min_value=6, max_value=18),
    lo=st.integers(min_value=2, max_value=6),
    extra=st.integers(min_value=0, max_value=3),
    width=st.integers(min_value=1, max_value=5),
    height=st.integers(min_value=1, max_value=5),
    data=st.lists(
        st.floats(min_value=-4, max_value=4, allow_nan=False, allow_infinity=False, width=64),
        min_size=18,
        max_size=18,
    ),
)
def test_hypothesis_small_partition(
    length: int,
    lo: int,
    extra: int,
    width: int,
    height: int,
    data: list[float],
) -> None:
    hi = min(length, lo + extra)
    if hi < lo:
        return
    values = np.asarray(data[:length], dtype=np.float64)
    store = _store_from([(2, values), (6, values[::-1].copy())])
    cfg = IndexConfig(LengthRange(lo, hi), m=min(3, lo), W=width, H=height)
    _assert_partition(store, cfg)


def test_broken_record_is_rejected_before_the_kernel(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(values: np.ndarray, out: np.ndarray) -> int:
        raise AssertionError(f"bad array entered kernel {values.dtype} {values.shape}")

    monkeypatch.setattr(distance_module, "_normalize_into", refuse)
    record = SeriesRecord(1, np.arange(4, dtype=np.float64))
    record.values.dtype = np.int64
    cfg = IndexConfig(LengthRange(2, 4), m=2)
    with pytest.raises(ValueError):
        build_blocks(SeriesStore((record,)), cfg)
    shaped = SeriesRecord(1, np.arange(4, dtype=np.float64))
    shaped.values.shape = (2, 2)
    with pytest.raises(ValueError):
        build_blocks(SeriesStore((shaped,)), cfg)
    with pytest.raises(ValueError):
        list(iter_block_ids((1, 0, 2), SeriesStore((record,)), cfg))


def test_budget_rejects_large_tables_before_allocation(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store_from([(1, np.zeros(512))])
    cfg = IndexConfig(LengthRange(512, 512), m=512, W=1, H=1)

    def huge_count(*_args: object, **_kwargs: object) -> int:
        return 2_000_000

    def refuse_allocation(*_args: object, **_kwargs: object) -> np.ndarray:
        raise AssertionError("allocation must not run")

    monkeypatch.setattr(blocks_module, "candidate_count", huge_count)
    monkeypatch.setattr(blocks_module, "_nonempty_block_count", huge_count)
    monkeypatch.setattr(blocks_module.np, "empty", refuse_allocation)
    with pytest.raises(MemoryBudgetExceeded) as caught:
        build_blocks(store, cfg)
    assert "4294967296" in str(caught.value)


def test_fingerprint_matches_legacy_bytes_and_rejects_bad_refs() -> None:
    left = SeriesRecord(3, np.array([1.0, 2.0, 3.0, 4.0]))
    same = SeriesRecord(3, np.array([1.0, 2.0, 3.0, 4.0]))
    renamed = SeriesRecord(4, np.array([1.0, 2.0, 3.0, 4.0]))
    changed = SeriesRecord(3, np.array([1.0, 2.0, 3.0, 5.0]))
    cfg = IndexConfig(LengthRange(2, 4), m=2, W=2, H=2)
    first = build_blocks(SeriesStore((left,)), cfg).content_fingerprint
    assert first == build_blocks(SeriesStore((same,)), cfg).content_fingerprint
    assert first != build_blocks(SeriesStore((renamed,)), cfg).content_fingerprint
    assert first != build_blocks(SeriesStore((changed,)), cfg).content_fingerprint
    legacy = np.ascontiguousarray(left.values, dtype=np.float64).tobytes(order="C")
    assert bytes(memoryview(left.values).cast("B")) == legacy
    assert len(first) == 64 and first == first.lower()
    store = SeriesStore((left,))
    with pytest.raises(ValueError):
        list(iter_block_ids({"a": 3, "b": 0, "c": 2}, store, cfg))
    with pytest.raises(ValueError):
        BlockTable(
            np.zeros((1, 3), dtype=np.int64),
            np.ones(1, dtype=np.int64),
            np.zeros((1, 2)),
            np.ones((1, 2)),
            cfg,
            " " + first[1:],
            True,
            0.0,
            False,
        )


def test_public_block_api_rejects_bad_arguments_and_stays_uncertified() -> None:
    store, cfg = _hand_store()
    with pytest.raises(ValueError):
        build_blocks(store, LengthRange(3, 5))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        build_blocks((SeriesRecord(1, np.ones(6)),), cfg)  # type: ignore[arg-type]
    table = build_blocks(store, cfg)
    assert table.certified is False
    assert environment_certified() is False
    assert "blocks" not in __import__("civet").__all__
