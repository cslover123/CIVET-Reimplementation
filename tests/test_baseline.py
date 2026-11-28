"""Correctness tests for the optimized exhaustive baseline.

Canonical equality is exact ``Match`` equality. Tolerances are not used to
accept a different Top-K. Oracle comparisons stay in the diagnostic helper.
"""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given, seed, settings
from hypothesis import strategies as st
from numba import get_num_threads

import civet.baseline as baseline
from civet.baseline import exhaustive_search, scan_tile
from civet.data import candidate_count, iter_candidates
from civet.distance import _finalize_distance, distance_ed, prepare_scaled
from civet.oracle import oracle_search
from civet.types import (
    INT64_MAX,
    INT64_MIN,
    LengthRange,
    Match,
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
assert_rankings = sys.modules[_SUPPORT_NAME].assert_rankings

WORK = {
    "examples": 0,
    "candidates": 0,
    "oracle_examples": 0,
    "oracle_candidates": 0,
}
CI = settings(derandomize=True, max_examples=100, deadline=None)
BASELINE_PATH = Path(__file__).resolve().parents[1] / "src" / "civet" / "baseline.py"


def _array(values: list[float]) -> np.ndarray:
    return np.asarray(values, dtype=np.float64)


def _record(series_id: int, values: list[float] | np.ndarray) -> SeriesRecord:
    return SeriesRecord(series_id, np.asarray(values, dtype=np.float64))


def _store(pairs: list[tuple[int, list[float] | np.ndarray]]) -> SeriesStore:
    ordered = sorted(pairs, key=lambda item: item[0])
    return SeriesStore(tuple(_record(series_id, values) for series_id, values in ordered))


def _assert_stats(stats: object, count: int) -> None:
    assert stats.total_candidates == count
    assert stats.exact_evaluated == count
    assert stats.seed_exact_evaluated == 0
    assert stats.refinement_exact_evaluated == count
    assert stats.pruned_pair == stats.pruned_block == stats.pruned_env == 0
    assert stats.pruned_node == stats.pruned_start == 0
    assert stats.visited_nodes == stats.visited_leaves == stats.visited_envelopes == 0
    assert stats.bound_calls == 0
    assert stats.uncertified_fallbacks == 0
    assert stats.pruned_candidates == 0
    if count == 0:
        assert stats.pruning_ratio is None
    else:
        assert stats.pruning_ratio == 0.0


def _assert_exact(store: SeriesStore, query: np.ndarray, lengths: LengthRange, k: int) -> None:
    try:
        reference = canonical_full_sort(store, query, lengths, k)
    except NumericalError:
        with pytest.raises(NumericalError):
            exhaustive_search(store, query, lengths, k)
        return
    found = exhaustive_search(store, query, lengths, k)
    assert found.matches == reference
    assert found.is_exact is True
    assert len(found.matches) == min(k, found.stats.total_candidates)
    assert len({item.candidate_id().as_tuple() for item in found.matches}) == len(found.matches)
    _assert_stats(found.stats, candidate_count(store, lengths))


def test_shared_finalize_keeps_recorded_float_bits() -> None:
    cases = {
        "zero": ([1.0, 2.0], [4.0, 4.0, 7.0, 7.0], "0x0.0p+0"),
        "two": ([1.0, 2.0], [7.0, 7.0, 4.0, 4.0], "0x1.0000000000000p+1"),
        "asym_f": ([0.0, 10.0, 20.0], [10.0, 20.0], "0x0.0p+0"),
        "asym_r": ([10.0, 20.0], [0.0, 10.0, 20.0], "0x1.0907dc1930690p-1"),
        "near": ([1.0, float(np.nextafter(1.0, 2.0))], [1.0, 1.0], "0x1.0000000000000p+0"),
        "s0": ([0.0, 0.0], [0.0, 0.0, 1.0], "0x1.0000000000000p+0"),
        "s1": ([0.0, 0.0], [0.0, 1.0, 2.0], "0x1.fffffffffffffp-1"),
        "big": ([1e300, -1e300], [1e300, 1e300], "0x1.0000000000000p+0"),
        "tiny": ([1e-300, -1e-300], [0.0, 0.0], "0x1.0000000000000p+0"),
    }
    rng = np.random.Generator(np.random.PCG64(20261125))
    left = rng.normal(size=17)
    right = rng.normal(size=17)
    right.setflags(write=False)
    cases["rand"] = (left, right, "0x1.375b86ef5197ep+0")
    for query_values, series_values, expected in cases.values():
        query = np.asarray(query_values, dtype=np.float64)
        series = np.asarray(series_values, dtype=np.float64)
        assert distance_ed(query, series).hex() == expected
        assert series.flags.writeable is (series_values is not right)


def test_group_a_known_topk_does_not_stop_at_zero() -> None:
    store = _store([(10, [4, 4, 7, 7]), (20, [7, 7, 4, 4]), (30, [8, 8, 11, 11])])
    query = _array([1, 2])
    lengths = LengthRange(4, 4)
    expected = (
        (0.0, 10, 0, 4),
        (0.0, 30, 0, 4),
        (2.0, 20, 0, 4),
    )
    for k, count in ((1, 1), (2, 2), (3, 3), (9, 3)):
        found = exhaustive_search(store, query, lengths, k)
        assert tuple(item.key for item in found.matches) == expected[:count]
        assert found.is_exact is True
        _assert_stats(found.stats, 3)
    top = exhaustive_search(store, query, lengths, 1)
    assert top.stats.exact_evaluated == 3
    assert top.stats.heap_updates == 4
    full = exhaustive_search(store, query, lengths, 3)
    assert full.stats.heap_updates == 6


def test_group_b_matches_canonical_full_sort_exactly() -> None:
    query = _array([1, -2, 0.5])
    store = _store(
        [
            (-3, [1, 3, 2, 0, -1, 4]),
            (4, [4, 4, 4, 4]),
            (11, [1, 1, 2, 2, 3]),
        ]
    )
    lengths = LengthRange(2, 4)
    for k in (1, 3, 10, 100):
        _assert_exact(store, query, lengths, k)


def test_group_c_candidate_coordinates_match_an_independent_set() -> None:
    series = [float(index) for index in range(7)]
    store = _store([(5, series)])
    lengths = LengthRange(3, 5)
    found = exhaustive_search(store, _array([1, 2, 3]), lengths, 100)
    identities = {item.candidate_id().as_tuple() for item in found.matches}
    enumerated = {item.as_tuple() for item in iter_candidates(store, lengths)}
    cartesian = {
        (5, start, length)
        for length in range(3, 6)
        for start in range(7 - length + 1)
    }
    assert len(cartesian) == 12
    assert identities == enumerated == cartesian
    _assert_stats(found.stats, 12)
    covered: list[tuple[int, int]] = []
    for length in range(3, 6):
        for start, stop in baseline._tile_spans(7 - length + 1, 4):
            covered.extend((offset, length) for offset in range(start, stop))
    assert len(covered) == len(set(covered)) == 12
    assert {(5, start, length) for start, length in covered} == cartesian


def test_group_c_edges_negative_ids_and_length_512() -> None:
    query = _array([0, 1])
    mixed = _store(
        [
            (-8, [1, 2, 3]),
            (-1, [9]),
            (4, [0, 1]),
            (6, [1]),
        ]
    )
    lengths = LengthRange(2, 4)
    found = exhaustive_search(mixed, query, lengths, 20)
    identities = {item.candidate_id().as_tuple() for item in found.matches}
    assert identities == {item.as_tuple() for item in iter_candidates(mixed, lengths)}
    assert all(item.series_id != -1 and item.series_id != 6 for item in found.matches)
    exact_fit = _store([(2, [3, 4])])
    assert exhaustive_search(exact_fit, query, LengthRange(2, 2), 5).matches[0].key[1:] == (2, 0, 2)
    short = _store([(2, [3, 4])])
    empty = exhaustive_search(short, query, LengthRange(3, 5), 2)
    assert empty.matches == ()
    _assert_stats(empty.stats, 0)
    fixed = _store([(1, [0, 1, 2, 3, 4])])
    fixed_ids = {
        item.candidate_id().as_tuple()
        for item in exhaustive_search(fixed, query, LengthRange(4, 4), 10).matches
    }
    assert fixed_ids == {(1, 0, 4), (1, 1, 4)}
    long_values = np.linspace(-1.0, 1.0, 513)
    long_store = SeriesStore((SeriesRecord(8, long_values),))
    long_found = exhaustive_search(long_store, query, LengthRange(512, 512), 10)
    assert {item.candidate_id().as_tuple() for item in long_found.matches} == {(8, 0, 512), (8, 1, 512)}
    assert long_found.matches == canonical_full_sort(long_store, query, LengthRange(512, 512), 10)
    _assert_stats(long_found.stats, 2)


def test_group_d_full_key_breaks_ties_including_int64_bounds() -> None:
    query = _array([1, 1])
    series = _store([(3, [5, 5, 5, 5, 5, 5])])
    lengths = LengthRange(2, 3)
    found = exhaustive_search(series, query, lengths, 3)
    assert tuple(item.key for item in found.matches) == (
        (0.0, 3, 0, 2),
        (0.0, 3, 0, 3),
        (0.0, 3, 1, 2),
    )
    length_major = [(3, start, 2) for start in range(5)][:3]
    assert [item.candidate_id().as_tuple() for item in found.matches] != length_major
    signed = _store([(-5, [1, 1]), (2, [1, 1]), (9, [1, 1])])
    signed_found = exhaustive_search(signed, query, LengthRange(2, 2), 2)
    assert [item.series_id for item in signed_found.matches] == [-5, 2]
    bounds = SeriesStore(
        (
            SeriesRecord(INT64_MIN, _array([3, 3])),
            SeriesRecord(INT64_MAX, _array([3, 3])),
        )
    )
    bounded = exhaustive_search(bounds, query, LengthRange(2, 2), 2)
    assert [item.series_id for item in bounded.matches] == [INT64_MIN, INT64_MAX]
    assert [item.distance for item in bounded.matches] == [0.0, 0.0]
    assert bounded.matches == canonical_full_sort(bounds, query, LengthRange(2, 2), 2)


def test_group_e_near_tie_follows_canonical_not_oracle() -> None:
    query = _array([0, 0])
    first = _array([0, 0, 1])
    second = _array([0, 1, 2])
    canonical_first = distance_ed(query, first)
    canonical_second = distance_ed(query, second)
    assert canonical_first == 1.0
    assert canonical_second == 0.9999999999999999
    store = SeriesStore((SeriesRecord(10, first), SeriesRecord(25, second)))
    lengths = LengthRange(3, 3)
    found = exhaustive_search(store, query, lengths, 1)
    reference = canonical_full_sort(store, query, lengths, 1)
    assert found.matches == reference
    assert found.matches[0].key == (canonical_second, 25, 0, 3)
    oracle = oracle_search(store, query, lengths, 1)
    assert oracle[0].key == (1.0, 10, 0, 3)
    assert found.matches[0].series_id != oracle[0].series_id
    full = exhaustive_search(store, query, lengths, 2)
    assert {item.candidate_id().as_tuple() for item in full.matches} == {(10, 0, 3), (25, 0, 3)}
    assert full.matches == canonical_full_sort(store, query, lengths, 2)


def test_group_f_tile_capacity_does_not_change_topk() -> None:
    store = _store([(1, np.arange(8, dtype=np.float64))])
    query = _array([1, 2, 4])
    lengths = LengthRange(2, 2)
    original = baseline._TILE_CAPACITY
    try:
        found = []
        for capacity in (1, 2, 6, 7, 8, 4096):
            baseline._TILE_CAPACITY = capacity
            found.append(exhaustive_search(store, query, lengths, 3))
    finally:
        baseline._TILE_CAPACITY = original
    assert all(item.matches == found[0].matches for item in found)
    assert all(item.stats.exact_evaluated == 7 for item in found)
    assert len({item.stats.heap_updates for item in found}) > 1


def test_group_g_local_tiles_merge_to_the_same_topk() -> None:
    values = _array([9, 9, 9, 1, 2, 0, 5])
    query = _array([1, 2])
    qcache = prepare_scaled(query, LengthRange(2, 3))
    store = SeriesStore((SeriesRecord(4, values), SeriesRecord(15, _array([1, 2, 1, 2]))))
    lengths = LengthRange(2, 3)
    for k in (1, 3, 10):
        kept: list[Match] = []
        for record in store:
            upper = min(3, len(record.values))
            for length in range(2, upper + 1):
                count = len(record.values) - length + 1
                for start, stop in baseline._tile_spans(count, 3):
                    coords = np.array(
                        [[offset, length] for offset in range(start, stop)],
                        dtype=np.int64,
                    )
                    rows, evaluated, _updates = scan_tile(record.values, qcache, coords, k)
                    assert evaluated == stop - start
                    for distance, window_start, window_length in rows:
                        kept.append(Match(distance, record.id, window_start, window_length))
        kept.sort(key=lambda item: item.key)
        merged = tuple(kept[:k])
        assert merged == canonical_full_sort(store, query, lengths, k)
        assert exhaustive_search(store, query, lengths, k).matches == merged


def test_group_h_query_cache_is_prepared_once_per_search(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"prepare": 0, "pack": 0}
    real_prepare = baseline.prepare_scaled
    real_pack = baseline._pack_query_cache

    def prepare(query: np.ndarray, lengths: LengthRange):
        calls["prepare"] += 1
        return real_prepare(query, lengths)

    def pack(qcache: tuple[np.ndarray, ...]):
        calls["pack"] += 1
        return real_pack(qcache)

    monkeypatch.setattr(baseline, "prepare_scaled", prepare)
    monkeypatch.setattr(baseline, "_pack_query_cache", pack)
    store = _store([(1, np.arange(12, dtype=np.float64))])
    lengths = LengthRange(3, 5)
    first = _array([1, 2, 0])
    second = _array([4, -1, 3])
    found = exhaustive_search(store, first, lengths, 4)
    assert calls == {"prepare": 1, "pack": 1}
    assert found.matches == canonical_full_sort(store, first, lengths, 4)
    again = exhaustive_search(store, second, lengths, 4)
    assert calls == {"prepare": 2, "pack": 2}
    assert again.matches == canonical_full_sort(store, second, lengths, 4)
    assert again.matches != found.matches
    qcache = real_prepare(first, lengths)
    assert [int(vector.shape[0]) for vector in qcache] == [3, 4, 5]
    coords = np.array([[0, 5], [2, 3], [1, 4]], dtype=np.int64)
    rows, evaluated, _updates = scan_tile(store[0].values, qcache, coords, 3)
    assert evaluated == 3
    for distance, start, length in rows:
        assert distance == distance_ed(first, store[0].values[start : start + length])
        assert qcache[length - lengths.lo].shape == (length,)


def test_group_i_oracle_cross_check_on_tiny_stores() -> None:
    stores = (
        _store([(1, [0, 2, 1, 2, 0]), (4, [5, 5, 5])]),
        _store([(-2, [1, -3, 1, -3]), (8, [0, 0, 1])]),
        SeriesStore((SeriesRecord(10, _array([0, 0, 1])), SeriesRecord(25, _array([0, 1, 2])))),
    )
    queries = (_array([1, 0, -1]), _array([0, 0]), _array([0, 0]))
    ranges = (LengthRange(2, 3), LengthRange(2, 3), LengthRange(3, 3))
    compared = 0
    for store, query, lengths in zip(stores, queries, ranges, strict=True):
        count = candidate_count(store, lengths)
        found = exhaustive_search(store, query, lengths, count + 3)
        canonical = canonical_full_sort(store, query, lengths, count + 3)
        oracle = oracle_search(store, query, lengths, count + 3)
        assert found.matches == canonical
        assert_rankings(oracle, canonical, count + 3)
        compared += count
    assert compared > 0


@CI
@seed(20261125)
@given(
    specs=st.lists(
        st.tuples(
            st.integers(min_value=-15, max_value=40),
            st.lists(
                st.one_of(
                    st.integers(min_value=-5, max_value=5).map(float),
                    st.just(0.0),
                    st.sampled_from([-2.0, 0.0, 1.0, 3.0]),
                    st.floats(
                        -30,
                        30,
                        allow_nan=False,
                        allow_infinity=False,
                        allow_subnormal=False,
                        width=64,
                    ),
                ),
                min_size=1,
                max_size=6,
            ),
        ),
        min_size=0,
        max_size=4,
        unique_by=lambda item: item[0],
    ),
    query=st.lists(
        st.one_of(
            st.integers(min_value=-3, max_value=3).map(float),
            st.floats(-10, 10, allow_nan=False, allow_infinity=False, allow_subnormal=False, width=64),
        ),
        min_size=2,
        max_size=5,
    ),
    lo=st.integers(min_value=2, max_value=4),
    span=st.integers(min_value=0, max_value=2),
    k=st.sampled_from([1, 3, 10, 100]),
)
def test_group_j_random_canonical_parity(
    specs: list[tuple[int, list[float]]],
    query: list[float],
    lo: int,
    span: int,
    k: int,
) -> None:
    ordered = tuple(sorted(specs, key=lambda item: item[0]))
    store = SeriesStore(
        tuple(SeriesRecord(series_id, np.asarray(values, dtype=np.float64)) for series_id, values in ordered)
    )
    lengths = LengthRange(lo, min(lo + span, 512))
    probe = np.asarray(query, dtype=np.float64)
    found = exhaustive_search(store, probe, lengths, k)
    reference = canonical_full_sort(store, probe, lengths, k)
    count = candidate_count(store, lengths)
    assert found.matches == reference
    assert found.is_exact is True
    assert len(found.matches) == min(k, count)
    assert len({item.candidate_id().as_tuple() for item in found.matches}) == len(found.matches)
    _assert_stats(found.stats, count)
    WORK["examples"] += 1
    WORK["candidates"] += count
    if count <= 6:
        oracle = oracle_search(store, probe, lengths, max(count, 1))
        canonical = canonical_full_sort(store, probe, lengths, max(count, 1))
        assert_rankings(oracle, canonical, max(count, 1))
        assert found.matches == canonical[: min(k, count)]
        WORK["oracle_examples"] += 1
        WORK["oracle_candidates"] += count


def test_group_k_extreme_values_match_canonical_distance() -> None:
    tiny = float(np.nextafter(0.0, 1.0))
    normal = float(np.finfo(np.float64).tiny)
    huge = float(np.finfo(np.float64).max)
    fixtures = [
        (_array([1, 1]), _store([(1, [4, 4, 4])]), LengthRange(2, 3)),
        (_array([1, float(np.nextafter(1.0, 2.0))]), _store([(1, [1, 1, 1])]), LengthRange(2, 3)),
        (_array([1e300, -1e300]), _store([(1, [1e300, 1e300, -1e300])]), LengthRange(2, 3)),
        (_array([-1e300, 1e300]), _store([(2, [-1e300, -1e300])]), LengthRange(2, 2)),
        (_array([1e-300, -1e-300]), _store([(3, [0.0, 0.0, 1e-300])]), LengthRange(2, 3)),
        (_array([huge, -huge]), _store([(4, [huge, huge])]), LengthRange(2, 2)),
        (_array([normal, -normal]), _store([(5, [normal, 0.0])]), LengthRange(2, 2)),
        (_array([tiny, 0.0]), _store([(6, [tiny, tiny, 0.0])]), LengthRange(2, 3)),
        (_array([0.0, tiny]), _store([(7, [0.0, 0.0])]), LengthRange(2, 2)),
        (_array([1e-6, -1e6, 2, -3]), _store([(8, [1e6, -1e-6, 4, -8, 0.25])]), LengthRange(2, 4)),
        (_array([0, 1, 2, 3, 4]), _store([(9, [1, 0, 4, 2])]), LengthRange(3, 3)),
    ]
    for query, store, lengths in fixtures:
        _assert_exact(store, query, lengths, 5)
    query = np.linspace(-1.0, 1.0, 4096)
    series = np.linspace(-2.0, 3.0, 512)
    store = SeriesStore((SeriesRecord(1, series),))
    lengths = LengthRange(512, 512)
    found = exhaustive_search(store, query, lengths, 1)
    assert found.matches == canonical_full_sort(store, query, lengths, 1)
    assert found.stats.exact_evaluated == 1


def test_group_l_heap_eviction_is_still_an_exact_evaluation() -> None:
    store = _store([(6, [1, 1, 1, 1, 1])])
    query = _array([2, 2])
    lengths = LengthRange(2, 2)
    found = exhaustive_search(store, query, lengths, 1)
    assert found.matches[0].key == (0.0, 6, 0, 2)
    _assert_stats(found.stats, 4)
    assert found.stats.heap_updates == 2
    original = baseline._TILE_CAPACITY
    try:
        baseline._TILE_CAPACITY = 1
        split = exhaustive_search(store, query, lengths, 1)
    finally:
        baseline._TILE_CAPACITY = original
    assert split.matches == found.matches
    assert split.stats.exact_evaluated == 4
    assert split.stats.heap_updates == 5


def test_group_m_invalid_inputs_do_not_mutate_or_enter_the_kernel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("kernel entered")

    monkeypatch.setattr(baseline, "_scan_tile_kernel", boom)
    query = _array([0, 1, 2, 3])
    original = query.copy()
    writeable = bool(query.flags.writeable)
    shape = query.shape
    dtype = query.dtype
    record = SeriesRecord(4, _array([1, 2, 3, 4]))
    snapshot = record.values.tobytes()
    pointer = record.values.__array_interface__["data"]
    record_flags = bool(record.values.flags.writeable)
    store = SeriesStore((record,))
    qcache = prepare_scaled(query, LengthRange(2, 3))
    invalid = (
        lambda: exhaustive_search((), query, LengthRange(2, 2), 1),
        lambda: exhaustive_search(store, query, (2, 2), 1),
        lambda: exhaustive_search(store, query.reshape(2, 2), LengthRange(2, 2), 1),
        lambda: exhaustive_search(store, np.array([1.0, 2.0], dtype=np.float32), LengthRange(2, 2), 1),
        lambda: exhaustive_search(store, query[::2], LengthRange(2, 2), 1),
        lambda: exhaustive_search(store, np.array([0.0, np.nan]), LengthRange(2, 2), 1),
        lambda: exhaustive_search(store, np.array([0.0, np.inf]), LengthRange(2, 2), 1),
        lambda: exhaustive_search(store, _array([1]), LengthRange(2, 2), 1),
        lambda: exhaustive_search(store, np.arange(4097, dtype=np.float64), LengthRange(2, 2), 1),
        lambda: exhaustive_search(store, query, LengthRange(2, 2), True),
        lambda: exhaustive_search(store, query, LengthRange(2, 2), 1.5),
        lambda: exhaustive_search(store, query, LengthRange(2, 2), 0),
        lambda: exhaustive_search(store, query, LengthRange(2, 2), -1),
        lambda: exhaustive_search(store, query, LengthRange(2, 2), INT64_MAX + 1),
        lambda: exhaustive_search(SeriesStore(()), np.array([1.0, np.nan]), LengthRange(2, 2), 1),
        lambda: exhaustive_search(SeriesStore(()), query, LengthRange(2, 2), False),
        lambda: scan_tile(store[0].values, qcache, np.array([[-1, 2]], dtype=np.int64), 1),
        lambda: scan_tile(store[0].values, qcache, np.array([[0, 2], [1, 4]], dtype=np.int64), 1),
        lambda: scan_tile(store[0].values, qcache, np.array([[3, 2]], dtype=np.int64), 1),
        lambda: scan_tile(store[0].values, qcache, np.array([[0, 2], [0, 2]], dtype=np.int64), 1),
        lambda: scan_tile(store[0].values, qcache, np.array([[0, 1]], dtype=np.int64), 1),
        lambda: scan_tile(store[0].values, qcache, np.zeros((2, 2), dtype=np.int32), 1),
        lambda: scan_tile(store[0].values, (), np.zeros((0, 2), dtype=np.int64), 1),
        lambda: scan_tile(
            store[0].values,
            (np.zeros(2, dtype=np.float64), np.zeros(4, dtype=np.float64)),
            np.array([[0, 2]], dtype=np.int64),
            1,
        ),
        lambda: scan_tile(store[0].values, qcache, np.zeros((2, 2), dtype=np.int64)[::-1], 1),
    )
    for call in invalid:
        with pytest.raises(ValueError):
            call()
    assert np.array_equal(query, original)
    assert query.flags.writeable is writeable
    assert query.shape == shape
    assert query.dtype == dtype
    assert record.values.tobytes() == snapshot
    assert record.values.__array_interface__["data"] == pointer
    assert record.values.flags.writeable is record_flags
    assert record.values.shape == (4,)
    assert record.values.dtype == np.float64
    empty = np.zeros((0, 2), dtype=np.int64)
    assert scan_tile(store[0].values, qcache, empty, 1) == ((), 0, 0)


def test_group_n_numerical_failure_does_not_return_a_partial_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*_args: object, **_kwargs: object) -> tuple[int, int, int, int]:
        return 0, 1, 0, 1

    monkeypatch.setattr(baseline, "_scan_tile_kernel", fail)
    store = _store([(1, [1, 2, 3, 4])])
    with pytest.raises(NumericalError):
        exhaustive_search(store, _array([1, 2]), LengthRange(2, 2), 1)
    qcache = prepare_scaled(_array([1, 2]), LengthRange(2, 2))
    coords = np.array([[0, 2]], dtype=np.int64)
    with pytest.raises(NumericalError):
        scan_tile(store[0].values, qcache, coords, 1)


def test_group_o_tile_kernel_is_compiled_single_threaded(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}
    real = baseline._scan_tile_kernel

    def wrapped(*args: object, **kwargs: object) -> tuple:
        calls["n"] += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(baseline, "_scan_tile_kernel", wrapped)
    monkeypatch.setattr(baseline, "_TILE_CAPACITY", 4)
    store = _store([(1, np.arange(10, dtype=np.float64))])
    found = exhaustive_search(store, _array([1, 2]), LengthRange(2, 2), 2)
    assert found.stats.exact_evaluated == 9
    assert calls["n"] == 3
    for kernel in (real, baseline._window_distance, _finalize_distance):
        assert kernel.targetoptions["fastmath"] is False
        assert kernel.targetoptions.get("parallel", False) is False
        assert len(kernel.nopython_signatures) >= 1
    assert get_num_threads() == 1
    spans = list(baseline._tile_spans(9, 4))
    assert spans == [(0, 4), (4, 8), (8, 9)]
    assert found.matches == canonical_full_sort(store, _array([1, 2]), LengthRange(2, 2), 2)


def test_group_n_tile_spans_are_lazy_and_keep_the_tail() -> None:
    assert list(baseline._tile_spans(9, 4)) == [(0, 4), (4, 8), (8, 9)]
    assert list(baseline._tile_spans(0, 4)) == []
    assert list(baseline._tile_spans(3, 8)) == [(0, 3)]
    assert list(baseline._tile_spans(4, 4)) == [(0, 4)]
    assert list(baseline._tile_spans(5, 4)) == [(0, 4), (4, 5)]
    assert list(baseline._tile_spans(12, 4)) == [(0, 4), (4, 8), (8, 12)]
    pending = baseline._tile_spans(10**12, 4096)
    assert next(pending) == (0, 4096)
    assert next(pending) == (4096, 8192)
    store = _store([(1, [4, 4, 7, 7]), (20, [7, 7, 4, 4]), (30, [8, 8, 11, 11])])
    query = _array([1, 2])
    lengths = LengthRange(4, 4)
    found = exhaustive_search(store, query, lengths, 3)
    assert tuple(item.key for item in found.matches) == (
        (0.0, 1, 0, 4),
        (0.0, 30, 0, 4),
        (2.0, 20, 0, 4),
    )
    _assert_stats(found.stats, 3)


def test_baseline_source_does_not_call_the_oracle_or_distance_ed() -> None:
    source = BASELINE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.add(node.module)
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
    assert "civet.oracle" not in imported
    assert "civet.data" not in imported
    assert "distance_ed" not in source
    assert "prange" not in source
    assert "fastmath=False" in source
