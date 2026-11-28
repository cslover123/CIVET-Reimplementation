"""Streaming W by H block construction for INDEX-001.

This module partitions every legal window of a ``SeriesStore`` into the
clipped grid of Definition 9. It stores one conservative UPAA box per
nonempty block. It does not encode SAX, build envelopes, or search.

The paper's ULISSE builder batches summaries with extra construction
optimizations. This project walks each legal window once, calls the existing
canonical normalize and outward-interval kernels, and keeps only the block
extrema. That is a streaming builder, not a claim that the ULISSE
construction has been reproduced.

Persistent numeric payload is ``B * (32 + 16 * m)`` bytes for the four
arrays. Scratch inside ``build_blocks`` is one length-``hi`` vector and four
length-``m`` vectors. Candidate identifiers, normalized windows, and member
boxes are not retained.

``content_fingerprint`` hashes series id, length, the float64 convention, and
each record's bytes in store order. It is not a dataset manifest hash.
``domain_ok`` reports whether every observed canonical ``z`` satisfied
``abs(z) <= 32``. ``certified`` is always false: a well-formed table does not
certify the runtime or authorize production pruning.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass

import numpy as np

import civet.distance as distance_module
import civet.upaa as upaa_module
from civet.data import candidate_count
from civet.types import (
    INT64_MAX,
    INT64_MIN,
    CandidateID,
    IndexConfig,
    MemoryBudgetExceeded,
    NumericalError,
    SeriesRecord,
    SeriesStore,
)

_MAX_CANDIDATES = 2_000_000
_DOMAIN_LIMIT = 32.0
_FINGERPRINT_TAG = b"float64"
_FINGERPRINT_PATTERN = re.compile(r"[0-9a-f]{64}")
_SOFT_BUDGET_BYTES = 4 * 1024**3
_FINITE_CHUNK = 65_536


@dataclass(frozen=True, slots=True)
class BlockTable:
    """Compact nonempty blocks. Arrays are bytes-backed snapshots.

    ``refs`` is int64 ``[B, 3]`` of ``(series_id, start0, length0)``.
    ``counts`` is int64 ``[B]``. ``lower`` and ``upper`` are float64 ``[B, m]``.
    An empty store or a store with no legal window uses ``B = 0`` and shapes
    ``(0, 3)``, ``(0,)``, ``(0, m)``, ``(0, m)``.

    A snapshot rejects ``setflags(write=True)`` because its base is ``bytes``.
    NumPy can still expose shape, dtype, and stride metadata; callers must not
    change those fields during a build or a later scan. Structural validity is
    not a mathematical certificate.
    """

    refs: np.ndarray
    counts: np.ndarray
    lower: np.ndarray
    upper: np.ndarray
    cfg: IndexConfig
    content_fingerprint: str
    domain_ok: bool
    max_abs_z: float
    certified: bool = False

    def __post_init__(self) -> None:
        if type(self.cfg) is not IndexConfig:
            raise ValueError("cfg must be an IndexConfig")
        if self.certified is not False:
            raise ValueError("BlockTable cannot certify the runtime environment")
        if type(self.domain_ok) is not bool:
            raise ValueError("domain_ok must be a bool")
        if type(self.content_fingerprint) is not str or _FINGERPRINT_PATTERN.fullmatch(self.content_fingerprint) is None:
            raise ValueError("content_fingerprint must be 64 lowercase hexadecimal characters")
        maximum = float(self.max_abs_z)
        if not math.isfinite(maximum) or maximum < 0.0:
            raise ValueError("max_abs_z must be a finite nonnegative float")
        if self.domain_ok and maximum > _DOMAIN_LIMIT:
            raise ValueError("domain_ok cannot be true when max_abs_z exceeds 32")
        if not self.domain_ok and maximum <= _DOMAIN_LIMIT:
            raise ValueError("domain_ok cannot be false inside the proved z domain")
        object.__setattr__(self, "max_abs_z", maximum)
        refs = _lock_array(self.refs, np.int64, 2)
        counts = _lock_array(self.counts, np.int64, 1)
        lower = _lock_array(self.lower, np.float64, 2)
        upper = _lock_array(self.upper, np.float64, 2)
        _validate_arrays(refs, counts, lower, upper, self.cfg)
        object.__setattr__(self, "refs", refs)
        object.__setattr__(self, "counts", counts)
        object.__setattr__(self, "lower", lower)
        object.__setattr__(self, "upper", upper)


def build_blocks(store: SeriesStore, cfg: IndexConfig) -> BlockTable:
    """Build one conservative box for every nonempty clipped block.

    Preconditions: ``store`` is a ``SeriesStore`` and ``cfg`` is an
    ``IndexConfig``. Every legal window is visited once. A normalization or
    interval failure raises ``NumericalError`` and does not return a partial
    table. Windows with ``abs(z) > 32`` are kept; ``domain_ok`` is then false.
    ``certified`` is false even when every window stays inside that domain.

    Time is ``O(C * (l_avg + m))`` kernel work plus ``O(A + R/H)`` counting.
    Persistent numeric memory is ``O(B * m)``. Scratch is ``O(hi + m)``.
    The candidate cap for this builder is 2,000,000 windows. Before allocation
    the known array payload is also compared with the 4 GiB soft budget. That
    static estimate is not a process RSS watchdog.
    """
    validated = _require_store(store)
    config = _require_cfg(cfg)
    data_bytes = _validate_store_records(validated)
    total_candidates = candidate_count(validated, config.lengths)
    if total_candidates > _MAX_CANDIDATES:
        raise MemoryBudgetExceeded(f"candidate count {total_candidates} exceeds {_MAX_CANDIDATES}")
    total_blocks = _nonempty_block_count(validated, config)
    segments = config.m
    _reject_over_budget(total_blocks, segments, config.lengths.hi, data_bytes)
    refs = np.empty((total_blocks, 3), dtype=np.int64)
    counts = np.empty((total_blocks,), dtype=np.int64)
    lower = np.empty((total_blocks, segments), dtype=np.float64)
    upper = np.empty((total_blocks, segments), dtype=np.float64)
    written, max_abs_z, fingerprint = _fill_blocks(
        validated,
        config,
        refs,
        counts,
        lower,
        upper,
    )
    if written != total_blocks:
        raise RuntimeError("nonempty block count did not match the filled table")
    if int(counts.sum()) != total_candidates if total_blocks else total_candidates != 0:
        raise RuntimeError("block counts did not cover every legal candidate")
    return BlockTable(
        refs,
        counts,
        lower,
        upper,
        config,
        fingerprint,
        max_abs_z <= _DOMAIN_LIMIT,
        max_abs_z,
        False,
    )


def iter_block_ids(ref: object, store: SeriesStore, cfg: IndexConfig) -> Iterator[CandidateID]:
    """Yield the legal members of one grid rectangle, without storing them.

    The reference must already be the clipped nonempty corner
    ``(series_id, start0, length0)``. A missing series, a misaligned corner,
    a boolean or floating coordinate, or an empty rectangle raises
    ``ValueError`` before the first yield. This function does not hash the
    store and does not scan unrelated records.

    Lookup is ``O(log A)``. This public wrapper then rescans the referenced
    series for finiteness, which is ``O(N_series)``, and yields the members
    in ``O(count)``. The combined cost is ``O(log A + N_series + count)``.
    A later search should validate the store once and use an internal walk.
    The checks stay in this wrapper. The rectangle rule is the same generator
    used by :func:`build_blocks`.
    """
    validated = _require_store(store)
    config = _require_cfg(cfg)
    series_id, start0, length0 = _parse_ref(ref)
    record = _record_for(validated, series_id)
    _validate_record(record)
    _require_occupied(start0, length0, len(record.values), config)
    return _yield_members(series_id, len(record.values), start0, length0, config)


def _yield_members(
    series_id: int,
    series_length: int,
    start0: int,
    length0: int,
    cfg: IndexConfig,
) -> Iterator[CandidateID]:
    for start, length in _iter_members(
        series_length,
        start0,
        length0,
        cfg.lengths.lo,
        cfg.lengths.hi,
        cfg.W,
        cfg.H,
    ):
        yield CandidateID(series_id, start, length)


def _fill_blocks(
    store: SeriesStore,
    cfg: IndexConfig,
    refs: np.ndarray,
    counts: np.ndarray,
    lower: np.ndarray,
    upper: np.ndarray,
) -> tuple[int, float, str]:
    lo = cfg.lengths.lo
    hi = cfg.lengths.hi
    width = cfg.W
    height = cfg.H
    segments = cfg.m
    scratch = np.empty((hi,), dtype=np.float64)
    member_lo = np.empty((segments,), dtype=np.float64)
    member_hi = np.empty((segments,), dtype=np.float64)
    block_lo = np.empty((segments,), dtype=np.float64)
    block_hi = np.empty((segments,), dtype=np.float64)
    digest = hashlib.sha256()
    written = 0
    max_abs_z = 0.0
    for record in store:
        _update_fingerprint(digest, record)
        values = record.values
        series_length = len(values)
        for start0, length0 in _iter_block_origins(series_length, lo, hi, width, height):
            count = 0
            for start, length in _iter_members(
                series_length,
                start0,
                length0,
                lo,
                hi,
                width,
                height,
            ):
                window = values[start : start + length]
                status = distance_module._normalize_into(window, scratch[:length])
                if status != 0:
                    raise NumericalError("canonical normalization failed during block construction")
                observed = _max_abs_finite(scratch[:length])
                if observed > max_abs_z:
                    max_abs_z = observed
                interval_status = upaa_module._upaa_interval_into(
                    scratch[:length],
                    np.int64(segments),
                    member_lo,
                    member_hi,
                )
                if interval_status != 0 or not np.isfinite(member_lo).all() or not np.isfinite(member_hi).all():
                    raise NumericalError("UPAA interval was not finite during block construction")
                if count == 0:
                    block_lo[:] = member_lo
                    block_hi[:] = member_hi
                else:
                    np.minimum(block_lo, member_lo, out=block_lo)
                    np.maximum(block_hi, member_hi, out=block_hi)
                count += 1
            if count <= 0:
                raise RuntimeError("an enumerated block origin had no legal member")
            refs[written, 0] = record.id
            refs[written, 1] = start0
            refs[written, 2] = length0
            counts[written] = count
            lower[written, :] = block_lo
            upper[written, :] = block_hi
            written += 1
    return written, max_abs_z, digest.hexdigest()


def _iter_block_origins(
    series_length: int,
    lo: int,
    hi: int,
    width: int,
    height: int,
) -> Iterator[tuple[int, int]]:
    last_start = series_length - lo + 1
    for start0 in range(0, max(0, last_start), width):
        last_length = min(hi, series_length - start0)
        for length0 in range(lo, last_length + 1, height):
            yield start0, length0


def _iter_members(
    series_length: int,
    start0: int,
    length0: int,
    lo: int,
    hi: int,
    width: int,
    height: int,
) -> Iterator[tuple[int, int]]:
    """Yield ``(start, length)`` inside one clipped rectangle.

    All bounds stay Python integers. ``start0 + width`` is never cast to a
    fixed-width integer before the ``min`` clip.
    """
    del lo
    start_stop = min(start0 + width, series_length - length0 + 1)
    for start in range(start0, start_stop):
        length_stop = min(length0 + height, hi + 1, series_length - start + 1)
        for length in range(length0, length_stop):
            yield start, length


def _nonempty_block_count(store: SeriesStore, cfg: IndexConfig) -> int:
    total = 0
    lo = cfg.lengths.lo
    hi = cfg.lengths.hi
    width = cfg.W
    height = cfg.H
    for record in store:
        series_length = len(record.values)
        for length0 in range(lo, hi + 1, height):
            span = series_length - length0 + 1
            total += (max(0, span) + width - 1) // width
    return total


def _require_occupied(start0: int, length0: int, series_length: int, cfg: IndexConfig) -> None:
    lo = cfg.lengths.lo
    hi = cfg.lengths.hi
    if start0 < 0 or start0 % cfg.W != 0:
        raise ValueError("start0 must be a nonnegative multiple of W")
    if length0 < lo or length0 > hi or (length0 - lo) % cfg.H != 0:
        raise ValueError("length0 must lie on the H grid inside the length range")
    if start0 + length0 > series_length:
        raise ValueError("block reference is empty for this series")


def _parse_ref(ref: object) -> tuple[int, int, int]:
    if isinstance(ref, (bool, np.bool_)):
        raise ValueError("block reference must contain three integers")
    if isinstance(ref, np.ndarray):
        if ref.dtype != np.int64 or ref.ndim != 1 or ref.shape != (3,):
            raise ValueError("block reference array must be int64 with shape (3,)")
        raw = (ref[0], ref[1], ref[2])
    else:
        if isinstance(ref, (str, bytes, Mapping)) or not hasattr(ref, "__len__") or not hasattr(ref, "__getitem__"):
            raise ValueError("block reference must contain three integers")
        try:
            if len(ref) != 3:  # type: ignore[arg-type]
                raise ValueError("block reference must contain three integers")
            raw = (ref[0], ref[1], ref[2])  # type: ignore[index]
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError("block reference must contain three integers") from exc
    parsed: list[int] = []
    for item in raw:
        if isinstance(item, (bool, np.bool_)) or not isinstance(item, (int, np.integer)):
            raise ValueError("block reference coordinates must be integers")
        number = int(item)
        if number < INT64_MIN or number > INT64_MAX:
            raise ValueError("block reference coordinate does not fit in int64")
        parsed.append(number)
    return parsed[0], parsed[1], parsed[2]


def _record_for(store: SeriesStore, series_id: int) -> SeriesRecord:
    low = 0
    high = len(store)
    while low < high:
        mid = (low + high) // 2
        current = store[mid].id
        if current < series_id:
            low = mid + 1
        else:
            high = mid
    if low >= len(store) or store[low].id != series_id:
        raise ValueError(f"series_id {series_id} is not in the store")
    return store[low]


def _max_abs_finite(values: np.ndarray) -> float:
    observed = 0.0
    for value in values:
        number = float(value)
        if not math.isfinite(number):
            raise NumericalError("normalized window was not finite")
        magnitude = abs(number)
        if magnitude > observed:
            observed = magnitude
    return observed


def fingerprint_validated_store(store: SeriesStore) -> str:
    """Hash records that have already passed ``_validate_store_records``.

    The byte rule matches block construction: signed int64 id, uint64 length,
    the ASCII ``float64`` tag, and the C-order float64 bytes. This is a
    content fingerprint, not a dataset-manifest hash, and it does not scan
    finiteness again.
    """
    digest = hashlib.sha256()
    for record in store:
        _update_fingerprint(digest, record)
    return digest.hexdigest()


def _update_fingerprint(digest: "hashlib._Hash", record: SeriesRecord) -> None:
    """Hash one validated little-endian float64 record without copying it.

    The byte order is the native order of this Windows build, which is
    little-endian. The same bytes are what ``ndarray.tobytes(order='C')``
    returns for an already contiguous float64 vector. This is not a claim
    that every CPU endianness produces the same digest.
    """
    digest.update(int(record.id).to_bytes(8, "little", signed=True))
    digest.update(len(record.values).to_bytes(8, "little", signed=False))
    digest.update(_FINGERPRINT_TAG)
    digest.update(memoryview(record.values).cast("B"))


def _validate_store_records(store: SeriesStore) -> int:
    """Check every record once and return the raw series payload in bytes."""
    previous: int | None = None
    total = 0
    for record in store:
        _validate_record(record)
        if previous is not None and record.id <= previous:
            raise ValueError("series ids must be strictly increasing")
        previous = record.id
        total += int(record.values.nbytes)
    return total


def _validate_record(record: object) -> None:
    """Reject a record whose array metadata no longer matches the snapshot contract."""
    if type(record) is not SeriesRecord:
        raise ValueError("store contains a value that is not a SeriesRecord")
    ident = record.id
    if isinstance(ident, bool) or type(ident) is not int or ident < INT64_MIN or ident > INT64_MAX:
        raise ValueError("series id is not a legal int64")
    values = record.values
    if not isinstance(values, np.ndarray):
        raise ValueError("series values must be a numpy.ndarray")
    if values.dtype != np.float64 or values.ndim != 1 or values.size == 0:
        raise ValueError("series values must be a non-empty 1-d float64 vector")
    if not values.flags.c_contiguous or values.flags.writeable:
        raise ValueError("series values must be read-only and C-contiguous")
    if not isinstance(values.base, bytes):
        raise ValueError("series values must keep the bytes-backed snapshot")
    _require_finite_chunked(values)


def _require_finite_chunked(values: np.ndarray) -> None:
    """Scan finiteness in bounded chunks. Each temporary mask has length at most 65536."""
    size = int(values.size)
    for start in range(0, size, _FINITE_CHUNK):
        stop = min(size, start + _FINITE_CHUNK)
        if not np.isfinite(values[start:stop]).all():
            raise ValueError("series values must contain only finite numbers")


def _reject_over_budget(blocks: int, segments: int, hi: int, data_bytes: int) -> None:
    """Refuse a build whose known arrays meet the soft budget.

    ``payload`` is the four BlockTable numeric arrays. The snapshot copies
    them once, and scratch holds one length-``hi`` vector plus four length-
    ``m`` vectors. This estimate does not measure RSS and does not promise
    that a passing build stays under 6 GiB.
    """
    payload = blocks * (32 + 16 * segments)
    scratch = 8 * (hi + 4 * segments)
    projected = payload * 2 + scratch + data_bytes
    if payload >= _SOFT_BUDGET_BYTES or projected >= _SOFT_BUDGET_BYTES:
        raise MemoryBudgetExceeded(
            f"projected block workspace is {projected} bytes "
            f"(array payload {payload} bytes) and the soft budget is {_SOFT_BUDGET_BYTES} bytes"
        )


def _require_store(store: object) -> SeriesStore:
    if type(store) is not SeriesStore:
        raise ValueError("store must be a SeriesStore")
    return store


def _require_cfg(cfg: object) -> IndexConfig:
    if type(cfg) is not IndexConfig:
        raise ValueError("cfg must be an IndexConfig")
    return cfg


def _lock_array(values: object, dtype: np.dtype, ndim: int) -> np.ndarray:
    if not isinstance(values, np.ndarray):
        raise ValueError("block arrays must be numpy.ndarray values")
    if values.dtype != dtype or values.ndim != ndim:
        raise ValueError("block array dtype or rank is not the BlockTable contract")
    source = np.ascontiguousarray(values, dtype=dtype)
    payload = source.tobytes(order="C")
    locked = np.frombuffer(payload, dtype=dtype).reshape(source.shape)
    if locked.flags.writeable or not locked.flags.c_contiguous:
        raise ValueError("block snapshot must be read-only and C-contiguous")
    return locked


def _validate_arrays(
    refs: np.ndarray,
    counts: np.ndarray,
    lower: np.ndarray,
    upper: np.ndarray,
    cfg: IndexConfig,
) -> None:
    blocks = refs.shape[0]
    if refs.shape != (blocks, 3) or counts.shape != (blocks,):
        raise ValueError("refs and counts must share B")
    if lower.shape != (blocks, cfg.m) or upper.shape != lower.shape:
        raise ValueError("lower and upper must have shape (B, m)")
    if blocks == 0:
        return
    if np.any(counts <= 0):
        raise ValueError("every stored block count must be positive")
    if not np.isfinite(lower).all() or not np.isfinite(upper).all():
        raise ValueError("block endpoints must be finite")
    if np.any(lower > upper):
        raise ValueError("block lower must be componentwise <= upper")
    previous: tuple[int, int, int] | None = None
    lo = cfg.lengths.lo
    hi = cfg.lengths.hi
    for row in refs:
        ref = (int(row[0]), int(row[1]), int(row[2]))
        if previous is not None and ref <= previous:
            raise ValueError("block refs must be strictly increasing")
        start0 = ref[1]
        length0 = ref[2]
        if start0 < 0 or start0 % cfg.W != 0:
            raise ValueError("stored start0 must lie on the W grid")
        if length0 < lo or length0 > hi or (length0 - lo) % cfg.H != 0:
            raise ValueError("stored length0 must lie on the H grid")
        previous = ref


__all__ = ["BlockTable", "build_blocks", "iter_block_ids"]
