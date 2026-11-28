"""Downward squared UPAA bounds and a fail-closed prune decision.

The four public functions follow PROJECT_SPEC §11.1. They bound the exact
real squared distance of stored float64 vectors. They do not search, and a
BoundBox or QueryCache value is not by itself a pruning certificate.

``environment_certified`` stays false until a future search has checked the
IEEE-754 assumptions in ``docs/numerical_audit.md``. A test double may still
set ``heap.certified = True`` to exercise the decision arithmetic. Production
search must not do that while this function returns false.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numba import njit

from civet.types import (
    MAX_INDEX_LENGTH,
    MIN_LENGTH,
    BoundBox,
    F64,
    LengthRange,
    QueryCache,
    _require_int,
)

# Single project guard. Spec §7.3. Do not copy a second numeric value.
GUARD_D2 = 1e-8


def proven_absolute_error() -> float:
    """Return the conditional absolute bound ``E`` on ``abs(real(D)^2 - R)``.

    ``E = 2^{-30} + 2^{-37} + 2^{-39}``. The derivation is in
    ``docs/numerical_audit.md``. This is not an observed sample maximum.
    """
    return (2.0**-30) + (2.0**-37) + (2.0**-39)


def environment_certified() -> bool:
    """Return whether this process may certify pruning.

    The current Windows run has a conditional proof and runtime probes, not a
    certificate for every compilation path. Future search must keep pruning
    off while this returns false.
    """
    return False


def gap_interval(a: float, b: float, c: float, d: float) -> float:
    """Return a downward gap between extended intervals ``[a, b]`` and ``[c, d]``.

    Finite endpoints still have to convert to float64 without rounding.
    ``bool`` and ``numpy.bool_`` are rejected. A finite inverted interval
    raises ``ValueError``. ``NaN`` and an illegal infinite combination return
    ``0.0`` so they cannot become a positive pruning bound.

    Legal non-empty extended intervals may use ``-inf`` or ``+inf`` as an
    outer endpoint. A positive result is produced only when the two inner
    endpoints of a strict separation are both finite; that subtraction is
    then rounded downward. Overlap, touching, and a subtraction that would
    overflow return ``0.0``. This scalar helper does not make ``box_lb2``
    accept a SAX box that contains infinity.

    The real value of a finite result is at most the exact gap. Time and
    extra space are ``O(1)``.
    """
    left_lo = _extended_endpoint("a", a)
    left_hi = _extended_endpoint("b", b)
    right_lo = _extended_endpoint("c", c)
    right_hi = _extended_endpoint("d", d)
    if left_lo is None or left_hi is None or right_lo is None or right_hi is None:
        return 0.0
    if math.isfinite(left_lo) and math.isfinite(left_hi) and left_lo > left_hi:
        raise ValueError("interval endpoints must be ordered")
    if math.isfinite(right_lo) and math.isfinite(right_hi) and right_lo > right_hi:
        raise ValueError("interval endpoints must be ordered")
    if not _extended_ordered(left_lo, left_hi) or not _extended_ordered(right_lo, right_hi):
        return 0.0
    if left_hi < right_lo and math.isfinite(left_hi) and math.isfinite(right_lo):
        return _down_positive(right_lo - left_hi)
    if right_hi < left_lo and math.isfinite(right_hi) and math.isfinite(left_lo):
        return _down_positive(left_lo - right_hi)
    return 0.0


def pair_lb2(qbox: BoundBox, sbox: BoundBox, l: int, m: int) -> float:
    """Return a downward pair bound ``floor(l/m) / l * sum(gap^2)``.

    Preconditions: both arguments are ``BoundBox`` values of dimension ``m``,
    ``2 <= l <= 512`` and ``1 <= m <= l``. Structural validity does not prove
    that the boxes contain the segment means of a particular vector. When the
    squares cannot be certified, the result is ``0.0``. The summation kernel
    is ``O(m)``. This wrapper also checks both boxes before that kernel.
    """
    if type(qbox) is not BoundBox or type(sbox) is not BoundBox:
        raise ValueError("qbox and sbox must be BoundBox values")
    length = _require_int("l", l, lo=MIN_LENGTH, hi=MAX_INDEX_LENGTH)
    segments = _require_int("m", m, lo=1, hi=length)
    _require_box_axes(qbox, segments)
    _require_box_axes(sbox, segments)
    total = _down_sum_gap_squares(qbox.lower, qbox.upper, sbox.lower, sbox.upper)
    if not math.isfinite(total):
        return 0.0
    return _down_ratio_product(length // segments, length, float(total))


def box_lb2(query: QueryCache, box: BoundBox, min_length: int, m: int) -> float:
    """Return a downward set bound ``t / (m*(t+1)) * sum(gap^2)``.

    ``t = floor(min_length / m)`` and the gaps use ``query.box``. Preconditions:
    ``query`` is a ``QueryCache``, ``min_length`` lies in ``query.lengths``,
    and ``m`` matches that cache. Every member represented by ``box`` must
    have length at least ``min_length``, and both boxes must cover those
    members. This function cannot recover a false ``min_length``. An
    uncertified arithmetic result is ``0.0``. The summation kernel is
    ``O(m)``. This wrapper also checks the query vectors and both boxes, so
    its cost is not only ``O(m)``. A later search can validate a trusted
    cache once and then call the kernel directly. The checks stay in place.
    """
    if type(query) is not QueryCache:
        raise ValueError("query must be a QueryCache")
    if type(box) is not BoundBox:
        raise ValueError("box must be a BoundBox")
    shortest = _require_int(
        "min_length",
        min_length,
        lo=query.lengths.lo,
        hi=query.lengths.hi,
    )
    segments = _require_int("m", m, lo=1, hi=query.lengths.lo)
    _require_query_axes(query, segments)
    _require_box_axes(box, segments)
    width = shortest // segments
    total = _down_sum_gap_squares(query.box.lower, query.box.upper, box.lower, box.upper)
    if not math.isfinite(total):
        return 0.0
    return _down_ratio_product(width, segments * (width + 1), float(total))


@dataclass(frozen=True, slots=True)
class DecodedBox:
    """Closed extended box produced by SAX or iSAX decoding.

    Each coordinate may be ``[finite, finite]``, ``[-inf, finite]``,
    ``[finite, +inf]``, or ``[-inf, +inf]``. ``NaN``, ``[+inf, +inf]``,
    ``[-inf, -inf]``, and an inverted pair are rejected. Infinity is stored
    as a real infinite float64 value. This type does not weaken ``BoundBox``.
    """

    lower: F64
    upper: F64

    def __post_init__(self) -> None:
        lower = _lock_extended("lower", self.lower)
        upper = _lock_extended("upper", self.upper)
        if lower.shape != upper.shape:
            raise ValueError("lower and upper must have the same shape")
        for index in range(int(lower.shape[0])):
            if not _decoded_pair_ok(float(lower[index]), float(upper[index])):
                raise ValueError("decoded endpoints are not a legal extended interval")
        object.__setattr__(self, "lower", lower)
        object.__setattr__(self, "upper", upper)

    def __eq__(self, other: object) -> bool:
        if type(other) is not DecodedBox:
            return NotImplemented
        return np.array_equal(self.lower, other.lower) and np.array_equal(self.upper, other.upper)


def decoded_box_lb2(query: QueryCache, box: DecodedBox, min_length: int, m: int) -> float:
    """Return the downward set bound of one decoded envelope or node box.

    The formula is ``t / (m*(t+1)) * sum(gap^2)`` with
    ``t = floor(min_length / m)``. ``query.box`` stays a finite ``BoundBox``.
    ``box`` is a ``DecodedBox`` and may contain real infinity. The summation
    reuses the finite-box kernel: after the extended interval has been
    checked, a strict separation only subtracts two finite inner endpoints.

    No ``guard_d2`` is added here. A non-finite sum becomes ``0.0``. A legal
    structure does not prove that ``min_length`` is the true shortest member
    or that the query cache came from the claimed query. This function does
    not prune. The kernel is ``O(m)``; the wrapper also checks the query
    vectors and the decoded box.
    """
    if type(query) is not QueryCache:
        raise ValueError("query must be a QueryCache")
    if type(box) is not DecodedBox:
        raise ValueError("box must be a DecodedBox")
    shortest = _require_int(
        "min_length",
        min_length,
        lo=query.lengths.lo,
        hi=query.lengths.hi,
    )
    segments = _require_int("m", m, lo=1, hi=query.lengths.lo)
    _require_query_axes(query, segments)
    _require_decoded_axes(box, segments)
    width = shortest // segments
    total = _down_sum_gap_squares(query.box.lower, query.box.upper, box.lower, box.upper)
    if not math.isfinite(total):
        return 0.0
    return _down_ratio_product(width, segments * (width + 1), float(total))


def can_prune(lb2: float, heap: object) -> bool:
    """Return whether ``lb2`` is strictly above the guarded heap threshold.

    The heap object is a read-only protocol, not a search structure. It needs
    ``certified is True`` and ``threshold2()``. Missing certification, a heap
    that is not full (``+inf``), a non-finite or negative value, or a
    threshold that overflows after ``guard_d2`` all return false. The
    comparison is ``lb2 > nextafter(threshold2() + GUARD_D2, +inf)``. Equality
    does not prune. Time is ``O(1)`` only when ``threshold2`` is cached; this
    module does not implement that cache.
    """
    if getattr(heap, "certified", False) is not True:
        return False
    threshold_fn = getattr(heap, "threshold2", None)
    if not callable(threshold_fn):
        return False
    try:
        raw_threshold = threshold_fn()
    except Exception:
        return False
    bound = _decision_float(lb2)
    threshold = _decision_float(raw_threshold)
    if bound is None or threshold is None or bound < 0.0 or threshold < 0.0:
        return False
    widened = threshold + GUARD_D2
    if not math.isfinite(widened):
        return False
    safe = math.nextafter(widened, math.inf)
    if not math.isfinite(safe):
        return False
    return bound > safe


def _extended_endpoint(name: str, value: object) -> float | None:
    """Return a float64 endpoint, keeping ``±inf`` and rejecting lossy values.

    ``None`` means NaN or another non-numeric value that must not create a
    positive gap. A boolean or an integer that float64 cannot hold raises
    ``ValueError``.
    """
    if isinstance(value, (bool, np.bool_)):
        raise ValueError(f"{name} must not be a boolean")
    if isinstance(value, (float, np.floating)):
        number = float(value)
        if isinstance(value, np.floating) and value.dtype != np.float64:
            restored = np.array(number, dtype=value.dtype)
            original = np.array(value, dtype=value.dtype)
            if not (np.isnan(original) and np.isnan(restored)) and restored != original:
                raise ValueError(f"{name} is not an exact float64 value")
        if math.isnan(number):
            return None
        return number
    if isinstance(value, (int, np.integer)):
        try:
            integer = int(value)
            number = float(integer)
        except (OverflowError, ValueError, ArithmeticError) as exc:
            raise ValueError(f"{name} is not an exact float64 value") from exc
        if not math.isfinite(number) or int(number) != integer:
            raise ValueError(f"{name} is not an exact float64 value")
        return number
    raise ValueError(f"{name} must be a real endpoint")


def _extended_ordered(left: float, right: float) -> bool:
    """Return whether ``[left, right]`` is a non-empty extended closed interval."""
    if math.isnan(left) or math.isnan(right):
        return False
    if left == math.inf or right == -math.inf:
        return False
    if left == -math.inf or right == math.inf:
        return True
    return left <= right


def _down_positive(difference: float) -> float:
    """Downward-round one positive subtraction. Overflow yields ``0.0``."""
    if not math.isfinite(difference) or difference <= 0.0:
        return 0.0
    lowered = math.nextafter(difference, -math.inf)
    if lowered <= 0.0:
        return 0.0
    return lowered


def _down_ratio_product(numerator: int, denominator: int, total: float) -> float:
    if total == 0.0:
        return 0.0
    if numerator <= 0 or denominator <= 0 or not math.isfinite(total) or total < 0.0:
        return 0.0
    quotient = float(numerator) / float(denominator)
    if not math.isfinite(quotient) or quotient <= 0.0:
        return 0.0
    ratio = quotient if quotient == 0.0 else math.nextafter(quotient, -math.inf)
    if ratio <= 0.0:
        return 0.0
    product = ratio * total
    if not math.isfinite(product) or product <= 0.0:
        return 0.0
    lowered = math.nextafter(product, -math.inf)
    if lowered <= 0.0:
        return 0.0
    return lowered


def _decision_float(value: object) -> float | None:
    """Return a finite nonnegative float64, or ``None`` when conversion is unsafe."""
    try:
        number = _exact_finite_float("value", value)
    except (ValueError, OverflowError, ArithmeticError):
        return None
    if number is None or not math.isfinite(number) or number < 0.0:
        return None
    return number


def _exact_finite_float(name: str, value: object) -> float | None:
    """Convert ``value`` only when float64 keeps it exactly.

    Non-finite floats return ``None``. Integers and higher-precision numbers
    that would round raise ``ValueError`` instead of narrowing an interval.
    """
    if isinstance(value, (bool, np.bool_)):
        raise ValueError(f"{name} must not be a boolean")
    if isinstance(value, (float, np.floating)):
        number = float(value)
        if isinstance(value, np.floating) and value.dtype != np.float64:
            restored = np.array(number, dtype=value.dtype)
            original = np.array(value, dtype=value.dtype)
            if not (np.isnan(original) and np.isnan(restored)) and restored != original:
                raise ValueError(f"{name} is not an exact float64 value")
        if not math.isfinite(number):
            return None
        return number
    if isinstance(value, (int, np.integer)):
        integer = int(value)
        number = float(integer)
        if not math.isfinite(number) or int(number) != integer:
            raise ValueError(f"{name} is not an exact float64 value")
        return number
    raise ValueError(f"{name} must be a real endpoint")


def _decoded_pair_ok(left: float, right: float) -> bool:
    """Accept one non-empty extended interval and reject degenerate infinities."""
    if math.isnan(left) or math.isnan(right):
        return False
    if left == math.inf or right == -math.inf:
        return False
    if left == -math.inf and right == -math.inf:
        return False
    if left == -math.inf or right == math.inf:
        return True
    return left <= right


def _lock_extended(name: str, values: object) -> np.ndarray:
    """Snapshot one decoded axis without turning infinity into a finite value."""
    if not isinstance(values, np.ndarray):
        raise ValueError(f"{name} must be a numpy.ndarray")
    if values.dtype != np.float64 or values.ndim != 1 or values.size == 0:
        raise ValueError(f"{name} must be a non-empty 1-d float64 vector")
    if not values.flags.c_contiguous:
        raise ValueError(f"{name} must be C-contiguous")
    if np.isnan(values).any():
        raise ValueError(f"{name} must not contain NaN")
    payload = values.tobytes(order="C")
    snapshot = np.frombuffer(payload, dtype=np.float64)
    if snapshot.shape != values.shape or snapshot.flags.writeable:
        raise ValueError(f"{name} snapshot does not match the input")
    return snapshot


def _require_decoded_axes(box: DecodedBox, segments: int) -> None:
    """Reject a decoded box whose metadata no longer matches its contract."""
    if type(box) is not DecodedBox:
        raise ValueError("box must be a DecodedBox")
    for name, values in (("lower", box.lower), ("upper", box.upper)):
        if (
            not isinstance(values, np.ndarray)
            or values.dtype != np.float64
            or values.ndim != 1
            or values.shape != (segments,)
            or not values.flags.c_contiguous
        ):
            raise ValueError(f"{name} must be a C-contiguous float64 vector of length {segments}")
        if np.isnan(values).any():
            raise ValueError(f"{name} must not contain NaN")
    for index in range(segments):
        if not _decoded_pair_ok(float(box.lower[index]), float(box.upper[index])):
            raise ValueError("decoded endpoints are not a legal extended interval")


def _require_box_axes(box: BoundBox, segments: int) -> None:
    """Reject a box whose ndarray metadata is no longer a finite 1-d row."""
    if type(box) is not BoundBox:
        raise ValueError("box must be a BoundBox")
    _require_f64_vector(box.lower, segments, "lower")
    _require_f64_vector(box.upper, segments, "upper")
    if np.any(box.lower > box.upper):
        raise ValueError("lower must be componentwise <= upper")


def _require_f64_vector(values: object, segments: int, name: str) -> None:
    if not isinstance(values, np.ndarray):
        raise ValueError(f"{name} must be a numpy.ndarray")
    if values.dtype != np.float64 or values.ndim != 1 or values.shape != (segments,):
        raise ValueError(f"{name} must have shape ({segments},) and dtype float64")
    if not values.flags.c_contiguous:
        raise ValueError(f"{name} must be C-contiguous")
    if not np.isfinite(values).all():
        raise ValueError(f"{name} must be finite")


def _require_query_axes(query: QueryCache, segments: int) -> None:
    """Check cache dimensions without recomputing its UPAA features."""
    if type(query) is not QueryCache or type(query.lengths) is not LengthRange:
        raise ValueError("query must be a QueryCache")
    count = query.lengths.r
    lower = query.lower_by_length
    upper = query.upper_by_length
    for name, values in (("lower_by_length", lower), ("upper_by_length", upper)):
        if (
            not isinstance(values, np.ndarray)
            or values.dtype != np.float64
            or values.ndim != 2
            or values.shape != (count, segments)
            or not values.flags.c_contiguous
            or not np.isfinite(values).all()
        ):
            raise ValueError(f"{name} must be a finite C-contiguous ({count}, {segments}) array")
    if np.any(lower > upper):
        raise ValueError("per-length lower must be componentwise <= upper")
    covered_lower = np.min(lower, axis=0)
    covered_upper = np.max(upper, axis=0)
    if np.any(query.box.lower > covered_lower) or np.any(query.box.upper < covered_upper):
        raise ValueError("query box must cover every per-length bound")
    vectors = query.z_by_length
    if type(vectors) is not tuple or len(vectors) != count:
        raise ValueError("z_by_length must contain one vector per length")
    for offset, vector in enumerate(vectors):
        _require_f64_vector(vector, query.lengths.lo + offset, f"z_by_length[{offset}]")
    _require_box_axes(query.box, segments)


@njit(fastmath=False, cache=False)
def _down_sum_gap_squares(
    left_lower: np.ndarray,
    left_upper: np.ndarray,
    right_lower: np.ndarray,
    right_upper: np.ndarray,
) -> float:
    """Downward sum of squared interval gaps. ``NaN`` means uncertified."""
    total = 0.0
    segments = left_lower.shape[0]
    for index in range(segments):
        left_lo = left_lower[index]
        left_hi = left_upper[index]
        right_lo = right_lower[index]
        right_hi = right_upper[index]
        gap = 0.0
        if left_hi < right_lo:
            difference = right_lo - left_hi
            if math.isfinite(difference) and difference > 0.0:
                gap = math.nextafter(difference, -math.inf)
        elif right_hi < left_lo:
            difference = left_lo - right_hi
            if math.isfinite(difference) and difference > 0.0:
                gap = math.nextafter(difference, -math.inf)
        if gap < 0.0 or not math.isfinite(gap):
            gap = 0.0
        if gap == 0.0:
            continue
        product = gap * gap
        if not math.isfinite(product):
            return math.nan
        square = math.nextafter(product, -math.inf)
        if square < 0.0 or not math.isfinite(square):
            square = 0.0
        if square == 0.0:
            continue
        summed = total + square
        if not math.isfinite(summed):
            return math.nan
        total = math.nextafter(summed, -math.inf)
        if total < 0.0 or not math.isfinite(total):
            return math.nan
    return total


@njit(fastmath=False, cache=False)
def _rounding_probe(left: float, right: float) -> tuple:
    """Runtime arithmetic used by the numeric audit. Arguments must not be constants folded away."""
    added = left + right
    product = left * right
    upward = math.nextafter(left, math.inf)
    downward = math.nextafter(left, -math.inf)
    return added, product, upward, downward
