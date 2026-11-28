"""SAX breakpoints, iSAX prefix decoding, and invSAX keys.

Gaussian breakpoints choose symbol bins. They do not require UPAA features
to be standard normal, and a correct code is not a distance or a pruning
certificate. ``decode_prefix`` returns real ``±inf`` endpoints. Those floats
are not packed into the finite ``BoundBox`` type.

``decode_prefix(symbol, depth, breaks)`` takes ``symbol`` as the already
shifted ``depth``-bit prefix, not as a full ``bits``-bit SAX code. ``depth``
0 accepts only prefix 0 and returns ``(-inf, +inf)``.

``invsax_key`` interleaves lower and upper codes as ``L1,U1,...,Lm,Um`` and
reads each symbol from MSB to LSB. The result is a fixed-width big-endian
bytes value. High bits are zero when the bit length is not a multiple of 8.
Python integers are used for the shifts, so a 128-bit or longer key is not
cut down to ``uint64``.
"""

from __future__ import annotations

import hashlib

import numpy as np
from scipy.stats import norm

from civet.types import F64, U8

_MAX_BITS = 8


def make_breakpoints(bits: int) -> F64:
    """Return the Gaussian breakpoint table for ``bits`` cardinality bits.

    ``A = 2**bits`` symbols. The table has length ``A + 1``, with real
    ``-inf`` and ``+inf`` at the ends and ``norm.ppf(k/A)`` in between.
    The same bits value produces the same little-endian float64 bytes on
    this Windows build. Callers should keep the returned snapshot and pass
    it to ``encode`` and ``decode_prefix``.

    Preconditions: ``bits`` is an integer from 1 through 8. Time is
    ``O(2**bits)``. The result is a read-only C-contiguous float64 vector.
    """
    width = _require_bits(bits)
    cardinality = 1 << width
    interior = norm.ppf(np.arange(1, cardinality, dtype=np.float64) / cardinality)
    table = np.empty(cardinality + 1, dtype=np.float64)
    table[0] = -np.inf
    table[-1] = np.inf
    table[1:-1] = interior
    if table[cardinality // 2] != 0.0 or not np.isfinite(interior).all():
        raise RuntimeError("Gaussian breakpoints were not finite and centered")
    locked = _lock_f64(table)
    _validate_breakpoints(locked)
    return locked


def encode(values: F64, breaks: F64) -> U8:
    """Encode finite features with the left-closed, right-open SAX rule.

    Symbol ``j`` means ``breaks[j] <= x < breaks[j+1]``. The implementation
    is ``searchsorted(breaks[1:-1], values, side='right')``. A finite value
    below the first interior breakpoint is 0, and one at or above the last
    interior breakpoint is ``A-1``. Signed zero follows the numeric value, so
    ``-0.0`` and ``+0.0`` receive the same code.

    Preconditions: ``values`` is a finite C-contiguous float64 vector, or an
    empty one-dimensional float64 vector. ``breaks`` is a valid full table.
    The input is not modified. An empty input returns an empty uint8 vector.
    Building the codes is ``O(n log A)``. Validating the table is ``O(A)``.
    """
    table = _validate_breakpoints(breaks)
    features = _require_features(values)
    if features.size == 0:
        return _lock_u8(np.empty(0, dtype=np.uint8))
    codes = np.searchsorted(table[1:-1], features, side="right")
    if int(codes.min()) < 0 or int(codes.max()) >= table.size - 1:
        raise ValueError("SAX code fell outside the breakpoint table")
    return _lock_u8(np.ascontiguousarray(codes, dtype=np.uint8))


def decode_prefix(symbol: int, depth: int, breaks: F64) -> tuple[float, float]:
    """Decode one iSAX prefix to a closed breakpoint interval.

    ``symbol`` is the ``depth``-bit prefix integer, not a full SAX code.
    ``depth`` 0 accepts only 0 and returns ``(-inf, +inf)``. At full depth
    the result is ``(breaks[symbol], breaks[symbol + 1])``. The returned ends
    may be infinite; this function does not construct a ``BoundBox`` and does
    not replace infinity by a finite constant.

    Preconditions: ``breaks`` is a valid table and the prefix fits in
    ``depth`` bits. Shifts use Python integers. After the table check, the
    index arithmetic is ``O(1)``. The table check is ``O(A)``.
    """
    table = _validate_breakpoints(breaks)
    cardinality = int(table.shape[0]) - 1
    bits = cardinality.bit_length() - 1
    level = _require_depth(depth, bits)
    prefix = _require_prefix(symbol, level)
    shift = bits - level
    left = prefix << shift
    right = (prefix + 1) << shift
    return float(table[left]), float(table[right])


def invsax_key(lower_codes: U8, upper_codes: U8, bits: int) -> bytes:
    """Interleave endpoint codes into a fixed-width big-endian key.

    The symbol order is ``L1, U1, ..., Lm, Um``. Bits are read from MSB to
    LSB. The byte length is ``ceil(2*m*bits/8)``, with zero padding in the
    high bits. Keys from different ``m`` or ``bits`` are not comparable.

    Preconditions: both arguments are non-empty C-contiguous uint8 vectors of
    equal length, each code is below ``2**bits``, and lower does not exceed
    upper. The bit loop uses Python integers, so its cost grows with the
    square of the bit length rather than as a machine-word shift. A direct
    byte fill would be linear; this form keeps the bit order obvious.
    """
    width = _require_bits(bits)
    lower = _require_codes(lower_codes, width, "lower_codes")
    upper = _require_codes(upper_codes, width, "upper_codes")
    if lower.shape != upper.shape or lower.size == 0:
        raise ValueError("lower_codes and upper_codes must be non-empty and the same shape")
    if np.any(lower > upper):
        raise ValueError("lower_codes must be componentwise <= upper_codes")
    symbols: list[int] = []
    for index in range(lower.size):
        symbols.append(int(lower[index]))
        symbols.append(int(upper[index]))
    return _interleave_codes(symbols, width)


def breakpoint_identity(bits: int) -> dict[str, object]:
    """Return the little-endian SHA256 of one breakpoint table.

    The digest is for this NumPy/SciPy build. It is not a universal constant
    across library versions. ``encode`` does not recompute it.
    """
    table = make_breakpoints(bits)
    payload = table.tobytes(order="C")
    return {
        "bits": int(bits),
        "cardinality": int(table.size - 1),
        "shape": tuple(int(item) for item in table.shape),
        "byteorder": "little",
        "sha256": hashlib.sha256(payload).hexdigest(),
    }


def _interleave_codes(symbols: list[int] | tuple[int, ...], bits: int) -> bytes:
    """Pack an already checked symbol sequence MSB-first.

    This helper accepts any validated symbol list. It does not require the
    lower/upper pairing used by :func:`invsax_key`.
    """
    key = 0
    for bit in range(bits - 1, -1, -1):
        for symbol in symbols:
            key = (key << 1) | ((symbol >> bit) & 1)
    total_bits = len(symbols) * bits
    width = (total_bits + 7) // 8
    return key.to_bytes(width, byteorder="big", signed=False)


def _require_bits(bits: object) -> int:
    if isinstance(bits, (bool, np.bool_)) or not isinstance(bits, (int, np.integer)):
        raise ValueError("bits must be an integer from 1 through 8")
    number = int(bits)
    if number < 1 or number > _MAX_BITS:
        raise ValueError("bits must be an integer from 1 through 8")
    return number


def _require_depth(depth: object, bits: int) -> int:
    if isinstance(depth, (bool, np.bool_)) or isinstance(depth, (float, np.floating)):
        raise ValueError("depth must be an integer")
    if not isinstance(depth, (int, np.integer)):
        raise ValueError("depth must be an integer")
    number = int(depth)
    if number < 0 or number > bits:
        raise ValueError("depth must lie in 0..bits")
    return number


def _require_prefix(symbol: object, depth: int) -> int:
    if isinstance(symbol, (bool, np.bool_)) or isinstance(symbol, (float, np.floating)):
        raise ValueError("prefix must be an integer")
    if not isinstance(symbol, (int, np.integer)):
        raise ValueError("prefix must be an integer")
    number = int(symbol)
    limit = 0 if depth == 0 else (1 << depth) - 1
    if number < 0 or number > limit:
        raise ValueError("prefix does not fit in the requested depth")
    return number


def _validate_breakpoints(breaks: object) -> np.ndarray:
    if not isinstance(breaks, np.ndarray) or breaks.dtype != np.float64 or breaks.ndim != 1:
        raise ValueError("breakpoints must be a 1-d float64 array")
    if not breaks.flags.c_contiguous:
        raise ValueError("breakpoints must be C-contiguous")
    cardinality = int(breaks.shape[0]) - 1
    if cardinality < 2 or cardinality > 256 or cardinality & (cardinality - 1):
        raise ValueError("breakpoint cardinality must be a power of two from 2 through 256")
    if breaks[0] != -np.inf or breaks[-1] != np.inf:
        raise ValueError("breakpoint table must start at -inf and end at +inf")
    interior = breaks[1:-1]
    if not np.isfinite(interior).all() or np.any(np.diff(breaks) <= 0):
        raise ValueError("interior breakpoints must be finite and strictly increasing")
    return breaks


def _require_features(values: object) -> np.ndarray:
    if not isinstance(values, np.ndarray) or values.dtype != np.float64 or values.ndim != 1:
        raise ValueError("features must be a 1-d float64 array")
    if not values.flags.c_contiguous:
        raise ValueError("features must be C-contiguous")
    if values.size and not np.isfinite(values).all():
        raise ValueError("features must be finite")
    return values


def _require_codes(values: object, bits: int, name: str) -> np.ndarray:
    if not isinstance(values, np.ndarray) or values.dtype != np.uint8 or values.ndim != 1:
        raise ValueError(f"{name} must be a 1-d uint8 array")
    if not values.flags.c_contiguous:
        raise ValueError(f"{name} must be C-contiguous")
    if values.size and int(values.max()) >= (1 << bits):
        raise ValueError(f"{name} contains a code outside the cardinality")
    return values


def _lock_f64(values: np.ndarray) -> np.ndarray:
    payload = np.ascontiguousarray(values, dtype=np.float64).tobytes(order="C")
    locked = np.frombuffer(payload, dtype=np.float64)
    if locked.shape != values.shape or locked.flags.writeable or not locked.flags.c_contiguous:
        raise RuntimeError("breakpoint snapshot is not a read-only vector")
    return locked


def _lock_u8(values: np.ndarray) -> np.ndarray:
    payload = np.ascontiguousarray(values, dtype=np.uint8).tobytes(order="C")
    locked = np.frombuffer(payload, dtype=np.uint8)
    if locked.shape != values.shape or locked.flags.writeable:
        raise RuntimeError("code snapshot is not read-only")
    return locked


__all__ = [
    "breakpoint_identity",
    "decode_prefix",
    "encode",
    "invsax_key",
    "make_breakpoints",
]
