"""UPAA segmentation, outward intervals, and query envelopes.

Fraction comparisons decide containment. Approximate float equality does not.
"""

from __future__ import annotations

import ast
import math
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given, seed, settings
from hypothesis import strategies as st
from numba import get_num_threads

import civet.upaa as upaa_module
from civet.baseline import exhaustive_search
from civet.distance import distance_ed, normalize, prepare_scaled, scale_uniform
from civet.types import IndexConfig, LengthRange, NumericalError, SeriesRecord, SeriesStore
from civet.upaa import prepare_query, segment_edges, upaa, upaa_interval

DIAG = {
    "hypothesis_examples": 0,
    "hypothesis_segments": 0,
    "canonical_segments": 0,
    "hand_segments": 0,
    "failures": 0,
    "min_width": None,
    "max_width": None,
}
CI = settings(derandomize=True, max_examples=100, deadline=None)
UPAA_PATH = Path(__file__).resolve().parents[1] / "src" / "civet" / "upaa.py"


def _array(values: list[float]) -> np.ndarray:
    return np.asarray(values, dtype=np.float64)


def _reference_edges(length: int, segments: int) -> list[int]:
    return [divmod(index * length, segments)[0] for index in range(segments + 1)]


def _track_width(lower: float, upper: float) -> None:
    width = float(Fraction.from_float(float(upper)) - Fraction.from_float(float(lower)))
    if DIAG["min_width"] is None or width < DIAG["min_width"]:
        DIAG["min_width"] = width
    if DIAG["max_width"] is None or width > DIAG["max_width"]:
        DIAG["max_width"] = width


def _assert_contains(z: np.ndarray, segments: int, bucket: str) -> None:
    vector = np.asarray(z, dtype=np.float64)
    edges = _reference_edges(int(vector.shape[0]), segments)
    box = upaa_interval(vector, segments)
    assert box.lower.shape == (segments,)
    assert box.upper.shape == (segments,)
    for index in range(segments):
        segment = vector[edges[index] : edges[index + 1]]
        mean = sum(Fraction.from_float(float(value)) for value in segment) / len(segment)
        lower = Fraction.from_float(float(box.lower[index]))
        upper = Fraction.from_float(float(box.upper[index]))
        if not lower <= mean <= upper:
            DIAG["failures"] += 1
        assert lower <= mean <= upper
        _track_width(box.lower[index], box.upper[index])
        DIAG[bucket] += 1


@pytest.mark.parametrize(
    ("length", "segments", "expected"),
    [
        (2, 1, [0, 2]),
        (2, 2, [0, 1, 2]),
        (5, 3, [0, 1, 3, 5]),
        (10, 3, [0, 3, 6, 10]),
        (7, 4, [0, 1, 3, 5, 7]),
        (8, 4, [0, 2, 4, 6, 8]),
    ],
)
def test_group_a_hand_worked_edges(length: int, segments: int, expected: list[int]) -> None:
    edges = segment_edges(length, segments)
    assert edges.dtype == np.int64
    assert edges.shape == (segments + 1,)
    assert edges.tolist() == expected
    assert edges.tolist() == _reference_edges(length, segments)


@pytest.mark.parametrize(("length", "segments"), [(512, 1), (512, 8), (512, 511), (512, 512)])
def test_group_a_length_512_edges(length: int, segments: int) -> None:
    edges = segment_edges(length, segments)
    assert edges.dtype == np.int64
    assert edges.shape == (segments + 1,)
    assert edges.tolist() == _reference_edges(length, segments)


def test_group_b_floor_edges_cover_every_legal_pair() -> None:
    for length in range(2, 513):
        for segments in range(1, length + 1):
            edges = segment_edges(length, segments)
            reference = _reference_edges(length, segments)
            assert edges.tolist() == reference
            widths = [reference[index + 1] - reference[index] for index in range(segments)]
            assert sum(widths) == length
            assert min(widths) == length // segments
            assert max(widths) == (length + segments - 1) // segments
            assert reference[0] == 0
            assert reference[-1] == length


def test_group_c_hand_worked_means_do_not_normalize(monkeypatch: pytest.MonkeyPatch) -> None:
    def _forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("upaa normalized its input")

    monkeypatch.setattr("civet.distance.normalize", _forbidden)
    first = _array([1, 2, 3, 4, 5])
    assert upaa(first, 3).tolist() == [1.0, 2.5, 4.5]
    second = _array([1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    assert upaa(second, 3).tolist() == [2.0, 5.0, 8.5]
    assert upaa(_array([-1, 1]), 1).tolist() == [0.0]
    identity = _array([1.5, -2.0, 0.0, 4.0])
    assert upaa(identity, identity.shape[0]).tobytes() == identity.tobytes()
    original = first.copy()
    upaa(first, 3)
    assert np.array_equal(first, original)


def test_group_d_and_e_fraction_contains_hand_and_adversarial_segments() -> None:
    fixtures = [
        _array([1, 2, 3, 4, 5]),
        _array([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]),
        _array([-1, 1]),
        _array([-4, -3, -2, -1]),
        _array([1, -2, 3, -4, 5, -6]),
        _array([2, 2, 2, 2]),
        _array([7, 7, 7]),
        np.array([0.0, -0.0, 0.0, -0.0], dtype=np.float64),
        np.array([1.0, float(np.nextafter(1.0, 2.0))], dtype=np.float64),
        np.array([float(np.nextafter(0.0, 1.0)), 0.0, float(np.nextafter(0.0, -1.0))], dtype=np.float64),
        np.array([float(np.finfo(np.float64).tiny), 0.0, float(-np.finfo(np.float64).tiny)], dtype=np.float64),
        np.array([32.0, 2.0**-52, -32.0], dtype=np.float64),
        np.array([32.0, -32.0, 2.0**-52, 1.0, -1.0], dtype=np.float64),
        np.array([32.0] * 20 + [2.0**-52, -32.0], dtype=np.float64),
        np.linspace(-32.0, 32.0, 512),
    ]
    for vector in fixtures:
        for segments in {1, int(vector.shape[0]), max(1, int(vector.shape[0]) // 3)}:
            _assert_contains(vector, segments, "hand_segments")
    huge = np.array(
        [float(np.finfo(np.float64).max), float(np.nextafter(np.finfo(np.float64).max, 0.0))],
        dtype=np.float64,
    )
    with pytest.raises(NumericalError):
        upaa_interval(huge, 1)
    with pytest.raises(NumericalError):
        upaa(huge, 1)


@CI
@seed(20261125)
@given(
    values=st.lists(
        st.one_of(
            st.integers(min_value=-12, max_value=12).map(float),
            st.just(0.0),
            st.sampled_from([-2.0, -1.0, 0.0, 1.0, 2.0]),
            st.floats(-32, 32, allow_nan=False, allow_infinity=False, allow_subnormal=False, width=64),
        ),
        min_size=2,
        max_size=20,
    ),
    mode=st.sampled_from(["one", "all", "middle"]),
    step=st.integers(min_value=1, max_value=19),
)
def test_group_f_random_fraction_containment(values: list[float], mode: str, step: int) -> None:
    vector = _array(values)
    if mode == "one":
        segments = 1
    elif mode == "all":
        segments = int(vector.shape[0])
    else:
        segments = 1 + (step % int(vector.shape[0]))
    DIAG["hypothesis_examples"] += 1
    _assert_contains(vector, segments, "hypothesis_segments")


def test_group_f_canonical_normalized_vectors_stay_inside_intervals() -> None:
    rng = np.random.Generator(np.random.PCG64(20261125))
    for size in (4, 5, 8, 9, 16, 17, 32, 33):
        raw = rng.normal(size=size)
        raw[0] = 0.0
        vector = normalize(raw)
        _assert_contains(vector, 1, "canonical_segments")
        _assert_contains(vector, size, "canonical_segments")
        _assert_contains(vector, max(1, size // 3), "canonical_segments")


def test_group_g_query_cache_covers_the_closed_length_interval() -> None:
    query = _array([0, 10, 20])
    lengths = LengthRange(2, 5)
    cfg = IndexConfig(lengths, m=2)
    cache = prepare_query(query, cfg)
    scaled = prepare_scaled(query, lengths)
    assert cache.lengths == lengths
    assert len(cache.z_by_length) == 4
    assert cache.lower_by_length.shape == (4, 2)
    assert cache.upper_by_length.shape == (4, 2)
    assert cache.box.lower.shape == (2,)
    assert cache.box.upper.shape == (2,)
    for offset, vector in enumerate(cache.z_by_length):
        assert vector.shape == (lengths.lo + offset,)
        assert vector.tobytes() == scaled[offset].tobytes()
        _assert_contains(vector, cfg.m, "hand_segments")
        assert np.all(cache.box.lower <= cache.lower_by_length[offset])
        assert np.all(cache.box.upper >= cache.upper_by_length[offset])
    assert cache.box.lower.tobytes() == cache.lower_by_length.min(axis=0).tobytes()
    assert cache.box.upper.tobytes() == cache.upper_by_length.max(axis=0).tobytes()
    _assert_cached_rows(cache, cfg.m)


def _assert_cached_rows(cache, segments: int) -> None:
    """Check the stored rows, not a freshly recomputed interval alone."""
    for offset, vector in enumerate(cache.z_by_length):
        edges = _reference_edges(int(vector.shape[0]), segments)
        fresh = upaa_interval(vector, segments)
        assert cache.lower_by_length[offset].tobytes() == fresh.lower.tobytes()
        assert cache.upper_by_length[offset].tobytes() == fresh.upper.tobytes()
        for index in range(segments):
            piece = vector[edges[index] : edges[index + 1]]
            mean = sum(Fraction.from_float(float(value)) for value in piece) / len(piece)
            lower = Fraction.from_float(float(cache.lower_by_length[offset, index]))
            upper = Fraction.from_float(float(cache.upper_by_length[offset, index]))
            assert lower <= mean <= upper
        assert np.all(cache.box.lower <= cache.lower_by_length[offset])
        assert np.all(cache.box.upper >= cache.upper_by_length[offset])


def test_group_g_stored_rows_match_their_own_vectors() -> None:
    queries = (
        _array([0, 10, 20]),
        _array([5, 1, 8, 2, 9, 0]),
        _array([3, 3, 3, 3]),
        _array([0, 0, 0, 1, 1, 1]),
        _array([1e-320, -1e-320, 2e-320, -2e-320]),
    )
    ranges = (
        IndexConfig(LengthRange(2, 5), m=2),
        IndexConfig(LengthRange(4, 7), m=3),
        IndexConfig(LengthRange(2, 4), m=2),
        IndexConfig(LengthRange(5, 8), m=3),
        IndexConfig(LengthRange(2, 4), m=1),
    )
    for query, cfg in zip(queries, ranges, strict=True):
        cache = prepare_query(query, cfg)
        _assert_cached_rows(cache, cfg.m)


def test_group_g_swapped_row_does_not_match_the_other_vector() -> None:
    cache = prepare_query(_array([0, 10, 20]), IndexConfig(LengthRange(2, 5), m=2))
    first = upaa_interval(cache.z_by_length[0], 2)
    second = upaa_interval(cache.z_by_length[1], 2)
    assert first.lower.tobytes() != second.lower.tobytes()
    assert cache.lower_by_length[0].tobytes() == first.lower.tobytes()
    assert cache.lower_by_length[1].tobytes() == second.lower.tobytes()
    assert cache.lower_by_length[0].tobytes() != second.lower.tobytes()
    assert cache.upper_by_length[1].tobytes() != first.upper.tobytes()


def test_group_h_query_preparation_scales_before_normalization(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}
    real = upaa_module.prepare_scaled

    def spy(query: np.ndarray, lengths: LengthRange):
        calls["n"] += 1
        return real(query, lengths)

    monkeypatch.setattr(upaa_module, "prepare_scaled", spy)
    raw = _array([0, 0, 10, 10, 20])
    scaled_first = normalize(scale_uniform(raw, 4))
    normalized_first = scale_uniform(normalize(raw), 4)
    assert scaled_first.tobytes() != normalized_first.tobytes()
    cache = prepare_query(raw, IndexConfig(LengthRange(4, 4), m=2))
    assert calls["n"] == 1
    assert cache.z_by_length[0].tobytes() == scaled_first.tobytes()
    short = prepare_query(_array([1, 3]), IndexConfig(LengthRange(4, 6), m=2))
    longer = prepare_query(_array([1, 2, 4, 8, 16, 32, 64, 128]), IndexConfig(LengthRange(2, 4), m=1))
    same = prepare_query(_array([1, 2, 3, 4]), IndexConfig(LengthRange(4, 4), m=2))
    constant = prepare_query(_array([5, 5, 5]), IndexConfig(LengthRange(2, 4), m=1))
    near = prepare_query(
        np.array([1.0, float(np.nextafter(1.0, 2.0))], dtype=np.float64),
        IndexConfig(LengthRange(2, 3), m=1),
    )
    wide = prepare_query(np.linspace(-1.0, 2.0, 4096), IndexConfig(LengthRange(512, 512), m=8))
    assert calls["n"] == 7
    for item in (short, longer, same, constant, near, wide):
        assert item.z_by_length[0].shape[0] == item.lengths.lo
        _assert_contains(item.z_by_length[0], item.lower_by_length.shape[1], "hand_segments")
    stepped = normalize(scale_uniform(raw, 3))
    assert stepped.shape == (3,)


def test_group_i_prepare_query_does_not_mutate_and_numba_can_read_the_snapshot() -> None:
    query = _array([0, 10, 20, 30])
    original = query.copy()
    writeable = bool(query.flags.writeable)
    cache = prepare_query(query, IndexConfig(LengthRange(2, 4), m=2))
    query[0] = -5.0
    assert query.flags.writeable is writeable
    assert np.shares_memory(cache.z_by_length[0], query) is False
    assert cache.z_by_length[0].flags.writeable is False
    assert isinstance(cache.z_by_length[0].base, bytes)
    with pytest.raises(ValueError):
        cache.z_by_length[0].setflags(write=True)
    means = upaa(cache.z_by_length[0], 2)
    assert means.shape == (2,)
    assert np.all(np.isfinite(means))
    restored = original.copy()
    again = prepare_query(restored, IndexConfig(LengthRange(2, 4), m=2))
    assert again.z_by_length[0].tobytes() == cache.z_by_length[0].tobytes()


def test_group_j_invalid_inputs_do_not_enter_the_kernel(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("kernel entered")

    monkeypatch.setattr(upaa_module, "_upaa_into", boom)
    monkeypatch.setattr(upaa_module, "_upaa_interval_into", boom)
    vector = _array([1, 2, 3, 4])
    invalid = (
        lambda: segment_edges(0, 1),
        lambda: segment_edges(1, 1),
        lambda: segment_edges(513, 1),
        lambda: segment_edges(4, 0),
        lambda: segment_edges(4, -1),
        lambda: segment_edges(4, 5),
        lambda: segment_edges(True, 1),
        lambda: segment_edges(4, True),
        lambda: segment_edges(4.0, 2),
        lambda: segment_edges(4, 2.0),
        lambda: upaa(np.array([1.0, 2.0], dtype=np.float32), 1),
        lambda: upaa(vector.reshape(2, 2), 1),
        lambda: upaa(vector[::2], 1),
        lambda: upaa(np.array([], dtype=np.float64), 1),
        lambda: upaa(np.array([0.0, np.nan]), 1),
        lambda: upaa(np.array([0.0, np.inf]), 1),
        lambda: upaa_interval(np.array([0.0, -np.inf]), 1),
        lambda: prepare_query(vector, LengthRange(2, 2)),
        lambda: prepare_query(np.arange(4097, dtype=np.float64), IndexConfig(LengthRange(2, 2), m=1)),
        lambda: prepare_query(_array([1]), IndexConfig(LengthRange(2, 2), m=1)),
    )
    for call in invalid:
        with pytest.raises(ValueError):
            call()
    with pytest.raises(ValueError):
        IndexConfig(LengthRange(4, 6), m=5)


def _squared_error(left: np.ndarray, right: np.ndarray) -> Fraction:
    total = Fraction(0)
    for first, second in zip(left, right, strict=True):
        difference = Fraction.from_float(float(first)) - Fraction.from_float(float(second))
        total += difference * difference
    return total


def _exact_means(vector: np.ndarray, segments: int) -> tuple[list[Fraction], list[int]]:
    edges = _reference_edges(int(vector.shape[0]), segments)
    means: list[Fraction] = []
    widths: list[int] = []
    for index in range(segments):
        segment = vector[edges[index] : edges[index + 1]]
        means.append(sum(Fraction.from_float(float(value)) for value in segment) / len(segment))
        widths.append(edges[index + 1] - edges[index])
    return means, widths


def test_group_k_theorem_1_holds_for_exact_segment_means() -> None:
    pairs = [
        (_array([1, 2, 3, 4]), _array([4, 3, 2, 1]), 1),
        (_array([1, 2, 3, 4]), _array([4, 3, 2, 1]), 2),
        (_array([1, 2, 3, 4]), _array([4, 3, 2, 1]), 4),
        (_array([1, 2, 3, 4, 5]), _array([0, 1, 1, 2, 4]), 3),
        (_array([2, 2, 2, 2, 2]), _array([2, 2, 2, 2, 2]), 3),
        (normalize(_array([0, 1, 4, 9, 16, 25])), normalize(_array([1, 1, 2, 3, 5, 8])), 4),
    ]
    rng = np.random.Generator(np.random.PCG64(20261125))
    for _ in range(10):
        size = int(rng.integers(2, 12))
        left = rng.normal(size=size)
        right = rng.normal(size=size)
        pairs.append((left, right, int(rng.integers(1, size + 1))))
    for left, right, segments in pairs:
        left = np.asarray(left, dtype=np.float64)
        right = np.asarray(right, dtype=np.float64)
        exact = _squared_error(left, right)
        left_means, widths = _exact_means(left, segments)
        right_means, _ = _exact_means(right, segments)
        weighted = sum(
            Fraction(width) * (first - second) ** 2
            for width, first, second in zip(widths, left_means, right_means, strict=True)
        )
        coarse = Fraction(len(left) // segments) * sum(
            (first - second) ** 2 for first, second in zip(left_means, right_means, strict=True)
        )
        assert exact >= weighted >= coarse
        if segments == len(left):
            assert weighted == exact


def test_group_l_near_tie_search_is_unchanged() -> None:
    query = _array([0, 0])
    store = SeriesStore(
        (
            SeriesRecord(10, _array([0, 0, 1])),
            SeriesRecord(25, _array([0, 1, 2])),
        )
    )
    found = exhaustive_search(store, query, LengthRange(3, 3), 1)
    assert distance_ed(query, _array([0, 0, 1])) == 1.0
    assert distance_ed(query, _array([0, 1, 2])) == 0.9999999999999999
    assert found.matches[0].key == (0.9999999999999999, 25, 0, 3)
    assert found.stats.exact_evaluated == 2
    assert found.stats.pruning_ratio == 0.0
    assert found.is_exact is True


def test_group_m_interval_kernel_is_compiled_and_workspace_is_bounded() -> None:
    vector = _array([1, 2, 3, 4, 5])
    upaa(vector, 3)
    upaa_interval(vector, 3)
    for kernel in (upaa_module._upaa_into, upaa_module._upaa_interval_into):
        assert kernel.targetoptions["fastmath"] is False
        assert kernel.targetoptions.get("parallel", False) is False
        assert len(kernel.nopython_signatures) >= 1
    assert get_num_threads() == 1
    cache = prepare_query(_array([1, 2, 3, 4]), IndexConfig(LengthRange(32, 64)))
    payload = (
        sum(item.nbytes for item in cache.z_by_length)
        + cache.lower_by_length.nbytes
        + cache.upper_by_length.nbytes
        + cache.box.lower.nbytes
        + cache.box.upper.nbytes
    )
    assert payload == 17024
    source = UPAA_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.add(node.module)
    assert "civet.bounds" not in imported
    assert "pair_lb2" not in source
    assert "fastmath=False" in source
    probe = math.nextafter(0.0, math.inf)
    assert probe > 0.0
    assert math.nextafter(0.0, -math.inf) < 0.0
    assert probe == float(np.nextafter(0.0, np.inf))


def test_group_f_fixed_batch_is_self_contained() -> None:
    """One hundred fixed vectors, independent of Hypothesis and of test order."""
    rng = np.random.Generator(np.random.PCG64(20261125))
    checked = 0
    for index in range(100):
        size = 2 + (index % 19)
        vector = rng.uniform(-32.0, 32.0, size=size)
        if index % 3 == 0:
            segments = 1
        elif index % 3 == 1:
            segments = size
        else:
            segments = max(1, size // 3)
        before = DIAG["failures"]
        _assert_contains(np.asarray(vector, dtype=np.float64), segments, "hand_segments")
        assert DIAG["failures"] == before
        checked += 1
    assert checked == 100
