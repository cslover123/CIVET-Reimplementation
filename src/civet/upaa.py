"""Uniform segmentation and conservative UPAA features.

Paper definitions, journal page 2126:

- Definition 7 places segment edges at ``floor(j * l / m)``.
- Definition 8 replaces each segment by its mean.

``upaa`` is that mean. ``upaa_interval`` keeps an outward float64 enclosure of
the exact mean of the stored float64 values. It does not enclose an ideal
unrounded normalization, and it is not a pruning certificate. ``prepare_query``
scales the raw query to every admissible length, normalizes each result, then
builds those intervals and their componentwise envelope. That order is
Equation 14 extended from point coefficients to conservative intervals.
"""

from __future__ import annotations

import math

import numpy as np
from numba import njit

from civet.distance import prepare_scaled
from civet.types import (
    MAX_INDEX_LENGTH,
    MIN_LENGTH,
    BoundBox,
    F64,
    I64,
    IndexConfig,
    NumericalError,
    QueryCache,
    _require_f64,
    _require_int,
)


def segment_edges(l: int, m: int) -> I64:
    """Return the Definition 7 edges of a length-``l`` vector with ``m`` segments.

    Preconditions: ``l`` and ``m`` are integers, not Booleans, with
    ``2 <= l <= 512`` and ``1 <= m <= l``. The result has shape ``(m + 1,)``,
    dtype int64, starts at 0, ends at ``l``, and is strictly increasing.
    Time and the returned buffer are ``O(m)``.
    """
    length = _require_int("l", l, lo=MIN_LENGTH, hi=MAX_INDEX_LENGTH)
    segments = _require_int("m", m, lo=1, hi=length)
    edges = np.empty(segments + 1, dtype=np.int64)
    for index in range(segments + 1):
        edges[index] = (index * length) // segments
    if int(edges[0]) != 0 or int(edges[-1]) != length or np.any(np.diff(edges) <= 0):
        raise RuntimeError("floor segmentation did not cover the vector")
    return edges


def upaa(z: F64, m: int) -> F64:
    """Return the left-to-right mean of each floor segment.

    Preconditions match :func:`segment_edges` together with a finite
    one-dimensional C-contiguous float64 vector. This function does not
    normalize ``z``. A non-finite sum or mean raises ``NumericalError``.
    Time is ``O(l + m)`` and the result has length ``m``.
    """
    vector, segments = _require_feature_input(z, m)
    means = np.empty(segments, dtype=np.float64)
    status = _upaa_into(vector, np.int64(segments), means)
    if int(status) != 0:
        raise NumericalError("UPAA mean was not finite")
    return means


def upaa_interval(z: F64, m: int) -> BoundBox:
    """Return an outward enclosure of each exact segment mean.

    The enclosed numbers are the real means of the float64 values already
    stored in ``z``, one mean per Definition 7 segment. Singleton and
    constant segments keep that exact value. Every other segment widens each
    addition and the final division with ``math.nextafter``. A non-finite
    endpoint raises ``NumericalError``. Time is ``O(l + m)``.
    """
    vector, segments = _require_feature_input(z, m)
    lower = np.empty(segments, dtype=np.float64)
    upper = np.empty(segments, dtype=np.float64)
    _write_interval(vector, segments, lower, upper)
    return BoundBox(lower, upper)


class QueryFeatureError(NumericalError):
    """Canonical query vectors exist, but the UPAA box was not finite.

    ``vectors`` is the one ``prepare_scaled`` result already computed for this
    call. Callers must reuse it instead of normalizing the query again.
    """

    def __init__(self, vectors: tuple[np.ndarray, ...]) -> None:
        super().__init__("UPAA interval was not finite")
        self.vectors = vectors


def prepare_query(q: F64, cfg: IndexConfig) -> QueryCache:
    """Build canonical per-length query vectors and their UPAA envelope.

    Preconditions: ``q`` is a finite query accepted by ``prepare_scaled``, and
    ``cfg`` is an ``IndexConfig``. Every length in ``cfg.lengths`` is scaled
    and normalized on its own, then enclosed by :func:`upaa_interval`. The box
    is the componentwise minimum of those lower rows and maximum of those
    upper rows. ``prepare_scaled`` is called once. A vector with absolute
    value above 32 is not clamped; the resulting cache describes those stored
    floats and is not a certificate for later pruning. Time is ``O(validation
    + sum of admissible lengths + R * m)``.
    """
    if type(cfg) is not IndexConfig:
        raise ValueError("cfg must be an IndexConfig")
    scaled = prepare_scaled(q, cfg.lengths)
    count = cfg.lengths.r
    lower = np.empty((count, cfg.m), dtype=np.float64)
    upper = np.empty((count, cfg.m), dtype=np.float64)
    try:
        for offset, vector in enumerate(scaled):
            _write_interval(vector, cfg.m, lower[offset], upper[offset])
        box = BoundBox(lower.min(axis=0), upper.max(axis=0))
    except NumericalError as exc:
        raise QueryFeatureError(scaled) from exc
    return QueryCache(scaled, lower, upper, box, cfg.lengths)


def _require_feature_input(z: object, m: object) -> tuple[np.ndarray, int]:
    vector = _require_f64("z", z, ndim=1)
    length = int(vector.shape[0])
    if length < MIN_LENGTH or length > MAX_INDEX_LENGTH:
        raise ValueError(f"z length {length} is outside [{MIN_LENGTH}, {MAX_INDEX_LENGTH}]")
    segments = _require_int("m", m, lo=1, hi=length)
    return vector, segments


def _write_interval(z: np.ndarray, m: int, lower: np.ndarray, upper: np.ndarray) -> None:
    status = _upaa_interval_into(z, np.int64(m), lower, upper)
    if int(status) != 0:
        raise NumericalError("UPAA interval was not finite")


@njit(fastmath=False, cache=False)
def _upaa_into(z: np.ndarray, m: np.int64, out: np.ndarray) -> int:
    """Write left-to-right segment means. Return 1 when a mean is not finite."""
    length = np.int64(z.shape[0])
    segments = np.int64(m)
    for segment in range(segments):
        start = (segment * length) // segments
        stop = ((segment + np.int64(1)) * length) // segments
        total = 0.0
        for index in range(start, stop):
            total = total + z[index]
        if not math.isfinite(total):
            return 1
        mean = total / (stop - start)
        if not math.isfinite(mean):
            return 1
        out[segment] = mean
    return 0


@njit(fastmath=False, cache=False)
def _upaa_interval_into(z: np.ndarray, m: np.int64, lower: np.ndarray, upper: np.ndarray) -> int:
    """Write an outward mean interval for each floor segment.

    Return 1 when an endpoint is not finite. The caller raises
    ``NumericalError`` and does not keep a partial box.
    """
    length = np.int64(z.shape[0])
    segments = np.int64(m)
    for segment in range(segments):
        start = (segment * length) // segments
        stop = ((segment + np.int64(1)) * length) // segments
        width = stop - start
        if width == np.int64(1):
            lower[segment] = z[start]
            upper[segment] = z[start]
            continue
        first = z[start]
        constant = True
        for index in range(start + np.int64(1), stop):
            if z[index] != first:
                constant = False
                break
        if constant:
            lower[segment] = first
            upper[segment] = first
            continue
        sum_lo = 0.0
        sum_hi = 0.0
        for index in range(start, stop):
            value = z[index]
            sum_lo = math.nextafter(sum_lo + value, -math.inf)
            sum_hi = math.nextafter(sum_hi + value, math.inf)
        if not math.isfinite(sum_lo) or not math.isfinite(sum_hi):
            return 1
        lower[segment] = math.nextafter(sum_lo / width, -math.inf)
        upper[segment] = math.nextafter(sum_hi / width, math.inf)
        if (
            not math.isfinite(lower[segment])
            or not math.isfinite(upper[segment])
            or lower[segment] > upper[segment]
        ):
            return 1
    return 0
