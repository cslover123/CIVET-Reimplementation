"""Canonical uniform-scaling Euclidean distance.

Paper definitions, journal page 2125:

- Definition 4 copies query samples with a ceiling index. The query is scaled
  and the candidate is not.
- Definition 5 is z-normalization. This module uses the project population
  standard deviation, ``ddof=0``. The paper does not define a zero-variance
  result; the all-zero image of an exactly constant vector is project contract
  A01 in ``CIVET_PROJECT_SPEC.md``.
- Definition 6 divides the Euclidean distance of the two normalized vectors by
  ``sqrt(candidate length)``.

The numerical steps follow specification §7.3 and decision DEC-003. Kernels use
``math.frexp``, ``math.ldexp`` and ``math.nextafter`` because Numba 0.60.0 does
not compile ``np.ldexp``. ``fastmath`` is off and every summation is a
left-to-right scalar loop. This module does not prune, does not apply
``guard_d2``, and does not build UPAA features.

``upper_d2`` bounds the exact squared distance of the float64 values it
receives. It is not a bound on an ideal unrounded series, and a successful
finite result is not a proof that later index pruning is safe.
"""

from __future__ import annotations

import math

import numpy as np
from numba import njit

from civet.types import (
    MAX_INDEX_LENGTH,
    MAX_QUERY_LENGTH,
    MIN_LENGTH,
    F64,
    LengthRange,
    NumericalError,
)

_NORM_OK = 0
_NORM_FAIL = 1


def _require_length(name: str, value: object, *, lo: int, hi: int) -> int:
    """Reject Booleans and non-integers, then enforce an inclusive range."""
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
        raise ValueError(f"{name} must be an integer")
    number = int(value)
    if number < lo or number > hi:
        raise ValueError(f"{name}={number} is outside [{lo}, {hi}]")
    return number


def _require_vector(name: str, values: object, *, lo: int, hi: int) -> np.ndarray:
    """Accept one finite C-contiguous float64 vector without copying it.

    A non-float64 buffer is rejected rather than cast. The caller's values and
    writeable flag are left unchanged.
    """
    if not isinstance(values, np.ndarray):
        raise ValueError(f"{name} must be a numpy.ndarray")
    if values.dtype != np.float64:
        raise ValueError(f"{name} must have dtype float64")
    if values.ndim != 1:
        raise ValueError(f"{name} must be one-dimensional")
    if not values.flags.c_contiguous:
        raise ValueError(f"{name} must be C-contiguous")
    if values.size < lo or values.size > hi:
        raise ValueError(f"{name} length {values.size} is outside [{lo}, {hi}]")
    if not np.isfinite(values).all():
        raise ValueError(f"{name} must contain only finite values")
    return values


@njit(fastmath=False, cache=False)
def _scale_into(q: np.ndarray, target_length: int, out: np.ndarray) -> None:
    """Write Definition 4 into ``out`` using the integer ceiling map."""
    n = np.int64(q.shape[0])
    width = np.int64(target_length)
    one = np.int64(1)
    for offset in range(target_length):
        index = ((np.int64(offset) + one) * n + width - one) // width - one
        out[offset] = q[int(index)]


@njit(fastmath=False, cache=False)
def _normalize_into(x: np.ndarray, out: np.ndarray) -> int:
    """Population-normalize ``x`` into ``out``.

    Returns 0 on success. Returns 1 when a non-constant input does not produce
    a finite positive norm. The input buffer is only read.

    Non-constant values are scaled by ``math.ldexp`` before any subtraction.
    Differences are scaled again, then centered with a left-to-right two-pass
    mean. Both power-of-two scales cancel in exact arithmetic, so the result
    is the population z-normalized vector.
    """
    count = x.shape[0]
    first = x[0]
    constant = True
    max_abs = abs(first)
    for index in range(1, count):
        value = x[index]
        if value != first:
            constant = False
        magnitude = abs(value)
        if magnitude > max_abs:
            max_abs = magnitude
    if constant:
        for index in range(count):
            out[index] = 0.0
        return _NORM_OK
    if not math.isfinite(max_abs) or max_abs == 0.0:
        return _NORM_FAIL

    _, exponent = math.frexp(max_abs)
    shift = -exponent
    anchor = math.ldexp(x[0], shift)
    if not math.isfinite(anchor):
        return _NORM_FAIL
    difference_max = 0.0
    for index in range(count):
        scaled = math.ldexp(x[index], shift)
        if not math.isfinite(scaled):
            return _NORM_FAIL
        difference = scaled - anchor
        out[index] = difference
        magnitude = abs(difference)
        if magnitude > difference_max:
            difference_max = magnitude
    if not math.isfinite(difference_max) or difference_max == 0.0:
        return _NORM_FAIL

    _, difference_exponent = math.frexp(difference_max)
    difference_shift = -difference_exponent
    for index in range(count):
        scaled_difference = math.ldexp(out[index], difference_shift)
        if not math.isfinite(scaled_difference):
            return _NORM_FAIL
        out[index] = scaled_difference

    total = 0.0
    for index in range(count):
        total = total + out[index]
    mean = total / count
    if not math.isfinite(mean):
        return _NORM_FAIL
    sum_of_squares = 0.0
    for index in range(count):
        centered = out[index] - mean
        sum_of_squares = sum_of_squares + centered * centered
    if not math.isfinite(sum_of_squares) or sum_of_squares == 0.0:
        return _NORM_FAIL
    sigma = math.sqrt(sum_of_squares / count)
    if not math.isfinite(sigma) or sigma == 0.0:
        return _NORM_FAIL
    for index in range(count):
        normalized = (out[index] - mean) / sigma
        if not math.isfinite(normalized):
            return _NORM_FAIL
        out[index] = normalized
    return _NORM_OK


@njit(fastmath=False, cache=False)
def _sum_of_squares(left: np.ndarray, right: np.ndarray) -> float:
    """Left-to-right sum of squared float differences. No renormalization."""
    total = 0.0
    for index in range(left.shape[0]):
        difference = left[index] - right[index]
        total = total + difference * difference
    return total


@njit(fastmath=False, cache=False)
def _upper_d2_kernel(left: np.ndarray, right: np.ndarray) -> float:
    """Upward-rounded squared distance of two float64 vectors.

    Each finite subtraction is widened by one ``nextafter`` step on both sides.
    The selected absolute value is squared and moved toward ``+inf``. Each
    positive square is then added with an upward step. The final division by
    the length is also moved toward ``+inf``. Exact zero differences contribute
    zero, so identical vectors return ``0.0``. Overflow yields ``+inf``.
    """
    count = left.shape[0]
    accumulated = 0.0
    saw_positive = False
    for index in range(count):
        difference = left[index] - right[index]
        if not math.isfinite(difference):
            return math.inf
        if difference == 0.0:
            continue
        widened_high = math.nextafter(difference, math.inf)
        widened_low = math.nextafter(difference, -math.inf)
        high_abs = abs(widened_high)
        low_abs = abs(widened_low)
        absolute_upper = high_abs if high_abs >= low_abs else low_abs
        if not math.isfinite(absolute_upper):
            return math.inf
        product = absolute_upper * absolute_upper
        if not math.isfinite(product):
            return math.inf
        square_upper = math.nextafter(product, math.inf)
        if not math.isfinite(square_upper):
            return math.inf
        if square_upper == 0.0:
            continue
        saw_positive = True
        accumulated = accumulated + square_upper
        if not math.isfinite(accumulated):
            return math.inf
        accumulated = math.nextafter(accumulated, math.inf)
        if not math.isfinite(accumulated):
            return math.inf
    if not saw_positive:
        return 0.0
    quotient = accumulated / count
    if not math.isfinite(quotient):
        return math.inf
    rounded_up = math.nextafter(quotient, math.inf)
    if not math.isfinite(rounded_up):
        return math.inf
    return rounded_up


def _scale_array(q: np.ndarray, target_length: int) -> np.ndarray:
    scaled = np.empty(target_length, dtype=np.float64)
    _scale_into(q, target_length, scaled)
    return scaled


def _normalize_array(values: np.ndarray) -> np.ndarray:
    normalized = np.empty(values.shape[0], dtype=np.float64)
    status = _normalize_into(values, normalized)
    if status != _NORM_OK:
        raise NumericalError(
            "non-constant input did not produce a finite positive population norm"
        )
    return normalized


def scale_uniform(q: F64, p: int) -> F64:
    """Scale ``q`` to length ``p`` by Definition 4.

    Preconditions: ``q`` is a finite C-contiguous float64 vector of length
    2 through 4096, and ``p`` is an integer from 2 through 512. The result is
    a new array. ``q`` and its flags are not modified. The core copy is ``O(p)``;
    validating ``q`` is ``O(len(q))``.

    The last output sample is always the last input sample, because
    ``ceil(p*n/p) = n``.
    """
    query = _require_vector("q", q, lo=MIN_LENGTH, hi=MAX_QUERY_LENGTH)
    target_length = _require_length("p", p, lo=MIN_LENGTH, hi=MAX_INDEX_LENGTH)
    return _scale_array(query, target_length)


def normalize(x: F64) -> F64:
    """Return the population z-normalized copy of a window.

    Preconditions: ``x`` is finite, C-contiguous, float64, and has length 2
    through 512. That is the certified candidate-length domain. Longer inputs
    are rejected rather than treated as a supported retrieval length.

    An exactly constant vector, including mixed signed zeros, becomes an
    all-zero vector. A non-constant vector is not classified by an epsilon
    cutoff. Float64 arithmetic can still give two different inputs the same
    representable output. Non-finite results raise
    :class:`civet.types.NumericalError`. The input is
    not modified. Time and workspace are ``O(len(x))``.
    """
    window = _require_vector("x", x, lo=MIN_LENGTH, hi=MAX_INDEX_LENGTH)
    return _normalize_array(window)


def distance_from_z(qz: F64, sz: F64) -> float:
    """Length-normalized Euclidean distance of two already normalized vectors.

    Preconditions: both arguments are finite C-contiguous float64 vectors of
    equal length, from 2 through 512. This function does not normalize again.
    It evaluates ``sqrt(sum((qz_i-sz_i)^2)/length)`` from left to right and
    returns ``D``, not ``D^2``. A non-finite sum raises ``NumericalError``.
    Neither input is modified. The arithmetic is ``O(length)`` with ``O(1)``
    extra memory.
    """
    left = _require_vector("qz", qz, lo=MIN_LENGTH, hi=MAX_INDEX_LENGTH)
    right = _require_vector("sz", sz, lo=MIN_LENGTH, hi=MAX_INDEX_LENGTH)
    if left.shape[0] != right.shape[0]:
        raise ValueError("qz and sz must have the same length")
    return _distance_from_validated(left, right)


def distance_ed(q: F64, s: F64) -> float:
    """Definition 6 uniform-scaling distance from a raw query and candidate.

    The candidate length is the only scale target. The scaled query and the
    candidate are normalized separately, then passed to :func:`distance_from_z`.
    ``q`` has length 2 through 4096 and ``s`` has length 2 through 512. Neither
    buffer is modified. Validation is ``O(len(q)+len(s))`` and the distance
    arithmetic is ``O(len(s))``.
    """
    query = _require_vector("q", q, lo=MIN_LENGTH, hi=MAX_QUERY_LENGTH)
    candidate = _require_vector("s", s, lo=MIN_LENGTH, hi=MAX_INDEX_LENGTH)
    scaled = _scale_array(query, int(candidate.shape[0]))
    normalized_query = _normalize_array(scaled)
    normalized_candidate = _normalize_array(candidate)
    return _distance_from_validated(normalized_query, normalized_candidate)


def upper_d2(qz: F64, sz: F64) -> float:
    """Conservative squared distance of two finite float64 vectors.

    The bound applies to the exact real sum of squares of these float values
    divided by their length. It is computed by widening each subtraction,
    square, addition and division toward ``+inf``. One final ``nextafter`` on
    an ordinary rounded square is not used as a substitute. Identical vectors
    return ``0.0``. Overflow returns ``+inf``, which is not a finite distance
    and tells a later caller that the bound is not a finite certificate.

    Preconditions match :func:`distance_from_z`. Inputs are not modified and
    are not normalized again. ``guard_d2`` is not applied here.
    """
    left = _require_vector("qz", qz, lo=MIN_LENGTH, hi=MAX_INDEX_LENGTH)
    right = _require_vector("sz", sz, lo=MIN_LENGTH, hi=MAX_INDEX_LENGTH)
    if left.shape[0] != right.shape[0]:
        raise ValueError("qz and sz must have the same length")
    return float(_upper_d2_kernel(left, right))


def prepare_scaled(q: F64, lengths: LengthRange) -> tuple[F64, ...]:
    """Normalize a separate uniform scaling of ``q`` at every length in range.

    ``cache[0]`` has length ``lengths.lo`` and ``cache[-1]`` has length
    ``lengths.hi``. Each length is scaled and normalized on its own. The raw
    query is never normalized once and then reused at another length. The
    result is a tuple of read-only float64 arrays that do not alias ``q``.
    There is no global cache and no UPAA box.

    Core time and memory are ``O(sum of the output lengths)``. Validating the
    query adds ``O(len(q))``.
    """
    query = _require_vector("q", q, lo=MIN_LENGTH, hi=MAX_QUERY_LENGTH)
    if type(lengths) is not LengthRange:
        raise ValueError("lengths must be a LengthRange")
    cached: list[np.ndarray] = []
    for target_length in range(lengths.lo, lengths.hi + 1):
        normalized = _normalize_array(_scale_array(query, target_length))
        normalized.setflags(write=False)
        cached.append(normalized)
    return tuple(cached)


@njit(fastmath=False, cache=False)
def _finalize_distance(total: float, count: int) -> float:
    """Turn a left-to-right squared sum into canonical distance.

    The division is by the real window length and the root is ``math.sqrt``.
    ``distance_from_z``, ``distance_ed`` and the exhaustive tile kernel all
    call this function. A non-finite sum or root returns NaN; the Python
    boundary raises ``NumericalError`` and does not skip the candidate.
    """
    if count <= 0 or not math.isfinite(total):
        return math.nan
    distance = math.sqrt(total / count)
    if not math.isfinite(distance):
        return math.nan
    return distance


def _distance_from_validated(left: np.ndarray, right: np.ndarray) -> float:
    total = float(_sum_of_squares(left, right))
    distance = float(_finalize_distance(total, int(left.shape[0])))
    if not math.isfinite(distance):
        if not math.isfinite(total):
            raise NumericalError("squared distance sum was not finite")
        raise NumericalError("canonical distance was not finite")
    return float(distance)
