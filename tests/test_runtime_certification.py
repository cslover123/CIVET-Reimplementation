"""TEST-001 runtime gates. Production certification stays closed."""

from __future__ import annotations

import math
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import civet.bounds as bounds_module
import civet.search as search_module
import civet.upaa as upaa_module
from civet.blocks import build_blocks
from civet.bounds import proven_absolute_error
from civet.distance import _sum_of_squares, upper_d2
from civet.bounds import environment_certified
from civet.index import build_index
from civet.search import exact_search
from civet.types import IndexConfig, LengthRange, NumericalError, SearchConfig, SeriesRecord, SeriesStore
from civet.upaa import prepare_query

import audit_runtime

DIAG = {
    "domain_samples": 0,
    "domain_max_error": 0.0,
    "domain_max_upper_excess": 0.0,
    "domain_nonfinite_upper": 0,
    "domain_violations": 0,
}


def _store() -> SeriesStore:
    values = (
        (1, [1.0, 1.0, 0.0, 0.0]),
        (2, [0.0, 0.0, 1.0, 1.0]),
    )
    return SeriesStore(tuple(SeriesRecord(series_id, np.asarray(row, dtype=np.float64)) for series_id, row in values))


def _cfg() -> IndexConfig:
    return IndexConfig(m=2, lengths=LengthRange(4, 4), W=1, H=1, ws=1, sax_bits=1, leaf_capacity=1)


def _query() -> np.ndarray:
    return np.asarray([1.0, 1.0, 0.0, 0.0], dtype=np.float64)


def _search(store, index, *, k=1, requested=True, visit=None):
    return exact_search(
        store,
        index,
        _query(),
        SearchConfig(k=k, method=index.method, certified_pruning=requested, max_visit=visit),
    )


def test_production_environment_is_not_certified() -> None:
    assert environment_certified() is False


def test_full_certification_matrix_keeps_uncertified_builds_closed(monkeypatch) -> None:
    store = _store()
    cfg = _cfg()
    query = _query()
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: False)
    uncertified = {method: build_index(store, cfg, method) for method in ("block", "envelope", "usi")}
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    certified = {method: build_index(store, cfg, method) for method in ("block", "envelope", "usi")}
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: False)
    both = {method: _search(store, uncertified[method]) for method in uncertified}
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    query_only = {method: _search(store, uncertified[method]) for method in uncertified}
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: False)
    build_only = {method: _search(store, certified[method]) for method in certified}
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    requested_off = {method: _search(store, certified[method], requested=False) for method in certified}
    enabled = {method: _search(store, certified[method]) for method in certified}
    for method in ("block", "envelope", "usi"):
        for result in (both[method], query_only[method], build_only[method], requested_off[method]):
            assert result.stats.pruned_candidates == 0
            assert result.stats.exact_evaluated == result.stats.total_candidates
            assert result.matches[0].key == enabled[method].matches[0].key
    assert query_only["usi"].stats.exact_evaluated == 2
    assert query_only["usi"].stats.pruned_node == 0
    assert query_only["usi"].stats.pruned_env == 0
    assert query_only["usi"].stats.uncertified_fallbacks == 1
    assert query_only["usi"].is_exact is True
    assert enabled["usi"].stats.pruned_node > 0
    monkeypatch.undo()
    assert environment_certified() is False


def test_pair_query_certification_does_not_require_a_built_box(monkeypatch) -> None:
    store = _store()
    cfg = _cfg()
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: False)
    index = build_index(store, cfg, "pair")
    assert index.built_certified is False
    closed = _search(store, index)
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    opened = _search(store, index)
    assert closed.stats.pruned_pair == 0
    assert closed.matches[0].key == opened.matches[0].key
    assert opened.stats.pruned_pair > 0
    monkeypatch.undo()
    assert environment_certified() is False


def test_certification_lost_before_any_prune_finishes_exact(monkeypatch) -> None:
    store = _store()
    cfg = _cfg()
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    index = build_index(store, cfg, "usi")
    calls = {"n": 0}

    def flip() -> bool:
        calls["n"] += 1
        return calls["n"] == 1

    monkeypatch.setattr(bounds_module, "environment_certified", flip)
    result = _search(store, index)
    assert result.is_exact is True
    assert result.stats.exact_evaluated == 2
    assert result.stats.pruned_node == 0
    assert result.stats.pruned_env == 0
    assert result.stats.uncertified_fallbacks >= 1
    monkeypatch.undo()


def test_certification_lost_after_a_prune_rejects_the_query(monkeypatch) -> None:
    store = _store()
    cfg = _cfg()
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    index = build_index(store, cfg, "usi")
    seen = {"pruned": False}
    original = search_module._mark_node_pruned

    def wrapped(state, node) -> None:
        original(state, node)
        seen["pruned"] = True

    monkeypatch.setattr(search_module, "_mark_node_pruned", wrapped)
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: not seen["pruned"])
    with pytest.raises(RuntimeError, match="expired"):
        _search(store, index)
    monkeypatch.undo()
    assert environment_certified() is False


def test_interval_failure_keeps_the_canonical_vectors(monkeypatch) -> None:
    store = _store()
    cfg = _cfg()
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    index = build_index(store, cfg, "usi")

    def broken(*_args, **_kwargs) -> None:
        raise NumericalError("UPAA interval was not finite")

    monkeypatch.setattr(upaa_module, "_write_interval", broken)
    result = _search(store, index)
    assert result.is_exact is True
    assert result.stats.exact_evaluated == 2
    assert result.stats.pruned_candidates == 0
    assert result.stats.uncertified_fallbacks >= 1
    monkeypatch.undo()


def test_canonical_failure_is_not_converted_to_a_scan(monkeypatch) -> None:
    store = _store()
    cfg = _cfg()
    index = build_index(store, cfg, "usi")

    def broken(*_args, **_kwargs):
        raise NumericalError("query normalization failed")

    monkeypatch.setattr(upaa_module, "prepare_scaled", broken)
    with pytest.raises(NumericalError, match="normalization"):
        _search(store, index)


def test_block_interval_failure_rejects_the_whole_build(monkeypatch) -> None:
    store = _store()
    cfg = _cfg()

    def broken(*_args, **_kwargs) -> int:
        return 1

    monkeypatch.setattr(upaa_module, "_upaa_interval_into", broken)
    with pytest.raises(NumericalError):
        build_blocks(store, cfg)


def test_prepare_query_does_not_hide_a_non_numerical_failure(monkeypatch) -> None:
    def broken(*_args, **_kwargs) -> None:
        raise RuntimeError("interval kernel crashed")

    monkeypatch.setattr(upaa_module, "_write_interval", broken)
    with pytest.raises(RuntimeError, match="crashed"):
        prepare_query(_query(), _cfg())


def test_domain_pairs_stay_inside_the_proved_error() -> None:
    rng = np.random.default_rng(20261125)
    proved = proven_absolute_error()
    plan = ((2, 200), (3, 200), (17, 200), (64, 200), (511, 100), (512, 100))
    samples = 0
    violations = 0
    nonfinite = 0
    max_error = 0.0
    max_excess = 0.0
    for length, count in plan:
        for _ in range(count):
            left = np.asarray(rng.uniform(-32.0, 32.0, size=length), dtype=np.float64)
            right = np.asarray(rng.uniform(-32.0, 32.0, size=length), dtype=np.float64)
            rounded = float(_sum_of_squares(left, right) / length)
            upper = float(upper_d2(left, right))
            real = Fraction(0)
            for first, second in zip(left, right, strict=True):
                diff = Fraction.from_float(float(first)) - Fraction.from_float(float(second))
                real += diff * diff
            real /= length
            samples += 1
            error = abs(real - Fraction.from_float(rounded))
            max_error = max(max_error, float(error))
            if error > proved:
                violations += 1
            if not math.isfinite(upper):
                nonfinite += 1
                continue
            if rounded > upper:
                violations += 1
            excess = Fraction.from_float(upper) - real
            if excess < 0:
                violations += 1
            max_excess = max(max_excess, float(excess))
    assert samples == 1000
    assert violations == 0
    assert nonfinite == 0
    assert max_error <= proved
    DIAG["domain_samples"] = samples
    DIAG["domain_max_error"] = max_error
    DIAG["domain_max_upper_excess"] = max_excess
    DIAG["domain_nonfinite_upper"] = nonfinite
    DIAG["domain_violations"] = violations


def test_runtime_probes_match_the_recorded_host() -> None:
    report = audit_runtime.collect()
    assert report["two_E_below_guard"] is True
    assert report["compiled_probes"]["subnormal_not_flushed"] is True
    assert report["compiled_probes"]["sqrt"] is True
    assert report["host_probes"]["minimum_subnormal_div_two_underflows_to_zero"] is True
    assert report["mxcsr"] == "UNKNOWN"
    assert report["decision"] == "PARTIAL_EVIDENCE"
    assert report["numba_threads"] == 1
    destination = ROOT / "results" / "audit" / "runtime.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(__import__("json").dumps(report, indent=2, sort_keys=True), encoding="utf-8")
