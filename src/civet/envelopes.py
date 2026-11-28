"""Compact non-overlapping SAX envelopes for INDEX-003.

Blocks are ordered by the existing invSAX key and then by the signed block
reference. Because a trusted ``BlockTable`` already stores strictly increasing
references, a stable sort on the key alone has the same order. The input order
itself is not an invSAX order.

Equation 13 then cuts that permutation into contiguous groups of ``ws``
blocks. The last group may be short. Groups do not overlap and do not slide.
One envelope may contain blocks from different series. Each candidate still
belongs to its own series.

The stored table keeps SAX codes, counts, offsets, the shortest ``length0``,
and the breakpoint table actually used for those codes. It does not keep the
float block boxes, the per-block keys, or the original ``BlockTable``. A
well-formed table is not a certificate that those blocks cover a store, and
``certified`` stays false.
"""

from __future__ import annotations

import hashlib
import math
import re
import sys
from dataclasses import dataclass

import numpy as np

from civet.blocks import BlockTable
from civet.bounds import DecodedBox
from civet.sax import encode, invsax_key, make_breakpoints
from civet.types import IndexConfig, MemoryBudgetExceeded

_MAX_CANDIDATES = 2_000_000
_SOFT_BUDGET_BYTES = 4 * 1024**3
_DOMAIN_LIMIT = 32.0
_FINGERPRINT_PATTERN = re.compile(r"[0-9a-f]{64}")
_FINITE_CHUNK = 65_536


@dataclass(frozen=True, slots=True)
class EnvelopeTable:
    """Flat envelope index. Array rows stay in invSAX group order.

    ``sequential_env_ids`` is a separate permutation ordered by each group's
    minimum ``(series_id, start0, length0)``. It is an in-memory refinement
    order, not a claim about disk I/O. ``content_fingerprint`` is copied from
    the input ``BlockTable`` and is not a manifest hash.
    """

    refs: np.ndarray
    block_counts: np.ndarray
    env_offsets: np.ndarray
    env_counts: np.ndarray
    min_lengths: np.ndarray
    lower_codes: np.ndarray
    upper_codes: np.ndarray
    sequential_env_ids: np.ndarray
    breakpoints: np.ndarray
    cfg: IndexConfig
    content_fingerprint: str
    breakpoint_sha256: str
    domain_ok: bool
    max_abs_z: float
    certified: bool = False

    def __post_init__(self) -> None:
        if type(self.cfg) is not IndexConfig:
            raise ValueError("cfg must be an IndexConfig")
        if self.certified is not False:
            raise ValueError("EnvelopeTable cannot certify the runtime environment")
        if type(self.domain_ok) is not bool:
            raise ValueError("domain_ok must be a bool")
        if type(self.content_fingerprint) is not str or _FINGERPRINT_PATTERN.fullmatch(self.content_fingerprint) is None:
            raise ValueError("content_fingerprint must be 64 lowercase hexadecimal characters")
        if type(self.breakpoint_sha256) is not str or _FINGERPRINT_PATTERN.fullmatch(self.breakpoint_sha256) is None:
            raise ValueError("breakpoint_sha256 must be 64 lowercase hexadecimal characters")
        maximum = float(self.max_abs_z)
        if not math.isfinite(maximum) or maximum < 0.0:
            raise ValueError("max_abs_z must be a finite nonnegative float")
        if self.domain_ok and maximum > _DOMAIN_LIMIT:
            raise ValueError("domain_ok cannot be true when max_abs_z exceeds 32")
        if not self.domain_ok and maximum <= _DOMAIN_LIMIT:
            raise ValueError("domain_ok cannot be false inside the proved z domain")
        object.__setattr__(self, "max_abs_z", maximum)
        segments = self.cfg.m
        block_count, envelope_count = _infer_counts(self.refs, self.env_counts, segments)
        locked = {
            "refs": _snapshot("refs", self.refs, np.int64, (block_count, 3)),
            "block_counts": _snapshot("block_counts", self.block_counts, np.int64, (block_count,)),
            "env_offsets": _snapshot("env_offsets", self.env_offsets, np.int64, (envelope_count + 1,)),
            "env_counts": _snapshot("env_counts", self.env_counts, np.int64, (envelope_count,)),
            "min_lengths": _snapshot("min_lengths", self.min_lengths, np.int64, (envelope_count,)),
            "lower_codes": _snapshot("lower_codes", self.lower_codes, np.uint8, (envelope_count, segments)),
            "upper_codes": _snapshot("upper_codes", self.upper_codes, np.uint8, (envelope_count, segments)),
            "sequential_env_ids": _snapshot(
                "sequential_env_ids",
                self.sequential_env_ids,
                np.int64,
                (envelope_count,),
            ),
            "breakpoints": _snapshot(
                "breakpoints",
                self.breakpoints,
                np.float64,
                ((1 << self.cfg.sax_bits) + 1,),
            ),
        }
        for name, values in locked.items():
            object.__setattr__(self, name, values)
        _audit_table(self)

    @property
    def n_blocks(self) -> int:
        return int(self.refs.shape[0])

    @property
    def n_envelopes(self) -> int:
        return int(self.env_counts.shape[0])

    @property
    def total_candidates(self) -> int:
        total = 0
        for value in self.env_counts:
            total += int(value)
        return total

    def numeric_nbytes(self) -> int:
        """Return the persistent numeric payload, excluding Python object headers."""
        return (
            self.refs.nbytes
            + self.block_counts.nbytes
            + self.env_offsets.nbytes
            + self.env_counts.nbytes
            + self.min_lengths.nbytes
            + self.lower_codes.nbytes
            + self.upper_codes.nbytes
            + self.sequential_env_ids.nbytes
            + self.breakpoints.nbytes
        )


def build_envelopes(blocks: BlockTable, cfg: IndexConfig) -> EnvelopeTable:
    """Group a block table into compact non-overlapping envelopes.

    Preconditions: ``blocks`` is a ``BlockTable`` and ``cfg`` is equal to
    ``blocks.cfg``. The arrays must still have the block contract. This
    function does not receive a ``SeriesStore``, so a structurally valid table
    can still contain the wrong counts or the wrong boxes. ``certified``
    remains false.

    The known workspace is rejected at 4 GiB before the key list and the
    output arrays are created. That estimate is not a process RSS limit.
    Time is one SAX encoding per block endpoint row, an invSAX bit interleave,
    a stable key sort, an ``O(B*m)`` extrema reduction, one encoding per
    envelope, and a sort of the ``E`` minimum references. Python integer
    shifts and byte comparisons grow with the key width. This is not the
    paper's ULISSE construction complexity.
    """
    table = _require_blocks(blocks)
    config = _require_cfg(cfg)
    if table.cfg != config:
        raise ValueError("cfg does not match the BlockTable")
    _require_block_arrays(table)
    block_count = int(table.refs.shape[0])
    total_candidates = _python_total(table.counts)
    if total_candidates > _MAX_CANDIDATES:
        raise MemoryBudgetExceeded(
            f"candidate count {total_candidates} exceeds {_MAX_CANDIDATES}"
        )
    segments = config.m
    bits = config.sax_bits
    group_width = config.ws
    envelope_count = 0 if block_count == 0 else (block_count + group_width - 1) // group_width
    block_payload = table.refs.nbytes + table.counts.nbytes + table.lower.nbytes + table.upper.nbytes
    _reject_over_budget(block_count, segments, envelope_count, bits, int(block_payload))
    breaks = make_breakpoints(bits)
    digest = hashlib.sha256(breaks.tobytes(order="C")).hexdigest()
    if block_count == 0:
        return _empty_table(table, config, breaks, digest, segments)
    keys = _block_keys(table, breaks, bits)
    order = sorted(range(block_count), key=keys.__getitem__)
    return _pack(table, config, breaks, digest, order, envelope_count, group_width)


def envelope_box(table: EnvelopeTable, eid: int) -> DecodedBox:
    """Decode one envelope at full SAX depth into a ``DecodedBox``.

    The code indexes the breakpoint table stored on ``table``. ``norm.ppf``
    is not called. ``uint8`` codes are widened with Python ``int`` before
    adding one, so code 255 reads the last finite-to-infinite edge rather
    than wrapping to ``breaks[0]``. The decoded floats are not cached.

    A negative eid is rejected. The public wrapper rechecks the table, so its
    cost includes that audit. A later search can validate the table once.
    """
    if type(table) is not EnvelopeTable:
        raise ValueError("table must be an EnvelopeTable")
    _audit_table(table)
    envelope_id = _require_eid(eid, table.n_envelopes)
    segments = table.cfg.m
    lower = np.empty(segments, dtype=np.float64)
    upper = np.empty(segments, dtype=np.float64)
    breaks = table.breakpoints
    cardinality = int(breaks.shape[0]) - 1
    for index in range(segments):
        left = int(table.lower_codes[envelope_id, index])
        right_code = int(table.upper_codes[envelope_id, index])
        right = right_code + 1
        if left < 0 or right_code < 0 or left >= cardinality or right >= breaks.shape[0]:
            raise ValueError("envelope code does not index the stored breakpoints")
        lower[index] = breaks[left]
        upper[index] = breaks[right]
    return DecodedBox(lower, upper)


def _empty_table(
    blocks: BlockTable,
    cfg: IndexConfig,
    breaks: np.ndarray,
    digest: str,
    segments: int,
) -> EnvelopeTable:
    return EnvelopeTable(
        np.zeros((0, 3), dtype=np.int64),
        np.zeros((0,), dtype=np.int64),
        np.zeros((1,), dtype=np.int64),
        np.zeros((0,), dtype=np.int64),
        np.zeros((0,), dtype=np.int64),
        np.zeros((0, segments), dtype=np.uint8),
        np.zeros((0, segments), dtype=np.uint8),
        np.zeros((0,), dtype=np.int64),
        breaks,
        cfg,
        blocks.content_fingerprint,
        digest,
        blocks.domain_ok,
        blocks.max_abs_z,
        False,
    )


def _pack(
    blocks: BlockTable,
    cfg: IndexConfig,
    breaks: np.ndarray,
    digest: str,
    order: list[int],
    envelope_count: int,
    group_width: int,
) -> EnvelopeTable:
    block_count = len(order)
    segments = cfg.m
    refs = np.empty((block_count, 3), dtype=np.int64)
    block_counts = np.empty((block_count,), dtype=np.int64)
    for position, source in enumerate(order):
        refs[position] = blocks.refs[source]
        block_counts[position] = blocks.counts[source]
    offsets = np.empty((envelope_count + 1,), dtype=np.int64)
    env_counts = np.empty((envelope_count,), dtype=np.int64)
    min_lengths = np.empty((envelope_count,), dtype=np.int64)
    lower_codes = np.empty((envelope_count, segments), dtype=np.uint8)
    upper_codes = np.empty((envelope_count, segments), dtype=np.uint8)
    run_lower = np.empty((segments,), dtype=np.float64)
    run_upper = np.empty((segments,), dtype=np.float64)
    offsets[0] = 0
    minima: list[tuple[tuple[int, int, int], int]] = []
    for envelope_id in range(envelope_count):
        begin = envelope_id * group_width
        end = min(block_count, begin + group_width)
        offsets[envelope_id + 1] = end
        first = order[begin]
        run_lower[:] = blocks.lower[first]
        run_upper[:] = blocks.upper[first]
        total = int(blocks.counts[first])
        shortest = int(blocks.refs[first, 2])
        minimum = (
            int(blocks.refs[first, 0]),
            int(blocks.refs[first, 1]),
            shortest,
        )
        for source in order[begin + 1 : end]:
            np.minimum(run_lower, blocks.lower[source], out=run_lower)
            np.maximum(run_upper, blocks.upper[source], out=run_upper)
            total += int(blocks.counts[source])
            length0 = int(blocks.refs[source, 2])
            if length0 < shortest:
                shortest = length0
            ref = (int(blocks.refs[source, 0]), int(blocks.refs[source, 1]), length0)
            if ref < minimum:
                minimum = ref
        env_counts[envelope_id] = total
        min_lengths[envelope_id] = shortest
        lower_codes[envelope_id] = encode(run_lower, breaks)
        upper_codes[envelope_id] = encode(run_upper, breaks)
        minima.append((minimum, envelope_id))
    minima.sort()
    sequential = np.fromiter((item[1] for item in minima), dtype=np.int64, count=envelope_count)
    return EnvelopeTable(
        refs,
        block_counts,
        offsets,
        env_counts,
        min_lengths,
        lower_codes,
        upper_codes,
        sequential,
        breaks,
        cfg,
        blocks.content_fingerprint,
        digest,
        blocks.domain_ok,
        blocks.max_abs_z,
        False,
    )


def _block_keys(blocks: BlockTable, breaks: np.ndarray, bits: int) -> list[bytes]:
    keys: list[bytes] = []
    segments_source = blocks.lower
    for row in range(segments_source.shape[0]):
        lower_codes = encode(segments_source[row], breaks)
        upper_codes = encode(blocks.upper[row], breaks)
        keys.append(invsax_key(lower_codes, upper_codes, bits))
    return keys


def _known_workspace_bytes(
    block_count: int,
    segments: int,
    envelope_count: int,
    bits: int,
    block_payload: int,
) -> int:
    """Estimate the known arrays and Python sort objects. This is not RSS."""
    cardinality = 1 << bits
    key_width = (2 * segments * bits + 7) // 8
    payload = (
        32 * block_count
        + (32 + 2 * segments) * envelope_count
        + 8
        + 8 * (cardinality + 1)
    )
    key_object = sys.getsizeof(bytes(key_width))
    pointer = 8
    key_list = sys.getsizeof([]) + block_count * pointer
    sort_temp = (block_count // 2 + 1) * (pointer + key_object)
    permutation = block_count * 8
    group_workspace = 16 * segments
    # CPython object headers on this process. ``sys.getsizeof`` includes the
    # allocator header for one sample object and is not a claim about RSS or
    # about other platforms. Small integers may be interned; the estimate still
    # charges one header per logical value so the preflight stays conservative.
    sample_int = block_count if block_count > 256 else 10**6
    int_bytes = sys.getsizeof(sample_int)
    ref_tuple = sys.getsizeof((0, 0, 0))
    keyed_pair = sys.getsizeof(((0, 0, 0), 0))
    order_list = sys.getsizeof([]) + block_count * (pointer + int_bytes)
    sort_slack = block_count * pointer
    min_ref_rows = envelope_count * (keyed_pair + ref_tuple + int_bytes)
    uniqueness = sys.getsizeof(set()) + block_count * (ref_tuple + pointer)
    permutation_list = sys.getsizeof([]) + envelope_count * (pointer + int_bytes)
    group_lists = envelope_count * sys.getsizeof([]) + block_count * pointer
    python_objects = (
        order_list + sort_slack + min_ref_rows + uniqueness + permutation_list + group_lists
    )
    return (
        block_payload
        + payload
        + payload
        + block_count * key_width
        + block_count * key_object
        + key_list
        + sort_temp
        + permutation
        + group_workspace
        + python_objects
    )


def _reject_over_budget(
    block_count: int,
    segments: int,
    envelope_count: int,
    bits: int,
    block_payload: int,
) -> None:
    projected = _known_workspace_bytes(
        block_count,
        segments,
        envelope_count,
        bits,
        block_payload,
    )
    if projected >= _SOFT_BUDGET_BYTES:
        raise MemoryBudgetExceeded(
            f"projected {projected} bytes exceeds soft budget {_SOFT_BUDGET_BYTES}"
        )


def _require_blocks(blocks: object) -> BlockTable:
    if type(blocks) is not BlockTable:
        raise ValueError("blocks must be a BlockTable")
    return blocks


def _require_cfg(cfg: object) -> IndexConfig:
    if type(cfg) is not IndexConfig:
        raise ValueError("cfg must be an IndexConfig")
    return cfg


def _require_block_arrays(blocks: BlockTable) -> None:
    if blocks.certified is not False:
        raise ValueError("BlockTable cannot certify the runtime environment")
    if type(blocks.domain_ok) is not bool:
        raise ValueError("domain_ok must be a bool")
    if not math.isfinite(float(blocks.max_abs_z)) or float(blocks.max_abs_z) < 0.0:
        raise ValueError("max_abs_z must be a finite nonnegative float")
    if blocks.domain_ok and float(blocks.max_abs_z) > _DOMAIN_LIMIT:
        raise ValueError("domain_ok cannot be true when max_abs_z exceeds 32")
    if not blocks.domain_ok and float(blocks.max_abs_z) <= _DOMAIN_LIMIT:
        raise ValueError("domain_ok cannot be false inside the proved z domain")
    if type(blocks.content_fingerprint) is not str or _FINGERPRINT_PATTERN.fullmatch(blocks.content_fingerprint) is None:
        raise ValueError("content_fingerprint must be 64 lowercase hexadecimal characters")
    if type(blocks.cfg) is not IndexConfig:
        raise ValueError("cfg must be an IndexConfig")
    refs = blocks.refs
    if not isinstance(refs, np.ndarray) or refs.ndim != 2 or refs.shape[1] != 3:
        raise ValueError("refs must have shape (B, 3)")
    block_count = int(refs.shape[0])
    segments = blocks.cfg.m
    _require_view("refs", refs, np.int64, (block_count, 3))
    _require_view("counts", blocks.counts, np.int64, (block_count,))
    _require_view("lower", blocks.lower, np.float64, (block_count, segments))
    _require_view("upper", blocks.upper, np.float64, (block_count, segments))
    if block_count == 0:
        return
    _require_finite_ordered(blocks.lower, blocks.upper)
    _audit_refs(refs, blocks.cfg)
    for value in blocks.counts:
        if int(value) <= 0:
            raise ValueError("every stored block count must be positive")


def _require_view(name: str, values: object, dtype: np.dtype, shape: tuple[int, ...]) -> None:
    if not isinstance(values, np.ndarray) or values.dtype != dtype or values.shape != shape:
        raise ValueError(f"{name} does not match the BlockTable contract")
    if not values.flags.c_contiguous or values.flags.writeable:
        raise ValueError(f"{name} must be read-only and C-contiguous")


def _require_finite_ordered(lower: np.ndarray, upper: np.ndarray) -> None:
    flat_lower = lower.reshape(-1)
    flat_upper = upper.reshape(-1)
    size = int(flat_lower.size)
    for start in range(0, size, _FINITE_CHUNK):
        stop = min(size, start + _FINITE_CHUNK)
        if not np.isfinite(flat_lower[start:stop]).all() or not np.isfinite(flat_upper[start:stop]).all():
            raise ValueError("block endpoints must be finite")
        if np.any(flat_lower[start:stop] > flat_upper[start:stop]):
            raise ValueError("block lower must be componentwise <= upper")


def _audit_output_refs(refs: np.ndarray, cfg: IndexConfig) -> None:
    """Check grid membership and uniqueness after the invSAX permutation.

    The stored row order is the key order, so these refs are not increasing.
    """
    seen: set[tuple[int, int, int]] = set()
    lo = cfg.lengths.lo
    hi = cfg.lengths.hi
    for row in refs:
        ref = (int(row[0]), int(row[1]), int(row[2]))
        if ref in seen:
            raise ValueError("block refs must be unique")
        seen.add(ref)
        if ref[1] < 0 or ref[1] % cfg.W != 0:
            raise ValueError("stored start0 must lie on the W grid")
        if ref[2] < lo or ref[2] > hi or (ref[2] - lo) % cfg.H != 0:
            raise ValueError("stored length0 must lie on the H grid")


def _audit_refs(refs: np.ndarray, cfg: IndexConfig) -> None:
    previous: tuple[int, int, int] | None = None
    lo = cfg.lengths.lo
    hi = cfg.lengths.hi
    for row in refs:
        ref = (int(row[0]), int(row[1]), int(row[2]))
        if previous is not None and ref <= previous:
            raise ValueError("block refs must be strictly increasing")
        if ref[1] < 0 or ref[1] % cfg.W != 0:
            raise ValueError("stored start0 must lie on the W grid")
        if ref[2] < lo or ref[2] > hi or (ref[2] - lo) % cfg.H != 0:
            raise ValueError("stored length0 must lie on the H grid")
        previous = ref


def _infer_counts(refs: object, env_counts: object, segments: int) -> tuple[int, int]:
    del segments
    if not isinstance(refs, np.ndarray) or refs.ndim != 2 or refs.shape[1] != 3:
        raise ValueError("refs must have shape (B, 3)")
    if not isinstance(env_counts, np.ndarray) or env_counts.ndim != 1:
        raise ValueError("env_counts must be one-dimensional")
    return int(refs.shape[0]), int(env_counts.shape[0])


def _snapshot(name: str, values: object, dtype: np.dtype, shape: tuple[int, ...]) -> np.ndarray:
    if not isinstance(values, np.ndarray) or values.dtype != dtype or values.shape != shape:
        raise ValueError(f"{name} does not match the envelope contract")
    if not values.flags.c_contiguous:
        raise ValueError(f"{name} must be C-contiguous")
    payload = values.tobytes(order="C")
    locked = np.frombuffer(payload, dtype=dtype).reshape(shape)
    if locked.flags.writeable or not locked.flags.c_contiguous:
        raise ValueError(f"{name} snapshot must be read-only and C-contiguous")
    return locked


def _audit_table(table: EnvelopeTable) -> None:
    if table.certified is not False:
        raise ValueError("EnvelopeTable cannot certify the runtime environment")
    config = table.cfg
    if type(config) is not IndexConfig:
        raise ValueError("cfg must be an IndexConfig")
    segments = config.m
    bits = config.sax_bits
    refs = table.refs
    if not isinstance(refs, np.ndarray) or refs.ndim != 2 or refs.shape[1] != 3 or refs.dtype != np.int64:
        raise ValueError("refs must have shape (B, 3)")
    block_count = int(refs.shape[0])
    envelope_count = int(table.env_counts.shape[0]) if isinstance(table.env_counts, np.ndarray) else -1
    _require_view("refs", refs, np.int64, (block_count, 3))
    _require_view("block_counts", table.block_counts, np.int64, (block_count,))
    _require_view("env_offsets", table.env_offsets, np.int64, (envelope_count + 1,))
    _require_view("env_counts", table.env_counts, np.int64, (envelope_count,))
    _require_view("min_lengths", table.min_lengths, np.int64, (envelope_count,))
    _require_view("lower_codes", table.lower_codes, np.uint8, (envelope_count, segments))
    _require_view("upper_codes", table.upper_codes, np.uint8, (envelope_count, segments))
    _require_view("sequential_env_ids", table.sequential_env_ids, np.int64, (envelope_count,))
    cardinality = 1 << bits
    _require_view("breakpoints", table.breakpoints, np.float64, (cardinality + 1,))
    digest = hashlib.sha256(table.breakpoints.tobytes(order="C")).hexdigest()
    if digest != table.breakpoint_sha256:
        raise ValueError("breakpoint SHA256 does not match the stored table")
    _require_breakpoints(table.breakpoints)
    width = config.ws
    if block_count == 0:
        if envelope_count != 0 or int(table.env_offsets[0]) != 0:
            raise ValueError("an empty block table allows only E=0 and offsets [0]")
    else:
        expected_envelopes = (block_count + width - 1) // width
        if envelope_count != expected_envelopes:
            raise ValueError("envelope count does not match the fixed ws grouping")
        for index in range(envelope_count + 1):
            value = int(table.env_offsets[index])
            if value < 0 or value > block_count:
                raise ValueError("envelope offset is outside [0, B]")
        for envelope_id in range(envelope_count):
            begin = int(table.env_offsets[envelope_id])
            end = int(table.env_offsets[envelope_id + 1])
            expected_begin = envelope_id * width
            expected_end = expected_begin + width
            if expected_end > block_count:
                expected_end = block_count
            if begin != expected_begin or end != expected_end:
                raise ValueError("envelope offsets are not the fixed ws grouping")
            total = 0
            shortest: int | None = None
            for row in range(begin, end):
                count = int(table.block_counts[row])
                if count <= 0:
                    raise ValueError("every stored block count must be positive")
                total += count
                length0 = int(refs[row, 2])
                if shortest is None or length0 < shortest:
                    shortest = length0
            if total != int(table.env_counts[envelope_id]) or int(table.env_counts[envelope_id]) <= 0:
                raise ValueError("env_counts does not match the block counts")
            if shortest != int(table.min_lengths[envelope_id]):
                raise ValueError("min_lengths is not the shortest length0 in the envelope")
    if block_count:
        _audit_output_refs(refs, config)
    if envelope_count and (
        np.any(table.lower_codes > table.upper_codes)
    ):
        raise ValueError("lower_codes must be componentwise <= upper_codes")
    if envelope_count and (
        np.any(table.lower_codes >= cardinality) or np.any(table.upper_codes >= cardinality)
    ):
        raise ValueError("SAX code is outside the stored cardinality")
    found = [int(value) for value in table.sequential_env_ids]
    expected_order: list[tuple[tuple[int, int, int], int]] = []
    for envelope_id in range(envelope_count):
        begin = envelope_id * width
        end = begin + width
        if end > block_count:
            end = block_count
        best: tuple[int, int, int] | None = None
        for row in range(begin, end):
            ref = (int(refs[row, 0]), int(refs[row, 1]), int(refs[row, 2]))
            if best is None or ref < best:
                best = ref
        if best is None:
            raise ValueError("ws group is empty")
        expected_order.append((best, envelope_id))
    expected_order.sort()
    expected_ids = [envelope_id for _ref, envelope_id in expected_order]
    if found != expected_ids:
        raise ValueError("sequential_env_ids must follow the minimum full reference in each ws group")


def _require_breakpoints(breaks: np.ndarray) -> None:
    count = int(breaks.shape[0])
    for index in range(count - 1):
        if not float(breaks[index]) < float(breaks[index + 1]):
            raise ValueError("breakpoints must be strictly increasing")
    if not math.isinf(float(breaks[0])) or float(breaks[0]) > 0.0:
        raise ValueError("breakpoint table must start at -inf")
    if not math.isinf(float(breaks[-1])) or float(breaks[-1]) < 0.0:
        raise ValueError("breakpoint table must end at +inf")
    if count > 2 and not np.isfinite(breaks[1:-1]).all():
        raise ValueError("interior breakpoints must be finite")


def _require_eid(eid: object, envelope_count: int) -> int:
    if isinstance(eid, (bool, np.bool_)) or not isinstance(eid, (int, np.integer)):
        raise ValueError("eid must be an integer")
    number = int(eid)
    if number < 0 or number >= envelope_count:
        raise ValueError("eid is outside the envelope table")
    return number


def _python_total(counts: np.ndarray) -> int:
    total = 0
    for value in counts:
        total += int(value)
    return total


__all__ = ["EnvelopeTable", "build_envelopes", "envelope_box"]
