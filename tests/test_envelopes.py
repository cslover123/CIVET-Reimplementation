"""INDEX-003 compact envelopes, decoded boxes, and fail-closed bounds.

These tests build real block tables for containment and lower bounds.
Artificial tables are used only for sort order, code indexing, budget, and
the explicit provenance counterexample. ``environment_certified()`` stays
false. A heap double with ``certified=True`` is not production pruning.
"""

from __future__ import annotations

import gc
import hashlib
import importlib.util
import math
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest
from numba import get_num_threads

import civet
import civet.bounds as bounds_module
import civet.envelopes as envelopes_module
from civet.blocks import BlockTable, build_blocks, iter_block_ids
from civet.bounds import (
    BoundBox,
    DecodedBox,
    box_lb2,
    can_prune,
    decoded_box_lb2,
    environment_certified,
    pair_lb2,
)
from civet.data import candidate_count
from civet.distance import distance_ed, normalize, upper_d2
from civet.envelopes import EnvelopeTable, build_envelopes, envelope_box
from civet.sax import encode
from civet.types import (
    INT64_MAX,
    INT64_MIN,
    IndexConfig,
    LengthRange,
    Match,
    MemoryBudgetExceeded,
    QueryCache,
    SeriesRecord,
    SeriesStore,
)
from civet.upaa import prepare_query

_SUPPORT_NAME = "civet_support_sort"
if _SUPPORT_NAME not in sys.modules:
    _support_path = Path(__file__).with_name("support_sort.py")
    _support_spec = importlib.util.spec_from_file_location(_SUPPORT_NAME, _support_path)
    assert _support_spec is not None and _support_spec.loader is not None
    _support = importlib.util.module_from_spec(_support_spec)
    sys.modules[_SUPPORT_NAME] = _support
    _support_spec.loader.exec_module(_support)
canonical_full_sort = sys.modules[_SUPPORT_NAME].canonical_full_sort

DIAG = {
    "workloads": 0,
    "blocks": 0,
    "envelopes": 0,
    "candidates": 0,
    "missing": 0,
    "duplicate": 0,
    "invalid": 0,
    "block_count_mismatch": 0,
    "envelope_count_mismatch": 0,
    "sort_failures": 0,
    "containment_envelopes": 0,
    "containment_blocks": 0,
    "containment_members": 0,
    "containment_segments": 0,
    "containment_failures": 0,
    "lb_calls": 0,
    "lb_members": 0,
    "lb_overshoot": 0,
    "lb_max": 0.0,
    "positive_lb": 0,
    "prune_workloads": 0,
    "prune_decisions": 0,
    "pruned_envelopes": 0,
    "pruned_candidates": 0,
    "exact_scored": 0,
    "accounting_mismatch": 0,
    "parity_failures": 0,
    "uncertified_pruned": 0,
    "positive_prune": 0,
    "fixture_a": {},
    "fixture_c_sequential": [],
    "fixture_c_first_ref_order": [],
    "sha256": "",
    "diag_c": 0,
    "diag_b": 0,
    "diag_e": 0,
    "diag_block_nbytes": 0,
    "diag_env_nbytes": 0,
    "diag_break_nbytes": 0,
    "diag_estimate": 0,
    "diag_first_s": 0.0,
    "diag_warm_s": 0.0,
}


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


def _store(rows: list[tuple[int, np.ndarray]]) -> SeriesStore:
    return SeriesStore(tuple(SeriesRecord(series_id, np.asarray(values, dtype=np.float64)) for series_id, values in rows))


def _legal(store: SeriesStore, cfg: IndexConfig) -> list[tuple[int, int, int]]:
    found: list[tuple[int, int, int]] = []
    for record in store:
        length_n = len(record.values)
        for length in range(cfg.lengths.lo, cfg.lengths.hi + 1):
            for start in range(max(0, length_n - length + 1)):
                found.append((record.id, start, length))
    return found


def _record(store: SeriesStore, series_id: int) -> SeriesRecord:
    for record in store:
        if record.id == series_id:
            return record
    raise AssertionError(series_id)


def _string_key(lower_codes: np.ndarray, upper_codes: np.ndarray, bits: int) -> bytes:
    symbols: list[int] = []
    for left, right in zip(lower_codes, upper_codes, strict=True):
        symbols.append(int(left))
        symbols.append(int(right))
    rendered = [format(code, f"0{bits}b") for code in symbols]
    bitstring = "".join("".join(text[bit] for text in rendered) for bit in range(bits))
    width = (len(bitstring) + 7) // 8
    return int(bitstring, 2).to_bytes(width, "big")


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


def _artificial(
    refs: list[list[int]],
    counts: list[int],
    lower: list[list[float]],
    upper: list[list[float]],
    cfg: IndexConfig,
    max_abs: float,
) -> BlockTable:
    return BlockTable(
        np.asarray(refs, dtype=np.int64),
        np.asarray(counts, dtype=np.int64),
        np.asarray(lower, dtype=np.float64),
        np.asarray(upper, dtype=np.float64),
        cfg,
        "ab" * 32,
        max_abs <= 32.0,
        max_abs,
        False,
    )


def _rows(values: np.ndarray) -> list[list[int]]:
    return [[int(item) for item in row] for row in values]


def test_group_a_shapes_cover_empty_and_tail_groups() -> None:
    empty = build_envelopes(
        build_blocks(SeriesStore(()), IndexConfig(LengthRange(4, 4), m=1, sax_bits=1)),
        IndexConfig(LengthRange(4, 4), m=1, sax_bits=1),
    )
    assert empty.n_blocks == 0 and empty.n_envelopes == 0 and empty.total_candidates == 0
    assert empty.env_offsets.shape == (1,) and int(empty.env_offsets[0]) == 0
    assert empty.lower_codes.shape == (0, 1) and empty.breakpoints.shape == (3,)
    assert empty.certified is False
    with pytest.raises(ValueError):
        envelope_box(empty, 0)
    short = build_envelopes(
        build_blocks(_store([(1, np.ones(3))]), IndexConfig(LengthRange(4, 4), m=1)),
        IndexConfig(LengthRange(4, 4), m=1),
    )
    assert short.n_envelopes == 0
    one = _store([(4, np.arange(6, dtype=np.float64))])
    for bits, segments, width, height, ws in (
        (1, 1, 1, 1, 1),
        (2, 4, 2, 1, 99),
        (8, 4, 3, 2, 2),
    ):
        cfg = IndexConfig(LengthRange(4, 6), m=segments, W=width, H=height, ws=ws, sax_bits=bits)
        blocks = build_blocks(one, cfg)
        before = blocks.lower.tobytes()
        envs = build_envelopes(blocks, cfg)
        assert blocks.lower.tobytes() == before
        assert envs.n_blocks == blocks.refs.shape[0]
        if envs.n_blocks:
            assert envs.n_envelopes == (envs.n_blocks + ws - 1) // ws
            assert int(envs.env_offsets[-1]) == envs.n_blocks
            assert envs.lower_codes.dtype == np.uint8
        assert envs.breakpoints.shape == (2**bits + 1,)
        assert hashlib.sha256(envs.breakpoints.tobytes(order="C")).hexdigest() == envs.breakpoint_sha256
        for name in (
            "refs",
            "block_counts",
            "env_offsets",
            "env_counts",
            "min_lengths",
            "lower_codes",
            "upper_codes",
            "sequential_env_ids",
            "breakpoints",
        ):
            array = getattr(envs, name)
            assert array.flags.c_contiguous and not array.flags.writeable
            with pytest.raises(ValueError):
                array.setflags(write=True)
    exact = IndexConfig(LengthRange(4, 4), m=1, W=4, H=1, ws=2, sax_bits=1)
    blocks = build_blocks(_store([(1, np.arange(8, dtype=np.float64))]), exact)
    envs = build_envelopes(blocks, exact)
    assert envs.n_blocks == 2
    assert exact.ws == 2 and envs.n_blocks % exact.ws == 0
    assert envs.n_envelopes == envs.n_blocks // exact.ws
    assert [int(value) for value in envs.env_offsets] == [0, 2]
    wide = IndexConfig(LengthRange(4, 4), m=4, W=1, H=1, ws=1_000_000, sax_bits=8)
    wide_blocks = build_blocks(_store([(1, np.arange(4, dtype=np.float64))]), wide)
    wide_envs = build_envelopes(wide_blocks, wide)
    assert wide_envs.n_blocks == 1 and wide_envs.n_envelopes == 1
    assert [int(value) for value in wide_envs.env_offsets] == [0, 1]
    assert "envelopes" not in civet.__all__
    assert get_num_threads() == 1


def test_group_b_hand_fixtures_match_the_grouped_counts() -> None:
    cfg = IndexConfig(LengthRange(3, 5), m=3, W=2, H=2, ws=2, sax_bits=2)
    store = _store([(7, np.ones(7))])
    blocks = build_blocks(store, cfg)
    envs = build_envelopes(blocks, cfg)
    DIAG["fixture_a"] = {
        "C": envs.total_candidates,
        "B": envs.n_blocks,
        "E": envs.n_envelopes,
        "refs": _rows(envs.refs),
        "block_counts": [int(value) for value in envs.block_counts],
        "env_offsets": [int(value) for value in envs.env_offsets],
        "env_counts": [int(value) for value in envs.env_counts],
        "min_lengths": [int(value) for value in envs.min_lengths],
        "lower_codes": _rows(envs.lower_codes),
        "upper_codes": _rows(envs.upper_codes),
        "sequential_env_ids": [int(value) for value in envs.sequential_env_ids],
    }
    assert DIAG["fixture_a"]["C"] == 12
    assert DIAG["fixture_a"]["B"] == 5 and DIAG["fixture_a"]["E"] == 3
    assert DIAG["fixture_a"]["refs"] == [[7, 0, 3], [7, 0, 5], [7, 2, 3], [7, 2, 5], [7, 4, 3]]
    assert DIAG["fixture_a"]["block_counts"] == [4, 2, 4, 1, 1]
    assert DIAG["fixture_a"]["env_offsets"] == [0, 2, 4, 5]
    assert DIAG["fixture_a"]["env_counts"] == [6, 5, 1]
    assert DIAG["fixture_a"]["min_lengths"] == [3, 3, 3]
    assert DIAG["fixture_a"]["lower_codes"] == [[2, 2, 2], [2, 2, 2], [2, 2, 2]]
    assert DIAG["fixture_a"]["upper_codes"] == [[2, 2, 2], [2, 2, 2], [2, 2, 2]]
    assert DIAG["fixture_a"]["sequential_env_ids"] == [0, 1, 2]
    box = envelope_box(envs, 0)
    assert float(box.lower[0]) == 0.0
    assert float(box.upper[0]) == float(envs.breakpoints[3])
    assert math.isfinite(float(box.upper[0]))
    listed = [
        item.as_tuple()
        for row in range(envs.n_blocks)
        for item in iter_block_ids(envs.refs[row], store, cfg)
    ]
    assert len(listed) == len(set(listed)) == candidate_count(store, cfg.lengths) == 12

    positive_cfg = IndexConfig(LengthRange(4, 4), m=2, W=1, H=1, ws=1, sax_bits=1)
    positive_store = _store([(1, np.array([0.0, 0.0, 1.0, 1.0]))])
    positive = build_envelopes(build_blocks(positive_store, positive_cfg), positive_cfg)
    decoded = envelope_box(positive, 0)
    assert math.isinf(float(decoded.lower[0])) and float(decoded.lower[0]) < 0.0
    assert math.isinf(float(decoded.upper[1])) and float(decoded.upper[1]) > 0.0
    query = np.array([1.0, 1.0, 0.0, 0.0])
    cache = prepare_query(query, positive_cfg)
    bound = decoded_box_lb2(cache, decoded, int(positive.min_lengths[0]), 2)
    assert math.isfinite(bound) and bound > 0.0
    real = _real_d2(cache.z_by_length[0], normalize(positive_store[0].values))
    assert Fraction(0) < Fraction.from_float(bound) <= real
    assert can_prune(bound, DecisionDouble([0.0], 1, False)) is False
    assert environment_certified() is False


def test_group_c_sort_trap_keeps_signed_ids_and_minimum_refs() -> None:
    cfg = IndexConfig(LengthRange(4, 4), m=1, W=4, H=1, ws=2, sax_bits=1)
    blocks = _artificial(
        [
            [INT64_MIN, 0, 4],
            [INT64_MIN, 4, 4],
            [INT64_MAX, 0, 4],
            [INT64_MAX, 4, 4],
        ],
        [1, 1, 1, 1],
        [[1.0], [0.0], [-1.0], [0.0]],
        [[1.0], [0.0], [-1.0], [0.0]],
        cfg,
        1.0,
    )
    envs = build_envelopes(blocks, cfg)
    assert _rows(envs.refs) == [
        [INT64_MAX, 0, 4],
        [INT64_MIN, 0, 4],
        [INT64_MIN, 4, 4],
        [INT64_MAX, 4, 4],
    ]
    first_refs = [_rows(envs.refs)[int(envs.env_offsets[item])] for item in range(envs.n_envelopes)]
    minimum_refs = []
    for envelope_id in range(envs.n_envelopes):
        begin = int(envs.env_offsets[envelope_id])
        end = int(envs.env_offsets[envelope_id + 1])
        minimum_refs.append(min(_rows(envs.refs)[begin:end]))
    wrong = [index for index, _ref in sorted(enumerate(first_refs), key=lambda item: item[1])]
    right = [int(value) for value in envs.sequential_env_ids]
    DIAG["fixture_c_sequential"] = right
    DIAG["fixture_c_first_ref_order"] = wrong
    assert first_refs[0] != minimum_refs[0]
    assert wrong == [1, 0]
    assert right == [0, 1]
    assert sorted(right) == [0, 1]

    cross_cfg = IndexConfig(LengthRange(4, 4), m=2, W=4, H=1, ws=4, sax_bits=2)
    cross_store = _store([(-5, np.ones(8)), (3, np.ones(8))])
    cross = build_envelopes(build_blocks(cross_store, cross_cfg), cross_cfg)
    assert cross.n_envelopes == 1 and cross.n_blocks == 4
    assert [row[0] for row in _rows(cross.refs)] == [-5, -5, 3, 3]
    owners = {
        item.series_id
        for row in range(cross.n_blocks)
        for item in iter_block_ids(cross.refs[row], cross_store, cross_cfg)
    }
    assert owners == {-5, 3}
    per_block = [
        {item.series_id for item in iter_block_ids(cross.refs[row], cross_store, cross_cfg)}
        for row in range(cross.n_blocks)
    ]
    assert per_block == [{-5}, {-5}, {3}, {3}]


def test_group_d_e_g_random_partition_containment_and_bounds() -> None:
    rng = np.random.Generator(np.random.PCG64(20261125))
    local_segments = 0
    local_members = 0
    positive_cfg = IndexConfig(LengthRange(4, 4), m=2, W=1, H=1, ws=1, sax_bits=1)
    positive_store = _store([(1, np.array([0.0, 0.0, 1.0, 1.0]))])
    positive_blocks = build_blocks(positive_store, positive_cfg)
    positive_envs = build_envelopes(positive_blocks, positive_cfg)
    _check_partition(positive_store, positive_cfg, positive_blocks, positive_envs, _legal(positive_store, positive_cfg))
    _check_sort(positive_blocks, positive_envs)
    added_segments, added_members = _check_coverage_and_bounds(
        positive_store,
        positive_cfg,
        positive_blocks,
        positive_envs,
    )
    local_segments += added_segments
    local_members += added_members
    positive_cache = prepare_query(np.array([1.0, 1.0, 0.0, 0.0]), positive_cfg)
    positive_bound = decoded_box_lb2(
        positive_cache,
        envelope_box(positive_envs, 0),
        int(positive_envs.min_lengths[0]),
        2,
    )
    assert math.isfinite(positive_bound) and positive_bound > 0.0
    DIAG["positive_lb"] += 1
    DIAG["lb_calls"] += 1
    for index in range(100):
        lo = 4
        hi = lo + (index % 3)
        segments = 1 + (index % lo)
        cfg = IndexConfig(
            LengthRange(lo, hi),
            m=segments,
            W=1 + (index % 4),
            H=1 + (index % 3),
            ws=1 + (index % 5),
            sax_bits=1 + (index % 8),
        )
        if index % 11 == 0:
            left = np.ones(14 + (index % 5))
            right = np.full(12 + (index % 4), -0.0)
        else:
            left = rng.normal(size=14 + (index % 6))
            right = rng.normal(size=12 + (index % 5))
        store = _store([(-8 - (index % 3), left), (2 + (index % 4), right)])
        legal = _legal(store, cfg)
        blocks = build_blocks(store, cfg)
        envs = build_envelopes(blocks, cfg)
        _check_partition(store, cfg, blocks, envs, legal)
        _check_sort(blocks, envs)
        added_segments, added_members = _check_coverage_and_bounds(store, cfg, blocks, envs)
        local_segments += added_segments
        local_members += added_members
    assert DIAG["workloads"] >= 100
    assert local_segments >= 1000 and local_members >= 1000
    assert DIAG["missing"] == DIAG["duplicate"] == DIAG["invalid"] == 0
    assert DIAG["block_count_mismatch"] == DIAG["envelope_count_mismatch"] == 0
    assert DIAG["sort_failures"] == DIAG["containment_failures"] == DIAG["lb_overshoot"] == 0
    assert DIAG["positive_lb"] >= 1
    assert environment_certified() is False


def _check_partition(store, cfg, blocks, envs, legal: list[tuple[int, int, int]]) -> None:
    listed: list[tuple[int, int, int]] = []
    for row in range(envs.n_blocks):
        members = [item.as_tuple() for item in iter_block_ids(envs.refs[row], store, cfg)]
        if len(members) != int(envs.block_counts[row]):
            DIAG["block_count_mismatch"] += 1
        listed.extend(members)
    if len(listed) != len(set(listed)):
        DIAG["duplicate"] += len(listed) - len(set(listed))
    missing = set(legal) - set(listed)
    extra = set(listed) - set(legal)
    DIAG["missing"] += len(missing)
    DIAG["invalid"] += len(extra)
    if sum(int(value) for value in envs.env_counts) != len(legal) or envs.total_candidates != candidate_count(store, cfg.lengths):
        DIAG["envelope_count_mismatch"] += 1
    for envelope_id in range(envs.n_envelopes):
        begin = int(envs.env_offsets[envelope_id])
        end = int(envs.env_offsets[envelope_id + 1])
        lengths = [
            item.length
            for row in range(begin, end)
            for item in iter_block_ids(envs.refs[row], store, cfg)
        ]
        if not lengths or min(lengths) != int(envs.min_lengths[envelope_id]):
            DIAG["envelope_count_mismatch"] += 1
        if sum(int(envs.block_counts[row]) for row in range(begin, end)) != int(envs.env_counts[envelope_id]):
            DIAG["envelope_count_mismatch"] += 1
    covered = list(range(envs.n_blocks))
    grouped = [
        row
        for envelope_id in range(envs.n_envelopes)
        for row in range(int(envs.env_offsets[envelope_id]), int(envs.env_offsets[envelope_id + 1]))
    ]
    assert grouped == covered
    DIAG["workloads"] += 1
    DIAG["blocks"] += envs.n_blocks
    DIAG["envelopes"] += envs.n_envelopes
    DIAG["candidates"] += len(legal)
    assert blocks.refs.shape[0] == envs.n_blocks


def _check_sort(blocks: BlockTable, envs: EnvelopeTable) -> None:
    breaks = envs.breakpoints
    bits = envs.cfg.sax_bits
    records = []
    for row in range(blocks.refs.shape[0]):
        lower_codes = encode(np.ascontiguousarray(blocks.lower[row]), breaks)
        upper_codes = encode(np.ascontiguousarray(blocks.upper[row]), breaks)
        key = _string_key(lower_codes, upper_codes, bits)
        ref = tuple(int(value) for value in blocks.refs[row])
        records.append((key, ref))
    forward = [ref for _key, ref in sorted(records)]
    reverse = [ref for _key, ref in sorted(reversed(records))]
    shuffled = list(records)
    np.random.default_rng(20261125).shuffle(shuffled)
    mixed = [ref for _key, ref in sorted(shuffled)]
    actual = [tuple(int(value) for value in row) for row in envs.refs]
    if not forward == reverse == mixed == actual:
        DIAG["sort_failures"] += 1


def _check_coverage_and_bounds(store, cfg, blocks, envs) -> tuple[int, int]:
    lookup = {tuple(int(value) for value in blocks.refs[row]): row for row in range(blocks.refs.shape[0])}
    cache = prepare_query(np.linspace(-0.5, 1.5, cfg.lengths.hi), cfg)
    query_lo = [_extended(value) for value in cache.box.lower]
    query_hi = [_extended(value) for value in cache.box.upper]
    segments_checked = 0
    members_checked = 0
    for envelope_id in range(envs.n_envelopes):
        begin = int(envs.env_offsets[envelope_id])
        end = int(envs.env_offsets[envelope_id + 1])
        source_rows = [lookup[tuple(int(value) for value in envs.refs[row])] for row in range(begin, end)]
        float_lower = np.min(blocks.lower[source_rows], axis=0)
        float_upper = np.max(blocks.upper[source_rows], axis=0)
        expected_lower = encode(np.ascontiguousarray(float_lower), envs.breakpoints)
        expected_upper = encode(np.ascontiguousarray(float_upper), envs.breakpoints)
        if expected_lower.tobytes() != envs.lower_codes[envelope_id].tobytes():
            DIAG["containment_failures"] += 1
        if expected_upper.tobytes() != envs.upper_codes[envelope_id].tobytes():
            DIAG["containment_failures"] += 1
        decoded = envelope_box(envs, envelope_id)
        DIAG["containment_envelopes"] += 1
        for index in range(cfg.m):
            if not (
                float(decoded.lower[index])
                <= float(float_lower[index])
                <= float(float_upper[index])
                <= float(decoded.upper[index])
            ):
                DIAG["containment_failures"] += 1
        bound = decoded_box_lb2(cache, decoded, int(envs.min_lengths[envelope_id]), cfg.m)
        DIAG["lb_calls"] += 1
        if not math.isfinite(bound) or bound < 0.0:
            DIAG["lb_overshoot"] += 1
            continue
        if bound > 0.0:
            DIAG["positive_lb"] += 1
        DIAG["lb_max"] = max(float(DIAG["lb_max"]), float(bound))
        width = int(envs.min_lengths[envelope_id]) // cfg.m
        coefficient = Fraction(width, cfg.m * (width + 1))
        decoded_sum = Fraction(0)
        finite_sum = Fraction(0)
        for index in range(cfg.m):
            decoded_sum += _exact_gap(
                query_lo[index],
                query_hi[index],
                _extended(float(decoded.lower[index])),
                _extended(float(decoded.upper[index])),
            ) ** 2
            finite_sum += _exact_gap(
                query_lo[index],
                query_hi[index],
                _extended(float(float_lower[index])),
                _extended(float(float_upper[index])),
            ) ** 2
        exact_decoded = coefficient * decoded_sum
        exact_finite = coefficient * finite_sum
        if Fraction.from_float(float(bound)) > exact_decoded or exact_decoded > exact_finite:
            DIAG["lb_overshoot"] += 1
        for row in range(begin, end):
            source = source_rows[row - begin]
            DIAG["containment_blocks"] += 1
            for ident in iter_block_ids(envs.refs[row], store, cfg):
                window = _record(store, ident.series_id).values[ident.start : ident.start + ident.length]
                normalized = normalize(window)
                means = _segment_means(normalized, cfg.m)
                DIAG["containment_members"] += 1
                members_checked += 1
                for segment, mean in enumerate(means):
                    DIAG["containment_segments"] += 1
                    segments_checked += 1
                    block_lower = Fraction.from_float(float(blocks.lower[source, segment]))
                    block_upper = Fraction.from_float(float(blocks.upper[source, segment]))
                    envelope_lower = Fraction.from_float(float(float_lower[segment]))
                    envelope_upper = Fraction.from_float(float(float_upper[segment]))
                    if not block_lower <= mean <= block_upper:
                        DIAG["containment_failures"] += 1
                    if not envelope_lower <= mean <= envelope_upper:
                        DIAG["containment_failures"] += 1
                    if not _covers(float(decoded.lower[segment]), float(decoded.upper[segment]), mean):
                        DIAG["containment_failures"] += 1
                z_query = cache.z_by_length[ident.length - cfg.lengths.lo]
                real = _real_d2(z_query, normalized)
                DIAG["lb_members"] += 1
                if not (Fraction(0) <= Fraction.from_float(float(bound)) <= exact_decoded <= exact_finite <= real):
                    DIAG["lb_overshoot"] += 1
    return segments_checked, members_checked


def _covers(lower: float, upper: float, mean: Fraction) -> bool:
    if math.isnan(lower) or math.isnan(upper):
        return False
    if not math.isinf(lower) and Fraction.from_float(lower) > mean:
        return False
    if not math.isinf(upper) and Fraction.from_float(upper) < mean:
        return False
    return True


def test_group_f_decoded_box_rejects_illegal_intervals(monkeypatch: pytest.MonkeyPatch) -> None:
    legal = (
        ([-math.inf], [math.inf]),
        ([-math.inf], [0.0]),
        ([0.0], [math.inf]),
        ([0.0], [0.0]),
        ([-2.0], [3.0]),
        ([-0.0], [0.0]),
    )
    for lower, upper in legal:
        box = DecodedBox(np.array(lower, dtype=np.float64), np.array(upper, dtype=np.float64))
        assert box.lower.flags.writeable is False
    illegal = [
        ([math.inf, math.inf],),
        ([-math.inf, -math.inf],),
        ([math.inf, 0.0],),
        ([0.0, -math.inf],),
        ([2.0, 1.0],),
        ([0.0, math.nan],),
    ]
    for (pair,) in illegal:
        with pytest.raises(ValueError):
            DecodedBox(np.array([pair[0]], dtype=np.float64), np.array([pair[1]], dtype=np.float64))
    with pytest.raises(ValueError):
        DecodedBox(np.array([0], dtype=np.int64), np.array([1], dtype=np.int64))
    with pytest.raises(ValueError):
        DecodedBox(np.array([[0.0, 1.0]]), np.array([[1.0, 2.0]]))
    with pytest.raises(ValueError):
        DecodedBox(np.array([0.0, 1.0]), np.array([1.0]))
    with pytest.raises(ValueError):
        DecodedBox(np.zeros(0), np.zeros(0))
    cache = prepare_query(np.array([0.0, 1.0, 1.0, 0.0]), IndexConfig(LengthRange(4, 4), m=2))
    box = DecodedBox(np.array([0.0, -1.0]), np.array([1.0, 0.0]))
    box.lower.dtype = np.int64

    def fail(*_args, **_kwargs):
        raise AssertionError("decoded kernel entered")

    monkeypatch.setattr(bounds_module, "_down_sum_gap_squares", fail)
    with pytest.raises(ValueError):
        decoded_box_lb2(cache, box, 4, 2)


def test_group_h_finite_bounds_match_and_overflow_stays_closed() -> None:
    finite_lower = np.array([0.0, -1.0])
    finite_upper = np.array([0.5, 0.0])
    cache = prepare_query(np.array([1.0, 0.0, 0.0, 1.0]), IndexConfig(LengthRange(4, 4), m=2))
    finite_box = BoundBox(finite_lower, finite_upper)
    decoded = DecodedBox(finite_lower.copy(), finite_upper.copy())
    assert decoded_box_lb2(cache, decoded, 4, 2) == box_lb2(cache, finite_box, 4, 2)
    left = BoundBox(np.array([0.0]), np.array([1.0]))
    right = BoundBox(np.array([3.0]), np.array([4.0]))
    paired = pair_lb2(left, right, 4, 1)
    assert math.isfinite(paired) and paired > 0.0
    zeros = QueryCache(
        (np.zeros(2),),
        np.zeros((1, 2)),
        np.zeros((1, 2)),
        BoundBox(np.zeros(2), np.zeros(2)),
        LengthRange(2, 2),
    )
    huge = DecodedBox(np.array([1e200, 1e200]), np.array([1e200, 1e200]))
    overflow = decoded_box_lb2(zeros, huge, 2, 2)
    assert overflow == 0.0 and math.isfinite(overflow)
    tiny = np.nextafter(0.0, -1.0)
    subnormal = DecodedBox(np.array([tiny, -0.0]), np.array([-0.0, np.nextafter(0.0, 1.0)]))
    small = decoded_box_lb2(zeros, subnormal, 2, 2)
    assert math.isfinite(small) and small >= 0.0
    assert can_prune(paired, DecisionDouble([0.0], 1, False)) is False
    for bits in range(1, 9):
        cfg = IndexConfig(LengthRange(4, 4), m=1, W=4, H=1, ws=1, sax_bits=bits)
        artificial = _artificial([[3, 0, 4]], [1], [[100.0]], [[100.0]], cfg, 100.0)
        envs = build_envelopes(artificial, cfg)
        assert int(envs.upper_codes[0, 0]) == (1 << bits) - 1
        edge = envelope_box(envs, 0)
        assert float(edge.upper[0]) == math.inf
        assert float(edge.lower[0]) == float(envs.breakpoints[-2])


def test_group_i_simulated_prune_matches_canonical_order() -> None:
    rng = np.random.Generator(np.random.PCG64(20261125))
    covered: set[tuple[int, bool, str]] = set()
    for index in range(30):
        k = (1, 3, 10, 10_000)[index % 4]
        certified = (index // 4) % 2 == 0
        order = ("forward", "reverse", "shuffle")[index % 3]
        covered.add((k, certified, order))
        store = _store(
            [
                (-2, rng.normal(size=16)),
                (5, rng.normal(size=15)),
            ]
        )
        cfg = IndexConfig(LengthRange(4, 6), m=2, W=2, H=1, ws=2, sax_bits=1 + (index % 3))
        _run_prune(store, cfg, rng.normal(size=6), k, order, certified, rng)
    assert {(1, True), (1, False), (3, True), (10, True), (10_000, True)} <= {(item[0], item[1]) for item in covered}
    assert {"forward", "reverse", "shuffle"} <= {item[2] for item in covered}
    positive_store = _store(
        [
            (1, np.array([1.0, 1.0, 0.0, 0.0])),
            (2, np.array([0.0, 0.0, 1.0, 1.0])),
        ]
    )
    positive_cfg = IndexConfig(LengthRange(4, 4), m=2, W=1, H=1, ws=1, sax_bits=1)
    _run_prune(
        positive_store,
        positive_cfg,
        np.array([1.0, 1.0, 0.0, 0.0]),
        1,
        "zero-first",
        True,
        None,
        positive=True,
    )
    _run_prune(
        positive_store,
        positive_cfg,
        np.array([1.0, 1.0, 0.0, 0.0]),
        1,
        "zero-first",
        False,
        None,
    )
    assert DIAG["prune_workloads"] >= 30
    assert DIAG["positive_prune"] >= 1
    assert DIAG["parity_failures"] == DIAG["accounting_mismatch"] == DIAG["uncertified_pruned"] == 0
    assert environment_certified() is False


def _run_prune(store, cfg, query, k, order, certified, rng, positive: bool = False) -> None:
    blocks = build_blocks(store, cfg)
    envs = build_envelopes(blocks, cfg)
    cache = prepare_query(np.asarray(query, dtype=np.float64), cfg)
    reference = canonical_full_sort(store, np.asarray(query, dtype=np.float64), cfg.lengths, k)
    legal_count = len(_legal(store, cfg))
    order_ids = list(range(envs.n_envelopes))
    if order == "reverse":
        order_ids.reverse()
    elif order == "shuffle":
        assert rng is not None
        rng.shuffle(order_ids)
    elif order == "zero-first":
        order_ids.sort(
            key=lambda envelope_id: 0
            if any(item.series_id == 1 for row in range(int(envs.env_offsets[envelope_id]), int(envs.env_offsets[envelope_id + 1])) for item in iter_block_ids(envs.refs[row], store, cfg))
            else 1
        )
    retained: list[tuple[Match, float]] = []
    seen: set[tuple[int, int, int]] = set()
    pruned_envelopes = 0
    pruned_candidates = 0
    evaluated = 0
    for envelope_id in order_ids:
        decoded = envelope_box(envs, envelope_id)
        bound = decoded_box_lb2(cache, decoded, int(envs.min_lengths[envelope_id]), cfg.m)
        view = DecisionDouble([upper for _match, upper in retained], k, certified)
        DIAG["prune_decisions"] += 1
        members = [
            item
            for row in range(int(envs.env_offsets[envelope_id]), int(envs.env_offsets[envelope_id + 1]))
            for item in iter_block_ids(envs.refs[row], store, cfg)
        ]
        assert members
        if can_prune(bound, view):
            pruned_envelopes += 1
            for ident in members:
                identity = ident.as_tuple()
                assert identity not in seen
                seen.add(identity)
                window = _record(store, ident.series_id).values[ident.start : ident.start + ident.length]
                distance = distance_ed(np.asarray(query, dtype=np.float64), window)
                assert retained
                assert all(distance > kept.distance for kept, _upper in retained)
                pruned_candidates += 1
            continue
        evaluated += len(members)
        for ident in members:
            identity = ident.as_tuple()
            assert identity not in seen
            seen.add(identity)
            window = _record(store, ident.series_id).values[ident.start : ident.start + ident.length]
            distance = distance_ed(np.asarray(query, dtype=np.float64), window)
            z_query = cache.z_by_length[ident.length - cfg.lengths.lo]
            upper = upper_d2(z_query, normalize(window))
            retained.append((Match(distance, ident.series_id, ident.start, ident.length), upper))
            retained.sort(key=lambda item: item[0].key)
            del retained[k:]
    got = tuple(item[0].key for item in retained)
    expected = tuple(item.key for item in reference)
    if evaluated + pruned_candidates != legal_count or len(seen) != legal_count:
        DIAG["accounting_mismatch"] += 1
    if got != expected:
        DIAG["parity_failures"] += 1
    assert got == expected
    assert evaluated + pruned_candidates == legal_count
    DIAG["prune_workloads"] += 1
    DIAG["pruned_envelopes"] += pruned_envelopes
    DIAG["pruned_candidates"] += pruned_candidates
    DIAG["exact_scored"] += evaluated
    if not certified:
        DIAG["uncertified_pruned"] += pruned_candidates
        assert pruned_candidates == 0
    if positive:
        assert pruned_envelopes >= 1 and pruned_candidates >= 1
        DIAG["positive_prune"] += 1


def test_group_j_invalid_structure_and_untrusted_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = IndexConfig(LengthRange(4, 4), m=2, W=4, H=1, ws=1, sax_bits=2)
    store = _store([(1, np.arange(8, dtype=np.float64))])
    blocks = build_blocks(store, cfg)
    other = IndexConfig(LengthRange(4, 4), m=2, W=4, H=1, ws=2, sax_bits=2)
    with pytest.raises(ValueError):
        build_envelopes(blocks, other)
    envs = build_envelopes(blocks, cfg)
    with pytest.raises(ValueError):
        envelope_box(envs, True)
    with pytest.raises(ValueError):
        envelope_box(envs, 1.5)
    with pytest.raises(ValueError):
        envelope_box(envs, -1)
    with pytest.raises(ValueError):
        envelope_box(envs, envs.n_envelopes)
    arrays = _copy_envelope(envs)
    arrays["env_offsets"][-1] = int(arrays["env_offsets"][-1]) + 1
    with pytest.raises(ValueError):
        _rebuild(envs, arrays)
    arrays = _copy_envelope(envs)
    if envs.n_envelopes > 1:
        arrays["env_offsets"][1] = int(arrays["env_offsets"][0])
        with pytest.raises(ValueError):
            _rebuild(envs, arrays)
    arrays = _copy_envelope(envs)
    arrays["env_counts"][0] = int(arrays["env_counts"][0]) + 1
    with pytest.raises(ValueError):
        _rebuild(envs, arrays)
    arrays = _copy_envelope(envs)
    arrays["min_lengths"][0] = int(arrays["min_lengths"][0]) + 1
    with pytest.raises(ValueError):
        _rebuild(envs, arrays)
    arrays = _copy_envelope(envs)
    arrays["upper_codes"][0, 0] = 0
    arrays["lower_codes"][0, 0] = 1
    with pytest.raises(ValueError):
        _rebuild(envs, arrays)
    arrays = _copy_envelope(envs)
    arrays["breakpoint_sha256"] = "cd" * 32
    with pytest.raises(ValueError):
        _rebuild(envs, arrays)
    arrays = _copy_envelope(envs)
    arrays["breakpoints"] = np.array([-np.inf, 0.0, np.inf])
    with pytest.raises(ValueError):
        _rebuild(envs, arrays)
    arrays = _copy_envelope(envs)
    with pytest.raises(ValueError):
        EnvelopeTable(
            arrays["refs"],
            arrays["block_counts"],
            arrays["env_offsets"],
            arrays["env_counts"],
            arrays["min_lengths"],
            arrays["lower_codes"],
            arrays["upper_codes"],
            arrays["sequential_env_ids"],
            arrays["breakpoints"],
            arrays["cfg"],
            arrays["content_fingerprint"],
            arrays["breakpoint_sha256"],
            arrays["domain_ok"],
            arrays["max_abs_z"],
            True,
        )
    arrays = _copy_envelope(envs)
    arrays["sequential_env_ids"][0] = 99
    with pytest.raises(ValueError):
        _rebuild(envs, arrays)
    lied = _artificial([[1, 0, 4]], [99], [[0.0, 0.0]], [[1.0, 1.0]], cfg, 1.0)
    untrusted = build_envelopes(lied, cfg)
    assert untrusted.certified is False
    assert untrusted.total_candidates == 99
    assert untrusted.total_candidates != candidate_count(store, cfg.lengths)
    changed = build_blocks(store, cfg)
    changed.lower.dtype = np.int64

    def fail(*_args, **_kwargs):
        raise AssertionError("encode entered")

    monkeypatch.setattr(envelopes_module, "encode", fail)
    with pytest.raises(ValueError):
        build_envelopes(changed, cfg)


def test_audit_rejects_wrong_ws_groups_order_and_range() -> None:
    """The three external counterexamples must raise ValueError, not IndexError."""
    cfg = IndexConfig(LengthRange(3, 5), m=3, W=2, H=2, ws=2, sax_bits=2)
    envs = build_envelopes(build_blocks(_store([(7, np.ones(7))]), cfg), cfg)
    assert envs.n_blocks == 5 and envs.n_envelopes == 3
    assert [int(value) for value in envs.env_offsets] == [0, 2, 4, 5]
    misgrouped = _copy_envelope(envs)
    misgrouped["env_offsets"] = np.array([0, 1, 4, 5], dtype=np.int64)
    misgrouped["env_counts"] = np.array([4, 7, 1], dtype=np.int64)
    with pytest.raises(ValueError, match="fixed ws grouping"):
        _rebuild(envs, misgrouped)
    reordered = _copy_envelope(envs)
    reordered["sequential_env_ids"] = np.array([2, 1, 0], dtype=np.int64)
    with pytest.raises(ValueError, match="minimum full reference"):
        _rebuild(envs, reordered)
    escaped = _copy_envelope(envs)
    escaped["env_offsets"] = np.array([0, 6, 7, 5], dtype=np.int64)
    with pytest.raises(ValueError, match="outside"):
        _rebuild(envs, escaped)


def _copy_envelope(envs: EnvelopeTable) -> dict[str, object]:
    return {
        "refs": np.array(envs.refs),
        "block_counts": np.array(envs.block_counts),
        "env_offsets": np.array(envs.env_offsets),
        "env_counts": np.array(envs.env_counts),
        "min_lengths": np.array(envs.min_lengths),
        "lower_codes": np.array(envs.lower_codes),
        "upper_codes": np.array(envs.upper_codes),
        "sequential_env_ids": np.array(envs.sequential_env_ids),
        "breakpoints": np.array(envs.breakpoints),
        "cfg": envs.cfg,
        "content_fingerprint": envs.content_fingerprint,
        "breakpoint_sha256": envs.breakpoint_sha256,
        "domain_ok": envs.domain_ok,
        "max_abs_z": envs.max_abs_z,
    }


def _rebuild(envs: EnvelopeTable, arrays: dict[str, object]) -> EnvelopeTable:
    del envs
    return EnvelopeTable(
        arrays["refs"],
        arrays["block_counts"],
        arrays["env_offsets"],
        arrays["env_counts"],
        arrays["min_lengths"],
        arrays["lower_codes"],
        arrays["upper_codes"],
        arrays["sequential_env_ids"],
        arrays["breakpoints"],
        arrays["cfg"],
        arrays["content_fingerprint"],
        arrays["breakpoint_sha256"],
        arrays["domain_ok"],
        arrays["max_abs_z"],
        False,
    )


def test_group_k_memory_identity_and_diagnostic() -> None:
    import time

    cfg = IndexConfig(LengthRange(4, 4), m=2, W=2, H=1, ws=2, sax_bits=2)
    store = _store([(1, np.arange(10, dtype=np.float64))])
    blocks = build_blocks(store, cfg)
    before = {name: getattr(blocks, name).tobytes() for name in ("refs", "counts", "lower", "upper")}
    held = sys.getrefcount(blocks)
    first = build_envelopes(blocks, cfg)
    second = build_envelopes(blocks, cfg)
    assert sys.getrefcount(blocks) == held
    assert all(type(item) is not BlockTable for item in gc.get_referents(first))
    assert not any(
        isinstance(item, np.ndarray) and item.dtype == np.float64 and item.ndim == 2
        for item in gc.get_referents(first)
    )
    for name in ("refs", "block_counts", "lower_codes", "upper_codes", "breakpoints", "sequential_env_ids"):
        assert getattr(first, name).tobytes() == getattr(second, name).tobytes()
    assert first.content_fingerprint == blocks.content_fingerprint == second.content_fingerprint
    assert first.breakpoint_sha256 == second.breakpoint_sha256
    assert {name: getattr(blocks, name).tobytes() for name in before} == before
    planned = 32 * first.n_blocks + (32 + 2 * cfg.m) * first.n_envelopes + 8 + 8 * (2**cfg.sax_bits + 1)
    assert first.numeric_nbytes() == planned

    def regenerated(_bits: int) -> np.ndarray:
        raise AssertionError("breakpoints were regenerated")

    original = envelopes_module.make_breakpoints
    envelopes_module.make_breakpoints = regenerated
    try:
        assert math.isfinite(float(envelope_box(first, 0).lower[0])) or math.isinf(float(envelope_box(first, 0).lower[0]))
    finally:
        envelopes_module.make_breakpoints = original
    shifted = np.array(first.breakpoints)
    shifted[1] = np.nextafter(float(shifted[1]), -np.inf)
    other_sha = hashlib.sha256(np.ascontiguousarray(shifted).tobytes(order="C")).hexdigest()
    assert other_sha != first.breakpoint_sha256
    arrays = _copy_envelope(first)
    arrays["breakpoints"] = shifted
    with pytest.raises(ValueError):
        _rebuild(first, arrays)
    with pytest.raises(MemoryBudgetExceeded, match="4294967296") as budget:
        envelopes_module._reject_over_budget(2_000_000, 512, 2_000_000, 8, 0)
    assert "projected" in str(budget.value)
    huge_counts = _artificial([[1, 0, 4]], [2_000_001], [[0.0, 0.0]], [[0.0, 0.0]], cfg, 0.0)

    def fail_empty(*_args, **_kwargs):
        raise AssertionError("array allocated")

    original_empty = np.empty
    np.empty = fail_empty
    try:
        with pytest.raises(MemoryBudgetExceeded):
            build_envelopes(huge_counts, cfg)
    finally:
        np.empty = original_empty

    rng = np.random.Generator(np.random.PCG64(20261125))
    diagnostic_store = _store([(1, rng.normal(size=1000))])
    diagnostic_cfg = IndexConfig(LengthRange(32, 64), m=8, W=8, H=8, ws=4, sax_bits=8)
    started = time.perf_counter()
    diagnostic_blocks = build_blocks(diagnostic_store, diagnostic_cfg)
    diagnostic = build_envelopes(diagnostic_blocks, diagnostic_cfg)
    DIAG["diag_first_s"] = time.perf_counter() - started
    started = time.perf_counter()
    warm_blocks = build_blocks(diagnostic_store, diagnostic_cfg)
    warm = build_envelopes(warm_blocks, diagnostic_cfg)
    DIAG["diag_warm_s"] = time.perf_counter() - started
    block_bytes = diagnostic_blocks.refs.nbytes + diagnostic_blocks.counts.nbytes + diagnostic_blocks.lower.nbytes + diagnostic_blocks.upper.nbytes
    DIAG["diag_c"] = int(sum(int(value) for value in diagnostic_blocks.counts))
    DIAG["diag_b"] = diagnostic.n_blocks
    DIAG["diag_e"] = diagnostic.n_envelopes
    DIAG["diag_block_nbytes"] = block_bytes
    DIAG["diag_env_nbytes"] = diagnostic.numeric_nbytes()
    DIAG["diag_break_nbytes"] = diagnostic.breakpoints.nbytes
    DIAG["diag_estimate"] = envelopes_module._known_workspace_bytes(
        diagnostic.n_blocks,
        8,
        diagnostic.n_envelopes,
        8,
        block_bytes,
    )
    DIAG["sha256"] = diagnostic.breakpoint_sha256
    assert warm.refs.tobytes() == diagnostic.refs.tobytes()
    assert DIAG["diag_c"] == 31449
    assert DIAG["diag_b"] == 600 and DIAG["diag_e"] == 150
    assert DIAG["diag_block_nbytes"] == 96000
    assert DIAG["diag_env_nbytes"] == 28464
    assert diagnostic.certified is False
    assert environment_certified() is False
