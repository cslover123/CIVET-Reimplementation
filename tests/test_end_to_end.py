"""TEST-001 independent exactness, bounds, and conditional pruning."""

from __future__ import annotations

import importlib.util
import json
import math
import subprocess
import sys
import time
from fractions import Fraction
from pathlib import Path

import numpy as np
import psutil
import pytest
from hypothesis import given, seed, settings
from hypothesis import strategies as st

import civet.bounds as bounds_module
import civet.search as search_module
from civet.blocks import _iter_members
from civet.bounds import box_lb2, decoded_box_lb2, pair_lb2
from civet.distance import distance_ed, normalize, scale_uniform
from civet.envelopes import envelope_box
from civet.index import build_index
from civet.oracle import oracle_distance
from civet.baseline import exhaustive_search
from civet.search import exact_search
from civet.types import BoundBox, IndexConfig, LengthRange, Match, NumericalError, SearchConfig, SeriesRecord, SeriesStore
from civet.upaa import prepare_query, upaa_interval
from civet.usi import node_box, node_lb2

DIAG = {
    "workloads_attempted": 0,
    "workloads_completed": 0,
    "canonical_success_workloads": 0,
    "documented_numerical_failure_workloads": 0,
    "queries_by_method": {},
    "candidate_comparisons": 0,
    "canonical_mismatches": 0,
    "candidate_identity_mismatches": 0,
    "oracle_compared": 0,
    "oracle_near_ties": 0,
    "bound_checks": {},
    "conditional_prunes": {},
}

_SUPPORT = None


def _support():
    global _SUPPORT
    if _SUPPORT is None:
        loaded = sys.modules.get("civet_support_sort")
        if loaded is None:
            path = Path(__file__).with_name("support_sort.py")
            spec = importlib.util.spec_from_file_location("civet_support_sort", path)
            loaded = importlib.util.module_from_spec(spec)
            sys.modules["civet_support_sort"] = loaded
            spec.loader.exec_module(loaded)
        _SUPPORT = loaded
    return _SUPPORT


def _store(rows: list[tuple[int, list[float]]]) -> SeriesStore:
    records = tuple(SeriesRecord(series_id, np.asarray(values, dtype=np.float64)) for series_id, values in rows)
    return SeriesStore(records)


def _ids(store: SeriesStore, lo: int, hi: int) -> list[tuple[int, int, int]]:
    found = []
    for record in store:
        series_length = len(record.values)
        for length in range(lo, hi + 1):
            for start in range(max(0, series_length - length + 1)):
                found.append((record.id, start, length))
    return found


def _keys(matches: tuple[Match, ...]) -> tuple[tuple[float, int, int, int], ...]:
    return tuple(item.key for item in matches)


def _cfg(lo: int, hi: int, m: int, width: int, height: int, group: int, bits: int, leaf: int) -> IndexConfig:
    return IndexConfig(m=m, lengths=LengthRange(lo, hi), W=width, H=height, ws=group, sax_bits=bits, leaf_capacity=leaf)


def _run_methods(store: SeriesStore, cfg: IndexConfig, query: np.ndarray, k: int) -> dict[str, object]:
    results = {}
    results["exhaustive"] = exhaustive_search(store, query, cfg.lengths, k)
    for method in ("pair", "block", "envelope"):
        index = build_index(store, cfg, method)
        results[method] = exact_search(
            store, index, query, SearchConfig(k=k, method=method, certified_pruning=False, max_visit=None)
        )
    index = build_index(store, cfg, "usi")
    for visit in (0, 1, 5, None):
        results[f"usi-{visit}"] = exact_search(
            store, index, query, SearchConfig(k=k, method="usi", certified_pruning=False, max_visit=visit)
        )
    return results


def _compare_workload(store: SeriesStore, cfg: IndexConfig, query: np.ndarray, k: int) -> None:
    DIAG["workloads_attempted"] += 1
    legal = _ids(store, cfg.lengths.lo, cfg.lengths.hi)
    try:
        reference = _support().canonical_full_sort(store, query, cfg.lengths, k)
        results = _run_methods(store, cfg, query, k)
    except NumericalError:
        DIAG["documented_numerical_failure_workloads"] += 1
        return
    DIAG["workloads_completed"] += 1
    reference_keys = _keys(reference)
    identity_ok = True
    for name, result in results.items():
        DIAG["queries_by_method"][name] = DIAG["queries_by_method"].get(name, 0) + 1
        if _keys(result.matches) != reference_keys:
            DIAG["canonical_mismatches"] += 1
            identity_ok = False
        for item in result.matches:
            DIAG["candidate_comparisons"] += 1
            if (item.series_id, item.start, item.length) not in legal:
                DIAG["candidate_identity_mismatches"] += 1
                identity_ok = False
        assert result.stats.exact_evaluated + result.stats.pruned_candidates == result.stats.total_candidates
        assert result.stats.total_candidates == len(legal)
    if len(legal) <= 24:
        records = {record.id: record for record in store}
        near = False
        for series_id, start, length in legal:
            raw = records[series_id].values[start:start + length]
            try:
                left = float(distance_ed(query, raw))
                right = float(oracle_distance(query, raw))
            except NumericalError:
                near = True
                continue
            DIAG["oracle_compared"] += 1
            if not math.isclose(left, right, rel_tol=1e-10, abs_tol=1e-10):
                DIAG["canonical_mismatches"] += 1
                identity_ok = False
            if left != right:
                near = True
        if near:
            DIAG["oracle_near_ties"] += 1
    if identity_ok:
        DIAG["canonical_success_workloads"] += 1
    assert DIAG["canonical_mismatches"] == 0
    assert DIAG["candidate_identity_mismatches"] == 0


def _family(index: int, rng: np.random.Generator) -> tuple[SeriesStore, IndexConfig, np.ndarray, int]:
    kind = index % 7
    if kind == 0:
        return _store([]), _cfg(4, 4, 1, 1, 1, 1, 1, 1), np.asarray([0.0, 1.0, 0.0, 1.0], dtype=np.float64), 1
    if kind == 1:
        rows = [(1, [1.0, 1.0, 0.0, 0.0]), (2, [0.0, 0.0, 1.0, 1.0])]
        return _store(rows), _cfg(4, 4, 2, 1, 1, 1, 1, 1), np.asarray(rows[0][1], dtype=np.float64), 1
    if kind == 2:
        rows = [(-(2**63), [0.0, 1.0, 2.0, 3.0]), (2**63 - 1, [0.0, 1.0, 2.0, 3.0])]
        return _store(rows), _cfg(4, 4, 2, 1, 1, 1, 2, 1), np.asarray([0.0, 1.0, 2.0, 3.0], dtype=np.float64), 3
    length = int(rng.integers(6, 10))
    lo = 4 if kind != 3 else length
    hi = lo if kind == 3 else min(length, lo + int(rng.integers(0, 3)))
    m = 1 if kind == 4 else (lo if kind == 5 else int(rng.integers(1, lo + 1)))
    values = rng.normal(size=length)
    if kind == 6:
        values = np.full(length, 1e-320)
    rows = [(index + 1, values.tolist())]
    if index % 2 == 0:
        rows.append((index + 2, rng.normal(size=length + 1).tolist()))
    query_length = 3 if index % 2 else length
    query = rng.normal(size=query_length)
    bits = (1, 2, 4, 8)[index % 4]
    leaf = 1 if index % 5 == 0 else int(rng.integers(1, 4))
    width = 1 if index % 3 else 2
    height = 1 if index % 4 else 2
    group = 1 if index % 5 else 2
    k = (1, 3, 10, 50)[index % 4]
    return _store(rows), _cfg(lo, hi, m, width, height, group, bits, leaf), np.asarray(query, dtype=np.float64), k


def test_fixed_workloads_match_canonical_keys() -> None:
    rng = np.random.default_rng(20261125)
    before = DIAG["canonical_mismatches"]
    for index in range(100):
        store, cfg, query, k = _family(index, rng)
        _compare_workload(store, cfg, query, k)
    assert DIAG["canonical_mismatches"] == before
    assert DIAG["workloads_attempted"] >= 100


@seed(20261125)
@settings(derandomize=True, max_examples=100, deadline=None)
@given(
    length=st.integers(min_value=4, max_value=8),
    extra=st.integers(min_value=0, max_value=2),
    bits=st.sampled_from((1, 2, 4, 8)),
    leaf=st.integers(min_value=1, max_value=3),
    k=st.sampled_from((1, 3, 10)),
    data=st.lists(st.floats(min_value=-2.0, max_value=2.0, allow_nan=False, allow_infinity=False), min_size=4, max_size=8),
)
def test_hypothesis_workloads_match_canonical_keys(length, extra, bits, leaf, k, data) -> None:
    values = list(data[:length])
    if len(values) < length:
        values = values + [0.0] * (length - len(values))
    rows = [(1, values)]
    if extra:
        rows.append((2, [value + 0.1 for value in values] + [0.0] * extra))
    lo = 4
    hi = min(length, 6)
    store = _store(rows)
    cfg = _cfg(lo, hi, 2, 1, 1, 1, bits, leaf)
    query = np.asarray(values[: max(4, length - extra)], dtype=np.float64)
    _compare_workload(store, cfg, query, k)


def _real_d2(left: np.ndarray, right: np.ndarray) -> Fraction:
    total = Fraction(0)
    for first, second in zip(left, right, strict=True):
        diff = Fraction.from_float(float(first)) - Fraction.from_float(float(second))
        total += diff * diff
    return total / len(left)


def _gap(a: float, b: float, c: float, d: float) -> Fraction:
    if math.isfinite(b) and math.isfinite(c) and b < c:
        return Fraction.from_float(c) - Fraction.from_float(b)
    if math.isfinite(d) and math.isfinite(a) and d < a:
        return Fraction.from_float(a) - Fraction.from_float(d)
    return Fraction(0)


def _expression(left_lo, left_hi, right_lo, right_hi, numerator: int, denominator: int) -> Fraction:
    total = Fraction(0)
    for index in range(len(left_lo)):
        gap = _gap(float(left_lo[index]), float(left_hi[index]), float(right_lo[index]), float(right_hi[index]))
        total += gap * gap
    return Fraction(numerator, denominator) * total


def _record(layer: str, bound: float, exact: Fraction, real: Fraction) -> None:
    slot = DIAG["bound_checks"].setdefault(
        layer,
        {"checks": 0, "positive_bounds": 0, "zero_bounds": 0, "overshoots": 0, "max_observed_lb2": 0.0, "max_observed_bound_violation": 0.0},
    )
    slot["checks"] += 1
    if bound > 0.0:
        slot["positive_bounds"] += 1
    else:
        slot["zero_bounds"] += 1
    slot["max_observed_lb2"] = max(slot["max_observed_lb2"], float(bound))
    got = Fraction.from_float(float(bound))
    violation = got - real
    if got > exact or exact > real:
        slot["overshoots"] += 1
        if violation > 0:
            slot["max_observed_bound_violation"] = max(slot["max_observed_bound_violation"], float(violation))


def test_real_indexes_have_no_bound_overshoot() -> None:
    rng = np.random.default_rng(20261125)
    rows = []
    for series_id in range(1, 5):
        rows.append((series_id, rng.normal(size=96).tolist()))
    store = _store(rows)
    cfg = _cfg(8, 12, 4, 2, 2, 2, 4, 2)
    query = prepare_query(np.asarray(rng.normal(size=10), dtype=np.float64), cfg)
    records = {record.id: record for record in store}
    pair_index = build_index(store, cfg, "pair")
    block_index = build_index(store, cfg, "block")
    envelope_index = build_index(store, cfg, "envelope")
    usi_index = build_index(store, cfg, "usi")
    assert pair_index.total_candidates > 1000
    for record in store:
        for length in range(cfg.lengths.lo, cfg.lengths.hi + 1):
            qz = query.z_by_length[length - cfg.lengths.lo]
            qbox = upaa_interval(qz, cfg.m)
            for start in range(len(record.values) - length + 1):
                if DIAG["bound_checks"].get("pair", {}).get("checks", 0) >= 1000:
                    break
                window = record.values[start:start + length]
                member = normalize(scale_uniform(window, length))
                sbox = upaa_interval(member, cfg.m)
                bound = pair_lb2(qbox, sbox, length, cfg.m)
                exact = _expression(qbox.lower, qbox.upper, sbox.lower, sbox.upper, length // cfg.m, length)
                _record("pair", bound, exact, _real_d2(qz, member))
            else:
                continue
            break
        else:
            continue
        break
    table = block_index.blocks
    for row in range(table.refs.shape[0]):
        series_id, start0, length0 = (int(table.refs[row, 0]), int(table.refs[row, 1]), int(table.refs[row, 2]))
        record = records[series_id]
        box = BoundBox(table.lower[row], table.upper[row])
        shortest = length0
        width = shortest // cfg.m
        exact = _expression(query.box.lower, query.box.upper, box.lower, box.upper, width, cfg.m * (width + 1))
        bound = box_lb2(query, box, shortest, cfg.m)
        for start, length in _iter_members(len(record.values), start0, length0, cfg.lengths.lo, cfg.lengths.hi, cfg.W, cfg.H):
            if DIAG["bound_checks"].get("block", {}).get("checks", 0) >= 1000:
                break
            member = normalize(scale_uniform(record.values[start:start + length], length))
            qz = query.z_by_length[length - cfg.lengths.lo]
            _record("block", bound, exact, _real_d2(qz, member))
    envelopes = envelope_index.envelopes
    for eid in range(envelopes.n_envelopes):
        decoded = envelope_box(envelopes, eid)
        shortest = int(envelopes.min_lengths[eid])
        width = shortest // cfg.m
        exact = _expression(query.box.lower, query.box.upper, decoded.lower, decoded.upper, width, cfg.m * (width + 1))
        bound = decoded_box_lb2(query, decoded, shortest, cfg.m)
        begin = int(envelopes.env_offsets[eid])
        end = int(envelopes.env_offsets[eid + 1])
        for row in range(begin, end):
            series_id, start0, length0 = (int(envelopes.refs[row, 0]), int(envelopes.refs[row, 1]), int(envelopes.refs[row, 2]))
            record = records[series_id]
            for start, length in _iter_members(len(record.values), start0, length0, cfg.lengths.lo, cfg.lengths.hi, cfg.W, cfg.H):
                if DIAG["bound_checks"].get("envelope", {}).get("checks", 0) >= 1000:
                    break
                member = normalize(scale_uniform(record.values[start:start + length], length))
                qz = query.z_by_length[length - cfg.lengths.lo]
                _record("envelope", bound, exact, _real_d2(qz, member))
    tree = usi_index.tree
    shortest = cfg.lengths.lo
    width = shortest // cfg.m
    for node in range(1, tree.n_nodes):
        begin = int(tree.env_begin[node])
        end = int(tree.env_end[node])
        if end <= begin or DIAG["bound_checks"].get("node", {}).get("checks", 0) >= 1000:
            continue
        decoded = node_box(tree, node)
        exact = _expression(query.box.lower, query.box.upper, decoded.lower, decoded.upper, width, cfg.m * (width + 1))
        bound = node_lb2(tree, node, query)
        for eid_pos in range(begin, end):
            eid = int(tree.leaf_env_ids[eid_pos])
            block_begin = int(usi_index.envelopes.env_offsets[eid])
            block_end = int(usi_index.envelopes.env_offsets[eid + 1])
            for row in range(block_begin, block_end):
                series_id, start0, length0 = (
                    int(usi_index.envelopes.refs[row, 0]),
                    int(usi_index.envelopes.refs[row, 1]),
                    int(usi_index.envelopes.refs[row, 2]),
                )
                record = records[series_id]
                for start, length in _iter_members(len(record.values), start0, length0, cfg.lengths.lo, cfg.lengths.hi, cfg.W, cfg.H):
                    if DIAG["bound_checks"].get("node", {}).get("checks", 0) >= 1000:
                        break
                    member = normalize(scale_uniform(record.values[start:start + length], length))
                    qz = query.z_by_length[length - cfg.lengths.lo]
                    _record("node", bound, exact, _real_d2(qz, member))
    for layer in ("pair", "block", "envelope", "node"):
        assert DIAG["bound_checks"][layer]["checks"] >= 1000
        assert DIAG["bound_checks"][layer]["overshoots"] == 0


def test_conditional_pruning_preserves_canonical_keys(monkeypatch) -> None:
    monkeypatch.setattr(bounds_module, "environment_certified", lambda: True)
    rng = np.random.default_rng(20261125)
    totals = {"pair": 0, "block": 0, "env": 0, "node": 0, "seed": 0, "refinement": 0, "workloads": 0, "variable": 0}
    search_module.TERMINALS.clear()
    search_module.RECORD_TERMINALS = True
    events = []
    real_can = search_module.can_prune

    def remember(lb2, heap):
        decision = real_can(lb2, heap)
        if decision:
            events.append((float(lb2), float(heap.threshold2())))
        return decision

    monkeypatch.setattr(search_module, "can_prune", remember)
    produced = 0
    cursor = 0
    while produced < 100:
        store, cfg, query, k = _family(cursor, rng)
        cursor += 1
        if cursor > 400:
            break
        if len(store) == 0:
            continue
        try:
            reference = _support().canonical_full_sort(store, query, cfg.lengths, k)
        except NumericalError:
            continue
        produced += 1
        totals["workloads"] += 1
        if cfg.lengths.lo < cfg.lengths.hi:
            totals["variable"] += 1
        reference_keys = _keys(reference)
        for method in ("pair", "block", "envelope", "usi"):
            index_built = build_index(store, cfg, method)
            visit = None if method != "usi" else (0 if cursor % 2 else None)
            result = exact_search(
                store,
                index_built,
                query,
                SearchConfig(k=k, method=method, certified_pruning=True, max_visit=visit),
            )
            assert _keys(result.matches) == reference_keys
            assert result.stats.exact_evaluated + result.stats.pruned_candidates == result.stats.total_candidates
            totals["pair"] += result.stats.pruned_pair
            totals["block"] += result.stats.pruned_block
            totals["env"] += result.stats.pruned_env
            totals["node"] += result.stats.pruned_node
            if method == "usi" and visit == 0:
                totals["refinement"] += result.stats.pruned_env
            if method == "usi" and visit is None:
                totals["seed"] += result.stats.pruned_node
            seen = {}
            for kind, series_id, start, length in search_module.TERMINALS:
                seen.setdefault((series_id, start, length), set()).add(kind)
            assert all(len(item) == 1 for item in seen.values())
            search_module.TERMINALS.clear()
    search_module.RECORD_TERMINALS = False
    DIAG["conditional_prunes"] = totals
    assert totals["workloads"] == 100
    assert totals["variable"] >= 30
    assert totals["pair"] > 0
    assert totals["block"] > 0
    assert totals["env"] > 0
    assert totals["node"] > 0
    assert totals["seed"] > 0
    assert totals["refinement"] > 0
    assert events
    guard = bounds_module.GUARD_D2
    lb2, threshold = events[0]
    limit = math.nextafter(threshold + guard, math.inf)
    assert Fraction.from_float(lb2) > Fraction.from_float(limit)
    monkeypatch.undo()
    assert bounds_module.environment_certified() is False


def test_resource_smoke_stays_inside_the_child_process() -> None:
    code = (
        "import numpy as np\n"
        "from civet.index import build_index\n"
        "from civet.search import exact_search\n"
        "from civet.types import IndexConfig, LengthRange, SearchConfig, SeriesRecord, SeriesStore\n"
        "rows=[SeriesRecord(i, np.asarray(np.linspace(0, 1, 32), dtype=np.float64)) for i in range(1, 4)]\n"
        "store=SeriesStore(tuple(rows))\n"
        "cfg=IndexConfig(LengthRange(8, 12), m=4, W=2, H=2, ws=2, sax_bits=4, leaf_capacity=4)\n"
        "index=build_index(store, cfg, 'usi')\n"
        "exact_search(store, index, rows[0].values[:10], SearchConfig(k=3, method='usi', certified_pruning=False, max_visit=None))\n"
        "print('ok')\n"
    )
    env = dict(**{key: "1" for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMBA_NUM_THREADS")})
    env.update({key: value for key, value in __import__("os").environ.items() if key not in env})
    src = str(Path(__file__).resolve().parents[1] / "src")
    env["PYTHONPATH"] = src if not env.get("PYTHONPATH") else src + __import__("os").pathsep + env["PYTHONPATH"]
    started = time.perf_counter()
    proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    samples = []
    while proc.poll() is None:
        try:
            rss = psutil.Process(proc.pid).memory_info().rss
        except psutil.Error:
            break
        samples.append(rss)
        if rss > 6 * 1024**3:
            proc.kill()
            pytest.fail("child exceeded the hard RSS cap")
        if time.perf_counter() - started > 60:
            proc.kill()
            pytest.fail("child exceeded the query timeout")
        time.sleep(0.05)
    out, err = proc.communicate()
    elapsed = time.perf_counter() - started
    peak = max(samples) if samples else 0
    report = {
        "pid": proc.pid,
        "elapsed_seconds": elapsed,
        "sample_interval_seconds": 0.05,
        "sample_count": len(samples),
        "peak_sampled_rss_bytes": peak,
        "returncode": proc.returncode,
        "note": "peak sampled RSS is not the process lifetime peak",
    }
    destination = Path(__file__).resolve().parents[1] / "results" / "audit" / "resource.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2), encoding="utf-8")
    assert proc.returncode == 0, err.decode("utf-8", errors="replace")
    assert b"ok" in out
    assert elapsed < 60
    assert peak < 4 * 1024**3


def test_ordinary_bad_representations_are_rejected() -> None:
    store = _store([(1, [1.0, 1.0, 0.0, 0.0]), (2, [0.0, 0.0, 1.0, 1.0])])
    cfg = _cfg(4, 4, 2, 1, 1, 1, 1, 1)
    query = np.asarray([1.0, 1.0, 0.0, 0.0], dtype=np.float64)
    block = build_index(store, cfg, "block")
    other = _store([(1, [0.0, 1.0, 0.0, 1.0]), (3, [1.0, 0.0, 1.0, 0.0])])
    with pytest.raises(ValueError, match="fingerprint"):
        exact_search(other, block, query, SearchConfig(k=1, method="block", certified_pruning=False))
    with pytest.raises(ValueError):
        SearchConfig(k=1, method="block", certified_pruning=False, max_visit=-1)
    empty = exact_search(
        _store([]),
        build_index(_store([]), cfg, "pair"),
        query,
        SearchConfig(k=1, method="pair", certified_pruning=False),
    )
    assert empty.matches == ()
    assert empty.stats.total_candidates == 0


def test_write_correctness_audit_record() -> None:
    destination = Path(__file__).resolve().parents[1] / "results" / "audit" / "correctness.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(DIAG, indent=2, sort_keys=True), encoding="utf-8")
