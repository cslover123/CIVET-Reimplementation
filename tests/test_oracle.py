"""Cross-checks for the independent oracle.

The Cartesian candidate list lives in this file. The canonical full sort lives
in ``support_sort.py`` and calls production distance. The oracle module does not.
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

import civet.data as data_module
import civet.distance as distance_module
from civet.data import iter_candidates
from civet.distance import distance_ed
from civet.oracle import oracle_distance, oracle_search
from civet.types import CandidateID, LengthRange, Match, SeriesRecord, SeriesStore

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
RANDOM_EXAMPLES = {"count": 0}

ATOL = 1e-10
RTOL = 1e-10
CI = settings(derandomize=True, max_examples=100, deadline=None)
ORACLE_PATH = Path(__file__).resolve().parents[1] / "src" / "civet" / "oracle.py"


def _array(values: list[float]) -> np.ndarray:
    return np.asarray(values, dtype=np.float64)


def _record(series_id: int, values: list[float]) -> SeriesRecord:
    return SeriesRecord(series_id, _array(values))


def _store(pairs: list[tuple[int, list[float]]]) -> SeriesStore:
    return SeriesStore(tuple(_record(series_id, values) for series_id, values in pairs))


def _cartesian(pairs: list[tuple[int, int]], lo: int, hi: int) -> list[tuple[int, int, int]]:
    found: list[tuple[int, int, int]] = []
    for series_id, series_length in pairs:
        for start in range(series_length):
            for width in range(lo, hi + 1):
                if start + width <= series_length:
                    found.append((series_id, start, width))
    return found


def _close(actual: float, expected: float) -> bool:
    return abs(actual - expected) <= ATOL + RTOL * abs(expected)


def test_group_a_hand_worked_distances() -> None:
    query = _array([1, 2])
    assert oracle_distance(query, _array([4, 4, 7, 7])) == 0.0
    assert oracle_distance(query, _array([7, 7, 4, 4])) == 2.0
    assert oracle_distance(_array([0, 10, 20]), _array([10, 20])) == 0.0
    reverse = oracle_distance(_array([10, 20]), _array([0, 10, 20]))
    assert _close(reverse, 0.5176380902050415)
    same = _array([0, 3, 6, 1])
    assert oracle_distance(same, same.copy()) == 0.0
    assert oracle_distance(same, 3.0 * same + 7.0) == pytest.approx(0.0, abs=ATOL, rel=RTOL)
    assert oracle_distance(same, -3.0 * same + 7.0) == pytest.approx(2.0, abs=ATOL, rel=RTOL)
    assert oracle_distance(_array([0, 1, 4, 9]), _array([1, 2, 0])) > 0.0
    assert oracle_distance(_array([1, 2, 2]), _array([9, 9])) == 0.0


def test_group_b_scaling_changes_the_distance() -> None:
    query = _array([0, 10, 20])
    assert oracle_distance(query, _array([10, 20])) == 0.0
    assert oracle_distance(query, _array([0, 10, 20])) == 0.0
    assert oracle_distance(query, _array([0, 10, 10, 20, 20])) == 0.0
    assert oracle_distance(query, _array([0, 0, 10, 10, 20])) > 0.0
    short = _array([0, 1, 2])
    assert oracle_distance(short, _array([1, 2])) == 0.0
    assert oracle_distance(_array([1, 2]), short) > 0.0


def test_group_c_constants_and_adjacent_values() -> None:
    assert oracle_distance(_array([5, 5, 5]), _array([-8, -8])) == 0.0
    assert oracle_distance(_array([5, 5]), _array([0, 1, 2])) == 1.0
    assert oracle_distance(_array([0, 1, 2]), _array([4, 4])) == 1.0
    signed = np.array([0.0, -0.0, 0.0], dtype=np.float64)
    assert oracle_distance(signed, _array([3, 3])) == 0.0
    near = _array([1.0, float(np.nextafter(1.0, 2.0))])
    assert oracle_distance(near, _array([1.0, 1.0])) == 1.0
    huge = np.float64(1e300)
    adjacent = np.array([huge, np.nextafter(huge, np.inf)], dtype=np.float64)
    assert oracle_distance(adjacent, _array([0.0, 1.0])) == pytest.approx(0.0, abs=ATOL, rel=RTOL)
    tiny = np.array([0.0, np.nextafter(0.0, 1.0)], dtype=np.float64)
    assert oracle_distance(tiny, _array([4.0, 4.0])) == 1.0


@pytest.mark.parametrize(
    "scale",
    [1e300, -1e300, 1e-300, float(np.finfo(np.float64).max), float(np.finfo(np.float64).tiny)],
)
def test_group_d_extreme_magnitudes_stay_finite(scale: float) -> None:
    raw = np.linspace(-1.0, 1.0, 8, dtype=np.float64) * np.float64(scale)
    if not np.isfinite(raw).all() or np.all(raw == raw[0]):
        raw = np.array([np.float64(scale), np.nextafter(np.float64(scale), 0.0)], dtype=np.float64)
    other = raw.copy()
    other[0] = np.nextafter(other[0], np.inf) if other[0] < np.finfo(np.float64).max else np.nextafter(other[0], -np.inf)
    assert np.isfinite(other).all()
    oracle_value = oracle_distance(raw, other)
    canonical_value = distance_ed(raw, other)
    assert np.isfinite(oracle_value)
    assert _close(oracle_value, canonical_value)


def test_group_d_long_query_and_full_candidate_length() -> None:
    query = np.linspace(0.0, 1.0, 4096, dtype=np.float64)
    candidate = np.array([0.25, 0.75], dtype=np.float64)
    assert _close(oracle_distance(query, candidate), distance_ed(query, candidate))
    long_candidate = np.linspace(-1.0, 2.0, 512, dtype=np.float64)
    probe = np.array([0.0, 1.0], dtype=np.float64)
    assert _close(oracle_distance(probe, long_candidate), distance_ed(probe, long_candidate))
    subnormal = np.array([np.nextafter(0.0, 1.0), np.nextafter(np.nextafter(0.0, 1.0), 1.0)], dtype=np.float64)
    assert np.isfinite(oracle_distance(subnormal, np.array([1.0, -1.0], dtype=np.float64)))


def test_group_e_covers_twelve_windows() -> None:
    values = [float(index) for index in range(7)]
    store = _store([(0, values)])
    lengths = LengthRange(3, 5)
    found = oracle_search(store, _array([1, 2]), lengths, 20)
    identities = [item.candidate_id().as_tuple() for item in found]
    reference = _cartesian([(0, 7)], 3, 5)
    assert set(identities) == set(reference)
    assert len(identities) == len(set(identities)) == 12
    assert (0, 4, 3) in identities
    assert found == tuple(sorted(found, key=lambda item: item.key))


def test_group_f_multiple_series_and_a_short_record() -> None:
    store = _store([(-3, [1, 2, 3]), (10, [4, 5, 6]), (25, [1])])
    lengths = LengthRange(2, 4)
    found = oracle_search(store, _array([0, 1]), lengths, 10)
    identities = [item.candidate_id().as_tuple() for item in found]
    assert set(identities) == set(_cartesian([(-3, 3), (10, 3), (25, 1)], 2, 4))
    assert len(identities) == 6
    assert all(item[0] != 25 for item in identities)
    repeated = _store([(1, [1, 2, 3]), (2, [1, 2, 3])])
    repeated_ids = [
        item.candidate_id().as_tuple()
        for item in oracle_search(repeated, _array([0, 1]), LengthRange(2, 2), 10)
    ]
    assert set(repeated_ids) == {(1, 0, 2), (1, 1, 2), (2, 0, 2), (2, 1, 2)}


def test_group_g_known_top_k_order() -> None:
    store = _store([(10, [4, 4, 7, 7]), (20, [7, 7, 4, 4]), (30, [8, 8, 11, 11])])
    query = _array([1, 2])
    lengths = LengthRange(4, 4)
    expected = (
        (0.0, 10, 0, 4),
        (0.0, 30, 0, 4),
        (2.0, 20, 0, 4),
    )
    full = oracle_search(store, query, lengths, 3)
    assert tuple(item.key for item in full) == expected
    assert oracle_search(store, query, lengths, 1) == full[:1]
    assert oracle_search(store, query, lengths, 2) == full[:2]
    assert oracle_search(store, query, lengths, 10) == full
    assert oracle_search(store, query, lengths, 3) == full


def test_group_h_constant_ties_follow_identifiers() -> None:
    store = _store([(2, [5, 5, 5, 5]), (9, [8, 8, 8])])
    found = oracle_search(store, _array([0, 0]), LengthRange(2, 4), 20)
    keys = [item.key for item in found]
    assert keys == sorted(keys)
    assert [item.distance for item in found] == [0.0] * len(found)
    assert [item.candidate_id().as_tuple() for item in found] == [
        (2, 0, 2),
        (2, 0, 3),
        (2, 0, 4),
        (2, 1, 2),
        (2, 1, 3),
        (2, 2, 2),
        (9, 0, 2),
        (9, 0, 3),
        (9, 1, 2),
    ]
    assert oracle_search(store, _array([0, 0]), LengthRange(2, 4), 4) == found[:4]


def test_group_i_empty_and_short_stores() -> None:
    query = _array([1, 2, 3])
    lengths = LengthRange(2, 4)
    assert oracle_search(SeriesStore(()), query, lengths, 5) == ()
    assert oracle_search(_store([(1, [4])]), query, lengths, 1) == ()
    exact = oracle_search(_store([(4, [1, 2])]), query, LengthRange(2, 2), 1)
    assert len(exact) == 1
    assert exact[0].candidate_id().as_tuple() == (4, 0, 2)
    longer = oracle_search(_store([(4, [1, 2, 3])]), query, LengthRange(2, 5), 10)
    assert [item.length for item in longer if item.series_id == 4]
    assert all(item.length <= 3 for item in longer)
    assert oracle_search(_store([(4, [1, 2, 3, 4])]), query, LengthRange(4, 4), 10**6)[0].length == 4
    with pytest.raises(ValueError):
        oracle_search(SeriesStore(()), _array([1.0]), lengths, 1)
    with pytest.raises(ValueError):
        oracle_search(SeriesStore(()), query, lengths, 0)


def test_group_j_three_candidate_sources_agree() -> None:
    pairs = [(4, [0, 1, 2, 3, 4, 5, 6]), (11, [2, 2, 2])]
    store = _store(pairs)
    lengths = LengthRange(2, 4)
    oracle_ids = {
        item.candidate_id().as_tuple()
        for item in oracle_search(store, _array([1, 3]), lengths, 100)
    }
    data_ids = {item.as_tuple() for item in iter_candidates(store, lengths)}
    reference_ids = set(_cartesian([(4, 7), (11, 3)], 2, 4))
    assert oracle_ids == data_ids == reference_ids


def test_group_k_every_small_candidate_is_close() -> None:
    store = _store([(0, [float(index) for index in range(7)]), (3, [1, 1, 1, 4])])
    query = _array([1, 2, 0])
    lengths = LengthRange(2, 4)
    oracle_rows = oracle_search(store, query, lengths, 100)
    canonical_rows = canonical_full_sort(store, query, lengths, 100)
    assert {item.candidate_id() for item in oracle_rows} == {item.candidate_id() for item in canonical_rows}
    by_canonical = {item.candidate_id().as_tuple(): item.distance for item in canonical_rows}
    worst = 0.0
    for item in oracle_rows:
        gap = abs(item.distance - by_canonical[item.candidate_id().as_tuple()])
        worst = max(worst, gap)
        assert _close(item.distance, by_canonical[item.candidate_id().as_tuple()])
    assert_rankings(oracle_rows, canonical_rows, len(oracle_rows))
    assert worst <= ATOL


def test_group_l_constant_query_near_tie_is_explained() -> None:
    query = _array([0, 0])
    first = _array([0, 0, 1])
    second = _array([0, 1, 2])
    oracle_first = oracle_distance(query, first)
    oracle_second = oracle_distance(query, second)
    canonical_first = distance_ed(query, first)
    canonical_second = distance_ed(query, second)
    assert oracle_first == 1.0
    assert oracle_second == 1.0
    assert canonical_first == 1.0
    assert canonical_second == 0.9999999999999999
    store = SeriesStore((SeriesRecord(10, first), SeriesRecord(25, second)))
    lengths = LengthRange(3, 3)
    oracle_top = oracle_search(store, query, lengths, 1)
    canonical_top = canonical_full_sort(store, query, lengths, 1)
    assert oracle_top[0].key == (1.0, 10, 0, 3)
    assert canonical_top[0].key == (0.9999999999999999, 25, 0, 3)
    oracle_ids = {item.candidate_id().as_tuple() for item in oracle_search(store, query, lengths, 2)}
    canonical_ids = {item.candidate_id().as_tuple() for item in canonical_full_sort(store, query, lengths, 2)}
    assert oracle_ids == canonical_ids == {(10, 0, 3), (25, 0, 3)}


def test_group_l_exact_float_ties_are_not_merged_by_tolerance() -> None:
    query = _array([1, 2])
    store = _store([(1, [4, 4, 7, 7]), (2, [8, 8, 11, 11])])
    found = oracle_search(store, query, LengthRange(4, 4), 2)
    assert [item.distance for item in found] == [0.0, 0.0]
    assert [item.series_id for item in found] == [1, 2]
    canonical = canonical_full_sort(store, query, LengthRange(4, 4), 2)
    assert [item.key for item in canonical] == [item.key for item in found]


@CI
@seed(20261125)
@given(
    specs=st.lists(
        st.tuples(
            st.integers(min_value=-5, max_value=12),
            st.integers(min_value=1, max_value=8),
        ),
        min_size=0,
        max_size=3,
        unique_by=lambda item: item[0],
    ),
    query=st.lists(st.integers(min_value=-5, max_value=5), min_size=2, max_size=6),
    lo=st.integers(min_value=2, max_value=4),
    span=st.integers(min_value=0, max_value=2),
    k=st.integers(min_value=1, max_value=6),
)
def test_group_m_property_oracle_and_canonical(
    specs: list[tuple[int, int]],
    query: list[int],
    lo: int,
    span: int,
    k: int,
) -> None:
    ordered = tuple(sorted(specs))
    store = SeriesStore(
        tuple(
            SeriesRecord(series_id, np.arange(series_length, dtype=np.float64))
            for series_id, series_length in ordered
        )
    )
    lengths = LengthRange(lo, lo + span)
    probe = np.asarray(query, dtype=np.float64)
    oracle_full = oracle_search(store, probe, lengths, 1000)
    canonical_full = canonical_full_sort(store, probe, lengths, 1000)
    reference = set(_cartesian(list(ordered), lo, lo + span))
    data_ids = {item.as_tuple() for item in iter_candidates(store, lengths)}
    oracle_ids = {item.candidate_id().as_tuple() for item in oracle_full}
    assert oracle_ids == data_ids == reference
    assert [item.key for item in oracle_full] == sorted(item.key for item in oracle_full)
    assert [item.key for item in canonical_full] == sorted(item.key for item in canonical_full)
    by_oracle = {item.candidate_id().as_tuple(): item.distance for item in oracle_full}
    by_canonical = {item.candidate_id().as_tuple(): item.distance for item in canonical_full}
    for identity, oracle_value in by_oracle.items():
        assert _close(oracle_value, by_canonical[identity])
    assert oracle_search(store, probe, lengths, k) == oracle_full[:k]
    assert_rankings(oracle_full, canonical_full, k)


@CI
@seed(20261125)
@given(
    specs=st.lists(
        st.tuples(
            st.integers(min_value=-12, max_value=30),
            st.lists(
                st.one_of(
                    st.integers(min_value=-6, max_value=6).map(float),
                    st.just(0.0),
                    st.sampled_from([-2.0, -1.0, 0.0, 1.0, 2.0, 0.5]),
                    st.floats(
                        -40,
                        40,
                        allow_nan=False,
                        allow_infinity=False,
                        allow_subnormal=False,
                        width=64,
                    ),
                ),
                min_size=1,
                max_size=5,
            ),
        ),
        min_size=0,
        max_size=3,
        unique_by=lambda item: item[0],
    ),
    query=st.lists(
        st.one_of(st.integers(min_value=-4, max_value=4).map(float), st.just(0.0)),
        min_size=2,
        max_size=4,
    ),
    lo=st.integers(min_value=2, max_value=4),
    span=st.integers(min_value=0, max_value=1),
    k=st.integers(min_value=1, max_value=5),
)
def test_group_m_random_nonmonotonic_values(
    specs: list[tuple[int, list[float]]],
    query: list[float],
    lo: int,
    span: int,
    k: int,
) -> None:
    RANDOM_EXAMPLES["count"] += 1
    ordered = tuple(sorted(specs, key=lambda item: item[0]))
    store = SeriesStore(
        tuple(SeriesRecord(series_id, np.asarray(values, dtype=np.float64)) for series_id, values in ordered)
    )
    lengths = LengthRange(lo, lo + span)
    probe = np.asarray(query, dtype=np.float64)
    oracle_full = oracle_search(store, probe, lengths, 1000)
    canonical_full = canonical_full_sort(store, probe, lengths, 1000)
    sizes = [(series_id, len(values)) for series_id, values in ordered]
    reference = set(_cartesian(sizes, lo, lo + span))
    data_ids = {item.as_tuple() for item in iter_candidates(store, lengths)}
    oracle_ids = {item.candidate_id().as_tuple() for item in oracle_full}
    assert oracle_ids == data_ids == reference
    assert len(oracle_ids) == len(oracle_full)
    assert_rankings(oracle_full, canonical_full, k)


def test_group_n_oracle_source_has_no_production_algorithm_import() -> None:
    tree = ast.parse(ORACLE_PATH.read_text(encoding="utf-8"))
    forbidden = {"civet.distance", "civet.data", "civet.baseline", "civet.search"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.module not in forbidden
        if isinstance(node, ast.Import):
            names = {alias.name for alias in node.names}
            assert names.isdisjoint(forbidden)
    source = ORACLE_PATH.read_text(encoding="utf-8")
    for name in ("distance_ed", "scale_uniform", "iter_candidates", "candidate_count", "get_slice"):
        assert name not in source


def test_group_n_monkeypatched_production_functions_are_not_required(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("oracle called a production algorithm")

    for name in ("distance_ed", "scale_uniform", "normalize", "distance_from_z"):
        monkeypatch.setattr(distance_module, name, _forbidden)
    for name in ("iter_candidates", "candidate_count", "get_slice"):
        monkeypatch.setattr(data_module, name, _forbidden)
    assert oracle_distance(_array([1, 2]), _array([4, 4, 7, 7])) == 0.0
    found = oracle_search(_store([(10, [4, 4, 7, 7])]), _array([1, 2]), LengthRange(4, 4), 1)
    assert found[0].key == (0.0, 10, 0, 4)


def test_group_o_invalid_inputs_do_not_mutate_arrays() -> None:
    query = _array([0, 1, 2, 3])
    original = query.copy()
    writeable = query.flags.writeable
    shape = query.shape
    dtype = query.dtype
    invalid = (
        lambda: oracle_distance(query.reshape(2, 2), _array([1, 2])),
        lambda: oracle_distance(np.array([], dtype=np.float64), _array([1, 2])),
        lambda: oracle_distance(_array([1]), _array([1, 2])),
        lambda: oracle_distance(np.arange(4097, dtype=np.float64), _array([1, 2])),
        lambda: oracle_distance(np.array([0.0, np.nan]), _array([1, 2])),
        lambda: oracle_distance(np.array([0.0, np.inf]), _array([1, 2])),
        lambda: oracle_distance(np.array([0.0, -np.inf]), _array([1, 2])),
        lambda: oracle_distance(np.array([1.0, 2.0], dtype=np.float32), _array([1, 2])),
        lambda: oracle_distance(query[::2], _array([1, 2])),
        lambda: oracle_distance(query, np.arange(513, dtype=np.float64)),
        lambda: oracle_search(SeriesStore(()), query, LengthRange(2, 2), True),
        lambda: oracle_search(SeriesStore(()), query, LengthRange(2, 2), 1.5),
        lambda: oracle_search(SeriesStore(()), query, (2, 4), 1),
        lambda: oracle_search((), query, LengthRange(2, 2), 1),
    )
    for call in invalid:
        with pytest.raises(ValueError):
            call()
    assert np.array_equal(query, original)
    assert query.flags.writeable is writeable
    assert query.shape == shape
    assert query.dtype == dtype
    frozen = _array([1, 2, 3])
    frozen.setflags(write=False)
    assert oracle_distance(frozen, _array([1, 2, 3])) == 0.0
    assert frozen.flags.writeable is False
    backed = SeriesRecord(5, _array([4, 4, 7, 7]))
    assert oracle_search(SeriesStore((backed,)), _array([1, 2]), LengthRange(4, 4), 1)[0].distance == 0.0


def test_assert_rankings_rejects_unsorted_match_keys() -> None:
    low = Match(0.0, 1, 0, 2)
    high = Match(1.0, 2, 0, 2)
    with pytest.raises(AssertionError, match="strictly increasing"):
        assert_rankings((high, low), (high, low), 1)
