"""SAX breakpoints, iSAX prefixes, invSAX keys, and decoded coverage.

A correct symbol is not a distance. ``environment_certified()`` stays false,
and these tests do not build envelopes or a search.
"""

from __future__ import annotations

import hashlib
import math
from fractions import Fraction
from statistics import NormalDist

import numpy as np
import pytest
from numba import get_num_threads
from scipy.stats import norm

from civet.blocks import build_blocks, iter_block_ids
from civet.bounds import environment_certified, gap_interval
from civet.distance import normalize
from civet.sax import (
    _interleave_codes,
    breakpoint_identity,
    decode_prefix,
    encode,
    invsax_key,
    make_breakpoints,
)
from civet.types import IndexConfig, LengthRange, SeriesRecord, SeriesStore
from civet.upaa import prepare_query

DIAG = {
    "breakpoint_checks": 0,
    "neighbor_checks": 0,
    "boundary_failures": 0,
    "prefix_checks": 0,
    "prefix_failures": 0,
    "key_checks": 0,
    "key_failures": 0,
    "containment_dims": 0,
    "containment_failures": 0,
    "real_blocks": 0,
    "real_members": 0,
    "decoded_members": 0,
    "decoded_overshoot": 0,
    "positive_decoded": 0,
    "sha256": {},
}

_NORMAL = NormalDist()


def _store(rows: list[tuple[int, np.ndarray]]) -> SeriesStore:
    return SeriesStore(tuple(SeriesRecord(series_id, values) for series_id, values in rows))


def _reference_key(symbols: list[int], bits: int) -> bytes:
    rendered = [format(int(code), f"0{bits}b") for code in symbols]
    bitstring = "".join("".join(text[bit] for text in rendered) for bit in range(bits))
    width = (len(bitstring) + 7) // 8
    return int(bitstring, 2).to_bytes(width, "big")


def _meaningful_bits(key: bytes, total_bits: int) -> str:
    return format(int.from_bytes(key, "big"), f"0{len(key) * 8}b")[-total_bits:]


def _extended(value: float) -> Fraction | float:
    number = float(value)
    if math.isinf(number):
        return number
    return Fraction.from_float(number)


def _before(left: Fraction | float, right: Fraction | float) -> bool:
    if left == math.inf or right == -math.inf:
        return False
    if left == -math.inf or right == math.inf:
        return True
    return left < right


def _exact_gap(a: Fraction | float, b: Fraction | float, c: Fraction | float, d: Fraction | float) -> Fraction:
    if _before(b, c):
        return c - b  # type: ignore[operator]
    if _before(d, a):
        return a - d  # type: ignore[operator]
    return Fraction(0)


def test_group_a_breakpoint_tables_are_deterministic() -> None:
    versions = {"numpy": np.__version__, "scipy": __import__("scipy").__version__}
    DIAG["versions"] = versions
    for bits in range(1, 9):
        first = make_breakpoints(bits)
        second = make_breakpoints(bits)
        cardinality = 1 << bits
        DIAG["breakpoint_checks"] += 1
        assert first.shape == (cardinality + 1,)
        assert first.dtype == np.float64
        assert first[0] == -np.inf and first[-1] == np.inf
        assert np.isfinite(first[1:-1]).all()
        assert np.all(np.diff(first) > 0)
        assert first[cardinality // 2] == 0.0
        assert first.tobytes() == second.tobytes()
        identity = breakpoint_identity(bits)
        assert identity["sha256"] == hashlib.sha256(first.tobytes()).hexdigest()
        DIAG["sha256"][bits] = identity["sha256"]
        with pytest.raises(ValueError):
            first.setflags(write=True)
        for offset in range(1, cardinality):
            assert abs(float(first[offset]) - _NORMAL.inv_cdf(offset / cardinality)) < 1e-9
    with pytest.raises(ValueError):
        make_breakpoints(True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        make_breakpoints(0)
    with pytest.raises(ValueError):
        make_breakpoints(9)
    with pytest.raises(ValueError):
        make_breakpoints(2.0)  # type: ignore[arg-type]
    one = make_breakpoints(1)
    two = make_breakpoints(2)
    DIAG["breaks_b1"] = [float(value) for value in one]
    DIAG["breaks_b2"] = [float(value) for value in two]
    assert DIAG["breaks_b1"][0] == -math.inf and DIAG["breaks_b1"][1] == 0.0
    assert float(two[2]) == 0.0
    assert abs(float(two[1]) - float(norm.ppf(0.25))) == 0.0
    assert abs(float(two[3]) - float(norm.ppf(0.75))) == 0.0


def test_group_b_breakpoint_neighbors_use_side_right() -> None:
    info = np.finfo(np.float64)
    for bits in range(1, 9):
        table = make_breakpoints(bits)
        for index in range(1, table.size - 1):
            beta = table[index]
            previous = np.nextafter(beta, -np.inf)
            following = np.nextafter(beta, np.inf)
            sample = np.array([previous, beta, following], dtype=np.float64)
            codes = encode(sample, table)
            DIAG["neighbor_checks"] += 3
            expected = (index - 1, index, index)
            if tuple(int(code) for code in codes) != expected:
                DIAG["boundary_failures"] += 1
    assert DIAG["boundary_failures"] == 0
    table = make_breakpoints(8)
    zeros = encode(np.array([-0.0, 0.0], dtype=np.float64), table)
    assert int(zeros[0]) == int(zeros[1])
    DIAG["signed_zero_code"] = int(zeros[0])
    extremes = np.array(
        [info.min, info.max, -1e300, 1e300, -32.0, 32.0, np.nextafter(0.0, 1.0)],
        dtype=np.float64,
    )
    extreme_codes = encode(extremes, table)
    assert int(extreme_codes[0]) == 0
    assert int(extreme_codes[1]) == 255
    assert int(extreme_codes[2]) == 0
    assert int(extreme_codes[3]) == 255
    DIAG["extreme_codes"] = [int(code) for code in extreme_codes]
    empty = encode(np.empty(0, dtype=np.float64), table)
    assert empty.dtype == np.uint8 and empty.shape == (0,) and empty.flags.c_contiguous
    original = np.array([0.0, 1.0], dtype=np.float64)
    before = original.tobytes()
    encode(original, table)
    assert original.tobytes() == before
    with pytest.raises(ValueError):
        encode(np.array([np.nan]), table)
    with pytest.raises(ValueError):
        encode(np.array([np.inf]), table)


def test_group_c_prefix_intervals_cover_their_children() -> None:
    for bits in range(1, 9):
        table = make_breakpoints(bits)
        for depth in range(bits + 1):
            limit = 1 if depth == 0 else 1 << depth
            for prefix in range(limit):
                left, right = decode_prefix(prefix, depth, table)
                shift = bits - depth
                assert left == float(table[prefix << shift])
                assert right == float(table[(prefix + 1) << shift])
                DIAG["prefix_checks"] += 1
                if depth == 0:
                    if (left, right) != (-math.inf, math.inf):
                        DIAG["prefix_failures"] += 1
                if depth:
                    parent_left, parent_right = decode_prefix(prefix >> 1, depth - 1, table)
                    if not (parent_left <= left and right <= parent_right):
                        DIAG["prefix_failures"] += 1
        full = 1 << bits
        assert decode_prefix(0, bits, table) == (float(table[0]), float(table[1]))
        assert decode_prefix(full - 1, bits, table) == (float(table[full - 1]), float(table[full]))
    assert DIAG["prefix_failures"] == 0
    with pytest.raises(ValueError):
        decode_prefix(1, 0, make_breakpoints(3))
    with pytest.raises(ValueError):
        decode_prefix(-1, 2, make_breakpoints(3))
    with pytest.raises(ValueError):
        decode_prefix(4, 2, make_breakpoints(3))
    with pytest.raises(ValueError):
        decode_prefix(0, 4, make_breakpoints(3))
    with pytest.raises(ValueError):
        decode_prefix(True, 1, make_breakpoints(2))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        decode_prefix(1.5, 1, make_breakpoints(2))  # type: ignore[arg-type]


def test_group_d_paper_bit_examples() -> None:
    symbols = [0b011, 0b101, 0b001]
    packed = _reference_key(symbols, 3)
    assert packed == _interleave_codes(symbols, 3)
    assert _meaningful_bits(packed, 9) == "010100111"
    assert packed.hex() == "00a7"
    assert len(packed) == 2
    lower = np.array([0b00, 0b10, 0b00], dtype=np.uint8)
    upper = np.array([0b01, 0b10, 0b01], dtype=np.uint8)
    key = invsax_key(lower, upper, 2)
    assert _meaningful_bits(key, 12) == "001100010001"
    assert key.hex() == "0311"
    assert len(key) == 2
    DIAG["paper_bits"] = ("010100111", "001100010001")
    DIAG["paper_hex"] = (packed.hex(), key.hex())


def test_group_e_long_keys_keep_high_bits() -> None:
    cases = [(1, 1), (1, 3), (3, 3), (8, 1), (8, 8), (16, 8), (512, 8), (8, 7)]
    for segments, bits in cases:
        cardinality = (1 << bits) - 1
        lower = np.zeros(segments, dtype=np.uint8)
        upper = np.full(segments, cardinality, dtype=np.uint8)
        symbols = [value for pair in zip(lower, upper) for value in (int(pair[0]), int(pair[1]))]
        produced = invsax_key(lower, upper, bits)
        assert produced == _reference_key(symbols, bits)
        assert len(produced) == ((2 * segments * bits) + 7) // 8
        DIAG["key_checks"] += 1
        if segments == 8 and bits == 8:
            assert len(produced) == 16
        if segments == 16 and bits == 8:
            assert len(produced) == 32
    changed = np.zeros(8, dtype=np.uint8)
    changed_upper = np.zeros(8, dtype=np.uint8)
    base = invsax_key(changed, changed_upper, 8)
    high = changed.copy()
    high_upper = changed_upper.copy()
    high[0] = 128
    high_upper[0] = 128
    low = changed_upper.copy()
    low[-1] = 1
    assert invsax_key(high, high_upper, 8) != base
    assert invsax_key(changed, low, 8) != base
    assert len(base) == 16
    odd = invsax_key(np.zeros(1, dtype=np.uint8), np.zeros(1, dtype=np.uint8), 3)
    assert odd == b"\x00"
    assert len(odd) == 1


def test_group_f_random_keys_match_the_bit_reference() -> None:
    rng = np.random.Generator(np.random.PCG64(20261125))
    keys: list[bytes] = []
    texts: list[str] = []
    for index in range(100):
        segments = 1 + (index % 6)
        bits = 1 + (index % 8)
        cardinality = 1 << bits
        lower = rng.integers(0, cardinality, size=segments, dtype=np.uint8)
        upper = rng.integers(0, cardinality, size=segments, dtype=np.uint8)
        order = lower <= upper
        lower = np.where(order, lower, upper).astype(np.uint8)
        upper = np.where(order, upper, lower).astype(np.uint8)
        symbols = [value for pair in zip(lower, upper) for value in (int(pair[0]), int(pair[1]))]
        produced = invsax_key(np.ascontiguousarray(lower), np.ascontiguousarray(upper), bits)
        expected = _reference_key(symbols, bits)
        DIAG["key_checks"] += 1
        if produced != expected:
            DIAG["key_failures"] += 1
        keys.append(produced)
        texts.append(_meaningful_bits(produced, 2 * segments * bits))
    assert DIAG["key_failures"] == 0
    same_bits = []
    for index in range(40):
        lower = rng.integers(0, 16, size=5, dtype=np.uint8)
        span = rng.integers(0, 16, size=5, dtype=np.uint8)
        upper = np.maximum(lower, span).astype(np.uint8)
        same_bits.append(invsax_key(lower, upper, 4))
    assert sorted(same_bits) == sorted(same_bits, key=lambda item: int.from_bytes(item, "big"))


def test_group_g_decoded_intervals_cover_finite_boxes() -> None:
    rng = np.random.Generator(np.random.PCG64(20261125))
    checked = 0
    round_index = 0
    per_bits = {bits: 0 for bits in range(1, 9)}
    while checked < 1000:
        bits = 1 + (round_index % 8)
        table = make_breakpoints(bits)
        count = 32
        left = rng.normal(size=count)
        right = left + np.abs(rng.normal(size=count))
        left[0] = right[0] = float(table[1 + (round_index % (table.size - 2))])
        left[1] = -1e300
        right[1] = 1e300
        left[2] = right[2] = -0.0
        codes_lo = encode(np.ascontiguousarray(left), table)
        codes_hi = encode(np.ascontiguousarray(right), table)
        for index in range(count):
            decoded_lo = decode_prefix(int(codes_lo[index]), bits, table)[0]
            decoded_hi = decode_prefix(int(codes_hi[index]), bits, table)[1]
            DIAG["containment_dims"] += 1
            per_bits[bits] += 1
            checked += 1
            if not decoded_lo <= left[index] <= right[index] <= decoded_hi:
                DIAG["containment_failures"] += 1
            if checked >= 1000:
                break
        round_index += 1
    DIAG["containment_by_bits"] = per_bits
    assert checked >= 1000
    assert all(per_bits[bits] > 0 for bits in range(1, 9))
    assert DIAG["containment_failures"] == 0


def test_group_h_real_blocks_keep_their_partition() -> None:
    samples = [
        ([(7, np.arange(7, dtype=np.float64))], LengthRange(3, 5), 3, 2, 2),
        ([( -4, np.ones(8)), (2, np.ones(8))], LengthRange(4, 4), 1, 2, 1),
        ([(1, np.linspace(-1, 1, 20)), (5, np.linspace(1, -1, 18))], LengthRange(4, 8), 4, 3, 2),
        ([(3, np.full(9, 2.0))], LengthRange(4, 6), 2, 4, 2),
        ([(6, np.array([1.0, 1.0, 1.0, 1.0 + 2.0**-40, 2, 2, 2, 3]) )], LengthRange(4, 4), 2, 3, 1),
        ([(-2, np.arange(24, dtype=np.float64))], LengthRange(8, 12), 8, 4, 2),
    ]
    checked_blocks = 0
    for rows, lengths, segments, width, height in samples:
        for bits in (1, 2, 8):
            if segments > lengths.lo:
                continue
            cfg = IndexConfig(lengths, m=segments, W=width, H=height, sax_bits=bits)
            store = _store(rows)
            legal = {
                (record.id, start, length)
                for record in store
                for start in range(len(record.values))
                for length in range(lengths.lo, lengths.hi + 1)
                if start + length <= len(record.values)
            }
            table = build_blocks(store, cfg)
            before_refs = table.refs.tobytes()
            before_counts = table.counts.tobytes()
            table_breaks = make_breakpoints(bits)
            order = []
            if table.refs.shape[0] == 0:
                assert legal == set()
            for block in range(table.refs.shape[0]):
                lower_codes = encode(np.ascontiguousarray(table.lower[block]), table_breaks)
                upper_codes = encode(np.ascontiguousarray(table.upper[block]), table_breaks)
                key = invsax_key(lower_codes, upper_codes, bits)
                for index in range(segments):
                    decoded_lo = decode_prefix(int(lower_codes[index]), bits, table_breaks)[0]
                    decoded_hi = decode_prefix(int(upper_codes[index]), bits, table_breaks)[1]
                    original_lo = float(table.lower[block, index])
                    original_hi = float(table.upper[block, index])
                    if not decoded_lo <= original_lo <= original_hi <= decoded_hi:
                        DIAG["containment_failures"] += 1
                ref = tuple(int(value) for value in table.refs[block])
                order.append((key, ref[0], ref[1], ref[2], block))
                DIAG["real_blocks"] += 1
                checked_blocks += 1
                for ident in iter_block_ids(table.refs[block], store, cfg):
                    DIAG["real_members"] += 1
            listed = [
                item.as_tuple()
                for block in range(table.refs.shape[0])
                for item in iter_block_ids(table.refs[block], store, cfg)
            ]
            assert len(listed) == len(set(listed)) == len(legal)
            assert set(listed) == legal
            assert sum(int(value) for value in table.counts) == len(listed)
            assert table.refs.tobytes() == before_refs
            assert table.counts.tobytes() == before_counts
            _assert_same_sort(order)
            if order and all(item[0] == order[0][0] for item in order):
                assert [item[1:4] for item in sorted(order)] == sorted(item[1:4] for item in order)
    rng = np.random.Generator(np.random.PCG64(20261125))
    for round_index in range(10):
        lo = 4
        hi = 4 + (round_index % 3)
        segments = 1 + (round_index % lo)
        width = 1 + (round_index % 3)
        height = 1 + ((round_index + 1) % 3)
        bits = 1 + (round_index % 8)
        store = _store(
            [
                (-3 - round_index, rng.normal(size=18 + round_index)),
                (4 + round_index, rng.normal(size=16 + (round_index % 5))),
            ]
        )
        lengths = LengthRange(lo, hi)
        cfg = IndexConfig(lengths, m=segments, W=width, H=height, sax_bits=bits)
        legal = {
            (record.id, start, length)
            for record in store
            for length in range(lo, hi + 1)
            for start in range(max(0, len(record.values) - length + 1))
        }
        table = build_blocks(store, cfg)
        breaks = make_breakpoints(bits)
        seen = []
        for block in range(table.refs.shape[0]):
            lower_codes = encode(np.ascontiguousarray(table.lower[block]), breaks)
            upper_codes = encode(np.ascontiguousarray(table.upper[block]), breaks)
            key = invsax_key(lower_codes, upper_codes, bits)
            for index in range(segments):
                decoded_lo = decode_prefix(int(lower_codes[index]), bits, breaks)[0]
                decoded_hi = decode_prefix(int(upper_codes[index]), bits, breaks)[1]
                if not decoded_lo <= float(table.lower[block, index]) <= float(table.upper[block, index]) <= decoded_hi:
                    DIAG["containment_failures"] += 1
            ref = tuple(int(value) for value in table.refs[block])
            seen.append((key, ref, block))
            DIAG["real_blocks"] += 1
            checked_blocks += 1
        listed = [
            item.as_tuple()
            for block in range(table.refs.shape[0])
            for item in iter_block_ids(table.refs[block], store, cfg)
        ]
        assert len(listed) == len(set(listed)) == len(legal)
        assert set(listed) == legal
        assert sum(int(value) for value in table.counts) == len(listed)
        _assert_same_sort([(item[0], item[1][0], item[1][1], item[1][2], item[2]) for item in seen])
    empty = build_blocks(SeriesStore(()), IndexConfig(LengthRange(4, 4), m=2))
    assert empty.refs.shape == (0, 3)
    assert checked_blocks >= 100
    assert DIAG["containment_failures"] == 0


def _assert_same_sort(order: list[tuple[bytes, int, int, int, int]]) -> None:
    identity = sorted(order)
    reversed_order = sorted(reversed(order))
    shuffled = list(order)
    np.random.default_rng(20261125).shuffle(shuffled)
    assert identity == reversed_order == sorted(shuffled)


def test_group_i_decoded_reference_does_not_exceed_real_distance() -> None:
    bits = 8
    table = make_breakpoints(bits)
    positive_store = _store(
        [(1, np.array([0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 0.0, 0.0], dtype=np.float64))]
    )
    positive_cfg = IndexConfig(LengthRange(4, 4), m=2, W=4, H=1)
    local_members = _check_decoded(
        positive_store,
        positive_cfg,
        np.array([1.0, 1.0, 0.0, 0.0]),
        table,
        bits,
    )
    rng = np.random.Generator(np.random.PCG64(20261125))
    round_index = 0
    while local_members < 1000:
        rows = [(series_id, rng.normal(size=24)) for series_id in (2, 9)]
        store = _store(rows)
        segments = 2 + (round_index % 3)
        cfg = IndexConfig(LengthRange(4, 6), m=segments, W=2, H=2)
        query = rng.normal(size=5)
        local_members += _check_decoded(store, cfg, query, table, bits)
        round_index += 1
    assert local_members >= 1000
    assert DIAG["decoded_members"] >= 1000
    assert DIAG["decoded_overshoot"] == 0
    assert DIAG["positive_decoded"] >= 1
    assert gap_interval(-math.inf, 0.0, 2.0, math.inf) > 0.0
    assert environment_certified() is False


def _check_decoded(
    store: SeriesStore,
    cfg: IndexConfig,
    query: np.ndarray,
    table_breaks: np.ndarray,
    bits: int,
) -> int:
    built = build_blocks(store, cfg)
    counted = 0
    cache = prepare_query(np.asarray(query, dtype=np.float64), cfg)
    query_lo = [_extended(value) for value in cache.box.lower]
    query_hi = [_extended(value) for value in cache.box.upper]
    coefficient_m = cfg.m
    for block in range(built.refs.shape[0]):
        lower_codes = encode(np.ascontiguousarray(built.lower[block]), table_breaks)
        upper_codes = encode(np.ascontiguousarray(built.upper[block]), table_breaks)
        decoded_lo = [decode_prefix(int(lower_codes[index]), bits, table_breaks)[0] for index in range(cfg.m)]
        decoded_hi = [decode_prefix(int(upper_codes[index]), bits, table_breaks)[1] for index in range(cfg.m)]
        finite_lo = [_extended(value) for value in built.lower[block]]
        finite_hi = [_extended(value) for value in built.upper[block]]
        min_length = int(built.refs[block, 2])
        width = min_length // coefficient_m
        coefficient = Fraction(width, coefficient_m * (width + 1))
        decoded_sum = Fraction(0)
        finite_sum = Fraction(0)
        for index in range(cfg.m):
            decoded_gap = _exact_gap(
                query_lo[index],
                query_hi[index],
                _extended(decoded_lo[index]),
                _extended(decoded_hi[index]),
            )
            finite_gap = _exact_gap(query_lo[index], query_hi[index], finite_lo[index], finite_hi[index])
            numeric = gap_interval(
                float(cache.box.lower[index]),
                float(cache.box.upper[index]),
                decoded_lo[index],
                decoded_hi[index],
            )
            assert math.isfinite(numeric)
            assert Fraction(0) <= Fraction.from_float(float(numeric)) <= decoded_gap
            decoded_sum += decoded_gap * decoded_gap
            finite_sum += finite_gap * finite_gap
        decoded_bound = coefficient * decoded_sum
        finite_bound = coefficient * finite_sum
        if decoded_bound > 0:
            DIAG["positive_decoded"] += 1
        for ident in iter_block_ids(built.refs[block], store, cfg):
            record = next(record for record in store if record.id == ident.series_id)
            window = record.values[ident.start : ident.start + ident.length]
            z_window = normalize(window)
            z_query = cache.z_by_length[ident.length - cfg.lengths.lo]
            real = Fraction(0)
            for left, right in zip(z_query, z_window, strict=True):
                diff = Fraction.from_float(float(left)) - Fraction.from_float(float(right))
                real += diff * diff
            real /= ident.length
            DIAG["decoded_members"] += 1
            counted += 1
            if not (Fraction(0) <= decoded_bound <= finite_bound <= real):
                DIAG["decoded_overshoot"] += 1
    return counted


def test_group_j_invalid_codes_and_tables_are_rejected() -> None:
    table = make_breakpoints(3)
    with pytest.raises(ValueError):
        encode(np.array([0.0, 1.0]), table[::-1])
    broken = np.array(table)
    broken[2] = np.nan
    with pytest.raises(ValueError):
        encode(np.array([0.0, 1.0]), broken)
    with pytest.raises(ValueError):
        invsax_key(np.array([0, 8], dtype=np.uint8), np.array([1, 1], dtype=np.uint8), 3)
    with pytest.raises(ValueError):
        invsax_key(np.array([2, 0], dtype=np.int16), np.array([3, 1], dtype=np.int16), 3)
    with pytest.raises(ValueError):
        invsax_key(np.array([0, 1], dtype=np.uint8), np.array([1], dtype=np.uint8), 3)
    with pytest.raises(ValueError):
        invsax_key(np.array([2], dtype=np.uint8), np.array([1], dtype=np.uint8), 3)
    values = np.array([0.25, -0.5], dtype=np.float64)
    before = values.tobytes()
    encode(values, table)
    assert values.tobytes() == before
    assert get_num_threads() == 1
    assert environment_certified() is False
    assert "sax" not in __import__("civet").__all__
