"""SEARCH-001 flat exact search. Conditional pruning is not a production result."""

from __future__ import annotations

import math
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from numba import get_num_threads

import civet.baseline as baseline_module
import civet.blocks as blocks_module
import civet.bounds as bounds_module
import civet.distance as distance_module
import civet.envelopes as envelopes_module
import civet.search as search_module
import civet.upaa as upaa_module
from civet.baseline import exhaustive_search
from civet.bounds import GUARD_D2, box_lb2, can_prune, decoded_box_lb2
from civet.data import candidate_count
from civet.distance import distance_ed
from civet.envelopes import EnvelopeTable, envelope_box
from civet.index import FlatIndex, build_flat_index
from civet.search import (
    CALLS,
    TopK,
    check_env_once,
    exact_search,
    finish_flat_search,
    prepare_flat_search,
)
from civet.types import (
    INT64_MAX,
    INT64_MIN,
    BoundBox,
    IndexConfig,
    LengthRange,
    Match,
    MemoryBudgetExceeded,
    NumericalError,
    SearchConfig,
    SearchResult,
    SeriesRecord,
    SeriesStore,
)
from civet.upaa import prepare_query

_SUPPORT_NAME = "civet_support_sort"
if _SUPPORT_NAME not in sys.modules:
    _support_path = Path(__file__).with_name("support_sort.py")
    _support_code = compile(_support_path.read_text(encoding="utf-8"), str(_support_path), "exec")
    _support_module = type(sys)(_SUPPORT_NAME)
    sys.modules[_SUPPORT_NAME] = _support_module
    exec(_support_code, _support_module.__dict__)
canonical_full_sort = sys.modules[_SUPPORT_NAME].canonical_full_sort

DIAG = {
    "workloads": 0,
    "queries": 0,
    "mismatch": 0,
    "false_dismissal": 0,
    "missing_terminal": 0,
    "duplicate_terminal": 0,
    "conditional_workloads": 0,
    "production_pruned": 0,
    "forged_lb2": None,
    "near_tie_id": None,
    "rss": "Not Measured",
}


def _array(values: list[float]) -> np.ndarray:
    return np.asarray(values, dtype=np.float64)


def _store(rows: list[tuple[int, np.ndarray]]) -> SeriesStore:
    return SeriesStore(tuple(SeriesRecord(series_id, np.asarray(values, dtype=np.float64)) for series_id, values in rows))


def _keys(result: SearchResult) -> tuple[tuple[float, int, int, int], ...]:
    return tuple(item.key for item in result.matches)


def _match_keys(matches: tuple[Match, ...]) -> tuple[tuple[float, int, int, int], ...]:
    return tuple(item.key for item in matches)


def _cfg(lo: int = 4, hi: int = 4, m: int = 2, w: int = 1, h: int = 1, ws: int = 1, bits: int = 2) -> IndexConfig:
    return IndexConfig(LengthRange(lo, hi), m=m, W=w, H=h, ws=ws, sax_bits=bits)


def _build_all(store: SeriesStore, cfg: IndexConfig) -> dict[str, FlatIndex]:
    return {method: build_flat_index(store, cfg, method) for method in ("pair", "block", "envelope")}


def _legal(store: SeriesStore, lengths: LengthRange) -> list[tuple[int, int, int]]:
    found: list[tuple[int, int, int]] = []
    for record in store:
        series_length = len(record.values)
        for length in range(lengths.lo, lengths.hi + 1):
            for start in range(max(0, series_length - length + 1)):
                found.append((record.id, start, length))
    return found


def _assert_stats(result: SearchResult, method: str, *, production: bool) -> None:
    stats = result.stats
    disposed = (
        stats.exact_evaluated
        + stats.pruned_pair
        + stats.pruned_block
        + stats.pruned_env
        + stats.pruned_node
        + stats.pruned_start
    )
    assert disposed == stats.total_candidates
    assert stats.exact_evaluated == stats.seed_exact_evaluated + stats.refinement_exact_evaluated
    assert stats.seed_exact_evaluated == 0
    assert stats.visited_nodes == 0 and stats.visited_leaves == 0
    assert stats.pruned_node == 0 and stats.pruned_start == 0
    assert result.is_exact is True
    if method == "pair":
        assert stats.pruned_block == stats.pruned_env == stats.visited_envelopes == 0
    elif method == "block":
        assert stats.pruned_pair == stats.pruned_env == stats.visited_envelopes == 0
    else:
        assert stats.pruned_pair == stats.pruned_block == 0
    if stats.total_candidates == 0:
        assert stats.pruning_ratio is None
    if production:
        assert stats.pruned_candidates == 0
        assert stats.bound_calls == 0
        assert stats.exact_evaluated == stats.total_candidates
        DIAG["production_pruned"] += stats.pruned_candidates


def _assert_same(store: SeriesStore, cfg: IndexConfig, query: np.ndarray, k: int) -> dict[str, SearchResult]:
    reference = canonical_full_sort(store, query, cfg.lengths, k)
    baseline = exhaustive_search(store, query, cfg.lengths, k)
    assert _keys(baseline) == _match_keys(reference)
    found: dict[str, SearchResult] = {}
    for method, index in _build_all(store, cfg).items():
        result = exact_search(
            store,
            index,
            query,
            SearchConfig(k=k, method=method, certified_pruning=True, max_visit=5),
        )
        if _keys(result) != _match_keys(reference):
            DIAG["mismatch"] += 1
        assert _keys(result) == _match_keys(reference)
        _assert_stats(result, method, production=True)
        assert result.stats.uncertified_fallbacks == 1
        found[method] = result
        DIAG["queries"] += 1
    return found


def test_group_a_capacity_order_and_threshold_cache() -> None:
    with pytest.raises(ValueError):
        TopK(True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        TopK(1.5)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        TopK(0)
    with pytest.raises(ValueError):
        TopK(-3)
    empty = TopK(1)
    assert empty.threshold2() == math.inf
    assert empty.sorted() == ()
    assert empty.offer(Match(1.0, 1, 0, 2), 4.0) is True
    assert empty.offer(Match(1.0, 1, 0, 2), 4.0) is False
    assert len(empty.sorted()) == 1
    with pytest.raises(ValueError):
        empty.offer(Match(0.5, 1, 0, 2), 4.0)
    with pytest.raises(ValueError):
        empty.offer(Match(1.0, 1, 0, 2), math.nan)
    with pytest.raises(ValueError):
        empty.offer(Match(1.0, 2, 0, 2), -1.0)
    inf_heap = TopK(1)
    assert inf_heap.offer(Match(1.0, 3, 0, 2), math.inf) is True
    assert inf_heap.threshold2() == math.inf
    assert can_prune(1.0e9, inf_heap) is False
    partial = TopK(2)
    partial.certified = True
    partial.offer(Match(1.0, 1, 0, 2), 1.0)
    assert partial.threshold2() == math.inf
    assert can_prune(1.0e9, partial) is False
    heap = TopK(2)
    heap.certified = True
    assert heap.offer(Match(1.0, 1, 0, 2), 10.0) is True
    assert heap.offer(Match(0.0, 2, 0, 2), 0.5) is True
    assert heap.threshold2() == 10.0
    assert heap.offer(Match(0.2, 3, 0, 2), 0.4) is True
    assert [item.series_id for item in heap.sorted()] == [2, 3]
    assert heap.threshold2() == 0.5
    shared = TopK(2)
    shared.offer(Match(1.0, 1, 0, 2), 3.0)
    shared.offer(Match(0.5, 2, 0, 2), 3.0)
    assert shared.threshold2() == 3.0
    assert shared.offer(Match(0.4, 3, 0, 2), 1.0) is True
    assert shared.threshold2() == 3.0
    signed = TopK(1)
    assert signed.offer(Match(1.0, INT64_MAX, 0, 2), 1.0) is True
    assert signed.offer(Match(0.0, INT64_MIN, 0, 2), 1.0) is True
    assert signed.sorted()[0].series_id == INT64_MIN
    assert signed.offer(Match(0.0, INT64_MIN, 0, 2), 1.0) is False
    assert signed.offer(Match(0.5, INT64_MAX, 0, 2), 1.0) is False
    with pytest.raises(ValueError):
        signed.offer(Match(0.0, INT64_MIN, 0, 2), 0.25)
    evicted = TopK(1)
    assert evicted.offer(Match(1.0, INT64_MIN, 0, 2), 2.0) is True
    assert evicted.offer(Match(0.0, INT64_MAX, 0, 2), 0.5) is True
    assert evicted.offer(Match(0.0, INT64_MIN, 0, 2), 0.25) is True
    assert evicted.sorted()[0].series_id == INT64_MIN
    edge = TopK(1)
    edge.certified = True
    edge.offer(Match(1.0, 1, 0, 2), 1.0)
    boundary = math.nextafter(edge.threshold2() + GUARD_D2, math.inf)
    assert can_prune(boundary, edge) is False
    assert can_prune(math.nextafter(boundary, math.inf), edge) is True
    assert can_prune(float("nan"), edge) is False
    rng = np.random.Generator(np.random.PCG64(20261125))
    for _trial in range(100):
        limit = int(rng.integers(1, 6))
        live = TopK(limit)
        seen: dict[tuple[int, int, int], tuple[float, float]] = {}
        for step in range(int(rng.integers(5, 25))):
            distance = float(rng.random())
            series_id = step - 12
            start = step % 3
            length = 2 + (step % 3)
            upper = float(rng.random() * 5.0)
            ident = (series_id, start, length)
            match = Match(distance, series_id, start, length)
            seen[ident] = (distance, upper)
            live.offer(match, upper)
            ranked = sorted(seen.items(), key=lambda item: (item[1][0], item[0][0], item[0][1], item[0][2]))[:limit]
            assert [item.key for item in live.sorted()] == [
                (item[1][0], item[0][0], item[0][1], item[0][2]) for item in ranked
            ]
            if len(seen) < limit:
                assert live.threshold2() == math.inf
            else:
                assert live.threshold2() == max(item[1][1] for item in ranked)


def test_group_b_rejects_bad_input_and_accepts_empty_results() -> None:
    cfg = _cfg(m=1, bits=1)
    empty = SeriesStore(())
    empty_index = build_flat_index(empty, cfg, "pair")
    with pytest.raises(ValueError):
        exact_search(empty, empty_index, _array([math.nan, 1.0]), SearchConfig(k=1, method="pair"))
    none = exact_search(empty, empty_index, _array([1.0, 2.0]), SearchConfig(k=1, method="pair", certified_pruning=False))
    assert none.matches == () and none.is_exact is True and none.stats.pruning_ratio is None
    short = _store([(1, np.ones(3))])
    short_index = build_flat_index(short, cfg, "block")
    with pytest.raises(ValueError):
        exact_search(short, short_index, _array([1.0, math.inf]), SearchConfig(k=1, method="block"))
    short_result = exact_search(short, short_index, _array([1.0, 2.0]), SearchConfig(k=3, method="block", certified_pruning=False))
    assert short_result.stats.total_candidates == 0 and short_result.matches == ()
    single = _store([(4, np.arange(4, dtype=np.float64))])
    _assert_same(single, cfg, _array([1.0, 2.0]), 10)
    wide = _store([(1, np.ones(512))])
    wide_cfg = _cfg(512, 512, m=1, bits=1)
    _assert_same(wide, wide_cfg, np.linspace(0.0, 1.0, 4096), 1)
    query = _array([1.0, 2.0])
    pair = build_flat_index(single, cfg, "pair")
    noncontiguous = np.arange(8, dtype=np.float64).reshape(4, 2)[:, 0]
    assert not noncontiguous.flags.c_contiguous
    with pytest.raises(ValueError):
        exact_search(single, pair, noncontiguous, SearchConfig(k=1, method="pair"))
    with pytest.raises(ValueError):
        exact_search(single, pair, np.array([1, 2], dtype=np.int64), SearchConfig(k=1, method="pair"))
    with pytest.raises(ValueError):
        exact_search(single, pair, query, SearchConfig(k=1, method="block"))
    with pytest.raises(ValueError):
        exact_search(single, pair, query, SearchConfig(k=1, method="usi"))
    with pytest.raises(ValueError):
        exact_search(single, pair, query, SearchConfig(k=1, method="pair", enhanced_filter=True))
    with pytest.raises(ValueError):
        build_flat_index(single, cfg, "usi")
    assert get_num_threads() == 1


def test_group_c_known_fixtures_match_canonical_order() -> None:
    store = _store(
        [
            (10, [4, 4, 7, 7]),
            (20, [7, 7, 4, 4]),
            (30, [0, 0, 1, 1]),
        ]
    )
    cfg = _cfg()
    query = _array([1.0, 2.0])
    for k in (1, 2, 3, 10):
        found = _assert_same(store, cfg, query, k)
        full = canonical_full_sort(store, query, cfg.lengths, 3)
        by_id = {item.series_id: item.distance for item in full}
        assert by_id[10] == 0.0 and by_id[30] == 0.0 and by_id[20] == 2.0
        assert [item.series_id for item in full[: min(k, 3)]] == [10, 30, 20][: min(k, 3)]
        assert found["pair"].stats.total_candidates == 3
    near_store = _store([(10, [0, 0, 1]), (25, [0, 1, 2])])
    near_cfg = _cfg(3, 3, m=1, bits=1)
    near_query = _array([0.0, 0.0])
    near = _assert_same(near_store, near_cfg, near_query, 1)
    assert near["envelope"].matches[0].series_id == 25
    assert near["envelope"].matches[0].distance == 0.9999999999999999
    DIAG["near_tie_id"] = 25
    constants = _store(
        [
            (INT64_MIN, [5, 5, 5, 5, 5]),
            (-3, [5, 5, 5, 5]),
            (4, [5, 5, 5]),
            (INT64_MAX, [5, 5, 5, 5]),
        ]
    )
    const_cfg = _cfg(3, 4, m=1, bits=1)
    total = candidate_count(constants, const_cfg.lengths)
    assert total >= 3
    _assert_same(constants, const_cfg, _array([8.0, 8.0]), max(1, total // 2))
    positive = _store([(1, [1, 1, 0, 0]), (2, [0, 0, 1, 1])])
    positive_cfg = _cfg(bits=1)
    _assert_same(positive, positive_cfg, _array([1.0, 1.0, 0.0, 0.0]), 1)
    _assert_same(positive, positive_cfg, _array([1.0, 1.0, 0.0, 0.0]), 10)


def test_group_d_random_workloads_match_exhaustive_search() -> None:
    rng = np.random.Generator(np.random.PCG64(20261125))
    workloads = 0
    for index in range(100):
        series_count = int(rng.integers(1, 4))
        hi_length = int(rng.integers(8, 13))
        rows = []
        for series in range(series_count):
            kind = int(rng.integers(0, 3))
            if kind == 0:
                values = np.zeros(hi_length)
            elif kind == 1:
                values = np.full(hi_length, float(rng.normal()))
            else:
                values = rng.normal(size=hi_length)
            ident = -5 if series == 0 and index % 5 == 0 else series + 1
            rows.append((ident, values))
        if index % 7 == 0:
            rows.append((9, rows[0][1].copy()))
        store = _store(rows)
        lo = int(rng.integers(2, 5))
        hi = int(rng.integers(lo, min(lo + 3, hi_length) + 1))
        segments = int(rng.choice([1, lo]))
        cfg = IndexConfig(
            LengthRange(lo, hi),
            m=segments,
            W=int(rng.choice([1, 2, 3])),
            H=int(rng.choice([1, 2])),
            ws=int(rng.choice([1, 2, 3])),
            sax_bits=int(rng.choice([1, 2, 8])),
        )
        if index % 4 == 0:
            query = np.asarray(rows[0][1][:lo], dtype=np.float64)
        else:
            query = rng.normal(size=int(rng.integers(2, 6)))
        k = (1, 3, 10, 100_000)[index % 4]
        _assert_same(store, cfg, np.asarray(query, dtype=np.float64), k)
        workloads += 1
    DIAG["workloads"] = workloads
    assert DIAG["mismatch"] == 0


def test_group_e_conditional_pruning_keeps_canonical_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    positive = _store([(1, [1, 1, 0, 0]), (2, [0, 0, 1, 1])])
    positive_cfg = _cfg(bits=1)
    positive_query = _array([1.0, 1.0, 0.0, 0.0])
    for method, index in _build_all(positive, positive_cfg).items():
        result = exact_search(
            positive,
            index,
            positive_query,
            SearchConfig(k=1, method=method, certified_pruning=True),
        )
        assert result.matches[0].series_id == 1 and result.matches[0].distance == 0.0
        assert result.stats.pruned_candidates == 1
        assert result.stats.exact_evaluated == 1
        assert result.stats.bound_calls >= 1
        assert result.stats.uncertified_fallbacks == 0
        DIAG[f"positive_{method}_pruned"] = result.stats.pruned_candidates
        DIAG[f"positive_{method}_exact"] = result.stats.exact_evaluated
        DIAG[f"positive_{method}_bounds"] = result.stats.bound_calls
    oversized = exact_search(
        positive,
        build_flat_index(positive, positive_cfg, "pair"),
        positive_query,
        SearchConfig(k=10, method="pair", certified_pruning=True),
    )
    assert oversized.stats.pruned_candidates == 0 and oversized.stats.exact_evaluated == 2
    rng = np.random.Generator(np.random.PCG64(20261126))
    pruned = {"pair": 0, "block": 0, "envelope": 0}
    exact = {"pair": 0, "block": 0, "envelope": 0}
    bounds = {"pair": 0, "block": 0, "envelope": 0}
    for index in range(30):
        length = int(rng.integers(6, 10))
        store = _store(
            [
                (1, rng.normal(size=length)),
                (2, rng.normal(size=length)),
            ]
        )
        lo = 4
        cfg = IndexConfig(LengthRange(lo, lo), m=int(rng.choice([1, 2, 4])), W=int(rng.choice([1, 2])), H=1, ws=int(rng.choice([1, 2])), sax_bits=int(rng.choice([1, 2])))
        query = rng.normal(size=lo)
        reference = canonical_full_sort(store, query, cfg.lengths, 1)
        legal = _legal(store, cfg.lengths)
        for method, built in _build_all(store, cfg).items():
            search_module.RECORD_TERMINALS = True
            search_module.TERMINALS = []
            try:
                result = exact_search(store, built, query, SearchConfig(k=1, method=method, certified_pruning=True))
                terminals = list(search_module.TERMINALS)
            finally:
                search_module.RECORD_TERMINALS = False
            if _keys(result) != _match_keys(reference):
                DIAG["mismatch"] += 1
            assert _keys(result) == _match_keys(reference)
            found = [(item[1], item[2], item[3]) for item in terminals]
            if sorted(found) != sorted(legal) or len(found) != len(set(found)):
                DIAG["missing_terminal"] += abs(len(legal) - len(set(found)))
                DIAG["duplicate_terminal"] += len(found) - len(set(found))
            assert sorted(found) == sorted(legal)
            worst = result.matches[-1].key
            for kind, series_id, start, length in terminals:
                if kind == "exact":
                    continue
                record = next(record for record in store if record.id == series_id)
                distance = distance_ed(query, record.values[start : start + length])
                if not (distance, series_id, start, length) > worst:
                    DIAG["false_dismissal"] += 1
                assert (distance, series_id, start, length) > worst
            pruned[method] += result.stats.pruned_candidates
            exact[method] += result.stats.exact_evaluated
            bounds[method] += result.stats.bound_calls
            DIAG["queries"] += 1
    DIAG["conditional_workloads"] = 30
    DIAG["conditional_pruned"] = pruned
    DIAG["conditional_exact"] = exact
    DIAG["conditional_bounds"] = bounds
    assert DIAG["false_dismissal"] == 0
    assert DIAG["mismatch"] == 0


def test_group_f_production_path_does_not_prune(monkeypatch: pytest.MonkeyPatch) -> None:
    assert bounds_module.environment_certified() is False
    store = _store([(1, [1, 1, 0, 0]), (2, [0, 0, 1, 1]), (3, np.linspace(0, 1, 8))])
    cfg = _cfg(4, 6, m=2, w=2, h=1, ws=2, bits=2)
    query = _array([1.0, 1.0, 0.0, 0.0])
    reference = canonical_full_sort(store, query, cfg.lengths, 3)
    for method, index in _build_all(store, cfg).items():
        for requested in (True, False):
            result = exact_search(
                store,
                index,
                query,
                SearchConfig(k=3, method=method, certified_pruning=requested),
            )
            assert _keys(result) == _match_keys(reference)
            _assert_stats(result, method, production=True)
            if requested:
                assert result.stats.uncertified_fallbacks == 1
            else:
                assert result.stats.uncertified_fallbacks == 0
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    monkeypatch.setattr(search_module, "_vectors_in_domain", lambda _vectors: False)
    blocked = exact_search(
        store,
        build_flat_index(store, cfg, "block"),
        query,
        SearchConfig(k=1, method="block", certified_pruning=True),
    )
    assert blocked.stats.pruned_candidates == 0
    assert blocked.stats.uncertified_fallbacks == 1
    assert _keys(blocked) == _match_keys(canonical_full_sort(store, query, cfg.lengths, 1))
    monkeypatch.setattr(search_module, "_vectors_in_domain", lambda _vectors: True)

    def infinite_upper(left: np.ndarray, right: np.ndarray) -> float:
        del left, right
        return math.inf

    monkeypatch.setattr(distance_module, "_upper_d2_kernel", infinite_upper)
    infinite = exact_search(
        store,
        build_flat_index(store, cfg, "envelope"),
        query,
        SearchConfig(k=1, method="envelope", certified_pruning=True),
    )
    assert infinite.stats.pruned_candidates == 0
    assert infinite.matches[0].key == canonical_full_sort(store, query, cfg.lengths, 1)[0].key


def test_group_g_rejects_forged_and_mismatched_indexes() -> None:
    values = _array([1.0, 1.0, 0.0, 0.0])
    query = _array([1.0, 1.0, 0.0, 0.0])
    store = _store([(1, values), (2, [0, 0, 1, 1])])
    cfg = _cfg(bits=8)
    indexes = _build_all(store, cfg)
    same = _store([(1, [1, 1, 0, 0]), (2, [0, 0, 1, 1])])
    assert exact_search(same, indexes["pair"], query, SearchConfig(k=1, method="pair")).matches[0].distance == 0.0
    changed = _store([(1, [1, 1, 0, 1]), (2, [0, 0, 1, 1])])
    with pytest.raises(ValueError, match="fingerprint"):
        exact_search(changed, indexes["pair"], query, SearchConfig(k=1, method="pair"))
    with pytest.raises(ValueError, match="fingerprint"):
        exact_search(_store([(1, values), (9, [0, 0, 1, 1])]), indexes["block"], query, SearchConfig(k=1, method="block"))
    with pytest.raises(ValueError, match="fingerprint"):
        exact_search(_store([(1, [1, 1, 0, 0, 0]), (2, [0, 0, 1, 1])]), indexes["envelope"], query, SearchConfig(k=1, method="envelope"))
    with pytest.raises(ValueError, match="fingerprint"):
        exact_search(_store([(1, values)]), indexes["pair"], query, SearchConfig(k=1, method="pair"))
    other = _cfg(m=1, bits=1)
    mismatched = build_flat_index(store, cfg, "block")
    mismatched.cfg = build_flat_index(_store([(1, np.ones(4))]), other, "block").cfg
    with pytest.raises(ValueError):
        exact_search(store, mismatched, query, SearchConfig(k=1, method="block"))
    real = indexes["envelope"].envelopes
    assert real is not None
    forged = EnvelopeTable(
        np.array(real.refs),
        np.array(real.block_counts),
        np.array(real.env_offsets),
        np.array(real.env_counts),
        np.array(real.min_lengths),
        np.array([[0, 255], [0, 255]], dtype=np.uint8),
        np.array([[0, 255], [0, 255]], dtype=np.uint8),
        np.array(real.sequential_env_ids),
        np.array(real.breakpoints),
        real.cfg,
        real.content_fingerprint,
        real.breakpoint_sha256,
        real.domain_ok,
        real.max_abs_z,
        False,
    )
    assert forged.content_fingerprint == real.content_fingerprint
    box = envelope_box(forged, 0)
    cache = prepare_query(query, cfg)
    forged_lb = decoded_box_lb2(cache, box, 4, cfg.m)
    DIAG["forged_lb2"] = forged_lb
    assert forged_lb > 0.0
    assert distance_ed(query, values) == 0.0
    with pytest.raises(ValueError, match="FlatIndex"):
        exact_search(store, forged, query, SearchConfig(k=1, method="envelope", certified_pruning=True))
    kept = exact_search(store, indexes["envelope"], query, SearchConfig(k=1, method="envelope", certified_pruning=True))
    assert kept.matches[0].series_id == 1 and kept.matches[0].distance == 0.0
    assert kept.stats.pruned_candidates == 0
    broken = build_flat_index(store, cfg, "block")
    assert broken.blocks is not None
    broken.blocks.refs.shape = (int(broken.blocks.refs.size),)
    with pytest.raises(ValueError):
        exact_search(store, broken, query, SearchConfig(k=1, method="block"))
    tampered = build_flat_index(store, cfg, "envelope")
    tampered.integrity = "0" * 64
    with pytest.raises(ValueError, match="integrity"):
        exact_search(store, tampered, query, SearchConfig(k=1, method="envelope"))


def test_group_h_extreme_values_follow_canonical_or_raise() -> None:
    cases = [
        (_store([(1, [0.0, -0.0])]), _cfg(2, 2, m=1, bits=1), _array([0.0, -0.0])),
        (_store([(1, [1.0, 1.0 + np.nextafter(0.0, 1.0)])]), _cfg(2, 2, m=1, bits=1), _array([1.0, 1.0])),
        (_store([(1, [1.0e300, -1.0e300])]), _cfg(2, 2, m=2, bits=1), _array([1.0, -1.0])),
        (_store([(1, [1.0e-300, -1.0e-300])]), _cfg(2, 2, m=1, bits=1), _array([1.0e-300, 0.0])),
        (_store([(1, np.full(8, np.finfo(np.float64).tiny))]), _cfg(8, 8, m=8, bits=1), _array([1.0, 2.0])),
        (_store([(1, np.full(8, np.nextafter(0.0, 1.0)))]), _cfg(8, 8, m=1, bits=1), _array([0.0, 1.0])),
        (_store([(1, np.ones(512))]), _cfg(511, 512, m=1, bits=1), _array([1.0, 1.0])),
    ]
    for store, cfg, query in cases:
        try:
            reference = canonical_full_sort(store, query, cfg.lengths, 2)
        except NumericalError:
            for method, index in _build_all(store, cfg).items():
                with pytest.raises(NumericalError):
                    exact_search(store, index, query, SearchConfig(k=1, method=method))
            continue
        for method, index in _build_all(store, cfg).items():
            result = exact_search(store, index, query, SearchConfig(k=2, method=method, certified_pruning=False))
            assert _keys(result) == _match_keys(reference)


def test_group_i_and_k_accounting_and_max_visit() -> None:
    store = _store([(1, np.arange(10, dtype=np.float64)), (4, np.ones(9))])
    cfg = _cfg(4, 6, m=2, w=3, h=2, ws=2, bits=2)
    query = _array([0.0, 1.0, 0.0])
    legal = _legal(store, cfg.lengths)
    for max_visit in (0, 1, 5, None):
        first = None
        for method, index in _build_all(store, cfg).items():
            search_module.RECORD_TERMINALS = True
            search_module.TERMINALS = []
            try:
                result = exact_search(
                    store,
                    index,
                    query,
                    SearchConfig(k=4, method=method, certified_pruning=True, max_visit=max_visit),
                )
                terminals = list(search_module.TERMINALS)
            finally:
                search_module.RECORD_TERMINALS = False
            assert sorted((item[1], item[2], item[3]) for item in terminals) == sorted(legal)
            assert len(terminals) == len(set((item[1], item[2], item[3]) for item in terminals))
            _assert_stats(result, method, production=True)
            if first is None:
                first = _keys(result)
            assert _keys(result) == first


def test_group_j_check_env_once_is_idempotent_in_any_order() -> None:
    store = _store([(1, np.arange(8, dtype=np.float64)), (2, np.ones(8))])
    cfg = _cfg(4, 4, m=2, w=2, h=1, ws=1, bits=2)
    query = _array([1.0, 2.0, 3.0, 4.0])
    index = build_flat_index(store, cfg, "envelope")
    assert index.envelopes is not None and index.envelopes.n_envelopes >= 2
    reference = canonical_full_sort(store, query, cfg.lengths, 3)
    every = list(range(index.envelopes.n_envelopes))
    orders = [
        [int(item) for item in index.envelopes.sequential_env_ids],
        list(reversed(every)),
        every[1:] + every[:1],
    ]
    for order in orders:
        state = prepare_flat_search(store, index, query, SearchConfig(k=3, method="envelope", certified_pruning=False))
        for eid in order:
            before = state.visited_envelopes
            check_env_once(state, int(eid))
            check_env_once(state, int(eid))
            assert state.visited_envelopes == before + 1
        result = finish_flat_search(state)
        assert _keys(result) == _match_keys(reference)
    partial = prepare_flat_search(store, index, query, SearchConfig(k=1, method="envelope", certified_pruning=False))
    check_env_once(partial, int(index.envelopes.sequential_env_ids[0]))
    with pytest.raises(RuntimeError):
        finish_flat_search(partial)


def test_group_l_validation_happens_once(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store([(1, np.arange(12, dtype=np.float64))])
    cfg = _cfg(4, 6, m=2, w=2, h=2, ws=2, bits=2)
    query = _array([1.0, 2.0, 0.0])
    index = build_flat_index(store, cfg, "envelope")
    audits = {"count": 0}
    original_audit = envelopes_module._audit_table

    def counting_audit(table: EnvelopeTable) -> None:
        audits["count"] += 1
        original_audit(table)

    monkeypatch.setattr(envelopes_module, "_audit_table", counting_audit)
    scaled = {"count": 0}
    original_scaled = distance_module.prepare_scaled

    def counting_scaled(*args: object, **kwargs: object) -> object:
        scaled["count"] += 1
        return original_scaled(*args, **kwargs)

    monkeypatch.setattr(distance_module, "prepare_scaled", counting_scaled)
    query_checks = {"count": 0}
    original_axes = bounds_module._require_query_axes

    def counting_axes(*args: object, **kwargs: object) -> None:
        query_checks["count"] += 1
        original_axes(*args, **kwargs)

    monkeypatch.setattr(bounds_module, "_require_query_axes", counting_axes)
    before = dict(CALLS)
    result = exact_search(store, index, query, SearchConfig(k=2, method="envelope", certified_pruning=True))
    assert audits["count"] == 1
    assert scaled["count"] == 1
    assert query_checks["count"] == 0
    for name in ("store_validation", "fingerprint", "index_audit", "query_preparation", "query_validation"):
        assert CALLS[name] - before[name] == 1
    assert result.stats.bound_calls == 0
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    certified_index = build_flat_index(store, cfg, "envelope")
    upaa_scaled = {"count": 0}
    original_upaa_scaled = upaa_module.prepare_scaled

    def counting_upaa(*args: object, **kwargs: object) -> object:
        upaa_scaled["count"] += 1
        return original_upaa_scaled(*args, **kwargs)

    monkeypatch.setattr(upaa_module, "prepare_scaled", counting_upaa)
    certified = exact_search(
        store,
        certified_index,
        query,
        SearchConfig(k=2, method="envelope", certified_pruning=True),
    )
    assert upaa_scaled["count"] == 1
    assert query_checks["count"] == 1
    assert certified.stats.bound_calls >= 1
    cache = prepare_query(query, cfg)
    block = build_flat_index(store, cfg, "block")
    assert block.blocks is not None
    public = box_lb2(cache, BoundBox(block.blocks.lower[0], block.blocks.upper[0]), int(block.blocks.refs[0, 2]), cfg.m)
    internal = bounds_module._down_ratio_product(
        int(block.blocks.refs[0, 2]) // cfg.m,
        cfg.m * (int(block.blocks.refs[0, 2]) // cfg.m + 1),
        float(
            bounds_module._down_sum_gap_squares(
                cache.box.lower,
                cache.box.upper,
                block.blocks.lower[0],
                block.blocks.upper[0],
            )
        ),
    )
    assert public == internal
    assert index.envelopes is not None
    decoded = envelope_box(index.envelopes, 0)
    decoded_lb = decoded_box_lb2(cache, decoded, int(index.envelopes.min_lengths[0]), cfg.m)
    decoded_gap = float(
        bounds_module._down_sum_gap_squares(cache.box.lower, cache.box.upper, decoded.lower, decoded.upper)
    )
    minimum = int(index.envelopes.min_lengths[0])
    decoded_internal = bounds_module._down_ratio_product(
        minimum // cfg.m,
        cfg.m * (minimum // cfg.m + 1),
        decoded_gap,
    )
    assert decoded_lb == decoded_internal
    direct = distance_ed(query, store_records(store, 1).values[:4])
    z_query = cache.z_by_length[0]
    window = np.empty(4, dtype=np.float64)
    assert distance_module._normalize_into(store_records(store, 1).values[:4], window) == 0
    total = float(distance_module._sum_of_squares(z_query, window))
    assert float(distance_module._finalize_distance(total, 4)) == direct


def store_records(store: SeriesStore, series_id: int) -> SeriesRecord:
    for record in store:
        if record.id == series_id:
            return record
    raise AssertionError("missing series")


def test_group_m_failures_do_not_return_partial_results(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store([(1, np.arange(6, dtype=np.float64))])
    cfg = _cfg(4, 4, m=1, bits=1)
    query = _array([1.0, 2.0])

    def fail(*_args: object, **_kwargs: object) -> None:
        raise NumericalError("candidate normalization or canonical distance was not finite")

    monkeypatch.setattr(baseline_module, "_scan_trusted", fail)
    with pytest.raises(NumericalError):
        exact_search(store, build_flat_index(store, cfg, "pair"), query, SearchConfig(k=1, method="pair"))
    monkeypatch.undo()
    with pytest.raises(ValueError):
        exact_search(store, build_flat_index(store, cfg, "pair").blocks, query, SearchConfig(k=1, method="pair"))  # type: ignore[arg-type]

    def huge(*_args: object, **_kwargs: object) -> int:
        return 2_000_001

    monkeypatch.setattr(blocks_module, "candidate_count", huge)
    with pytest.raises(MemoryBudgetExceeded):
        build_flat_index(store, cfg, "block")


def test_pair_builds_no_table_and_envelope_drops_blocks(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store([(1, np.arange(6, dtype=np.float64))])
    cfg = _cfg(4, 4, m=1, bits=1)

    def fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("pair mode built a block table")

    monkeypatch.setattr(blocks_module, "build_blocks", fail)
    pair = build_flat_index(store, cfg, "pair")
    assert pair.blocks is None and pair.envelopes is None and pair.numeric_nbytes == 0
    monkeypatch.undo()
    block = build_flat_index(store, cfg, "block")
    envelope = build_flat_index(store, cfg, "envelope")
    assert block.blocks is not None and block.envelopes is None
    assert envelope.blocks is None and envelope.envelopes is not None
    assert envelope.content_fingerprint == block.content_fingerprint


def test_development_diagnostic_is_not_a_benchmark() -> None:
    rng = np.random.Generator(np.random.PCG64(20261125))
    store = _store([(1, rng.normal(size=1000))])
    cfg = IndexConfig(LengthRange(32, 64), m=8, W=8, H=8, ws=4, sax_bits=8)
    query = np.random.Generator(np.random.PCG64(20261126)).normal(size=48)
    started = time.perf_counter()
    baseline = exhaustive_search(store, query, cfg.lengths, 10)
    DIAG["baseline_first_s"] = time.perf_counter() - started
    reference = _keys(baseline)
    builds = {}
    indexes = {}
    for method in ("pair", "block", "envelope"):
        started = time.perf_counter()
        indexes[method] = build_flat_index(store, cfg, method)
        builds[method] = time.perf_counter() - started
    DIAG["build_s"] = builds
    DIAG["candidates"] = indexes["block"].total_candidates
    assert indexes["block"].blocks is not None and indexes["envelope"].envelopes is not None
    DIAG["blocks"] = int(indexes["block"].blocks.refs.shape[0])
    DIAG["envelopes"] = indexes["envelope"].envelopes.n_envelopes
    DIAG["block_bytes"] = indexes["block"].numeric_nbytes
    DIAG["envelope_bytes"] = indexes["envelope"].numeric_nbytes
    DIAG["certified"] = bounds_module.environment_certified()
    first = {}
    warm = {}
    evaluated = {}
    pruned = {}
    bound_calls = {}
    fallbacks = {}
    for method, index in indexes.items():
        started = time.perf_counter()
        result = exact_search(store, index, query, SearchConfig(k=10, method=method, certified_pruning=True))
        first[method] = time.perf_counter() - started
        assert _keys(result) == reference
        assert result.stats.pruned_candidates == 0
        assert result.stats.exact_evaluated == result.stats.total_candidates
        samples = []
        for _repeat in range(3):
            started = time.perf_counter()
            warm_result = exact_search(store, index, query, SearchConfig(k=10, method=method, certified_pruning=True))
            samples.append(time.perf_counter() - started)
            assert _keys(warm_result) == reference
        warm[method] = samples
        evaluated[method] = result.stats.exact_evaluated
        pruned[method] = result.stats.pruned_candidates
        bound_calls[method] = result.stats.bound_calls
        fallbacks[method] = result.stats.uncertified_fallbacks
    DIAG["first_query_s"] = first
    DIAG["warm_query_s"] = warm
    DIAG["exact_evaluated"] = evaluated
    DIAG["pruned"] = pruned
    DIAG["bound_calls"] = bound_calls
    DIAG["fallbacks"] = fallbacks
    DIAG["label"] = "DEVELOPMENT_DIAGNOSTIC — NOT FORMAL BENCHMARK"


def test_dtype_rewrite_is_rejected_before_the_bound_kernel() -> None:
    """The reproduced int64 view must not be accepted or rehashed into a prune."""
    store = _store([(1, [1.0, 1.0, 1.0, 1.0]), (2, [1.0, 1.0, 0.0, 0.0])])
    query = _array([1.0, 1.0, 0.0, 0.0])
    cfg = _cfg(4, 4, m=2, w=1, h=1, ws=1, bits=1)
    block = build_flat_index(store, cfg, "block")
    envelope = build_flat_index(store, cfg, "envelope")
    assert block.blocks is not None and envelope.envelopes is not None
    block.blocks.lower.dtype = np.int64
    block.blocks.upper.dtype = np.int64
    for requested in (False, True):
        with pytest.raises(ValueError):
            exact_search(store, block, query, SearchConfig(k=1, method="block", certified_pruning=requested))
    repaired = build_flat_index(store, cfg, "block")
    assert repaired.blocks is not None
    repaired.blocks.lower.dtype = np.int64
    repaired.blocks.upper.dtype = np.int64
    from civet.index import _integrity

    repaired.integrity = _integrity(
        repaired.method,
        repaired.cfg,
        repaired.content_fingerprint,
        repaired.total_candidates,
        repaired.domain_ok,
        repaired.built_certified,
        repaired.blocks,
        repaired.envelopes,
    )
    with pytest.raises(ValueError):
        exact_search(store, repaired, query, SearchConfig(k=1, method="block", certified_pruning=False))
    cases = []
    lower_float = build_flat_index(store, cfg, "block")
    assert lower_float.blocks is not None
    try:
        lower_float.blocks.lower.dtype = np.float32
    except (ValueError, TypeError):
        pass
    else:
        cases.append((lower_float, "block"))
    upper_int = build_flat_index(store, cfg, "block")
    assert upper_int.blocks is not None
    upper_int.blocks.upper.dtype = np.int64
    cases.append((upper_int, "block"))
    refs = build_flat_index(store, cfg, "block")
    assert refs.blocks is not None
    refs.blocks.refs.dtype = np.float64
    cases.append((refs, "block"))
    counts = build_flat_index(store, cfg, "block")
    assert counts.blocks is not None
    counts.blocks.counts.dtype = np.float64
    cases.append((counts, "block"))
    shaped = build_flat_index(store, cfg, "block")
    assert shaped.blocks is not None
    shaped.blocks.lower.shape = (int(shaped.blocks.lower.size),)
    cases.append((shaped, "block"))
    codes = build_flat_index(store, cfg, "envelope")
    assert codes.envelopes is not None
    codes.envelopes.lower_codes.dtype = np.bool_
    cases.append((codes, "envelope"))
    breaks = build_flat_index(store, cfg, "envelope")
    assert breaks.envelopes is not None
    breaks.envelopes.breakpoints.dtype = np.int64
    cases.append((breaks, "envelope"))
    digest = build_flat_index(store, cfg, "block")
    digest.integrity = "0" * 64
    cases.append((digest, "block"))
    for index, method in cases:
        with pytest.raises(ValueError):
            exact_search(store, index, query, SearchConfig(k=1, method=method, certified_pruning=False))


def test_build_and_query_certification_are_both_required(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store([(1, [1.0, 1.0, 0.0, 0.0]), (2, [0.0, 0.0, 1.0, 1.0])])
    cfg = _cfg(bits=1)
    query = _array([1.0, 1.0, 0.0, 0.0])
    reference = canonical_full_sort(store, query, cfg.lengths, 1)
    uncertified = _build_all(store, cfg)
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    for method in ("block", "envelope"):
        result = exact_search(store, uncertified[method], query, SearchConfig(k=1, method=method, certified_pruning=True))
        assert _keys(result) == _match_keys(reference)
        assert result.stats.pruned_candidates == 0
        assert result.stats.exact_evaluated == result.stats.total_candidates
        assert result.stats.uncertified_fallbacks == 1
    pair = exact_search(store, uncertified["pair"], query, SearchConfig(k=1, method="pair", certified_pruning=True))
    assert _keys(pair) == _match_keys(reference)
    monkeypatch.undo()
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    certified_build = _build_all(store, cfg)
    assert all(index.built_certified is True for index in certified_build.values())
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: False)
    for method, index in certified_build.items():
        result = exact_search(store, index, query, SearchConfig(k=1, method=method, certified_pruning=True))
        assert result.stats.pruned_candidates == 0
        assert result.stats.uncertified_fallbacks == 1
        assert _keys(result) == _match_keys(reference)
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    for method, index in certified_build.items():
        result = exact_search(store, index, query, SearchConfig(k=1, method=method, certified_pruning=True))
        assert result.matches[0].series_id == 1 and result.matches[0].distance == 0.0
        assert result.stats.pruned_candidates == 1
    flipped = certified_build["block"]
    flipped.built_certified = False
    with pytest.raises(ValueError, match="integrity"):
        exact_search(store, flipped, query, SearchConfig(k=1, method="block", certified_pruning=True))
    assert bounds_module.environment_certified() is True
    monkeypatch.undo()
    assert bounds_module.environment_certified() is False
    fresh = build_flat_index(store, cfg, "block")
    assert fresh.built_certified is False
    produced = exact_search(store, fresh, query, SearchConfig(k=1, method="block", certified_pruning=True))
    assert produced.stats.pruned_candidates == 0


def test_pair_interval_failure_does_not_read_the_gap_buffer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    store = _store([(1, [1.0, 1.0, 0.0, 0.0]), (2, [0.0, 0.0, 1.0, 1.0])])
    cfg = _cfg(bits=1)
    query = _array([1.0, 1.0, 0.0, 0.0])
    index = build_flat_index(store, cfg, "pair")

    def fail_interval(*_args: object, **_kwargs: object) -> int:
        return 1

    gap_calls = {"count": 0}
    original = search_module._down_sum_gap_squares

    def counting_gap(*args: object, **kwargs: object) -> float:
        gap_calls["count"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(search_module, "_upaa_interval_into", fail_interval)
    monkeypatch.setattr(search_module, "_down_sum_gap_squares", counting_gap)
    result = exact_search(store, index, query, SearchConfig(k=1, method="pair", certified_pruning=True))
    assert result.matches[0].series_id == 1 and result.matches[0].distance == 0.0
    assert result.stats.pruned_candidates == 0
    assert result.stats.exact_evaluated == 2
    assert result.stats.bound_calls >= 1
    assert gap_calls["count"] == 0
    assert result.stats.uncertified_fallbacks == 1


def test_envelope_exception_closes_the_search_state(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store([(1, np.arange(8, dtype=np.float64))])
    cfg = _cfg(4, 4, m=2, w=1, h=1, ws=2, bits=2)
    query = _array([1.0, 2.0, 3.0, 4.0])
    index = build_flat_index(store, cfg, "envelope")
    assert index.envelopes is not None
    target = None
    for envelope_id in range(index.envelopes.n_envelopes):
        begin = int(index.envelopes.env_offsets[envelope_id])
        end = int(index.envelopes.env_offsets[envelope_id + 1])
        if end - begin >= 2:
            target = envelope_id
            break
    assert target is not None
    real = search_module._score_indexed_block

    def fail_midway(state: object, refs: np.ndarray, row: int) -> None:
        fail_midway.calls += 1
        if fail_midway.calls >= 2:
            raise RuntimeError("mid-envelope")
        real(state, refs, row)

    fail_midway.calls = 0
    monkeypatch.setattr(search_module, "_score_indexed_block", fail_midway)
    state = prepare_flat_search(store, index, query, SearchConfig(k=1, method="envelope", certified_pruning=False))
    with pytest.raises(RuntimeError, match="mid-envelope"):
        check_env_once(state, target)
    evaluated = state.exact_evaluated
    assert state.failed is True and state.closed is True
    with pytest.raises(RuntimeError, match="closed"):
        check_env_once(state, target)
    assert state.exact_evaluated == evaluated
    with pytest.raises(RuntimeError, match="cannot return an exact result"):
        finish_flat_search(state)
    other = prepare_flat_search(store, index, query, SearchConfig(k=1, method="envelope", certified_pruning=False))
    with pytest.raises(ValueError):
        check_env_once(other, True)
    with pytest.raises(RuntimeError, match="closed"):
        check_env_once(other, np.bool_(False))
    with pytest.raises(RuntimeError, match="cannot return an exact result"):
        finish_flat_search(other)


def test_variable_length_conditional_search_matches_canonical(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    rng = np.random.Generator(np.random.PCG64(20261127))
    wrong = missing = duplicate = dismissed = 0
    workloads = 0
    pruned = {"pair": 0, "block": 0, "envelope": 0}
    for index in range(30):
        lo = int(rng.integers(4, 7))
        hi = int(rng.integers(lo + 1, lo + 4))
        segments = (1, 2, 3, lo)[index % 4]
        width = (1, 2, 3)[index % 3]
        height = (1, 2)[index % 2]
        window = (1, 2, 3)[index % 3]
        bits = (1, 2, 4, 8)[index % 4]
        choice = (1, 3, 10, 100_000)[index % 4]
        cfg = IndexConfig(
            LengthRange(lo, hi),
            m=segments,
            W=width,
            H=height,
            ws=window,
            sax_bits=bits,
        )
        first = int(rng.integers(hi, hi + 6))
        second = int(rng.integers(hi, hi + 6))
        store = _store([(1, rng.normal(size=first)), (2, rng.normal(size=second))])
        query = rng.normal(size=int(rng.integers(lo, hi + 1)))
        total = candidate_count(store, cfg.lengths)
        k = choice if choice <= total else total + 5
        reference = canonical_full_sort(store, query, cfg.lengths, k)
        exhaustive = exhaustive_search(store, query, cfg.lengths, k)
        assert _keys(exhaustive) == _match_keys(reference)
        legal = _legal(store, cfg.lengths)
        for method, built in _build_all(store, cfg).items():
            assert built.built_certified is True
            search_module.RECORD_TERMINALS = True
            search_module.TERMINALS = []
            try:
                result = exact_search(store, built, query, SearchConfig(k=k, method=method, certified_pruning=True))
                terminals = list(search_module.TERMINALS)
            finally:
                search_module.RECORD_TERMINALS = False
            if _keys(result) != _match_keys(reference):
                wrong += 1
            assert _keys(result) == _match_keys(reference)
            found = [(item[1], item[2], item[3]) for item in terminals]
            if sorted(found) != sorted(legal):
                missing += abs(len(legal) - len(set(found)))
            if len(found) != len(set(found)):
                duplicate += len(found) - len(set(found))
            assert sorted(found) == sorted(legal)
            _assert_stats(result, method, production=False)
            if result.matches:
                worst = result.matches[-1].key
                for kind, series_id, start, length in terminals:
                    if kind == "exact":
                        continue
                    record = next(record for record in store if record.id == series_id)
                    distance = distance_ed(query, record.values[start : start + length])
                    if not (distance, series_id, start, length) > worst:
                        dismissed += 1
                    assert (distance, series_id, start, length) > worst
            pruned[method] += result.stats.pruned_candidates
        workloads += 1
    DIAG["variable_workloads"] = workloads
    DIAG["variable_pruned"] = pruned
    DIAG["variable_wrong"] = wrong
    DIAG["variable_missing"] = missing
    DIAG["variable_duplicate"] = duplicate
    DIAG["variable_dismissed"] = dismissed
    assert workloads >= 30
    assert wrong == missing == duplicate == dismissed == 0
