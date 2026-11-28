"""INDEX-004 static USI structure. Node bounds are not a search."""

from __future__ import annotations

import hashlib
import math
import sys
import time
from fractions import Fraction

import numpy as np
import pytest

import civet.bounds as bounds_module
import civet.sax as sax_module
import civet.search as search_module
import civet.usi as usi_module
from civet.blocks import build_blocks
from civet.distance import _normalize_into
from civet.envelopes import EnvelopeTable, build_envelopes, envelope_box
from civet.index import build_flat_index
from civet.search import exact_search
from civet.types import (
    IndexConfig,
    LengthRange,
    MemoryBudgetExceeded,
    SearchConfig,
    SeriesRecord,
    SeriesStore,
)
from civet.upaa import prepare_query
from civet.usi import (
    build_usi,
    describe_usi,
    iter_descendant_envs,
    node_box,
    node_lb2,
    verify_usi,
)

_SUPPORT_NAME = "civet_support_sort"
if _SUPPORT_NAME not in sys.modules:
    _support_path = __import__("pathlib").Path(__file__).with_name("support_sort.py")
    _support_code = compile(_support_path.read_text(encoding="utf-8"), str(_support_path), "exec")
    _support_module = type(sys)(_SUPPORT_NAME)
    sys.modules[_SUPPORT_NAME] = _support_module
    exec(_support_code, _support_module.__dict__)
canonical_full_sort = sys.modules[_SUPPORT_NAME].canonical_full_sort

DIAG = {
    "artificial_tables": 0,
    "artificial_checks": 0,
    "real_workloads": 0,
    "coverage_failures": 0,
    "bound_checks": 0,
    "bound_overshoot": 0,
    "positive_node_lb": 0,
    "max_node_lb": 0.0,
    "rss": "Not Measured",
}


def _sha(values: np.ndarray) -> str:
    return hashlib.sha256(values.tobytes()).hexdigest()


def _manual(cfg: IndexConfig, lower: np.ndarray, upper: np.ndarray) -> EnvelopeTable:
    lower = np.asarray(lower, dtype=np.uint8)
    upper = np.asarray(upper, dtype=np.uint8)
    envelopes, segments = lower.shape
    refs = np.array([[1, index * cfg.W, cfg.lengths.lo] for index in range(envelopes)], dtype=np.int64)
    counts = np.ones(envelopes, dtype=np.int64)
    offsets = np.arange(envelopes + 1, dtype=np.int64)
    mins = np.full(envelopes, cfg.lengths.lo, dtype=np.int64)
    order = np.arange(envelopes, dtype=np.int64)
    breaks = sax_module.make_breakpoints(cfg.sax_bits)
    return EnvelopeTable(
        refs,
        counts,
        offsets,
        counts.copy(),
        mins,
        lower,
        upper,
        order,
        breaks,
        cfg,
        "ab" * 32,
        _sha(breaks),
        True,
        1.0,
        False,
    )


def _empty(cfg: IndexConfig) -> EnvelopeTable:
    breaks = sax_module.make_breakpoints(cfg.sax_bits)
    return EnvelopeTable(
        np.zeros((0, 3), dtype=np.int64),
        np.zeros(0, dtype=np.int64),
        np.zeros(1, dtype=np.int64),
        np.zeros(0, dtype=np.int64),
        np.zeros(0, dtype=np.int64),
        np.zeros((0, cfg.m), dtype=np.uint8),
        np.zeros((0, cfg.m), dtype=np.uint8),
        np.zeros(0, dtype=np.int64),
        breaks,
        cfg,
        "ab" * 32,
        _sha(breaks),
        True,
        1.0,
        False,
    )


def _parents(usi: usi_module.USI) -> list[int]:
    parents = [-1] * usi.n_nodes
    for node in range(usi.n_nodes):
        begin = int(usi.child_offsets[node])
        end = int(usi.child_offsets[node + 1])
        for edge in range(begin, end):
            parents[int(usi.child_ids[edge])] = node
    return parents


def _assert_partition(usi: usi_module.USI) -> None:
    stats = describe_usi(usi)
    envelopes = usi.n_envelopes
    found = [int(value) for value in usi.leaf_env_ids]
    assert sorted(found) == list(range(envelopes))
    assert len(found) == len(set(found))
    assert int(usi.candidate_counts[0]) == usi.envs.total_candidates
    seen: set[int] = set()
    for node in range(usi.n_nodes):
        begin = int(usi.env_begin[node])
        end = int(usi.env_end[node])
        assert 0 <= begin <= end <= envelopes
        kids = list(range(int(usi.child_offsets[node]), int(usi.child_offsets[node + 1])))
        if not kids:
            continue
        cursor = begin
        spans = sorted((int(usi.env_begin[int(usi.child_ids[edge])]), int(usi.env_end[int(usi.child_ids[edge])])) for edge in kids)
        for left, right in spans:
            assert left == cursor and right > left
            cursor = right
        assert cursor == end
        assert int(usi.candidate_counts[node]) == sum(int(usi.candidate_counts[int(usi.child_ids[edge])]) for edge in kids)
    assert stats["overflow_leaves"] >= 0
    if envelopes == 0:
        assert stats["empty_sentinel"] is True
        assert stats["leaves"] == 0


def _assert_prefixes(usi: usi_module.USI) -> int:
    bits = usi.cfg.sax_bits
    checks = 0
    parents = _parents(usi)
    for node in range(usi.n_nodes):
        members = list(iter_descendant_envs(usi, node))
        box = node_box(usi, node)
        for dim in range(usi.cfg.m):
            depth = int(usi.depths[node, dim])
            maximum = 0
            for envelope_id in members:
                code = int(usi.envs.lower_codes[envelope_id, dim])
                assert (code >> (bits - depth)) == int(usi.lower_prefix[node, dim])
                other = int(usi.envs.upper_codes[envelope_id, dim])
                if other > maximum:
                    maximum = other
            expect = 0 if depth == 0 else maximum >> (bits - depth)
            assert int(usi.upper_prefix[node, dim]) == expect
        for envelope_id in members:
            other = envelope_box(usi.envs, envelope_id)
            for index in range(usi.cfg.m):
                assert float(box.lower[index]) <= float(other.lower[index])
                assert float(other.upper[index]) <= float(box.upper[index])
                checks += 1
        parent = parents[node]
        if parent >= 0:
            parent_box = node_box(usi, parent)
            for index in range(usi.cfg.m):
                assert float(parent_box.lower[index]) <= float(box.lower[index])
                assert float(box.upper[index]) <= float(parent_box.upper[index])
                checks += 1
    return checks


def _segment_means(values: np.ndarray, segments: int) -> list[Fraction]:
    length = len(values)
    means: list[Fraction] = []
    for segment in range(segments):
        start = (segment * length) // segments
        stop = ((segment + 1) * length) // segments
        total = sum((Fraction.from_float(float(values[index])) for index in range(start, stop)), Fraction(0))
        means.append(total / (stop - start))
    return means


def _extended(value: float) -> Fraction | float:
    number = float(value)
    if math.isinf(number):
        return number
    return Fraction.from_float(number)


def _exact_gap(a: Fraction | float, b: Fraction | float, c: Fraction | float, d: Fraction | float) -> Fraction:
    def before(left: Fraction | float, right: Fraction | float) -> bool:
        if left == math.inf or right == -math.inf:
            return False
        if left == -math.inf or right == math.inf:
            return True
        return left < right

    if before(b, c):
        return c - b  # type: ignore[operator]
    if before(d, a):
        return a - d  # type: ignore[operator]
    return Fraction(0)


def _real_d2(left: np.ndarray, right: np.ndarray) -> Fraction:
    total = Fraction(0)
    for first, second in zip(left, right, strict=True):
        diff = Fraction.from_float(float(first)) - Fraction.from_float(float(second))
        total += diff * diff
    return total / len(left)


def test_group_a_empty_singleton_and_rejected_ids() -> None:
    cfg = IndexConfig(LengthRange(4, 4), m=2, W=1, H=1, ws=1, sax_bits=3, leaf_capacity=1)
    empty = build_usi(_empty(cfg), cfg)
    assert empty.root_id == 0 and empty.n_nodes == 1 and empty.n_envelopes == 0
    assert list(iter_descendant_envs(empty, 0)) == []
    assert bool(empty.overflow[0]) is False
    assert int(empty.candidate_counts[0]) == 0
    box = node_box(empty, 0)
    assert np.isneginf(box.lower).all() and np.isposinf(box.upper).all()
    query = prepare_query(np.array([1.0, 0.0, 0.0, 1.0]), cfg)
    assert node_lb2(empty, 0, query) == 0.0
    single = _manual(cfg, [[1, 2]], [[3, 4]])
    one = build_usi(single, cfg)
    assert one.n_envelopes == 1
    wide = IndexConfig(LengthRange(4, 4), m=2, W=1, H=1, ws=1, sax_bits=3, leaf_capacity=8)
    held = build_usi(_manual(wide, [[0, 1], [2, 3]], [[1, 1], [2, 3]]), wide)
    assert describe_usi(held)["overflow_leaves"] == 0
    with pytest.raises(ValueError):
        build_usi(single, wide)
    with pytest.raises(ValueError):
        build_usi(single, "cfg")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        node_box(one, -1)
    with pytest.raises(ValueError):
        node_box(one, 99)
    with pytest.raises(ValueError):
        node_box(one, True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        node_lb2(one, np.bool_(False), query)
    rewritten = build_usi(single, cfg)
    rewritten.lower_prefix.dtype = np.bool_
    with pytest.raises(ValueError):
        node_box(rewritten, 0)
    _assert_partition(empty)
    _assert_partition(one)


def test_group_b_sparse_root_and_long_key() -> None:
    cfg = IndexConfig(LengthRange(4, 4), m=2, W=1, H=1, ws=1, sax_bits=3, leaf_capacity=64)
    lower = np.array([[0, 0], [1, 3], [0, 4], [4, 4]], dtype=np.uint8)
    usi = build_usi(_manual(cfg, lower, lower), cfg)
    keys = []
    for envelope_id in range(4):
        keys.append(tuple(int(lower[envelope_id, dim]) >> 2 for dim in range(2)))
    occupied = sorted(set(keys))
    assert occupied == [(0, 0), (0, 1), (1, 1)]
    assert (1, 0) not in occupied
    children = []
    for edge in range(int(usi.child_offsets[0]), int(usi.child_offsets[1])):
        child = int(usi.child_ids[edge])
        prefix = tuple(int(value) for value in usi.lower_prefix[child])
        members = list(iter_descendant_envs(usi, child))
        children.append((prefix, members))
        assert tuple(int(value) for value in usi.depths[child]) == (1, 1)
    assert children == [((0, 0), [0, 1]), ((0, 1), [2]), ((1, 1), [3])]
    assert describe_usi(usi)["root_children"] == 3
    assert usi.child_ids.size == usi.n_nodes - 1
    long_cfg = IndexConfig(LengthRange(512, 512), m=512, W=1, H=1, ws=1, sax_bits=8, leaf_capacity=4)
    long_lower = np.zeros((3, 512), dtype=np.uint8)
    long_lower[1, 0] = 128
    long_lower[2, 200] = 255
    started = time.perf_counter()
    long_tree = build_usi(_manual(long_cfg, long_lower, long_lower), long_cfg)
    elapsed = time.perf_counter() - started
    DIAG["long_key_seconds"] = elapsed
    assert long_tree.numeric_nbytes < 64 * 1024
    assert long_tree.workspace_estimate < 4 * 1024**3
    assert describe_usi(long_tree)["root_children"] <= 3
    assert long_tree.n_nodes < 20
    assert long_tree.child_ids.size < 20
    _assert_partition(usi)
    _assert_partition(long_tree)


def test_group_c_compression_overflow_and_ties() -> None:
    shared = IndexConfig(LengthRange(4, 4), m=1, W=1, H=1, ws=1, sax_bits=3, leaf_capacity=1)
    compressed = build_usi(_manual(shared, [[0], [1]], [[0], [1]]), shared)
    assert describe_usi(compressed)["max_prefix_depth"] == 3
    assert describe_usi(compressed)["leaves"] == 2
    assert describe_usi(compressed)["overflow_leaves"] == 0
    leaves = [node for node in range(compressed.n_nodes) if int(compressed.child_offsets[node]) == int(compressed.child_offsets[node + 1])]
    assert sorted(int(compressed.lower_prefix[node, 0]) for node in leaves) == [0, 1]
    assert all(int(compressed.depths[node, 0]) == 3 for node in leaves)
    same = IndexConfig(LengthRange(4, 4), m=1, W=1, H=1, ws=1, sax_bits=3, leaf_capacity=2)
    lower = np.zeros((17, 1), dtype=np.uint8)
    upper = (np.arange(17, dtype=np.uint8) % 8).reshape(17, 1)
    overflow = build_usi(_manual(same, lower, upper), same)
    stats = describe_usi(overflow)
    assert stats["overflow_leaves"] == 1
    assert stats["max_occupancy"] == 17
    assert stats["envelopes"] == 17
    assert int(overflow.candidate_counts[0]) == 17
    assert list(iter_descendant_envs(overflow, 0)) == list(range(17)) or sorted(iter_descendant_envs(overflow, 0)) == list(range(17))
    tie = IndexConfig(LengthRange(4, 4), m=2, W=1, H=1, ws=1, sax_bits=3, leaf_capacity=1)
    tied = build_usi(_manual(tie, [[0, 0], [1, 1]], [[0, 0], [1, 1]]), tie)
    split_parent = None
    for node in range(tied.n_nodes):
        if int(tied.child_offsets[node + 1]) - int(tied.child_offsets[node]) == 2:
            depths = tied.depths[node]
            if int(depths[0]) == 2 and int(depths[1]) == 2:
                split_parent = node
    assert split_parent is not None
    begin = int(tied.child_offsets[split_parent])
    child = int(tied.child_ids[begin])
    assert int(tied.depths[child, 0]) == 3
    assert int(tied.depths[child, 1]) == 2
    bits1 = IndexConfig(LengthRange(4, 4), m=1, W=1, H=1, ws=1, sax_bits=1, leaf_capacity=1)
    single_bit = build_usi(_manual(bits1, [[0], [0], [0]], [[1], [1], [1]]), bits1)
    assert describe_usi(single_bit)["overflow_leaves"] == 1
    assert describe_usi(single_bit)["max_occupancy"] == 3
    bits8 = IndexConfig(LengthRange(4, 4), m=1, W=1, H=1, ws=1, sax_bits=8, leaf_capacity=1)
    high = build_usi(_manual(bits8, [[0], [1]], [[255], [255]]), bits8)
    assert describe_usi(high)["max_prefix_depth"] == 8
    limit = sys.getrecursionlimit()
    again = build_usi(_manual(bits8, [[0], [255]], [[0], [255]]), bits8)
    assert sys.getrecursionlimit() == limit
    assert describe_usi(again)["leaves"] == 2
    first = build_usi(_manual(shared, [[0], [1]], [[7], [7]]), shared)
    second = build_usi(_manual(shared, [[0], [1]], [[7], [7]]), shared)
    assert first.integrity == second.integrity
    assert first.leaf_env_ids.tobytes() == second.leaf_env_ids.tobytes()
    assert first.lower_prefix.tobytes() == second.lower_prefix.tobytes()
    assert first.depths.tobytes() == second.depths.tobytes()
    _assert_partition(compressed)
    _assert_partition(overflow)


def test_group_d_and_e_upper_prefix_containment() -> None:
    cross = IndexConfig(LengthRange(4, 4), m=1, W=1, H=1, ws=1, sax_bits=3, leaf_capacity=4)
    tree = build_usi(_manual(cross, [[0]], [[7]]), cross)
    child = int(tree.child_ids[0])
    assert int(tree.lower_prefix[child, 0]) == 0
    assert int(tree.depths[child, 0]) == 1
    box = node_box(tree, child)
    assert float(box.lower[0]) == -math.inf
    assert float(box.upper[0]) == math.inf
    rng = np.random.Generator(np.random.PCG64(20261125))
    checks = 0
    for trial in range(100):
        bits = 1 + trial % 8
        segments = (1, 2, 3, 4)[trial % 4]
        capacity = (1, 2, 4, 8)[trial % 4]
        count = 1 + trial % 12
        cfg = IndexConfig(LengthRange(8, 8), m=segments, W=1, H=1, ws=1, sax_bits=bits, leaf_capacity=capacity)
        lower = rng.integers(0, 1 << bits, size=(count, segments), dtype=np.uint8)
        if trial % 5 == 0:
            lower[:] = lower[0]
        extra = rng.integers(0, 1 << bits, size=(count, segments), dtype=np.uint16)
        upper = np.maximum(lower, np.minimum((1 << bits) - 1, lower.astype(np.uint16) + extra)).astype(np.uint8)
        if trial % 7 == 0:
            upper[:, 0] = (1 << bits) - 1
        usi = build_usi(_manual(cfg, lower, upper), cfg)
        _assert_partition(usi)
        checks += _assert_prefixes(usi)
        verify_usi(usi)
    DIAG["artificial_tables"] = 100
    DIAG["artificial_checks"] = checks
    assert checks > 0


def test_group_f_and_g_real_coverage_and_node_bounds() -> None:
    rng = np.random.Generator(np.random.PCG64(20261125))
    failures = 0
    bound_checks = 0
    overshoot = 0
    positive = 0
    maximum = 0.0
    for index in range(60):
        lo = int(4 + index % 3)
        hi = lo if index % 4 == 0 else lo + 1 + index % 3
        segments = (1, 2, 3, lo)[index % 4]
        cfg = IndexConfig(
            LengthRange(lo, hi),
            m=segments,
            W=(1, 2, 3)[index % 3],
            H=(1, 2)[index % 2],
            ws=(1, 2, 3)[index % 3],
            sax_bits=(1, 2, 4, 8)[index % 4],
            leaf_capacity=(1, 2, 4, 16)[index % 4],
        )
        length = int(rng.integers(hi + 1, hi + 8))
        if index % 5 == 0:
            rows = [(1, np.full(length, 1.0))]
        elif index % 5 == 1:
            values = np.full(length, 1.0)
            values[-1] = 1.0000001
            rows = [(1, values), (2, np.linspace(0.0, 1.0, length + 2))]
        elif index % 5 == 2:
            rows = [(1, rng.normal(size=length))]
        else:
            rows = [(1, rng.normal(size=length)), (2, rng.normal(size=length + 1 + index % 3))]
        store = SeriesStore(tuple(SeriesRecord(series_id, np.asarray(values, dtype=np.float64)) for series_id, values in rows))
        blocks = build_blocks(store, cfg)
        envs = build_envelopes(blocks, cfg)
        usi = build_usi(envs, cfg)
        assert usi.envs is envs
        assert usi.certified is False
        _assert_partition(usi)
        positions = {int(usi.leaf_env_ids[pos]): pos for pos in range(usi.n_envelopes)}
        leaf_of = {}
        for node in range(usi.n_nodes):
            if int(usi.child_offsets[node]) != int(usi.child_offsets[node + 1]):
                continue
            for envelope_id in iter_descendant_envs(usi, node):
                assert envelope_id not in leaf_of
                leaf_of[int(envelope_id)] = node
        assert set(leaf_of) == set(range(usi.n_envelopes))
        parents = _parents(usi)
        query = rng.normal(size=lo)
        cache = prepare_query(np.asarray(query, dtype=np.float64), cfg)
        assert node_lb2(usi, 0, cache) == 0.0
        query_lo = [Fraction.from_float(float(value)) for value in cache.box.lower]
        query_hi = [Fraction.from_float(float(value)) for value in cache.box.upper]
        records = {record.id: record for record in store}
        seen_ids: set[tuple[int, int, int]] = set()
        for record in store:
            series_length = len(record.values)
            for length in range(lo, hi + 1):
                for start in range(series_length - length + 1):
                    start0 = (start // cfg.W) * cfg.W
                    length0 = lo + ((length - lo) // cfg.H) * cfg.H
                    row = None
                    for candidate_row in range(envs.n_blocks):
                        if (
                            int(envs.refs[candidate_row, 0]) == record.id
                            and int(envs.refs[candidate_row, 1]) == start0
                            and int(envs.refs[candidate_row, 2]) == length0
                        ):
                            row = candidate_row
                            break
                    if row is None:
                        failures += 1
                        continue
                    envelope_id = row // cfg.ws
                    if envelope_id not in leaf_of or positions[envelope_id] < 0:
                        failures += 1
                        continue
                    identity = (record.id, start, length)
                    if identity in seen_ids:
                        failures += 1
                    seen_ids.add(identity)
                    window = np.empty(length, dtype=np.float64)
                    assert _normalize_into(record.values[start : start + length], window) == 0
                    means = _segment_means(window, cfg.m)
                    node = leaf_of[envelope_id]
                    ancestors = []
                    while node >= 0:
                        ancestors.append(node)
                        node = parents[node]
                    if bound_checks >= 1200 and index % 3 != 0:
                        continue
                    qz = cache.z_by_length[length - lo]
                    real = _real_d2(qz, window)
                    coefficient = Fraction(lo // cfg.m, cfg.m * (lo // cfg.m + 1))
                    for ancestor in ancestors:
                        box = node_box(usi, ancestor)
                        for dim, mean in enumerate(means):
                            left = _extended(float(box.lower[dim]))
                            right = _extended(float(box.upper[dim]))
                            assert left <= mean <= right
                        actual = node_lb2(usi, ancestor, cache)
                        exact = Fraction(0)
                        for dim in range(cfg.m):
                            gap = _exact_gap(
                                query_lo[dim],
                                query_hi[dim],
                                _extended(float(box.lower[dim])),
                                _extended(float(box.upper[dim])),
                            )
                            exact += gap * gap
                        exact *= coefficient
                        observed = Fraction.from_float(float(actual))
                        bound_checks += 1
                        if not (Fraction(0) <= observed <= exact <= real):
                            overshoot += 1
                        assert Fraction(0) <= observed <= exact <= real
                        if actual > 0.0:
                            positive += 1
                            if actual > maximum:
                                maximum = float(actual)
        expected = 0
        for record in store:
            series_length = len(record.values)
            for length in range(lo, hi + 1):
                expected += max(0, series_length - length + 1)
        if len(seen_ids) != expected:
            failures += abs(expected - len(seen_ids))
        del records
    separated = IndexConfig(LengthRange(8, 8), m=2, W=1, H=1, ws=1, sax_bits=4, leaf_capacity=4)
    left = np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 6.0], dtype=np.float64)
    right = np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 7.0], dtype=np.float64)
    store = SeriesStore((SeriesRecord(1, left), SeriesRecord(2, right)))
    envs = build_envelopes(build_blocks(store, separated), separated)
    usi = build_usi(envs, separated)
    cache = prepare_query(np.array([8.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]), separated)
    assert node_lb2(usi, 0, cache) == 0.0
    found_positive = False
    for node in range(usi.n_nodes):
        value = node_lb2(usi, node, cache)
        if value > 0.0:
            found_positive = True
            positive += 1
            if value > maximum:
                maximum = float(value)
        window = left
        qz = cache.z_by_length[0]
        scratch = np.empty(8, dtype=np.float64)
        assert _normalize_into(window, scratch) == 0
        real = _real_d2(qz, scratch)
        box = node_box(usi, node)
        coefficient = Fraction(8 // 2, 2 * (8 // 2 + 1))
        query_lo = [Fraction.from_float(float(item)) for item in cache.box.lower]
        query_hi = [Fraction.from_float(float(item)) for item in cache.box.upper]
        exact = Fraction(0)
        for dim in range(2):
            gap = _exact_gap(query_lo[dim], query_hi[dim], _extended(float(box.lower[dim])), _extended(float(box.upper[dim])))
            exact += gap * gap
        exact *= coefficient
        observed = Fraction.from_float(float(value))
        bound_checks += 1
        if not (Fraction(0) <= observed <= exact <= real):
            overshoot += 1
        assert Fraction(0) <= observed <= exact <= real
    assert found_positive
    DIAG["real_workloads"] = 60
    DIAG["coverage_failures"] = failures
    DIAG["bound_checks"] = bound_checks
    DIAG["bound_overshoot"] = overshoot
    DIAG["positive_node_lb"] = positive
    DIAG["max_node_lb"] = maximum
    assert failures == 0
    assert overshoot == 0
    assert bound_checks >= 1000
    assert positive >= 1
    assert maximum > 0.0


def test_group_h_uses_stored_breakpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = IndexConfig(LengthRange(4, 4), m=1, W=1, H=1, ws=1, sax_bits=8, leaf_capacity=2)
    usi = build_usi(_manual(cfg, [[0], [255]], [[255], [255]]), cfg)
    saved = usi.envs.breakpoint_sha256
    foreign = _manual(cfg, [[1]], [[1]])

    def fail_breakpoints(_bits: int) -> np.ndarray:
        raise RuntimeError("breakpoints must come from the stored table")

    monkeypatch.setattr(sax_module, "make_breakpoints", fail_breakpoints)
    box = node_box(usi, int(usi.child_ids[0]))
    assert math.isinf(float(box.upper[0])) and float(box.upper[0]) > 0.0
    query = prepare_query(np.array([1.0, 0.0, 0.0, -1.0]), cfg)
    assert node_lb2(usi, 0, query) == 0.0
    assert node_lb2(usi, int(usi.child_ids[0]), query) >= 0.0
    object.__setattr__(usi.envs, "breakpoint_sha256", "cd" * 32)
    with pytest.raises(ValueError):
        node_box(usi, 0)
    object.__setattr__(usi.envs, "breakpoint_sha256", saved)
    object.__setattr__(foreign, "breakpoint_sha256", "cd" * 32)
    with pytest.raises(ValueError):
        build_usi(foreign, cfg)


def test_group_i_rejects_corrupt_trees() -> None:
    cfg = IndexConfig(LengthRange(4, 4), m=2, W=1, H=1, ws=1, sax_bits=3, leaf_capacity=1)
    table = _manual(cfg, [[0, 0], [1, 1], [4, 2]], [[7, 7], [1, 1], [4, 5]])
    usi = build_usi(table, cfg)
    query = prepare_query(np.ones(4), cfg)
    forged = build_usi(table, cfg)
    assert forged.certified is False
    assert node_lb2(forged, 0, query) == 0.0

    def lock(values: np.ndarray) -> np.ndarray:
        return np.frombuffer(np.array(values).tobytes(), dtype=values.dtype).reshape(values.shape)

    duplicate = build_usi(table, cfg)
    copied = np.array(duplicate.leaf_env_ids)
    copied[:] = 0
    duplicate.leaf_env_ids = lock(copied)
    duplicate.integrity = usi_module._integrity_of(duplicate)
    with pytest.raises(ValueError):
        node_lb2(duplicate, 0, query)
    missing = build_usi(table, cfg)
    copied = np.array(missing.leaf_env_ids)
    copied[-1] = copied[0]
    missing.leaf_env_ids = lock(copied)
    missing.integrity = usi_module._integrity_of(missing)
    with pytest.raises(ValueError):
        verify_usi(missing)
    offsets = build_usi(table, cfg)
    bad_offsets = np.array(offsets.child_offsets)
    bad_offsets[-1] = 0
    offsets.child_offsets = lock(bad_offsets)
    with pytest.raises(ValueError):
        verify_usi(offsets)
    cycle = build_usi(table, cfg)
    if cycle.child_ids.size:
        bad_ids = np.array(cycle.child_ids)
        bad_ids[0] = 0
        cycle.child_ids = lock(bad_ids)
        cycle.integrity = usi_module._integrity_of(cycle)
        with pytest.raises(ValueError):
            node_box(cycle, 0)
    counts = build_usi(table, cfg)
    bad_counts = np.array(counts.candidate_counts)
    bad_counts[0] = 0
    counts.candidate_counts = lock(bad_counts)
    counts.integrity = usi_module._integrity_of(counts)
    with pytest.raises(ValueError):
        verify_usi(counts)
    lower = build_usi(table, cfg)
    bad_lower = np.array(lower.lower_prefix)
    bad_lower[0, 0] = 1
    lower.lower_prefix = lock(bad_lower)
    lower.integrity = usi_module._integrity_of(lower)
    with pytest.raises(ValueError):
        verify_usi(lower)
    upper = build_usi(table, cfg)
    bad_upper = np.array(upper.upper_prefix)
    if upper.n_nodes > 1:
        bad_upper[1, 0] = np.uint8(int(bad_upper[1, 0]) ^ 1)
    upper.upper_prefix = lock(bad_upper)
    upper.integrity = usi_module._integrity_of(upper)
    with pytest.raises(ValueError):
        node_lb2(upper, 0, query)
    typed = build_usi(table, cfg)
    typed.depths.dtype = np.bool_
    with pytest.raises(ValueError):
        node_lb2(typed, 0, query)
    shaped = build_usi(table, cfg)
    shaped.lower_prefix.shape = (shaped.lower_prefix.size,)
    with pytest.raises(ValueError):
        node_box(shaped, 0)
    digest = build_usi(table, cfg)
    object.__setattr__(digest.envs, "breakpoint_sha256", "11" * 32)
    with pytest.raises(ValueError):
        node_lb2(digest, 1 if digest.n_nodes > 1 else 0, query)


def test_group_j_and_k_are_deterministic_and_compact(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = IndexConfig(LengthRange(8, 10), m=3, W=2, H=2, ws=2, sax_bits=4, leaf_capacity=2)
    store = SeriesStore(
        (
            SeriesRecord(1, np.random.Generator(np.random.PCG64(7)).normal(size=16)),
            SeriesRecord(2, np.random.Generator(np.random.PCG64(8)).normal(size=18)),
        )
    )
    envs = build_envelopes(build_blocks(store, cfg), cfg)
    first = build_usi(envs, cfg)
    second = build_usi(envs, cfg)
    assert first.integrity == second.integrity
    assert first.n_nodes == second.n_nodes
    for name in (
        "lower_prefix",
        "upper_prefix",
        "depths",
        "child_offsets",
        "child_ids",
        "env_begin",
        "env_end",
        "candidate_counts",
        "overflow",
        "leaf_env_ids",
    ):
        assert getattr(first, name).tobytes() == getattr(second, name).tobytes()
        assert getattr(first, name).flags.writeable is False
    assert first.envs is envs and second.envs is envs
    assert first.envs.refs is envs.refs
    assert not hasattr(first, "descendants")
    payload = sum(int(getattr(first, name).nbytes) for name in (
        "lower_prefix",
        "upper_prefix",
        "depths",
        "child_offsets",
        "child_ids",
        "env_begin",
        "env_end",
        "candidate_counts",
        "overflow",
        "leaf_env_ids",
    ))
    assert first.numeric_nbytes == payload
    monkeypatch.setattr(usi_module, "_SOFT_BUDGET_BYTES", 1)
    with pytest.raises(MemoryBudgetExceeded):
        build_usi(envs, cfg)


def test_group_l_flat_search_stays_exact_and_flat_index_rejects_usi() -> None:
    assert bounds_module.environment_certified() is False
    store = SeriesStore(
        (
            SeriesRecord(1, np.array([1.0, 1.0, 0.0, 0.0], dtype=np.float64)),
            SeriesRecord(2, np.array([0.0, 0.0, 1.0, 1.0], dtype=np.float64)),
        )
    )
    cfg = IndexConfig(LengthRange(4, 4), m=2, W=1, H=1, ws=1, sax_bits=2)
    query = np.array([1.0, 1.0, 0.0, 0.0], dtype=np.float64)
    reference = canonical_full_sort(store, query, cfg.lengths, 1)
    for method in ("pair", "block", "envelope"):
        result = exact_search(store, build_flat_index(store, cfg, method), query, SearchConfig(k=1, method=method, certified_pruning=True))
        assert result.matches[0].key == reference[0].key
        assert result.stats.pruned_candidates == 0
        assert result.is_exact is True
    with pytest.raises(ValueError, match="usi"):
        exact_search(store, build_flat_index(store, cfg, "pair"), query, SearchConfig(k=1, method="usi"))
    with pytest.raises(ValueError):
        build_flat_index(store, cfg, "usi")
    assert search_module.exact_search is exact_search


def test_development_diagnostic_tree_sizes() -> None:
    cfg = IndexConfig(LengthRange(32, 64), m=8, W=8, H=8, ws=4, sax_bits=8, leaf_capacity=64)
    values = np.random.Generator(np.random.PCG64(20261125)).normal(size=1000)
    store = SeriesStore((SeriesRecord(1, values),))
    envs = build_envelopes(build_blocks(store, cfg), cfg)
    base = {
        "candidates": envs.total_candidates,
        "blocks": envs.n_blocks,
        "envelopes": envs.n_envelopes,
        "envelope_bytes": envs.numeric_nbytes(),
    }
    rows = {}
    for capacity in (4, 16, 64):
        retargeted = IndexConfig(LengthRange(32, 64), m=8, W=8, H=8, ws=4, sax_bits=8, leaf_capacity=capacity)
        copied = EnvelopeTable(
            np.array(envs.refs),
            np.array(envs.block_counts),
            np.array(envs.env_offsets),
            np.array(envs.env_counts),
            np.array(envs.min_lengths),
            np.array(envs.lower_codes),
            np.array(envs.upper_codes),
            np.array(envs.sequential_env_ids),
            np.array(envs.breakpoints),
            retargeted,
            envs.content_fingerprint,
            envs.breakpoint_sha256,
            envs.domain_ok,
            envs.max_abs_z,
            False,
        )
        assert copied.lower_codes.tobytes() == envs.lower_codes.tobytes()
        started = time.perf_counter()
        tree = build_usi(copied, retargeted)
        elapsed = time.perf_counter() - started
        again = build_usi(copied, retargeted)
        assert again.integrity == tree.integrity
        stats = describe_usi(tree)
        query = np.random.Generator(np.random.PCG64(20261126)).normal(size=48)
        cache = prepare_query(query, retargeted)
        sample = [node_lb2(tree, node, cache) for node in range(min(tree.n_nodes, 8))]
        rows[capacity] = {
            "stats": stats,
            "seconds": elapsed,
            "sample_lb": sample,
            "root_lb": node_lb2(tree, 0, cache),
        }
        assert rows[capacity]["root_lb"] == 0.0
    DIAG["diagnostic_base"] = base
    DIAG["diagnostic_rows"] = {
        capacity: {
            "nodes": rows[capacity]["stats"]["nodes"],
            "root_children": rows[capacity]["stats"]["root_children"],
            "leaves": rows[capacity]["stats"]["leaves"],
            "overflow_leaves": rows[capacity]["stats"]["overflow_leaves"],
            "max_occupancy": rows[capacity]["stats"]["max_occupancy"],
            "max_prefix_depth": rows[capacity]["stats"]["max_prefix_depth"],
            "max_path_depth": rows[capacity]["stats"]["max_path_depth"],
            "tree_bytes": rows[capacity]["stats"]["tree_bytes"],
            "combined_bytes": rows[capacity]["stats"]["combined_bytes"],
            "workspace_estimate": rows[capacity]["stats"]["workspace_estimate"],
            "seconds": rows[capacity]["seconds"],
            "root_lb": rows[capacity]["root_lb"],
            "max_sample_lb": max(rows[capacity]["sample_lb"]),
        }
        for capacity in rows
    }
    DIAG["label"] = "DEVELOPMENT_DIAGNOSTIC — NOT FORMAL BENCHMARK"


def test_envelope_identity_is_bound_before_decode() -> None:
    cfg = IndexConfig(LengthRange(4, 4), m=2, W=1, H=1, ws=1, sax_bits=3, leaf_capacity=1)
    table_a = _manual(cfg, [[0, 7]], [[0, 7]])
    table_b = _manual(cfg, [[7, 0]], [[7, 0]])
    query = np.array([1.0, 1.0, 0.0, 0.0], dtype=np.float64)
    cache = prepare_query(query, cfg)
    swapped = build_usi(table_a, cfg)
    swapped.envs = table_b
    for probe in (lambda: node_box(swapped, 1), lambda: node_lb2(swapped, 1, cache), lambda: list(iter_descendant_envs(swapped, 1)), lambda: verify_usi(swapped)):
        with pytest.raises(ValueError):
            probe()
    codes = build_usi(_manual(cfg, [[0, 7]], [[0, 7]]), cfg)
    object.__setattr__(codes.envs, "lower_codes", table_b.lower_codes)
    with pytest.raises(ValueError):
        node_box(codes, 1)
    breaks = build_usi(_manual(cfg, [[0, 7]], [[0, 7]]), cfg)
    foreign = np.array(breaks.envs.breakpoints, copy=True)
    foreign[1] = 0.25
    object.__setattr__(breaks.envs, "breakpoints", foreign)
    with pytest.raises(ValueError):
        verify_usi(breaks)
    paired = build_usi(_manual(cfg, [[0, 7]], [[0, 7]]), cfg)
    paired.envs = table_b
    fresh = usi_module._integrity_of(paired)
    paired.integrity = fresh
    with pytest.raises(ValueError):
        verify_usi(paired)
    rewritten = build_usi(_manual(cfg, [[0, 7]], [[0, 7]]), cfg)
    rewritten.envs.lower_codes.dtype = np.bool_
    for probe in (lambda: node_box(rewritten, 1), lambda: verify_usi(rewritten)):
        with pytest.raises(ValueError):
            probe()
