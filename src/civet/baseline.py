"""Optimized exhaustive variable-length subsequence search.

This is the canonical Top-K baseline for later timing comparisons. It scores
every legal window with the MATH-001 distance, keeps a bounded heap, and does
not prune, abandon early, or rank by squared distance.

Tile capacity, the ``scan_tile`` return shape, and the heap-update counter are
project engineering contracts recorded in ``docs/decisions.md``. They are not
paper formulas. Query preparation uses ``prepare_scaled`` once per call.
"""

from __future__ import annotations

import heapq
import math
from collections.abc import Iterator

import numpy as np
from numba import njit

from civet.distance import (
    _finalize_distance,
    _normalize_into,
    _require_vector,
    _sum_of_squares,
    prepare_scaled,
)
from civet.types import (
    INT64_MAX,
    MAX_INDEX_LENGTH,
    MAX_QUERY_LENGTH,
    MIN_LENGTH,
    F64,
    I64,
    LengthRange,
    Match,
    NumericalError,
    SearchResult,
    SearchStats,
    SeriesRecord,
    SeriesStore,
)

# Engineering parameter, not a paper default and not a public argument.
_TILE_CAPACITY = 4096
_NORM_OK = 0


def exhaustive_search(
    store: SeriesStore,
    q: F64,
    lengths: LengthRange,
    k: int,
) -> SearchResult:
    """Return the exact canonical Top-K over every legal window.

    Preconditions: ``store`` is a ``SeriesStore``; ``q`` is a finite
    one-dimensional C-contiguous float64 vector of length 2 to 4096;
    ``lengths`` is a ``LengthRange``; ``k`` is an integer with
    ``1 <= k <= 2**63-1``. Booleans and non-integers are rejected. These
    checks run even when the store has no legal window. Each stored vector
    is checked once, at this boundary, for dtype, rank, contiguity, the
    read-only snapshot flag, and finiteness. That scan is ``O(N)`` and is
    not repeated inside a tile.

    Postcondition: ``is_exact`` is True only after every legal candidate has
    been scored. ``matches`` has length ``min(k, C)`` and is strictly ordered
    by ``Match.key``. ``stats.exact_evaluated`` is the number of windows the
    tile kernel actually scored. A non-finite normalization or distance raises
    ``NumericalError`` and does not build a result. Complexity is

    ``O(validation + query preparation + enumeration + L_sum
    + C log(K_eff+1) + final sorting)``,

    plus ``O(A*R)`` outer iteration when every admissible length is visited.
    Empty length groups are skipped. Memory beyond the store is the query
    cache, one tile coordinate buffer, one scratch vector of length ``hi``,
    a local heap of capacity ``min(k, tile capacity)``, and a global heap of
    capacity ``min(k, C)``.
    """
    validated_store = _require_store(store)
    validated_lengths = _require_lengths(lengths)
    validated_k = _require_k(k)
    query = _require_vector("q", q, lo=MIN_LENGTH, hi=MAX_QUERY_LENGTH)
    for record in validated_store:
        _require_record_values(record.values)

    qcache = prepare_scaled(query, validated_lengths)
    qmatrix, q_lo = _pack_query_cache(qcache)
    capacity = _require_capacity(_TILE_CAPACITY)
    scratch = np.empty(validated_lengths.hi, dtype=np.float64)
    coords = np.empty((capacity, 2), dtype=np.int64)
    heap_limit = capacity if capacity < validated_k else validated_k
    heap_d = np.empty(heap_limit, dtype=np.float64)
    heap_s = np.empty(heap_limit, dtype=np.int64)
    heap_l = np.empty(heap_limit, dtype=np.int64)
    heap: list[tuple[tuple[float, int, int, int], tuple[float, int, int, int]]] = []
    evaluated = 0
    enumerated = 0
    local_updates = 0
    global_updates = 0

    for record in validated_store:
        series_id = int(record.id)
        values = record.values
        series_length = int(values.shape[0])
        upper = validated_lengths.hi if validated_lengths.hi < series_length else series_length
        if upper < validated_lengths.lo:
            continue
        for length in range(validated_lengths.lo, upper + 1):
            count = series_length - length + 1
            for start, stop in _tile_spans(count, capacity):
                batch = stop - start
                for offset in range(batch):
                    coords[offset, 0] = start + offset
                    coords[offset, 1] = length
                rows, tile_evaluated, tile_updates = _scan_trusted(
                    values,
                    qmatrix,
                    q_lo,
                    coords[:batch],
                    validated_k,
                    scratch,
                    heap_d,
                    heap_s,
                    heap_l,
                )
                evaluated += tile_evaluated
                enumerated += batch
                local_updates += tile_updates
                for distance, window_start, window_length in rows:
                    global_updates += _consider_global(
                        heap,
                        validated_k,
                        distance,
                        series_id,
                        window_start,
                        window_length,
                    )

    closed = _closed_candidate_count(validated_store, validated_lengths)
    if evaluated != enumerated or evaluated != closed:
        raise RuntimeError(
            "candidate accounting mismatch: "
            f"evaluated={evaluated}, enumerated={enumerated}, closed={closed}"
        )
    matches = _matches_from_heap(heap)
    if len(matches) != (validated_k if validated_k < evaluated else evaluated):
        raise RuntimeError("Top-K size does not match min(k, C)")
    stats = SearchStats(
        total_candidates=evaluated,
        exact_evaluated=evaluated,
        heap_updates=local_updates + global_updates,
        seed_exact_evaluated=0,
        refinement_exact_evaluated=evaluated,
    )
    return SearchResult(matches, stats, True)


def scan_tile(
    values: F64,
    qcache: tuple[F64, ...],
    coords: I64,
    k: int,
) -> tuple[tuple[tuple[float, int, int], ...], int, int]:
    """Score one bounded tile of a single series.

    Preconditions, all checked before the compiled kernel: ``values`` is one
    finite C-contiguous float64 series; ``qcache`` is the contiguous per-length
    output of ``prepare_scaled`` (or the same shape); ``coords`` has shape
    ``(B, 2)``, dtype int64, and is C-contiguous; each row is a unique
    ``(start, length)`` with ``start >= 0``, ``length`` equal to some cache
    row, and ``start + length <= len(values)``; ``k >= 1`` fits in int64.
    Rows that fail these checks raise ``ValueError``. This function does not
    rescan a series that has already been accepted by ``exhaustive_search``.

    The return value is ``(rows, exact_evaluated, local_heap_updates)``.
    Each row is ``(distance, start, length)`` and the rows are ordered by that
    full local key. ``series_id`` is fixed for the tile and is not part of the
    local key. ``exact_evaluated`` counts every scored coordinate, including
    coordinates that lose the local heap. An empty coordinate array returns
    ``((), 0, 0)``. A non-finite window raises ``NumericalError``.
    """
    series = _require_series_buffer(values)
    cache = _require_qcache(qcache)
    validated_k = _require_k(k)
    table = _require_coords(coords, series.shape[0], cache)
    if table.shape[0] == 0:
        return (), 0, 0
    qmatrix, q_lo = _pack_query_cache(cache)
    hi = int(cache[-1].shape[0])
    scratch = np.empty(hi, dtype=np.float64)
    heap_limit = validated_k if validated_k < table.shape[0] else int(table.shape[0])
    heap_d = np.empty(heap_limit, dtype=np.float64)
    heap_s = np.empty(heap_limit, dtype=np.int64)
    heap_l = np.empty(heap_limit, dtype=np.int64)
    return _scan_trusted(
        series,
        qmatrix,
        q_lo,
        table,
        validated_k,
        scratch,
        heap_d,
        heap_s,
        heap_l,
    )


def _require_store(store: object) -> SeriesStore:
    if type(store) is not SeriesStore:
        raise ValueError("store must be a SeriesStore")
    return store


def _require_lengths(lengths: object) -> LengthRange:
    if type(lengths) is not LengthRange:
        raise ValueError("lengths must be a LengthRange")
    return lengths


def _require_k(k: object) -> int:
    if isinstance(k, bool) or not isinstance(k, (int, np.integer)):
        raise ValueError("k must be an integer")
    number = int(k)
    if number < 1 or number > INT64_MAX:
        raise ValueError(f"k={number} is outside [1, {INT64_MAX}]")
    return number


def _require_capacity(capacity: object) -> int:
    if isinstance(capacity, bool) or type(capacity) is not int or capacity < 1:
        raise ValueError("tile capacity must be an integer >= 1")
    return capacity


def _require_record_values(values: object) -> np.ndarray:
    """Check one stored series at the public search boundary.

    The finite scan reads each sample once per query. Tile kernels do not
    repeat it. Shape, dtype, strides, flags, and the buffer are not modified.
    """
    if type(values) is not np.ndarray:
        raise ValueError("series values must be a numpy.ndarray")
    if values.dtype != np.float64 or values.ndim != 1 or not values.flags.c_contiguous:
        raise ValueError("series values must be one-dimensional C-contiguous float64")
    if values.shape[0] < 1:
        raise ValueError("series values must be non-empty")
    if values.flags.writeable:
        raise ValueError("series values must remain read-only")
    if not np.isfinite(values).all():
        raise ValueError("series values must contain only finite values")
    return values


def _require_series_buffer(values: object) -> np.ndarray:
    if not isinstance(values, np.ndarray):
        raise ValueError("values must be a numpy.ndarray")
    if values.dtype != np.float64 or values.ndim != 1 or not values.flags.c_contiguous:
        raise ValueError("values must be one-dimensional C-contiguous float64")
    if values.shape[0] < 1:
        raise ValueError("values must be non-empty")
    if not np.isfinite(values).all():
        raise ValueError("values must contain only finite values")
    return values


def _require_qcache(qcache: object) -> tuple[np.ndarray, ...]:
    if type(qcache) is not tuple or len(qcache) == 0:
        raise ValueError("qcache must be a non-empty tuple of scaled queries")
    expected = 0
    checked: list[np.ndarray] = []
    for offset, vector in enumerate(qcache):
        if not isinstance(vector, np.ndarray):
            raise ValueError("qcache entries must be numpy arrays")
        if vector.dtype != np.float64 or vector.ndim != 1 or not vector.flags.c_contiguous:
            raise ValueError("qcache entries must be one-dimensional C-contiguous float64")
        width = int(vector.shape[0])
        if offset == 0:
            expected = width
        if width != expected or width < MIN_LENGTH or width > MAX_INDEX_LENGTH:
            raise ValueError("qcache lengths must be contiguous and inside [2, 512]")
        if not np.isfinite(vector).all():
            raise ValueError("qcache entries must be finite")
        checked.append(vector)
        expected += 1
    return tuple(checked)


def _require_coords(coords: object, series_length: int, qcache: tuple[np.ndarray, ...]) -> np.ndarray:
    if not isinstance(coords, np.ndarray):
        raise ValueError("coords must be a numpy.ndarray")
    if coords.dtype != np.int64 or coords.ndim != 2 or coords.shape[1] != 2:
        raise ValueError("coords must have shape (B, 2) and dtype int64")
    if not coords.flags.c_contiguous:
        raise ValueError("coords must be C-contiguous")
    lo = int(qcache[0].shape[0])
    hi = int(qcache[-1].shape[0])
    seen: set[tuple[int, int]] = set()
    for row in range(int(coords.shape[0])):
        start = int(coords[row, 0])
        length = int(coords[row, 1])
        if start < 0 or length < lo or length > hi or start + length > series_length:
            raise ValueError(f"illegal tile coordinate {(start, length)}")
        identity = (start, length)
        if identity in seen:
            raise ValueError(f"duplicate tile coordinate {identity}")
        seen.add(identity)
    return coords


def _pack_query_cache(qcache: tuple[np.ndarray, ...]) -> tuple[np.ndarray, int]:
    """Copy per-length normalized queries into one matrix.

    Row ``length - lo`` holds the length-``length`` vector in its prefix.
    The padded tail is never read by normalization or the squared-difference
    loop. Building the matrix is part of query preparation.
    """
    lo = int(qcache[0].shape[0])
    hi = int(qcache[-1].shape[0])
    matrix = np.zeros((hi - lo + 1, hi), dtype=np.float64)
    for offset, vector in enumerate(qcache):
        width = int(vector.shape[0])
        matrix[offset, :width] = vector
    return matrix, lo


def _tile_spans(count: int, capacity: int) -> Iterator[tuple[int, int]]:
    """Yield contiguous half-open batches of size at most ``capacity``.

    Preconditions: ``count`` is a non-negative integer and ``capacity`` is an
    integer >= 1. The generator does not materialize the spans. Order is the
    same as the previous list: ``[0, capacity), [capacity, 2*capacity), ...``,
    with a shorter tail when ``count`` is not a multiple of ``capacity``.
    """
    if isinstance(count, bool) or not isinstance(count, (int, np.integer)):
        raise ValueError("count must be an integer")
    if isinstance(capacity, bool) or not isinstance(capacity, (int, np.integer)):
        raise ValueError("tile capacity must be an integer")
    total = int(count)
    step = int(capacity)
    if total < 0 or step < 1:
        raise ValueError("tile span bounds are invalid")
    for offset in range(0, total, step):
        stop = offset + step
        yield offset, stop if stop < total else total


def _closed_candidate_count(store: SeriesStore, lengths: LengthRange) -> int:
    """Independent integer count of legal windows. It does not score them."""
    total = 0
    for record in store:
        series_length = int(record.values.shape[0])
        upper = lengths.hi if lengths.hi < series_length else series_length
        if upper < lengths.lo:
            continue
        widths = upper - lengths.lo + 1
        total += widths * (series_length + 1) - (lengths.lo + upper) * widths // 2
    return total


def _consider_global(
    heap: list[tuple[tuple[float, int, int, int], tuple[float, int, int, int]]],
    limit: int,
    distance: float,
    series_id: int,
    start: int,
    length: int,
) -> int:
    """Push or replace on the full key. Return 1 when the heap changes.

    The heap is a min-heap of negated Python integers, so the root is the
    worst retained match. ``series_id`` is negated as a Python int. This
    accepts ``-2**63`` without an int64 overflow.
    """
    distance = float(distance)
    series_id = int(series_id)
    start = int(start)
    length = int(length)
    key = (-distance, -series_id, -start, -length)
    payload = (distance, series_id, start, length)
    if len(heap) < limit:
        heapq.heappush(heap, (key, payload))
        return 1
    if key > heap[0][0]:
        heapq.heapreplace(heap, (key, payload))
        return 1
    return 0


def _matches_from_heap(
    heap: list[tuple[tuple[float, int, int, int], tuple[float, int, int, int]]],
) -> tuple[Match, ...]:
    rows = [payload for _key, payload in heap]
    rows.sort()
    return tuple(Match(distance, series_id, start, length) for distance, series_id, start, length in rows)


def _scan_trusted(
    values: np.ndarray,
    qmatrix: np.ndarray,
    q_lo: int,
    coords: np.ndarray,
    k: int,
    scratch: np.ndarray,
    heap_d: np.ndarray,
    heap_s: np.ndarray,
    heap_l: np.ndarray,
) -> tuple[tuple[tuple[float, int, int], ...], int, int]:
    batch = int(coords.shape[0])
    local_k = k if k < batch else batch
    size, evaluated, updates, status = _scan_tile_kernel(
        values,
        qmatrix,
        np.int64(q_lo),
        coords,
        np.int64(local_k),
        scratch,
        heap_d,
        heap_s,
        heap_l,
    )
    if int(status) != _NORM_OK:
        raise NumericalError("candidate normalization or canonical distance was not finite")
    if int(evaluated) != batch or int(size) != local_k:
        raise RuntimeError("tile kernel did not score every coordinate")
    rows = tuple(
        (float(heap_d[index]), int(heap_s[index]), int(heap_l[index]))
        for index in range(local_k)
    )
    return rows, batch, int(updates)


@njit(fastmath=False, cache=False)
def _window_distance(raw: np.ndarray, query_z: np.ndarray, scratch: np.ndarray) -> float:
    """Normalize one window into ``scratch`` and return canonical distance.

    ``scratch`` must have the same length as ``raw`` and ``query_z``. The
    caller passes a prefix, so unused tail samples stay out of the sum.
    """
    status = _normalize_into(raw, scratch)
    if status != _NORM_OK:
        return math.nan
    total = _sum_of_squares(query_z, scratch)
    return _finalize_distance(total, raw.shape[0])


@njit(fastmath=False, cache=False)
def _strictly_better(
    left_d: float,
    left_s: int,
    left_l: int,
    right_d: float,
    right_s: int,
    right_l: int,
) -> bool:
    """True when ``(left_d, left_s, left_l)`` is a strictly better local key."""
    if left_d < right_d:
        return True
    if left_d > right_d:
        return False
    if left_s < right_s:
        return True
    if left_s > right_s:
        return False
    return left_l < right_l


@njit(fastmath=False, cache=False)
def _swap_heap(
    distances: np.ndarray,
    starts: np.ndarray,
    lengths: np.ndarray,
    left: int,
    right: int,
) -> None:
    distance = distances[left]
    start = starts[left]
    length = lengths[left]
    distances[left] = distances[right]
    starts[left] = starts[right]
    lengths[left] = lengths[right]
    distances[right] = distance
    starts[right] = start
    lengths[right] = length


@njit(fastmath=False, cache=False)
def _sift_up(
    distances: np.ndarray,
    starts: np.ndarray,
    lengths: np.ndarray,
    index: int,
) -> None:
    while index > 0:
        parent = (index - 1) // 2
        if _strictly_better(
            distances[parent],
            starts[parent],
            lengths[parent],
            distances[index],
            starts[index],
            lengths[index],
        ):
            _swap_heap(distances, starts, lengths, index, parent)
            index = parent
        else:
            return


@njit(fastmath=False, cache=False)
def _sift_down(
    distances: np.ndarray,
    starts: np.ndarray,
    lengths: np.ndarray,
    heap_size: int,
    index: int,
) -> None:
    while True:
        left = 2 * index + 1
        if left >= heap_size:
            return
        worst = index
        if _strictly_better(
            distances[worst],
            starts[worst],
            lengths[worst],
            distances[left],
            starts[left],
            lengths[left],
        ):
            worst = left
        right = left + 1
        if right < heap_size and _strictly_better(
            distances[worst],
            starts[worst],
            lengths[worst],
            distances[right],
            starts[right],
            lengths[right],
        ):
            worst = right
        if worst == index:
            return
        _swap_heap(distances, starts, lengths, index, worst)
        index = worst


@njit(fastmath=False, cache=False)
def _sort_local_ascending(
    distances: np.ndarray,
    starts: np.ndarray,
    lengths: np.ndarray,
    heap_size: int,
) -> None:
    """Turn the max-heap prefix into ascending local-key order."""
    remaining = heap_size
    while remaining > 1:
        remaining -= 1
        _swap_heap(distances, starts, lengths, 0, remaining)
        _sift_down(distances, starts, lengths, remaining, 0)


@njit(fastmath=False, cache=False)
def _scan_tile_kernel(
    values: np.ndarray,
    qmatrix: np.ndarray,
    q_lo: np.int64,
    coords: np.ndarray,
    local_k: np.int64,
    scratch: np.ndarray,
    heap_d: np.ndarray,
    heap_s: np.ndarray,
    heap_l: np.ndarray,
) -> tuple:
    """Score every coordinate and keep the local Top-K.

    Returns ``(kept, evaluated, heap_updates, status)``. Status 1 means the
    window was not finite. The caller raises and discards the partial heap.
    """
    batch = coords.shape[0]
    size = 0
    updates = 0
    evaluated = 0
    limit = int(local_k)
    for row in range(batch):
        start = coords[row, 0]
        length = coords[row, 1]
        q_index = length - q_lo
        distance = _window_distance(
            values[start : start + length],
            qmatrix[q_index, :length],
            scratch[:length],
        )
        evaluated += 1
        if not math.isfinite(distance):
            return size, evaluated, updates, 1
        if size < limit:
            heap_d[size] = distance
            heap_s[size] = start
            heap_l[size] = length
            _sift_up(heap_d, heap_s, heap_l, size)
            size += 1
            updates += 1
        elif _strictly_better(distance, start, length, heap_d[0], heap_s[0], heap_l[0]):
            heap_d[0] = distance
            heap_s[0] = start
            heap_l[0] = length
            _sift_down(heap_d, heap_s, heap_l, size, 0)
            updates += 1
    _sort_local_ascending(heap_d, heap_s, heap_l, size)
    return size, evaluated, updates, 0
