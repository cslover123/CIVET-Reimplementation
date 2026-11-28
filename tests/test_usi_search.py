"""SEARCH-002 best-first USI seed and exact refinement.

Production ``environment_certified()`` stays false. Conditional pruning uses
a test-only double installed before the index is built. Timings in ``DIAG``
are a development diagnostic, not a formal benchmark.
"""

from __future__ import annotations

import heapq
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given, seed, settings
from hypothesis import strategies as st

import civet.bounds as bounds_module
import civet.envelopes as envelopes_module
import civet.sax as sax_module
import civet.search as search_module
import civet.upaa as upaa_module
import civet.usi as usi_module
from civet.baseline import exhaustive_search
from civet.blocks import _validate_store_records, fingerprint_validated_store
from civet.data import candidate_count, get_slice, iter_candidates
from civet.distance import distance_ed
from civet.index import (
    FlatIndex,
    USIIndex,
    build_flat_index,
    build_index,
    build_usi_index,
)
from civet.search import exact_search, finish_flat_search, prepare_usi_search
from civet.types import (
    INT64_MAX,
    INT64_MIN,
    CandidateID,
    IndexConfig,
    LengthRange,
    NumericalError,
    SearchConfig,
    SearchResult,
    SeriesRecord,
    SeriesStore,
)
from civet.upaa import prepare_query
from civet.usi import _node_lb2_trusted, build_usi, node_box, node_lb2, verify_usi

_SUPPORT_NAME = "civet_support_sort"
if _SUPPORT_NAME not in sys.modules:
    _support_path = Path(__file__).with_name("support_sort.py")
    _support_code = compile(_support_path.read_text(encoding="utf-8"), str(_support_path), "exec")
    _support_module = type(sys)(_SUPPORT_NAME)
    sys.modules[_SUPPORT_NAME] = _support_module
    exec(_support_code, _support_module.__dict__)
canonical_full_sort = sys.modules[_SUPPORT_NAME].canonical_full_sort

CI = settings(derandomize=True, max_examples=100, deadline=None)

DIAG = {
    "fixed_workloads": 0,
    "fixed_queries": 0,
    "hypothesis_examples": 0,
    "hypothesis_queries": 0,
    "mismatch": 0,
    "conditional_workloads": 0,
    "conditional_variable": 0,
    "conditional_pruned_node": 0,
    "conditional_pruned_env": 0,
    "conditional_with_node_prune": 0,
    "conditional_with_env_prune": 0,
    "rss": "Not Measured",
    "label": "DEVELOPMENT_DIAGNOSTIC — NOT FORMAL BENCHMARK",
}


def _array(values) -> np.ndarray:
    return np.asarray(values, dtype=np.float64)


def _store(rows) -> SeriesStore:
    return SeriesStore(tuple(SeriesRecord(int(series_id), _array(values)) for series_id, values in rows))


def _cfg(lo: int, hi: int, **kwargs) -> IndexConfig:
    return IndexConfig(LengthRange(lo, hi), **kwargs)


def _keys(result: SearchResult):
    return tuple(match.key for match in result.matches)


def _search(store, index, query, k, visit, certified=True):
    method = index.method
    return exact_search(
        store,
        index,
        query,
        SearchConfig(k=k, method=method, max_visit=visit, certified_pruning=certified),
    )


def _independent_ids(store: SeriesStore, lo: int, hi: int) -> set[tuple[int, int, int]]:
    found = set()
    for record in store:
        series_length = len(record.values)
        for length in range(lo, hi + 1):
            for start in range(max(0, series_length - length + 1)):
                found.add((record.id, start, length))
    return found


def _assert_cp003(result: SearchResult, total: int, k: int, legal: set[tuple[int, int, int]] | None = None) -> None:
    assert result.is_exact is True
    assert len(result.matches) == min(k, total)
    assert result.stats.total_candidates == total
    assert result.stats.exact_evaluated + result.stats.pruned_candidates == total
    assert (
        result.stats.seed_exact_evaluated + result.stats.refinement_exact_evaluated
        == result.stats.exact_evaluated
    )
    keys = _keys(result)
    assert all(keys[index] < keys[index + 1] for index in range(len(keys) - 1))
    identities = [(item.series_id, item.start, item.length) for item in result.matches]
    assert len(identities) == len(set(identities))
    if legal is not None:
        assert set(identities) <= legal
    if total == 0:
        assert result.stats.pruning_ratio is None
        assert result.matches == ()


def _parity(store, cfg, query, k, index=None) -> USIIndex:
    built = index if index is not None else build_index(store, cfg, "usi")
    assert type(built) is USIIndex
    reference = tuple(match.key for match in canonical_full_sort(store, query, cfg.lengths, k))
    exhaustive = _keys(exhaustive_search(store, query, cfg.lengths, k))
    flat = _keys(_search(store, build_index(store, cfg, "envelope"), query, k, 0))
    previous = None
    for visit in (0, 1, 5, None):
        result = _search(store, built, query, k, visit)
        assert _keys(result) == reference == exhaustive == flat
        _assert_accounting(result, built.total_candidates, k, store, cfg)
        if visit == 0:
            assert result.stats.visited_nodes == 0
            assert result.stats.visited_leaves == 0
            assert result.stats.seed_exact_evaluated == 0
            assert result.stats.pruned_node == 0
        elif visit is not None:
            assert result.stats.visited_leaves <= visit
        if previous is not None:
            assert _keys(result) == previous
        previous = _keys(result)
        DIAG["fixed_queries"] += 1
    return built


def _assert_accounting(result: SearchResult, total: int, k: int, store: SeriesStore | None = None, cfg: IndexConfig | None = None) -> None:
    legal = None if store is None or cfg is None else _independent_ids(store, cfg.lengths.lo, cfg.lengths.hi)
    _assert_cp003(result, total, k, legal)
    assert result.stats.pruned_pair == result.stats.pruned_block == result.stats.pruned_start == 0


def test_group_a_public_api_and_trusted_build() -> None:
    store = _store([(1, [1.0, 1.0, 0.0, 0.0]), (2, [0.0, 0.0, 1.0, 1.0])])
    cfg = _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=1, leaf_capacity=1)
    query = _array([1.0, 1.0, 0.0, 0.0])
    built = {}
    for method in ("pair", "block", "envelope", "usi"):
        built[method] = build_index(store, cfg, method)
    assert type(built["pair"]) is FlatIndex and built["pair"].method == "pair"
    assert type(built["usi"]) is USIIndex and built["usi"].method == "usi"
    assert build_flat_index(store, cfg, "pair").method == "pair"
    with pytest.raises(ValueError):
        build_flat_index(store, cfg, "usi")
    usi = built["usi"]
    assert usi.tree.envs is usi.envelopes
    assert not hasattr(usi, "blocks")
    assert usi.numeric_nbytes == usi.envelopes.numeric_nbytes() + usi.tree.numeric_nbytes
    assert usi.tree.certified is False
    assert usi.content_fingerprint == usi.envelopes.content_fingerprint
    other = _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=2, leaf_capacity=1)
    with pytest.raises(ValueError):
        exact_search(store, usi, query, SearchConfig(k=1, method="envelope"))
    with pytest.raises(ValueError):
        exact_search(store, built["pair"], query, SearchConfig(k=1, method="usi"))
    changed = _store([(1, [1.0, 0.0, 0.0, 1.0]), (2, [0.0, 0.0, 1.0, 1.0])])
    with pytest.raises(ValueError):
        exact_search(changed, usi, query, SearchConfig(k=1, method="usi"))
    with pytest.raises(ValueError):
        exact_search(store, usi.tree, query, SearchConfig(k=1, method="usi"))
    with pytest.raises(ValueError):
        exact_search(store, usi.envelopes, query, SearchConfig(k=1, method="usi"))
    with pytest.raises(ValueError):
        exact_search(store, usi, query, SearchConfig(k=1, method="usi", enhanced_filter=True))
    with pytest.raises(ValueError):
        SearchConfig(k=1, method="usi", max_visit=-1)
    assert other != cfg
    assert _keys(_search(store, usi, query, 1, None))[0][1] == 1


def test_group_b_envelope_identity_rejects_public_access(monkeypatch) -> None:
    cfg = _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=3, leaf_capacity=1)
    store = _store([(1, [1.0, 1.0, 0.0, 0.0])])
    index = build_index(store, cfg, "usi")
    query = _array([1.0, 1.0, 0.0, 0.0])
    cache = prepare_query(query, cfg)
    index.envelopes.lower_codes.dtype = np.bool_
    for probe in (
        lambda: node_box(index.tree, 1 if index.tree.n_nodes > 1 else 0),
        lambda: node_lb2(index.tree, 0, cache),
        lambda: verify_usi(index.tree),
        lambda: exact_search(store, index, query, SearchConfig(k=1, method="usi")),
    ):
        with pytest.raises(ValueError):
            probe()
    fresh = build_index(store, cfg, "usi")
    object.__setattr__(fresh.envelopes, "refs", np.zeros_like(fresh.envelopes.refs))
    with pytest.raises(ValueError):
        exact_search(store, fresh, query, SearchConfig(k=1, method="usi"))


def test_fixture_a_positive_node_pruning_and_production_fallback(monkeypatch) -> None:
    store = _store([(1, [1.0, 1.0, 0.0, 0.0]), (2, [0.0, 0.0, 1.0, 1.0])])
    cfg = _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=1, leaf_capacity=1)
    query = _array([1.0, 1.0, 0.0, 0.0])
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    certified = build_index(store, cfg, "usi")
    assert certified.built_certified is True
    result = _search(store, certified, query, 1, None, True)
    assert result.matches[0].series_id == 1
    assert result.matches[0].distance == 0.0
    assert result.stats.pruned_node > 0
    assert result.stats.pruned_env == 0
    assert result.stats.exact_evaluated + result.stats.pruned_node + result.stats.pruned_env == 2
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: False)
    plain = build_index(store, cfg, "usi")
    assert plain.built_certified is False
    assert bounds_module.environment_certified() is False
    production = _search(store, plain, query, 1, None, True)
    assert production.matches[0].key == result.matches[0].key
    assert production.stats.pruned_node == 0
    assert production.stats.pruned_env == 0
    assert production.stats.exact_evaluated == 2
    assert production.stats.bound_calls > 0


def test_fixture_b_seed_budget_does_not_return_early() -> None:
    store = _store([(1, [1.0, 1.0, 0.0, 0.0]), (2, [1.0, 0.0, 1.0, 0.0])])
    cfg = _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=1, leaf_capacity=1)
    query = _array([1.0, 1.0, 0.0, 0.0])
    index = build_index(store, cfg, "usi")
    search_module.RECORD_FRONTIER = True
    try:
        state = prepare_usi_search(store, index, query, SearchConfig(k=1, method="usi", max_visit=1, certified_pruning=False))
        search_module._run_usi(state)
        final = tuple(match.key for match in state.topk.sorted())
        assert state.seed_keys == ((1.4142135623730951, 2, 0, 4),)
        assert final == ((0.0, 1, 0, 4),)
        assert final != state.seed_keys
        assert final == tuple(match.key for match in canonical_full_sort(store, query, cfg.lengths, 1))
    finally:
        search_module.RECORD_FRONTIER = False
    result = _search(store, index, query, 1, 1, False)
    assert _keys(result) == final
    assert result.stats.refinement_exact_evaluated > 0


def test_fixture_c_equal_distance_keeps_smaller_id() -> None:
    store = _store([(1, [0.0, 0.0, 1.0, 1.0]), (9, [0.0, 1.0, 1.0, 0.0])])
    cfg = _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=2, leaf_capacity=1)
    query = _array([0.0, 1.0, 0.0, 1.0])
    index = build_index(store, cfg, "usi")
    search_module.RECORD_FRONTIER = True
    try:
        state = prepare_usi_search(store, index, query, SearchConfig(k=1, method="usi", max_visit=1, certified_pruning=False))
        search_module._run_usi(state)
        assert state.seed_keys[0][1] == 9
        assert state.topk.sorted()[0].series_id == 1
        assert state.seed_keys[0][0] == state.topk.sorted()[0].distance == 1.4142135623730951
    finally:
        search_module.RECORD_FRONTIER = False


def test_fixture_d_near_tie_follows_canonical() -> None:
    store = _store([(10, [0.0, 0.0, 1.0]), (25, [0.0, 1.0, 2.0])])
    cfg = _cfg(3, 3, m=1, W=1, H=1, ws=1, sax_bits=1, leaf_capacity=1)
    query = _array([0.0, 0.0])
    result = _search(store, build_index(store, cfg, "usi"), query, 1, None)
    assert result.matches[0].series_id == 25
    assert result.matches[0].distance == 0.9999999999999999
    assert _keys(result) == tuple(match.key for match in canonical_full_sort(store, query, cfg.lengths, 1))


def test_fixture_e_overflow_leaf_is_one_visit() -> None:
    store = _store([(1, [1.0, 2.0, 3.0, 4.0]), (2, [1.0, 2.0, 3.0, 4.0])])
    cfg = _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=2, leaf_capacity=1)
    query = _array([1.0, 2.0, 3.0, 4.0])
    index = build_index(store, cfg, "usi")
    assert int(np.sum(index.tree.overflow)) >= 1
    result = _search(store, index, query, 2, 1)
    assert result.stats.visited_leaves == 1
    assert result.stats.visited_envelopes == 2
    assert result.stats.exact_evaluated == 2
    assert _keys(result) == tuple(match.key for match in canonical_full_sort(store, query, cfg.lengths, 2))


def test_fixture_f_k_greater_than_c_does_not_prune(monkeypatch) -> None:
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    store = _store([(1, [1.0, 1.0, 0.0, 0.0]), (2, [0.0, 1.0, 1.0, 0.0])])
    cfg = _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=1, leaf_capacity=1)
    query = _array([1.0, 1.0, 0.0, 0.0])
    result = _search(store, build_index(store, cfg, "usi"), query, 10, None, True)
    assert result.stats.total_candidates == 2
    assert len(result.matches) == 2
    assert result.stats.pruned_node == 0
    assert result.stats.pruned_env == 0
    assert result.stats.exact_evaluated == 2
    assert _keys(result) == tuple(sorted(_keys(result)))


def test_fixture_g_empty_and_short_series() -> None:
    cfg = _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=1, leaf_capacity=1)
    query = _array([1.0, 1.0, 0.0, 0.0])
    empty = SeriesStore(())
    empty_index = build_index(empty, cfg, "usi")
    empty_result = _search(empty, empty_index, query, 1, None)
    assert empty_result.matches == ()
    assert empty_result.stats.total_candidates == 0
    assert empty_result.stats.visited_nodes == 0
    assert empty_result.stats.bound_calls == 0
    assert empty_result.stats.pruning_ratio is None
    short = _store([(1, [1.0, 2.0]), (2, [0.0, 1.0, 2.0])])
    short_result = _search(short, build_index(short, cfg, "usi"), query, 1, None)
    assert short_result.stats.total_candidates == 0
    mixed = _store([(1, [1.0, 2.0]), (4, [1.0, 1.0, 0.0, 0.0])])
    mixed_result = _search(mixed, build_index(mixed, cfg, "usi"), query, 3, 0)
    assert mixed_result.stats.total_candidates == 1
    assert mixed_result.stats.exact_evaluated == 1
    assert mixed_result.matches[0].series_id == 4
    with pytest.raises(ValueError):
        exact_search(empty, empty_index, _array([np.nan, 0.0]), SearchConfig(k=1, method="usi"))


def test_group_c_frontier_matches_an_independent_heap() -> None:
    store = _store([(1, [1.0, 1.0, 0.0, 0.0]), (2, [0.0, 0.0, 1.0, 1.0]), (3, [1.0, 0.0, 1.0, 0.0])])
    cfg = _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=2, leaf_capacity=1)
    query = _array([0.2, 0.4, 0.1, 0.0])
    index = build_index(store, cfg, "usi")
    search_module.RECORD_FRONTIER = True
    try:
        state = prepare_usi_search(store, index, query, SearchConfig(k=2, method="usi", max_visit=5, certified_pruning=False))
        search_module._run_usi(state)
        shadow: list[tuple[float, int]] = []
        popped: list[int] = []
        leaves = 0
        for kind, priority, node in state.events:
            assert np.isfinite(priority) and priority >= 0.0
            if kind == "push":
                heapq.heappush(shadow, (priority, node))
            elif kind == "pop":
                assert heapq.heappop(shadow) == (priority, node)
                popped.append(node)
            elif kind == "leaf":
                leaves += 1
        assert len(popped) == len(set(popped)) == state.visited_nodes
        assert leaves == state.visited_leaves <= 5
        assert all(0 <= node < index.tree.n_nodes for node in popped)
    finally:
        search_module.RECORD_FRONTIER = False


def test_group_d_max_visit_parity() -> None:
    store = _store([(-2, [2.0, 2.0, 0.0, 1.0]), (1, [1.0, 2.0, 0.0, 0.5, 0.2]), (3, [0.0, 1.0, 1.0, 0.0])])
    cfg = _cfg(4, 5, m=2, W=2, H=1, ws=1, sax_bits=2, leaf_capacity=2)
    query = _array([1.0, 2.0, 0.0, 0.5])
    _parity(store, cfg, query, 2)


def _special_workload(index: int, rng: np.random.Generator):
    if index == 0:
        return _store([(1, rng.normal(size=6))]), _cfg(4, 4, m=1, W=1, H=1, ws=1, sax_bits=1, leaf_capacity=1), _array(rng.normal(size=3)), 1
    if index == 1:
        return _store([(-5, [1.0, 2.0, 3.0, 4.0]), (-1, [0.0, 1.0, 0.0, 1.0])]), _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=2, leaf_capacity=2), _array([0.0, 1.0, 0.0, 2.0]), 3
    if index == 2:
        return _store([(INT64_MIN, [1.0, 0.0, 1.0, 0.0]), (INT64_MAX, [0.0, 1.0, 0.0, 1.0])]), _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=4, leaf_capacity=1), _array([1.0, 0.0, 0.0, 1.0]), 10
    if index == 3:
        return _store([(1, [5.0, 5.0, 5.0, 5.0])]), _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=1, leaf_capacity=4), _array([8.0, 8.0]), 1
    if index == 4:
        return _store([(1, [1.0, 1.0, 1.0, 1.0 + 1e-8])]), _cfg(4, 4, m=1, W=1, H=1, ws=1, sax_bits=8, leaf_capacity=1), _array([1.0, 1.0, 1.0, 1.0]), 1
    if index == 5:
        return _store([(2, [1.0, 2.0, 3.0, 4.0]), (7, [1.0, 2.0, 3.0, 4.0])]), _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=1, leaf_capacity=64), _array([1.0, 2.0, 3.0, 4.0]), 2
    if index == 7:
        return _store([(1, [0.0, 1.0, 2.0, 3.0, 4.0])]), _cfg(4, 5, m=2, W=1, H=2, ws=1, sax_bits=2, leaf_capacity=2), _array([0.0, 1.0]), 1
    if index == 8:
        return _store([(1, [0.0, 1.0, 2.0, 3.0])]), _cfg(4, 4, m=4, W=1, H=1, ws=1, sax_bits=1, leaf_capacity=1), _array(np.linspace(0.0, 1.0, 8)), 1
    if index == 9:
        return _store([(1, [1.0, 1.0, 0.0, 0.0]), (2, [1.0, 1.0, 0.0, 0.0])]), _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=1, leaf_capacity=1), _array([1.0, 0.0, 0.0, 1.0]), 2
    if index == 13:
        return _store([(1, rng.normal(size=7))]), _cfg(5, 6, m=2, W=2, H=2, ws=2, sax_bits=4, leaf_capacity=4), _array(rng.normal(size=5)), 3
    bits = (1, 2, 4, 8)[int(rng.integers(0, 4))]
    capacity = (1, 2, 4, 64)[int(rng.integers(0, 4))]
    lo = int(rng.integers(4, 8))
    hi = lo if int(rng.integers(0, 2)) == 0 else int(rng.integers(lo, lo + 3))
    m = 1 if int(rng.integers(0, 3)) == 0 else lo if int(rng.integers(0, 3)) == 0 else max(1, lo // 2)
    if m > lo:
        m = lo
    count = int(rng.integers(1, 4))
    rows = []
    next_id = int(rng.integers(-3, 4))
    for _ in range(count):
        length = int(rng.integers(lo, hi + 3))
        rows.append((next_id, rng.normal(size=length)))
        next_id += int(rng.integers(1, 4))
    query_length = int(rng.integers(2, hi + 2))
    k_roll = int(rng.integers(0, 4))
    k = (1, 3, 10, 10**6)[k_roll]
    width = (1, 2, 3)[int(rng.integers(0, 3))]
    return (
        _store(rows),
        _cfg(lo, hi, m=m, W=width, H=width, ws=width, sax_bits=bits, leaf_capacity=capacity),
        _array(rng.normal(size=query_length)),
        k,
    )


def test_group_e_fixed_random_workloads() -> None:
    rng = np.random.Generator(np.random.PCG64(20261125))
    completed = 0
    for index in range(100):
        store, cfg, query, k = _special_workload(index, rng)
        if index == 6:
            window = np.asarray(store[0].values[: cfg.lengths.lo], dtype=np.float64)
            query = window.copy()
        total = candidate_count(store, cfg.lengths)
        k = total + 1 if k > total and index % 5 == 0 else min(k, max(total, 1))
        if k < 1:
            k = 1
        try:
            reference = canonical_full_sort(store, query, cfg.lengths, k)
        except NumericalError:
            with pytest.raises(NumericalError):
                exact_search(store, build_index(store, cfg, "usi"), query, SearchConfig(k=k, method="usi"))
            completed += 1
            continue
        _parity(store, cfg, query, k)
        assert tuple(match.key for match in reference) == _keys(_search(store, build_index(store, cfg, "usi"), query, k, None))
        completed += 1
    DIAG["fixed_workloads"] = completed
    assert completed == 100


@seed(20261125)
@CI
@given(
    lo=st.integers(min_value=4, max_value=7),
    extra=st.integers(min_value=0, max_value=2),
    bits=st.sampled_from((1, 2, 4, 8)),
    capacity=st.sampled_from((1, 2, 4, 64)),
    width=st.integers(min_value=1, max_value=3),
    series=st.integers(min_value=1, max_value=3),
    data=st.lists(
        st.floats(min_value=-3, max_value=3, allow_nan=False, allow_infinity=False, width=64),
        min_size=24,
        max_size=24,
    ),
    k_slot=st.integers(min_value=0, max_value=3),
)
def test_group_e_hypothesis_workloads(lo, extra, bits, capacity, width, series, data, k_slot) -> None:
    hi = lo + extra
    m = 1 if lo % 2 == 0 else min(2, lo)
    if k_slot == 2:
        m = lo
    values = np.asarray(data, dtype=np.float64)
    rows = []
    cursor = 0
    series_id = -2
    for _ in range(series):
        length = lo + (cursor % (extra + 1))
        rows.append((series_id, values[cursor : cursor + length]))
        cursor += length
        series_id += 3
    store = _store(rows)
    cfg = _cfg(lo, hi, m=m, W=width, H=1, ws=width, sax_bits=bits, leaf_capacity=capacity)
    query = values[:lo]
    total = candidate_count(store, cfg.lengths)
    k = (1, 3, 10, total + 1)[k_slot]
    if k < 1:
        k = 1
    try:
        canonical_full_sort(store, query, cfg.lengths, k)
    except NumericalError:
        with pytest.raises(NumericalError):
            exact_search(store, build_index(store, cfg, "usi"), query, SearchConfig(k=k, method="usi"))
    else:
        before = DIAG["fixed_queries"]
        _parity(store, cfg, query, k)
        DIAG["hypothesis_queries"] += DIAG["fixed_queries"] - before
        DIAG["fixed_queries"] = before
    DIAG["hypothesis_examples"] += 1


def test_group_f_conditional_pruning(monkeypatch) -> None:
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    rng = np.random.Generator(np.random.PCG64(20261127))
    node_total = 0
    env_total = 0
    node_cases = 0
    env_cases = 0
    variable = 0
    for index in range(40):
        variable_length = index % 2 == 0
        if variable_length:
            variable += 1
        lo = int(rng.integers(4, 7))
        hi = lo + int(rng.integers(1, 3)) if variable_length else lo
        rows = []
        series_id = 1
        for _ in range(3):
            rows.append((series_id, rng.normal(size=int(rng.integers(lo, hi + 2)))))
            series_id += 1
        cfg = _cfg(lo, hi, m=max(1, lo // 2), W=1, H=1, ws=1, sax_bits=int((1, 2, 4)[index % 3]), leaf_capacity=int((1, 2, 4)[index % 3]))
        store = _store(rows)
        query = _array(rng.normal(size=lo))
        total = candidate_count(store, cfg.lengths)
        k = (1, 3, total + 1)[index % 3]
        visit = (0, 1, 5, None)[index % 4]
        result = _search(store, build_index(store, cfg, "usi"), query, k, visit, True)
        assert _keys(result) == tuple(match.key for match in canonical_full_sort(store, query, cfg.lengths, k))
        _assert_accounting(result, total, k, store, cfg)
        node_total += result.stats.pruned_node
        env_total += result.stats.pruned_env
        node_cases += int(result.stats.pruned_node > 0)
        env_cases += int(result.stats.pruned_env > 0)
        if k > total:
            assert result.stats.pruned_node == 0
            assert result.stats.pruned_env == 0
    DIAG["conditional_workloads"] = 40
    DIAG["conditional_variable"] = variable
    DIAG["conditional_pruned_node"] = node_total
    DIAG["conditional_pruned_env"] = env_total
    DIAG["conditional_with_node_prune"] = node_cases
    DIAG["conditional_with_env_prune"] = env_cases
    assert variable >= 20


def test_group_g_unique_terminals(monkeypatch) -> None:
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    store = _store([(1, [1.0, 1.0, 0.0, 0.0, 0.2]), (2, [0.0, 0.0, 1.0, 1.0, 0.4]), (3, [1.0, 0.0, 1.0, 0.0, 0.3])])
    cfg = _cfg(4, 5, m=2, W=1, H=2, ws=1, sax_bits=1, leaf_capacity=1)
    query = _array([1.0, 1.0, 0.0, 0.0])
    index = build_index(store, cfg, "usi")
    search_module.RECORD_TERMINALS = True
    search_module.TERMINALS.clear()
    try:
        result = _search(store, index, query, 1, None, True)
    finally:
        search_module.RECORD_TERMINALS = False
    legal = {(item.series_id, item.start, item.length) for item in iter_candidates(store, cfg.lengths)}
    seen = {}
    for kind, series_id, start, length in search_module.TERMINALS:
        identity = (series_id, start, length)
        assert identity in legal
        assert identity not in seen
        seen[identity] = kind
    assert set(seen) == legal
    counts = {"exact": 0, "env": 0, "node": 0}
    for kind in seen.values():
        counts[kind] += 1
    assert counts["exact"] == result.stats.exact_evaluated
    assert counts["env"] == result.stats.pruned_env
    assert counts["node"] == result.stats.pruned_node
    assert result.stats.seed_exact_evaluated + result.stats.refinement_exact_evaluated == counts["exact"]
    if result.matches:
        worst = result.matches[-1].key
        retained = {(item.series_id, item.start, item.length) for item in result.matches}
        for identity, kind in seen.items():
            if kind == "exact":
                continue
            assert identity not in retained
            distance = distance_ed(query, get_slice(store, CandidateID(*identity)))
            assert (distance, *identity) > worst
    search_module.TERMINALS.clear()


def test_group_h_certification_matrix(monkeypatch) -> None:
    store = _store([(1, [1.0, 1.0, 0.0, 0.0]), (2, [0.0, 0.0, 1.0, 1.0])])
    cfg = _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=1, leaf_capacity=1)
    query = _array([1.0, 1.0, 0.0, 0.0])
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: False)
    uncertified = build_index(store, cfg, "usi")
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    certified = build_index(store, cfg, "usi")
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: False)
    both_off = _search(store, uncertified, query, 1, None, True)
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    query_only = _search(store, uncertified, query, 1, None, True)
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: False)
    build_only = _search(store, certified, query, 1, None, True)
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    requested_off = _search(store, certified, query, 1, None, False)
    enabled = _search(store, certified, query, 1, None, True)
    for disabled in (both_off, query_only, build_only, requested_off):
        assert disabled.stats.pruned_node == 0
        assert disabled.stats.pruned_env == 0
        assert disabled.stats.exact_evaluated == 2
        assert disabled.matches[0].key == enabled.matches[0].key
    assert query_only.stats.uncertified_fallbacks == 1
    assert enabled.stats.pruned_node > 0
    assert requested_off.stats.uncertified_fallbacks == 0
    assert both_off.stats.bound_calls > 0
    monkeypatch.undo()
    assert bounds_module.environment_certified() is False


def test_group_i_failures_do_not_return_partial_exact(monkeypatch) -> None:
    store = _store([(1, [1.0, 2.0, 0.0, 1.0]), (2, [0.0, 1.0, 1.0, 0.0])])
    cfg = _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=1, leaf_capacity=1)
    query = _array([1.0, 0.0, 0.0, 1.0])
    index = build_index(store, cfg, "usi")
    with pytest.raises(ValueError):
        exact_search(store, index, _array([np.inf, 0.0, 0.0, 1.0]), SearchConfig(k=1, method="usi"))
    state = prepare_usi_search(store, index, query, SearchConfig(k=1, method="usi", max_visit=1))
    search_module._run_usi(state)
    finish_flat_search(state)
    with pytest.raises(RuntimeError):
        finish_flat_search(state)
    failed = prepare_usi_search(store, index, query, SearchConfig(k=1, method="usi"))
    failed.failed = True
    with pytest.raises(RuntimeError):
        finish_flat_search(failed)

    def explode(*_args, **_kwargs):
        raise RuntimeError("seed stopped")

    monkeypatch.setattr(search_module.baseline_module, "_scan_trusted", explode)
    with pytest.raises(RuntimeError, match="seed stopped"):
        exact_search(store, index, query, SearchConfig(k=1, method="usi", max_visit=None))
    monkeypatch.undo()
    again = exact_search(store, index, query, SearchConfig(k=1, method="usi", max_visit=None))
    assert again.is_exact is True
    calls = {"n": 0}
    original = usi_module._node_lb2_trusted

    def fail_second(tree, node, lower, upper):
        calls["n"] += 1
        if calls["n"] >= 2:
            return 0.0, False
        return original(tree, node, lower, upper)

    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    certified = build_index(store, cfg, "usi")
    monkeypatch.setattr(search_module, "_node_lb2_trusted", fail_second)
    revoked = _search(store, certified, query, 1, None, True)
    assert revoked.stats.uncertified_fallbacks >= 1
    assert _keys(revoked) == tuple(match.key for match in canonical_full_sort(store, query, cfg.lengths, 1))


def test_group_j_validation_runs_once(monkeypatch) -> None:
    store = _store([(1, [1.0, 0.5, 0.0, 0.2, 0.1]), (2, [0.0, 1.0, 1.0, 0.0, 0.4]), (4, [0.2, 0.2, 1.0, 0.0, 0.3])])
    cfg = _cfg(4, 5, m=2, W=1, H=1, ws=1, sax_bits=2, leaf_capacity=1)
    query = _array([1.0, 0.5, 0.0, 0.2])
    index = build_index(store, cfg, "usi")
    counts = {name: 0 for name in ("store", "fingerprint", "audit", "tree", "prepare", "axes", "breaks", "box")}
    original_store = _validate_store_records
    original_fp = fingerprint_validated_store
    original_audit = envelopes_module._audit_table
    original_tree = usi_module._verify_structure
    original_prepare = upaa_module.prepare_query
    original_axes = bounds_module._require_query_axes

    def wrap(bucket, function):
        def inner(*args, **kwargs):
            counts[bucket] += 1
            return function(*args, **kwargs)
        return inner

    monkeypatch.setattr(search_module, "_validate_store_records", wrap("store", original_store))
    monkeypatch.setattr(search_module, "fingerprint_validated_store", wrap("fingerprint", original_fp))
    monkeypatch.setattr(envelopes_module, "_audit_table", wrap("audit", original_audit))
    monkeypatch.setattr(usi_module, "_verify_structure", wrap("tree", original_tree))
    monkeypatch.setattr(upaa_module, "prepare_query", wrap("prepare", original_prepare))
    monkeypatch.setattr(bounds_module, "_require_query_axes", wrap("axes", original_axes))
    monkeypatch.setattr(sax_module, "make_breakpoints", lambda *_args, **_kwargs: counts.__setitem__("breaks", counts["breaks"] + 1))
    monkeypatch.setattr(usi_module, "node_box", lambda *_args, **_kwargs: counts.__setitem__("box", counts["box"] + 1))
    result = exact_search(store, index, query, SearchConfig(k=2, method="usi", max_visit=None, certified_pruning=True))
    assert counts == {"store": 1, "fingerprint": 1, "audit": 1, "tree": 1, "prepare": 1, "axes": 1, "breaks": 0, "box": 0}
    assert result.stats.visited_nodes > 1
    cache = original_prepare(query, cfg)
    for node in range(index.tree.n_nodes):
        public = node_lb2(index.tree, node, cache)
        internal, _confirmed = _node_lb2_trusted(index.tree, node, cache.box.lower, cache.box.upper)
        assert internal == public


def test_group_k_repeat_is_deterministic() -> None:
    store = _store([(1, [0.2, 1.0, 0.0, 0.5]), (5, [1.0, 0.0, 1.0, 0.0])])
    cfg = _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=2, leaf_capacity=1)
    query = _array([0.2, 0.4, 0.0, 0.1])
    index = build_index(store, cfg, "usi")
    config = SearchConfig(k=2, method="usi", max_visit=5, certified_pruning=True)
    search_module.RECORD_FRONTIER = True
    try:
        first_state = prepare_usi_search(store, index, query, config)
        search_module._run_usi(first_state)
        first = finish_flat_search(first_state)
        second_state = prepare_usi_search(store, index, query, config)
        search_module._run_usi(second_state)
        second = finish_flat_search(second_state)
        assert first_state.events == second_state.events
        assert _keys(first) == _keys(second)
        assert first.stats == second.stats
    finally:
        search_module.RECORD_FRONTIER = False
    other = exact_search(store, index, _array([1.0, 0.0, 0.0, 1.0]), SearchConfig(k=1, method="usi", max_visit=0))
    assert _keys(other) == tuple(match.key for match in canonical_full_sort(store, _array([1.0, 0.0, 0.0, 1.0]), cfg.lengths, 1))


def test_internal_bound_matches_public_node_lb2() -> None:
    store = _store([(1, [1.0, 2.0, 0.0, 0.5, 0.2, 0.1])])
    cfg = _cfg(4, 6, m=2, W=2, H=2, ws=1, sax_bits=3, leaf_capacity=1)
    index = build_index(store, cfg, "usi")
    cache = prepare_query(_array([1.0, 0.0, 0.2, 0.4]), cfg)
    for node in range(index.tree.n_nodes):
        assert _node_lb2_trusted(index.tree, node, cache.box.lower, cache.box.upper)[0] == node_lb2(index.tree, node, cache)


def test_build_certification_must_hold_at_both_ends(monkeypatch) -> None:
    store = _store([(1, [1.0, 1.0, 0.0, 0.0])])
    cfg = _cfg(4, 4, m=2, W=1, H=1, ws=1, sax_bits=1, leaf_capacity=1)
    calls = {"n": 0}

    def flip() -> bool:
        calls["n"] += 1
        return calls["n"] == 1

    monkeypatch.setattr(bounds_module, "environment_certified", flip)
    index = build_usi_index(store, cfg)
    assert calls["n"] >= 2
    assert index.built_certified is False
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    assert build_usi_index(store, cfg).built_certified is True
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: False)
    assert build_index(store, cfg, "block").built_certified is False


def test_development_diagnostic_not_a_benchmark() -> None:
    cfg = _cfg(32, 64, m=8, W=8, H=8, ws=4, sax_bits=8, leaf_capacity=16)
    values = np.random.Generator(np.random.PCG64(20261125)).normal(size=1000)
    query = np.random.Generator(np.random.PCG64(20261126)).normal(size=48)
    store = SeriesStore((SeriesRecord(1, values),))
    started = time.perf_counter()
    usi = build_index(store, cfg, "usi")
    usi_build_s = time.perf_counter() - started
    started = time.perf_counter()
    envelope = build_index(store, cfg, "envelope")
    envelope_build_s = time.perf_counter() - started
    reference = tuple(match.key for match in canonical_full_sort(store, query, cfg.lengths, 10))
    exhaustive = exhaustive_search(store, query, cfg.lengths, 10)
    flat = exact_search(store, envelope, query, SearchConfig(k=10, method="envelope", certified_pruning=True))
    rows = {}
    for visit in (0, 1, 5, None):
        first_started = time.perf_counter()
        result = exact_search(store, usi, query, SearchConfig(k=10, method="usi", max_visit=visit, certified_pruning=True))
        first_s = time.perf_counter() - first_started
        warm = []
        for _ in range(3):
            warm_started = time.perf_counter()
            again = exact_search(store, usi, query, SearchConfig(k=10, method="usi", max_visit=visit, certified_pruning=True))
            warm.append(time.perf_counter() - warm_started)
            assert _keys(again) == _keys(result)
        assert _keys(result) == reference == _keys(exhaustive) == _keys(flat)
        assert result.stats.pruned_node == 0
        assert result.stats.pruned_env == 0
        assert result.stats.exact_evaluated == usi.total_candidates
        rows[str(visit)] = {
            "first_s": first_s,
            "warm_s": warm,
            "seed_exact": result.stats.seed_exact_evaluated,
            "refinement_exact": result.stats.refinement_exact_evaluated,
            "visited_nodes": result.stats.visited_nodes,
            "visited_leaves": result.stats.visited_leaves,
            "visited_envelopes": result.stats.visited_envelopes,
            "bound_calls": result.stats.bound_calls,
            "pruned_node": result.stats.pruned_node,
            "pruned_env": result.stats.pruned_env,
            "exact": result.stats.exact_evaluated,
        }
    DIAG["diagnostic"] = {
        "candidates": usi.total_candidates,
        "blocks": usi.envelopes.n_blocks,
        "envelopes": usi.envelopes.n_envelopes,
        "nodes": usi.tree.n_nodes,
        "envelope_bytes": usi.envelopes.numeric_nbytes(),
        "tree_bytes": usi.tree.numeric_nbytes,
        "combined_bytes": usi.numeric_nbytes,
        "usi_build_s": usi_build_s,
        "envelope_build_s": envelope_build_s,
        "rows": rows,
        "environment_certified": bounds_module.environment_certified(),
        "rss": "Not Measured",
        "label": "DEVELOPMENT_DIAGNOSTIC — NOT FORMAL BENCHMARK",
    }
    assert bounds_module.environment_certified() is False
