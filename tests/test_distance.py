"""Independent checks for the canonical uniform-scaling distance.

The reference helpers below do not call the production kernels. Scaling uses
``divmod`` ceiling, and moments use ``Fraction.from_float``. A passing
comparison at ``atol=1e-10`` and ``rtol=1e-10`` is a regression tolerance, not
a pruning certificate.
"""

from __future__ import annotations

import math
from decimal import Decimal, localcontext
from fractions import Fraction

import numpy as np
import pytest
from hypothesis import given, seed, settings
from hypothesis import strategies as st
from numba import get_num_threads

from civet.distance import (
    _normalize_into,
    _scale_into,
    _sum_of_squares,
    _upper_d2_kernel,
    distance_ed,
    distance_from_z,
    normalize,
    prepare_scaled,
    scale_uniform,
    upper_d2,
)
from civet.types import (
    MAX_INDEX_LENGTH,
    MAX_QUERY_LENGTH,
    MIN_LENGTH,
    LengthRange,
    NumericalError,
)

ATOL = 1e-10
RTOL = 1e-10
CI = settings(derandomize=True, max_examples=100, deadline=None)
def _decimal_digits(value: Fraction) -> int:
    """Enough decimal digits to keep the exact fraction's leading value."""
    return (value.numerator.bit_length() + value.denominator.bit_length()) // 3 + 50


def _ceil_index(one_based: int, source_length: int, target_length: int) -> int:
    """1-based ceiling position from integer division, then converted to 0-based."""
    quotient, remainder = divmod(one_based * source_length, target_length)
    position = quotient if remainder == 0 else quotient + 1
    return position - 1


def _reference_scale(values: np.ndarray, target_length: int) -> list[float]:
    source_length = int(values.shape[0])
    return [
        float(values[_ceil_index(position, source_length, target_length)])
        for position in range(1, target_length + 1)
    ]


def _is_exact_constant(values: list[float]) -> bool:
    first = values[0]
    return all(item == first for item in values)


def _population_z(values: list[float]) -> list[Decimal]:
    """Exact population z-normalization of the float values, then a decimal root."""
    if _is_exact_constant(values):
        return [Decimal(0)] * len(values)
    samples = [Fraction.from_float(item) for item in values]
    count = len(samples)
    mean = sum(samples, start=Fraction(0)) / count
    centered = [sample - mean for sample in samples]
    variance = sum((item * item for item in centered), start=Fraction(0)) / count
    if variance == 0:
        return [Decimal(0)] * count
    digits = _decimal_digits(variance)
    for item in centered:
        digits = max(digits, _decimal_digits(item))
    with localcontext() as context:
        context.prec = digits
        sigma = (Decimal(variance.numerator) / Decimal(variance.denominator)).sqrt()
        return [
            (Decimal(item.numerator) / Decimal(item.denominator)) / sigma
            for item in centered
        ]


def _reference_distance(query: np.ndarray, candidate: np.ndarray) -> Decimal:
    scaled = _reference_scale(query, int(candidate.shape[0]))
    left = _population_z(scaled)
    right = _population_z([float(item) for item in candidate])
    count = len(left)
    with localcontext() as context:
        context.prec = 80
        total = sum(((a - b) * (a - b) for a, b in zip(left, right)), start=Decimal(0))
        return (total / Decimal(count)).sqrt()


def _exact_d2(left: np.ndarray, right: np.ndarray) -> Fraction:
    total = Fraction(0)
    for first, second in zip(left, right, strict=True):
        difference = Fraction.from_float(float(first)) - Fraction.from_float(float(second))
        total += difference * difference
    return total / len(left)


def _assert_close(actual: float, expected: Decimal) -> None:
    expected_float = float(expected)
    assert math.isfinite(actual)
    assert abs(actual - expected_float) <= ATOL + RTOL * abs(expected_float)


def _f64(*values: float) -> np.ndarray:
    return np.array(values, dtype=np.float64)


def _copy_flags(values: np.ndarray) -> tuple[np.ndarray, bool]:
    return values.copy(), bool(values.flags.writeable)


def _assert_same_buffer(values: np.ndarray, original: np.ndarray, writeable: bool) -> None:
    assert values.flags.writeable is writeable
    assert np.array_equal(values, original, equal_nan=True)


def test_group_a_hand_scale_and_reference() -> None:
    query = _f64(0, 10, 20)
    expected = {2: [10.0, 20.0], 3: [0.0, 10.0, 20.0], 5: [0.0, 10.0, 10.0, 20.0, 20.0]}
    original, writeable = _copy_flags(query)
    for target, answer in expected.items():
        scaled = scale_uniform(query, target)
        assert scaled.dtype == np.float64
        assert scaled.shape == (target,)
        assert scaled.tolist() == answer
        assert scaled.tolist() == _reference_scale(query, target)
        assert scaled[-1] == query[-1]
        assert not np.shares_memory(scaled, query)
    _assert_same_buffer(query, original, writeable)


@pytest.mark.parametrize("target", [2, 3, 4, 5, 7, 8, 16, 512])
def test_group_a_integer_and_non_integer_ratios(target: int) -> None:
    query = np.linspace(-3.0, 9.0, 12, dtype=np.float64)
    scaled = scale_uniform(query, target)
    assert scaled.tolist() == _reference_scale(query, target)
    assert scaled[-1] == query[-1]


def test_group_a_identity_length_is_owned() -> None:
    query = _f64(4.0, -2.0, 8.0, 1.0)
    scaled = scale_uniform(query, 4)
    scaled[0] = 100.0
    assert query[0] == 4.0
    assert scaled.tolist()[1:] == _reference_scale(query, 4)[1:]


def test_group_a_longest_query_and_extreme_targets() -> None:
    query = np.arange(MAX_QUERY_LENGTH, dtype=np.float64)
    short = scale_uniform(query, MIN_LENGTH)
    long = scale_uniform(query, MAX_INDEX_LENGTH)
    assert short.tolist() == _reference_scale(query, MIN_LENGTH)
    assert long.tolist() == _reference_scale(query, MAX_INDEX_LENGTH)
    assert short[-1] == query[-1]
    assert long[-1] == query[-1]


def test_group_b_paper_examples_and_affine() -> None:
    query = _f64(1, 2)
    assert distance_ed(query, _f64(4, 4, 7, 7)) == 0.0
    assert distance_ed(query, _f64(7, 7, 4, 4)) == 2.0
    same = _f64(0, 3, 6, 1)
    assert distance_ed(same, same.copy()) == 0.0
    positive = 3.0 * same + 7.0
    negative = -3.0 * same + 7.0
    assert distance_ed(same, positive) == pytest.approx(0.0, abs=ATOL, rel=RTOL)
    assert distance_ed(same, negative) == pytest.approx(2.0, abs=ATOL, rel=RTOL)
    forward_query = _f64(0, 10, 20)
    forward_candidate = _f64(10, 20)
    forward = distance_ed(forward_query, forward_candidate)
    reverse = distance_ed(forward_candidate, forward_query)
    assert forward == pytest.approx(0.0, abs=ATOL, rel=RTOL)
    _assert_close(reverse, _reference_distance(forward_candidate, forward_query))
    assert reverse > 0.1


def test_group_c_scale_before_normalize() -> None:
    query = _f64(0, 1, 2)
    scaled = scale_uniform(query, 2)
    assert scaled.tolist() == [1.0, 2.0]
    normalized = normalize(scaled)
    assert normalized == pytest.approx(_f64(-1.0, 1.0), abs=ATOL, rel=RTOL)
    wrong_order = scale_uniform(normalize(query), 2)
    assert not np.allclose(wrong_order, normalized, atol=ATOL, rtol=RTOL)


def test_group_d_constants_and_scale_induced_constant() -> None:
    constants = (
        _f64(5, 5, 5),
        _f64(0, 0, 0),
        np.array([0.0, -0.0, 0.0], dtype=np.float64),
        _f64(1e300, 1e300),
        _f64(-1e300, -1e300, -1e300),
        _f64(np.finfo(np.float64).tiny, np.finfo(np.float64).tiny),
    )
    for values in constants:
        assert np.all(normalize(values) == 0.0)
    assert distance_ed(_f64(5, 5, 5), _f64(-8, -8)) == 0.0
    assert distance_ed(_f64(5, 5), _f64(0, 1, 2)) == pytest.approx(1.0, abs=ATOL, rel=RTOL)
    assert distance_ed(_f64(0, 1, 2), _f64(4, 4)) == pytest.approx(1.0, abs=ATOL, rel=RTOL)
    collapsed = normalize(scale_uniform(_f64(1, 2, 2), 2))
    assert collapsed.tolist() == [0.0, 0.0]
    assert distance_ed(_f64(1, 2, 2), _f64(9, 9)) == 0.0
    near = _f64(1.0, np.nextafter(1.0, 2.0))
    assert not np.all(normalize(near) == 0.0)


@pytest.mark.parametrize("length", [2, 3, 17, 64, 512])
@pytest.mark.parametrize(
    "scale",
    [
        1e300,
        1e-300,
        float(np.finfo(np.float64).max),
        float(np.finfo(np.float64).tiny),
        float(np.nextafter(0.0, 1.0)),
    ],
)
def test_group_e_extreme_magnitudes(length: int, scale: float) -> None:
    raw = np.linspace(-1.0, 1.0, length, dtype=np.float64) * np.float64(scale)
    if np.any(raw[1:] == raw[0]) or not np.isfinite(raw).all():
        raw = raw.copy()
        raw[-1] = np.nextafter(raw[0], np.inf) if raw[-1] == raw[0] else raw[-1]
    assert np.isfinite(raw).all()
    normalized = normalize(raw)
    reference = _population_z([float(item) for item in raw])
    assert np.isfinite(normalized).all()
    assert not np.all(normalized == 0.0)
    for actual, expected in zip(normalized, reference, strict=True):
        _assert_close(float(actual), expected)
    candidate = raw.copy()
    if candidate[0] < np.finfo(np.float64).max:
        candidate[0] = np.nextafter(candidate[0], np.inf)
    else:
        candidate[0] = np.nextafter(candidate[0], -np.inf)
    assert np.isfinite(candidate).all()
    _assert_close(distance_ed(raw, candidate), _reference_distance(raw, candidate))


def test_group_e_adjacent_and_mixed_magnitudes() -> None:
    huge = np.float64(1e300)
    adjacent = np.array([huge, np.nextafter(huge, np.inf)], dtype=np.float64)
    normalized = normalize(adjacent)
    assert normalized == pytest.approx(_f64(-1.0, 1.0), abs=ATOL, rel=RTOL)
    largest = float(np.finfo(np.float64).max)
    mixed = _f64(largest, -largest)
    assert normalize(mixed) == pytest.approx(_f64(1.0, -1.0), abs=ATOL, rel=RTOL)
    spread = _f64(1e308, 1e-308, -1e200)
    normalized_spread = normalize(spread)
    reference = _population_z(spread.tolist())
    for actual, expected in zip(normalized_spread, reference, strict=True):
        _assert_close(float(actual), expected)
    subnormal = np.array(
        [np.nextafter(0.0, 1.0), np.nextafter(np.nextafter(0.0, 1.0), 1.0)],
        dtype=np.float64,
    )
    assert not np.all(normalize(subnormal) == 0.0)
    assert np.isfinite(normalize(subnormal)).all()


def test_group_f_moment_properties_do_not_replace_distance() -> None:
    values = _f64(-2.0, 0.5, 4.0, 7.5)
    normalized = normalize(values)
    assert abs(float(np.mean(normalized))) <= ATOL
    assert abs(float(np.mean(normalized * normalized)) - 1.0) <= 1e-9
    assert np.all(normalize(_f64(3, 3, 3, 3)) == 0.0)
    transformed = 2.5 * values - 4.0
    assert distance_ed(values, transformed) == pytest.approx(0.0, abs=ATOL, rel=RTOL)


def test_group_g_independent_distance_reference() -> None:
    pairs = (
        (_f64(1, 2), _f64(4, 4, 7, 7)),
        (_f64(1, 2), _f64(7, 7, 4, 4)),
        (_f64(0, 10, 20), _f64(10, 20)),
        (_f64(10, 20), _f64(0, 10, 20)),
        (_f64(0, 1, 2), _f64(1, 2)),
        (_f64(-4, 0, 4, 8), _f64(1, -3, 9)),
    )
    for query, candidate in pairs:
        _assert_close(distance_ed(query, candidate), _reference_distance(query, candidate))


def test_group_h_fraction_upper_bound_edges() -> None:
    base = normalize(_f64(0, 1, 3, 6, 10))
    flipped = -base
    close = base.copy()
    close[0] = np.nextafter(close[0], 0.0)
    cases = (
        (base, base),
        (base, close),
        (base, flipped),
        (np.zeros(4, dtype=np.float64), np.zeros(4, dtype=np.float64)),
        (
            np.array([0.0, np.nextafter(0.0, 1.0)], dtype=np.float64),
            np.array([np.nextafter(0.0, 1.0), 0.0], dtype=np.float64),
        ),
    )
    finite_bounds = 0
    for left, right in cases:
        bound = upper_d2(left, right)
        exact = _exact_d2(left, right)
        assert math.isfinite(bound) or math.isinf(bound)
        if math.isfinite(bound):
            finite_bounds += 1
            assert Fraction.from_float(bound) >= exact
        else:
            assert math.isinf(bound) and bound > 0.0
    assert finite_bounds == len(cases)
    assert upper_d2(base, base) == 0.0


def test_group_h_random_fraction_upper_bounds() -> None:
    generator = np.random.Generator(np.random.PCG64(20261125))
    finite_count = 0
    for _ in range(100):
        length = int(generator.integers(2, 17))
        left = generator.normal(size=length).astype(np.float64)
        right = generator.normal(size=length).astype(np.float64)
        bound = upper_d2(left, right)
        exact = _exact_d2(left, right)
        assert math.isfinite(bound)
        assert Fraction.from_float(bound) >= exact
        finite_count += 1
    length = 512
    left = generator.normal(size=length).astype(np.float64)
    right = generator.normal(size=length).astype(np.float64)
    bound = upper_d2(left, right)
    assert math.isfinite(bound)
    assert Fraction.from_float(bound) >= _exact_d2(left, right)
    assert finite_count == 100


def test_group_h_overflow_is_infinite_not_a_distance() -> None:
    huge = float(np.finfo(np.float64).max)
    left = _f64(huge, huge)
    right = _f64(-huge, -huge)
    assert upper_d2(left, right) == math.inf
    with pytest.raises(NumericalError):
        distance_from_z(left, right)


def test_group_i_cache_contract() -> None:
    query = _f64(0, 10, 20, 30)
    original = query.copy()
    single = prepare_scaled(query, LengthRange(4, 4))
    assert isinstance(single, tuple)
    assert len(single) == 1
    assert single[0].shape == (4,)
    assert single[0].dtype == np.float64
    assert not single[0].flags.writeable
    many = prepare_scaled(query, LengthRange(2, 5))
    assert [item.shape[0] for item in many] == [2, 3, 4, 5]
    assert many[0].shape[0] == 2
    assert many[-1].shape[0] == 5
    with pytest.raises(TypeError):
        many[0] = many[1]  # type: ignore[index]
    for offset, length in enumerate(range(2, 6)):
        expected = normalize(scale_uniform(query, length))
        assert np.array_equal(many[offset], expected)
        assert not np.shares_memory(many[offset], query)
    query[0] = 999.0
    assert np.array_equal(many[0], normalize(scale_uniform(original, 2)))


def test_group_k_invalid_inputs_leave_arrays_unchanged() -> None:
    query = _f64(0, 1, 2, 3)
    original, writeable = _copy_flags(query)
    invalid_calls = (
        lambda: scale_uniform(query.reshape(2, 2), 2),
        lambda: scale_uniform(np.array([], dtype=np.float64), 2),
        lambda: scale_uniform(_f64(1.0), 2),
        lambda: scale_uniform(np.array([0.0, np.nan], dtype=np.float64), 2),
        lambda: scale_uniform(np.array([0.0, np.inf], dtype=np.float64), 2),
        lambda: scale_uniform(np.array([0.0, -np.inf], dtype=np.float64), 2),
        lambda: scale_uniform(np.arange(MAX_QUERY_LENGTH + 1, dtype=np.float64), 2),
        lambda: scale_uniform(query, True),
        lambda: scale_uniform(query, 1.5),
        lambda: scale_uniform(query, 1),
        lambda: scale_uniform(query, 513),
        lambda: scale_uniform(np.array([1.0, 2.0], dtype=np.float32), 2),
        lambda: scale_uniform(np.array([1, 2], dtype=np.int64), 2),
        lambda: scale_uniform(query[::2], 2),
        lambda: normalize(np.arange(MAX_INDEX_LENGTH + 1, dtype=np.float64)),
        lambda: distance_ed(query, np.arange(MAX_INDEX_LENGTH + 1, dtype=np.float64)),
        lambda: distance_from_z(_f64(0, 1), _f64(0, 1, 2)),
        lambda: upper_d2(_f64(0, 1), _f64(0, 1, 2)),
        lambda: prepare_scaled(query, (2, 4)),
    )
    for call in invalid_calls:
        with pytest.raises(ValueError):
            call()
    _assert_same_buffer(query, original, writeable)
    nan_query = np.array([0.0, np.nan], dtype=np.float64)
    nan_original = nan_query.copy()
    with pytest.raises(ValueError):
        scale_uniform(nan_query, 2)
    assert np.array_equal(nan_query, nan_original, equal_nan=True)


def test_group_l_numba_contract() -> None:
    query = _f64(0, 10, 20)
    candidate = _f64(10, 20)
    assert distance_ed(query, candidate) == pytest.approx(0.0, abs=ATOL, rel=RTOL)
    assert upper_d2(normalize(query), normalize(query)) == 0.0
    kernels = (_scale_into, _normalize_into, _sum_of_squares, _upper_d2_kernel)
    for kernel in kernels:
        assert kernel.targetoptions["fastmath"] is False
        assert kernel.targetoptions.get("parallel", False) is False
        assert len(kernel.nopython_signatures) >= 1
    assert get_num_threads() == 1
    left = normalize(query)
    right = normalize(scale_uniform(query, 3))
    python_total = 0.0
    for first, second in zip(left, right, strict=True):
        difference = float(first) - float(second)
        python_total += difference * difference
    assert float(_sum_of_squares(left, right)) == python_total


@CI
@seed(20261125)
@given(
    values=st.lists(
        st.floats(
            min_value=-1e3,
            max_value=1e3,
            allow_nan=False,
            allow_infinity=False,
            allow_subnormal=False,
            width=64,
        ),
        min_size=2,
        max_size=24,
    ),
    target=st.integers(min_value=2, max_value=32),
)
def test_property_scale_matches_integer_reference(values: list[float], target: int) -> None:
    query = np.asarray(values, dtype=np.float64)
    assert scale_uniform(query, target).tolist() == _reference_scale(query, target)


@CI
@seed(20261125)
@given(
    values=st.lists(
        st.floats(
            min_value=-1e3,
            max_value=1e3,
            allow_nan=False,
            allow_infinity=False,
            allow_subnormal=False,
            width=64,
        ),
        min_size=2,
        max_size=16,
    )
)
def test_property_normalization_moments(values: list[float]) -> None:
    window = np.asarray(values, dtype=np.float64)
    normalized = normalize(window)
    if _is_exact_constant([float(item) for item in window]):
        assert np.all(normalized == 0.0)
        return
    assert abs(float(np.mean(normalized))) <= 1e-8
    assert abs(float(np.mean(normalized * normalized)) - 1.0) <= 1e-8


@CI
@seed(20261125)
@given(
    query=st.lists(
        st.floats(
            min_value=-1e3,
            max_value=1e3,
            allow_nan=False,
            allow_infinity=False,
            allow_subnormal=False,
            width=64,
        ),
        min_size=2,
        max_size=8,
    ),
    candidate=st.lists(
        st.floats(
            min_value=-1e3,
            max_value=1e3,
            allow_nan=False,
            allow_infinity=False,
            allow_subnormal=False,
            width=64,
        ),
        min_size=2,
        max_size=8,
    ),
)
def test_property_distance_matches_reference(query: list[float], candidate: list[float]) -> None:
    left = np.asarray(query, dtype=np.float64)
    right = np.asarray(candidate, dtype=np.float64)
    _assert_close(distance_ed(left, right), _reference_distance(left, right))


@CI
@seed(20261125)
@given(
    left=st.lists(
        st.floats(
            min_value=-10.0,
            max_value=10.0,
            allow_nan=False,
            allow_infinity=False,
            allow_subnormal=False,
            width=64,
        ),
        min_size=2,
        max_size=12,
    ),
    right=st.lists(
        st.floats(
            min_value=-10.0,
            max_value=10.0,
            allow_nan=False,
            allow_infinity=False,
            allow_subnormal=False,
            width=64,
        ),
        min_size=2,
        max_size=12,
    ),
)
def test_property_upper_d2_is_conservative(left: list[float], right: list[float]) -> None:
    width = min(len(left), len(right))
    first = np.asarray(left[:width], dtype=np.float64)
    second = np.asarray(right[:width], dtype=np.float64)
    bound = upper_d2(first, second)
    assert math.isfinite(bound)
    assert Fraction.from_float(bound) >= _exact_d2(first, second)
