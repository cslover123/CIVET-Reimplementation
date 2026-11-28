"""Independent mathematical oracle for tiny correctness checks.

The scaling index uses integer ``divmod`` ceiling. Moments are exact
``Fraction`` values of the float64 inputs, and square roots use a local
``Decimal`` context. This is not the production ``frexp``/``ldexp`` kernel
and it does not enumerate candidates through ``civet.data``.

Returned distances are Python floats. Exact constant identities from the
project numerical policy are returned as ``0.0`` or ``1.0`` only after the
general formula agrees. Other results are not snapped to 0, 1, or 2.
Sorting uses those floats and ``Match.key``. A high-precision tie is not
merged with a canonical float64 ranking.
"""

from __future__ import annotations

import math
from decimal import Decimal, localcontext
from fractions import Fraction

import numpy as np

from civet.types import (
    MAX_INDEX_LENGTH,
    MAX_QUERY_LENGTH,
    MIN_LENGTH,
    F64,
    LengthRange,
    Match,
    NumericalError,
    SeriesStore,
)

_INT64_MAX = 2**63 - 1
_MIN_DECIMAL_DIGITS = 80
_CONSTANT_IDENTITY_TOLERANCE = Decimal("1e-20")


def _require_k(value: object) -> int:
    """Reject Booleans and non-integers, then enforce ``1 <= k <= int64 max``."""
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
        raise ValueError("k must be an integer")
    number = int(value)
    if number < 1 or number > _INT64_MAX:
        raise ValueError(f"k={number} is outside [1, {_INT64_MAX}]")
    return number


def _require_vector(name: str, values: object, *, lo: int, hi: int) -> np.ndarray:
    """Accept one finite C-contiguous float64 vector without copying it."""
    if not isinstance(values, np.ndarray):
        raise ValueError(f"{name} must be a numpy.ndarray")
    if values.dtype != np.float64:
        raise ValueError(f"{name} must have dtype float64")
    if values.ndim != 1:
        raise ValueError(f"{name} must be one-dimensional")
    if not values.flags.c_contiguous:
        raise ValueError(f"{name} must be C-contiguous")
    count = int(values.size)
    if count < lo or count > hi:
        raise ValueError(f"{name} length {count} is outside [{lo}, {hi}]")
    for item in values:
        if not math.isfinite(float(item)):
            raise ValueError(f"{name} must contain only finite values")
    return values


def _ceil_sample(values: np.ndarray, target_length: int) -> list[float]:
    """Copy Definition 4 by an integer ceiling that is not the production index."""
    source_length = int(values.shape[0])
    scaled: list[float] = []
    for position in range(1, target_length + 1):
        quotient, remainder = divmod(position * source_length, target_length)
        if remainder != 0:
            quotient += 1
        scaled.append(float(values[quotient - 1]))
    return scaled


def _is_constant(values: list[float]) -> bool:
    """Exact equality, so signed zeros match and nearby floats do not."""
    first = values[0]
    return all(item == first for item in values)


def _decimal_digits(value: Fraction) -> int:
    """Digits that cover the fraction's magnitude and leave guard digits."""
    width = value.numerator.bit_length() + value.denominator.bit_length()
    return max(_MIN_DECIMAL_DIGITS, width // 3 + 40)


def _population_z(values: list[float]) -> list[Decimal]:
    """Population z-normalization from exact moments of the float values."""
    if _is_constant(values):
        return [Decimal(0)] * len(values)
    samples = [Fraction.from_float(item) for item in values]
    count = len(samples)
    mean = sum(samples, start=Fraction(0)) / count
    centered = [sample - mean for sample in samples]
    variance = sum((item * item for item in centered), start=Fraction(0)) / count
    if variance == 0:
        raise NumericalError(
            "non-constant input produced a zero population variance"
        )
    digits = _decimal_digits(variance)
    for item in centered:
        digits = max(digits, _decimal_digits(item))
    with localcontext() as context:
        context.prec = digits
        sigma = (Decimal(variance.numerator) / Decimal(variance.denominator)).sqrt()
        if not sigma.is_finite() or sigma == 0:
            raise NumericalError("population scale was not finite and positive")
        normalized: list[Decimal] = []
        for item in centered:
            value = (Decimal(item.numerator) / Decimal(item.denominator)) / sigma
            if not value.is_finite():
                raise NumericalError("normalized value was not finite")
            normalized.append(value)
        return normalized


def _general_distance(left: list[float], right: list[float]) -> Decimal:
    """Definition 6 from the two raw windows, without a constant shortcut."""
    count = len(left)
    left_z = _population_z(left)
    right_z = _population_z(right)
    digits = _MIN_DECIMAL_DIGITS
    for value in left_z:
        digits = max(digits, len(value.as_tuple().digits) + 20)
    for value in right_z:
        digits = max(digits, len(value.as_tuple().digits) + 20)
    with localcontext() as context:
        context.prec = min(max(digits, _MIN_DECIMAL_DIGITS), 200)
        total = Decimal(0)
        for first, second in zip(left_z, right_z, strict=True):
            difference = first - second
            total += difference * difference
        distance = (total / Decimal(count)).sqrt()
    if not distance.is_finite() or distance < 0:
        raise NumericalError("oracle distance was not finite and non-negative")
    return distance


def oracle_distance(q: F64, s: F64) -> float:
    """Independent Definition 6 distance from a raw query and candidate.

    Preconditions: both arguments are finite, one-dimensional, C-contiguous
    float64 arrays. ``q`` has length 2 through 4096 and ``s`` has length 2
    through 512. Neither buffer nor its flags are modified.

    The query is scaled with integer ceiling division, then both sides are
    population-normalized. An exactly constant pair returns ``0.0``. A pair
    with one exactly constant side returns ``1.0`` when the general formula
    agrees. Those identities are project policy, not a paper zero-variance
    rule. The result is ``D``, not ``D`` squared, and it is not clamped.

    Time is linear in the candidate length for ordinary data. Fraction and
    Decimal cost also depends on the exponent range. Invalid input raises
    ``ValueError``. A non-finite high-precision result raises
    :class:`civet.types.NumericalError`.
    """
    query = _require_vector("q", q, lo=MIN_LENGTH, hi=MAX_QUERY_LENGTH)
    candidate = _require_vector("s", s, lo=MIN_LENGTH, hi=MAX_INDEX_LENGTH)
    scaled = _ceil_sample(query, int(candidate.shape[0]))
    raw_candidate = [float(item) for item in candidate]
    distance = _general_distance(scaled, raw_candidate)
    query_constant = _is_constant(scaled)
    candidate_constant = _is_constant(raw_candidate)
    if query_constant and candidate_constant:
        if abs(distance) > _CONSTANT_IDENTITY_TOLERANCE:
            raise NumericalError("constant pair did not agree with distance 0")
        return 0.0
    if query_constant or candidate_constant:
        if abs(distance - Decimal(1)) > _CONSTANT_IDENTITY_TOLERANCE:
            raise NumericalError("constant mismatch did not agree with distance 1")
        return 1.0
    result = float(distance)
    if not math.isfinite(result) or result < 0.0:
        raise NumericalError("oracle float distance was not finite and non-negative")
    return result


def oracle_search(
    store: SeriesStore,
    q: F64,
    lengths: LengthRange,
    k: int,
) -> tuple[Match, ...]:
    """Rank every legal window by this oracle's own float distance.

    Preconditions: ``store`` is a ``SeriesStore``, ``q`` is a legal query,
    ``lengths`` is a ``LengthRange``, and ``k`` is an integer of at least 1.
    An empty store still requires a legal query and ``k``.

    Enumeration is length-major and does not call the production candidate
    iterator. Windows never cross records. Every legal window is scored,
    including overlaps and duplicate values with different identifiers.
    The full list is sorted by ``Match.key``, which is
    ``(distance, series_id, start, length)``. There is no tolerance merge
    and no heap. The result has length ``min(k, C)``; no legal windows
    gives an empty tuple.

    Time is ``O(C * average length + C log C)`` arithmetic steps, with extra
    memory ``O(C)`` for the match list. High-precision arithmetic can cost
    more than that expression. This function is for tiny correctness sets.
    """
    if type(store) is not SeriesStore:
        raise ValueError("store must be a SeriesStore")
    if type(lengths) is not LengthRange:
        raise ValueError("lengths must be a LengthRange")
    limit = _require_k(k)
    query = _require_vector("q", q, lo=MIN_LENGTH, hi=MAX_QUERY_LENGTH)
    found: list[Match] = []
    for record in store:
        series_length = len(record.values)
        for width in range(lengths.lo, lengths.hi + 1):
            for start in range(series_length - width + 1):
                window = record.values[start : start + width]
                distance = oracle_distance(query, window)
                found.append(Match(distance, record.id, start, width))
    found.sort(key=lambda item: item.key)
    return tuple(found[:limit])
