"""Frozen data contracts for Problem 1 and PROJECT_SPEC §11.

Paper Problem 1 (p. 2125): given one series, a closed length range, and K,
return K subsequences whose uniform-scaling normalized distance is minimal.
This module does not compute that distance. Project extensions that are already
fixed by the specification, and are therefore part of the frozen API, are:

- several independent series, addressed by ``series_id`` (§2 [D]);
- 0-based ``(series_id, start, length)`` identifiers (§7.1);
- deterministic tie order ``(distance, series_id, start, length)`` (§7.7).

No scaling, normalization, UPAA, bound, or search routine is defined here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Any, Iterable, Mapping

import numpy as np
from numpy.typing import NDArray

F64 = NDArray[np.float64]
I64 = NDArray[np.int64]
U8 = NDArray[np.uint8]

# §7.1 domain caps. They are project limits, not paper theorems.
MIN_LENGTH = 2
MAX_INDEX_LENGTH = 512
MAX_QUERY_LENGTH = 4096
MAX_SAX_BITS = 8
INT64_MIN = -2**63
INT64_MAX = 2**63 - 1

_TERMINAL_FIELDS = (
    "exact_evaluated",
    "pruned_pair",
    "pruned_block",
    "pruned_env",
    "pruned_node",
    "pruned_start",
)
_COUNT_FIELDS = (
    "total_candidates",
    *_TERMINAL_FIELDS,
    "visited_nodes",
    "visited_leaves",
    "visited_envelopes",
    "bound_calls",
    "uncertified_fallbacks",
    "heap_updates",
    "seed_exact_evaluated",
    "refinement_exact_evaluated",
)


class NumericalError(Exception):
    """Raised when the canonical numeric policy cannot certify a finite result.

    Specified by §7.3. Callers must fail the whole build or query. Skipping the
    offending candidate is not a valid recovery.
    """


class MemoryBudgetExceeded(Exception):
    """Raised when a worker crosses the hard memory budget in §17.3."""


class IndexMode(str, Enum):
    """Index modes named in §11. Exhaustive search stays a separate API."""

    PAIR = "pair"
    BLOCK = "block"
    ENVELOPE = "envelope"
    USI = "usi"


def _require_int(name: str, value: object, *, lo: int, hi: int | None = None) -> int:
    """Return a Python ``int`` inside the inclusive bounds, or raise ValueError."""
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
        raise ValueError(f"{name} must be an integer")
    number = int(value)
    if number < INT64_MIN or number > INT64_MAX:
        raise ValueError(f"{name} is outside int64")
    if number < lo or (hi is not None and number > hi):
        upper = "unbounded" if hi is None else str(hi)
        raise ValueError(f"{name}={number} is outside [{lo}, {upper}]")
    return number


def _require_bool(name: str, value: object) -> bool:
    if type(value) is not bool:
        raise ValueError(f"{name} must be a bool")
    return value


def _require_finite_float(name: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (float, np.floating)):
        raise ValueError(f"{name} must be a float64 distance")
    number = float(value)
    if not np.isfinite(number):
        raise ValueError(f"{name} must be finite")
    if number < 0.0:
        raise ValueError(f"{name} must be >= 0")
    return number


def _require_f64(name: str, values: object, *, ndim: int) -> np.ndarray:
    """Reject a buffer that is not a finite C-contiguous float64 array.

    The returned object is the caller's array. This function does not copy it
    and does not change its flags. Non-float64 input is rejected rather than
    coerced (§7.1).
    """
    if not isinstance(values, np.ndarray):
        raise ValueError(f"{name} must be a numpy.ndarray")
    if values.dtype != np.float64:
        raise ValueError(f"{name} must have dtype float64")
    if values.ndim != ndim:
        raise ValueError(f"{name} must have ndim {ndim}")
    if not values.flags.c_contiguous:
        raise ValueError(f"{name} must be C-contiguous")
    if values.size == 0:
        raise ValueError(f"{name} must be non-empty")
    if not np.isfinite(values).all():
        raise ValueError(f"{name} must contain only finite values")
    return values


def _lock_f64(name: str, values: object, *, ndim: int) -> np.ndarray:
    """Return a bytes-backed snapshot for boxes and query caches.

    The caller’s array and flags are not changed. The snapshot keeps the
    validated shape, including one- and two-dimensional arrays. ``OWNDATA`` is
    false because the bytes object owns the buffer. ``setflags(write=True)``
    cannot reopen that buffer. ndarray metadata such as ``shape`` can still be
    reassigned; algorithms must not do that.
    """
    validated = _require_f64(name, values, ndim=ndim)
    payload = validated.tobytes(order="C")
    flat = np.frombuffer(payload, dtype=np.float64)
    snapshot = flat if validated.ndim == 1 else flat.reshape(validated.shape)
    if snapshot.shape != validated.shape or snapshot.dtype != np.float64:
        raise ValueError(f"{name} snapshot does not match the input")
    if snapshot.flags.writeable:
        raise ValueError(f"{name} snapshot is writeable")
    return snapshot


def _snapshot_series_values(values: object) -> np.ndarray:
    """Copy one series into an immutable bytes buffer and view it as float64.

    ``tobytes`` is the only persistent copy. ``numpy.frombuffer`` borrows that
    bytes object, so the array's lifetime does not depend on the caller and
    ``OWNDATA`` stays false. A later ``setflags(write=True)`` cannot reopen an
    immutable buffer. The caller's array and flags are left unchanged.
    """
    validated = _require_f64("values", values, ndim=1)
    payload = validated.tobytes(order="C")
    owned = np.frombuffer(payload, dtype=np.float64)
    if owned.shape != validated.shape or owned.dtype != np.float64:
        raise ValueError("values snapshot does not match the input")
    return owned


@dataclass(frozen=True, slots=True)
class LengthRange:
    """Closed integer length interval ``[lo, hi]`` from Paper Problem 1.

    Preconditions: ``2 <= lo <= hi <= 512`` (§7.1). The paper itself does not
    impose 512; that cap is the project safety limit.
    """

    lo: int
    hi: int

    def __post_init__(self) -> None:
        lo = _require_int("lo", self.lo, lo=MIN_LENGTH, hi=MAX_INDEX_LENGTH)
        hi = _require_int("hi", self.hi, lo=MIN_LENGTH, hi=MAX_INDEX_LENGTH)
        if lo > hi:
            raise ValueError(f"lo={lo} is greater than hi={hi}")
        object.__setattr__(self, "lo", lo)
        object.__setattr__(self, "hi", hi)

    @property
    def r(self) -> int:
        """Number of admissible lengths, ``R = hi - lo + 1`` (§7.1)."""
        return self.hi - self.lo + 1


@dataclass(frozen=True, slots=True)
class IndexConfig:
    """Frozen build configuration. Defaults are the local protocol in §16.1 [D]."""

    lengths: LengthRange
    m: int = 8
    W: int = 8
    H: int = 8
    ws: int = 4
    sax_bits: int = 8
    leaf_capacity: int = 64

    def __post_init__(self) -> None:
        validate_config(self)


@dataclass(frozen=True, slots=True)
class SearchConfig:
    """Frozen query configuration. ``method`` selects an index mode, not the oracle.

    ``max_visit is None`` means an unlimited exact seed (§8.4). Zero selects
    flat refinement. Negative values, including the prose alias ``-1``, are
    rejected so callers cannot confuse the two spellings.
    """

    k: int = 1
    max_visit: int | None = 5
    method: str = "usi"
    certified_pruning: bool = True
    enhanced_filter: bool = False

    def __post_init__(self) -> None:
        validate_config(self)


def validate_config(cfg: object) -> None:
    """Reject an invalid build or query configuration.

    Preconditions: ``cfg`` is an ``IndexConfig`` or ``SearchConfig``.
    Postcondition: the configuration satisfies §7.1 and §11, otherwise
    ``ValueError``. This function does not repair or truncate fields.

    A build/query mismatch is equality of two ``IndexConfig`` values. Search
    code must raise ``ValueError`` when the config stored on an index is not
    equal to the config requested for that query. No second helper is added
    here, because §11 does not name one.
    """
    if type(cfg) is IndexConfig:
        _validate_index_config(cfg)
        return
    if type(cfg) is SearchConfig:
        _validate_search_config(cfg)
        return
    raise ValueError("validate_config expects IndexConfig or SearchConfig")


def _validate_index_config(cfg: IndexConfig) -> None:
    if type(cfg.lengths) is not LengthRange:
        raise ValueError("lengths must be a LengthRange")
    m = _require_int("m", cfg.m, lo=1, hi=cfg.lengths.lo)
    w = _require_int("W", cfg.W, lo=1)
    h = _require_int("H", cfg.H, lo=1)
    ws = _require_int("ws", cfg.ws, lo=1)
    sax_bits = _require_int("sax_bits", cfg.sax_bits, lo=1, hi=MAX_SAX_BITS)
    leaf_capacity = _require_int("leaf_capacity", cfg.leaf_capacity, lo=1)
    object.__setattr__(cfg, "m", m)
    object.__setattr__(cfg, "W", w)
    object.__setattr__(cfg, "H", h)
    object.__setattr__(cfg, "ws", ws)
    object.__setattr__(cfg, "sax_bits", sax_bits)
    object.__setattr__(cfg, "leaf_capacity", leaf_capacity)


def _validate_search_config(cfg: SearchConfig) -> None:
    k = _require_int("k", cfg.k, lo=1)
    if cfg.max_visit is None:
        max_visit: int | None = None
    else:
        max_visit = _require_int("max_visit", cfg.max_visit, lo=0)
    allowed = tuple(mode.value for mode in IndexMode)
    if isinstance(cfg.method, IndexMode):
        method = cfg.method.value
    elif type(cfg.method) is str and cfg.method in allowed:
        method = cfg.method
    else:
        raise ValueError(f"method must be one of {', '.join(allowed)}")
    certified = _require_bool("certified_pruning", cfg.certified_pruning)
    enhanced = _require_bool("enhanced_filter", cfg.enhanced_filter)
    object.__setattr__(cfg, "k", k)
    object.__setattr__(cfg, "max_visit", max_visit)
    object.__setattr__(cfg, "method", method)
    object.__setattr__(cfg, "certified_pruning", certified)
    object.__setattr__(cfg, "enhanced_filter", enhanced)


@dataclass(frozen=True, slots=True, order=True)
class CandidateID:
    """0-based identity of one legal window (§7.7).

    Preconditions: ``series_id`` fits in int64, ``start >= 0``, and
    ``2 <= length <= 512``. Ordering is ``(series_id, start, length)``.
    """

    series_id: int
    start: int
    length: int

    def __post_init__(self) -> None:
        series_id = _require_int("series_id", self.series_id, lo=INT64_MIN, hi=INT64_MAX)
        start = _require_int("start", self.start, lo=0)
        length = _require_int("length", self.length, lo=MIN_LENGTH, hi=MAX_INDEX_LENGTH)
        object.__setattr__(self, "series_id", series_id)
        object.__setattr__(self, "start", start)
        object.__setattr__(self, "length", length)

    def as_tuple(self) -> tuple[int, int, int]:
        """Return the stable identity used for tie-breaking."""
        return (self.series_id, self.start, self.length)


@dataclass(frozen=True, slots=True, order=True)
class Match:
    """One returned neighbor. Sort key is §7.7, not a floating tolerance.

    Preconditions: ``distance`` is a finite float and is not negative.
    Postcondition: ``key`` is ``(distance, series_id, start, length)``.
    """

    distance: float
    series_id: int
    start: int
    length: int

    def __post_init__(self) -> None:
        distance = _require_finite_float("distance", self.distance)
        series_id = _require_int("series_id", self.series_id, lo=INT64_MIN, hi=INT64_MAX)
        start = _require_int("start", self.start, lo=0)
        length = _require_int("length", self.length, lo=MIN_LENGTH, hi=MAX_INDEX_LENGTH)
        object.__setattr__(self, "distance", distance)
        object.__setattr__(self, "series_id", series_id)
        object.__setattr__(self, "start", start)
        object.__setattr__(self, "length", length)

    @property
    def key(self) -> tuple[float, int, int, int]:
        """Lexicographic exact-result key from §7.7."""
        return (self.distance, self.series_id, self.start, self.length)

    def candidate_id(self) -> CandidateID:
        """Identity of the matched window, without the distance."""
        return CandidateID(self.series_id, self.start, self.length)


@dataclass(frozen=True, slots=True)
class SearchStats:
    """Disjoint candidate accounting from §11.3.

    Preconditions: every counter is a non-negative integer. The six terminal
    dispositions sum to ``total_candidates`` (§7.7). ``pruning_ratio`` is
    ``None`` when there are no candidates, and is never replaced by zero in
    that case.
    """

    total_candidates: int = 0
    exact_evaluated: int = 0
    pruned_pair: int = 0
    pruned_block: int = 0
    pruned_env: int = 0
    pruned_node: int = 0
    pruned_start: int = 0
    visited_nodes: int = 0
    visited_leaves: int = 0
    visited_envelopes: int = 0
    bound_calls: int = 0
    uncertified_fallbacks: int = 0
    heap_updates: int = 0
    seed_exact_evaluated: int = 0
    refinement_exact_evaluated: int = 0

    def __post_init__(self) -> None:
        for name in _COUNT_FIELDS:
            number = _require_int(name, getattr(self, name), lo=0)
            object.__setattr__(self, name, number)
        disposed = sum(getattr(self, name) for name in _TERMINAL_FIELDS)
        if disposed != self.total_candidates:
            raise ValueError(
                "terminal dispositions must sum to total_candidates: "
                f"{disposed} != {self.total_candidates}"
            )

    @property
    def pruned_candidates(self) -> int:
        """Candidates removed by one terminal pruning layer."""
        return sum(getattr(self, name) for name in _TERMINAL_FIELDS if name != "exact_evaluated")

    @property
    def pruning_ratio(self) -> float | None:
        """``pruned_candidates / total_candidates``, or ``None`` when ``C == 0``."""
        if self.total_candidates == 0:
            return None
        return self.pruned_candidates / self.total_candidates


@dataclass(frozen=True, slots=True)
class SearchResult:
    """Exact or explicitly non-exact output. Timeout does not build this object.

    Preconditions: ``matches`` is strictly ordered by ``Match.key`` and contains
    no duplicate candidate identity. ``is_exact`` is a bool.
    """

    matches: tuple[Match, ...]
    stats: SearchStats
    is_exact: bool

    def __post_init__(self) -> None:
        if type(self.matches) is not tuple or any(type(item) is not Match for item in self.matches):
            raise ValueError("matches must be a tuple of Match")
        if type(self.stats) is not SearchStats:
            raise ValueError("stats must be a SearchStats")
        _require_bool("is_exact", self.is_exact)
        seen: set[tuple[int, int, int]] = set()
        previous: tuple[float, int, int, int] | None = None
        for item in self.matches:
            identity = item.candidate_id().as_tuple()
            if identity in seen:
                raise ValueError(f"duplicate candidate {identity}")
            seen.add(identity)
            if previous is not None and not item.key > previous:
                raise ValueError("matches must be strictly ordered by Match.key")
            previous = item.key


@dataclass(frozen=True, slots=True)
class BoundBox:
    """Closed componentwise box. Endpoints are finite float64 vectors of equal shape.

    Preconditions: both arrays are 1-d, C-contiguous, and ``lower <= upper``.
    This type does not encode SAX breakpoints; non-finite endpoints are rejected.
    """

    lower: F64
    upper: F64

    def __post_init__(self) -> None:
        lower = _lock_f64("lower", self.lower, ndim=1)
        upper = _lock_f64("upper", self.upper, ndim=1)
        if lower.shape != upper.shape:
            raise ValueError("lower and upper must have the same shape")
        if np.any(lower > upper):
            raise ValueError("lower must be componentwise <= upper")
        object.__setattr__(self, "lower", lower)
        object.__setattr__(self, "upper", upper)

    def __eq__(self, other: object) -> bool:
        if type(other) is not BoundBox:
            return NotImplemented
        return np.array_equal(self.lower, other.lower) and np.array_equal(self.upper, other.upper)


@dataclass(frozen=True, slots=True)
class QueryCache:
    """Per-length scaled query storage and the enclosing UPAA box (§11).

    Shape contract, not a feature algorithm: ``z_by_length[i]`` has length
    ``lo + i``; the bound matrices have shape ``(R, m)``; ``box`` covers every
    per-length row. ``1 <= m <= lo``.
    """

    z_by_length: tuple[F64, ...]
    lower_by_length: F64
    upper_by_length: F64
    box: BoundBox
    lengths: LengthRange

    def __post_init__(self) -> None:
        if type(self.lengths) is not LengthRange:
            raise ValueError("lengths must be a LengthRange")
        if type(self.box) is not BoundBox:
            raise ValueError("box must be a BoundBox")
        if type(self.z_by_length) is not tuple:
            raise ValueError("z_by_length must be a tuple")
        expected = self.lengths.r
        if len(self.z_by_length) != expected:
            raise ValueError("z_by_length must contain one vector per admissible length")
        locked_z: list[np.ndarray] = []
        for offset, values in enumerate(self.z_by_length):
            vector = _lock_f64(f"z_by_length[{offset}]", values, ndim=1)
            if vector.shape != (self.lengths.lo + offset,):
                raise ValueError(
                    f"z_by_length[{offset}] must have length {self.lengths.lo + offset}"
                )
            locked_z.append(vector)
        lower = _lock_f64("lower_by_length", self.lower_by_length, ndim=2)
        upper = _lock_f64("upper_by_length", self.upper_by_length, ndim=2)
        if lower.shape != upper.shape or lower.shape[0] != expected:
            raise ValueError("bound matrices must have shape (R, m)")
        m = int(lower.shape[1])
        if m < 1 or m > self.lengths.lo:
            raise ValueError(f"m={m} is outside [1, lo={self.lengths.lo}]")
        if np.any(lower > upper):
            raise ValueError("per-length lower must be componentwise <= upper")
        box_snapshot = BoundBox(self.box.lower, self.box.upper)
        if box_snapshot.lower.shape != (m,):
            raise ValueError("box dimension must equal m")
        if np.any(box_snapshot.lower > lower.min(axis=0)) or np.any(
            box_snapshot.upper < upper.max(axis=0)
        ):
            raise ValueError("box must cover every per-length bound")
        object.__setattr__(self, "z_by_length", tuple(locked_z))
        object.__setattr__(self, "lower_by_length", lower)
        object.__setattr__(self, "upper_by_length", upper)
        object.__setattr__(self, "box", box_snapshot)

    def __eq__(self, other: object) -> bool:
        if type(other) is not QueryCache:
            return NotImplemented
        return (
            self.lengths == other.lengths
            and self.box == other.box
            and len(self.z_by_length) == len(other.z_by_length)
            and all(np.array_equal(a, b) for a, b in zip(self.z_by_length, other.z_by_length))
            and np.array_equal(self.lower_by_length, other.lower_by_length)
            and np.array_equal(self.upper_by_length, other.upper_by_length)
        )


@dataclass(frozen=True, slots=True)
class SeriesRecord:
    """One independent finite series. Windows must not cross records (§2 [D]).

    Preconditions: ``id`` fits in int64; ``values`` is a non-empty 1-d
    C-contiguous finite float64 vector. A series may be shorter than ``lo``.
    The stored vector is a bytes-backed read-only snapshot. Metadata is a new
    top-level read-only mapping; nested objects are not deep-frozen.
    """

    id: int
    values: F64
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        series_id = _require_int("id", self.id, lo=INT64_MIN, hi=INT64_MAX)
        values = _snapshot_series_values(self.values)
        if isinstance(self.metadata, MappingProxyType) or type(self.metadata) is dict:
            metadata = MappingProxyType(dict(self.metadata))
        else:
            raise ValueError("metadata must be a dict")
        object.__setattr__(self, "id", series_id)
        object.__setattr__(self, "values", values)
        object.__setattr__(self, "metadata", metadata)

    def __eq__(self, other: object) -> bool:
        if type(other) is not SeriesRecord:
            return NotImplemented
        return (
            self.id == other.id
            and np.array_equal(self.values, other.values)
            and dict(self.metadata) == dict(other.metadata)
        )


class SeriesStore(tuple[SeriesRecord, ...]):
    """Immutable tuple of independent records, strictly sorted by series id.

    An empty store is valid. An empty record is not. Construction rejects
    unsorted or duplicate ids instead of sorting them.
    """

    def __new__(cls, records: Iterable[SeriesRecord]) -> SeriesStore:
        materialized = tuple(records)
        previous: int | None = None
        for record in materialized:
            if type(record) is not SeriesRecord:
                raise ValueError("SeriesStore contains only SeriesRecord values")
            if previous is not None and record.id <= previous:
                raise ValueError("series ids must be strictly increasing")
            previous = record.id
        return super().__new__(cls, materialized)


__all__ = [
    "MAX_INDEX_LENGTH",
    "MAX_QUERY_LENGTH",
    "MAX_SAX_BITS",
    "MIN_LENGTH",
    "BoundBox",
    "CandidateID",
    "F64",
    "I64",
    "IndexConfig",
    "IndexMode",
    "LengthRange",
    "Match",
    "MemoryBudgetExceeded",
    "NumericalError",
    "QueryCache",
    "SearchConfig",
    "SearchResult",
    "SearchStats",
    "SeriesRecord",
    "SeriesStore",
    "U8",
    "validate_config",
]
