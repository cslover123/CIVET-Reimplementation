"""Exact Top-K search for flat indexes and a trusted in-memory USI.

``max_visit`` limits only how many nonempty USI leaves the seed expands.
It never limits the final candidate set. Production pruning stays off while
``environment_certified`` is false. An uncertified USI may still order nodes
by Equation 22; that priority does not delete a candidate. Enhanced
filtering is not implemented.

Pair pruning is a Python correctness loop. Block and envelope exact scoring
reuse the baseline tile kernel. Recomputing a canonical ``z`` to obtain
``upper_d2`` for a globally accepted match is not an extra ``exact_evaluated``.
"""

from __future__ import annotations

import heapq
import math

import numpy as np

from civet import bounds as bounds_module
from civet import baseline as baseline_module
from civet import distance as distance_module
from civet import upaa as upaa_module
from civet.baseline import _TILE_CAPACITY, _pack_query_cache
from civet.blocks import (
    _DOMAIN_LIMIT,
    _iter_members,
    _validate_store_records,
    fingerprint_validated_store,
)
from civet.bounds import _down_ratio_product, _down_sum_gap_squares, can_prune
from civet.data import candidate_count
from civet.distance import (
    _finalize_distance,
    _normalize_into,
    _require_vector,
    _sum_of_squares,
)
from civet.index import FlatIndex, USIIndex, verify_flat_index, verify_usi_index
from civet.usi import _node_lb2_trusted
from civet.types import (
    INT64_MAX,
    MAX_QUERY_LENGTH,
    MIN_LENGTH,
    F64,
    LengthRange,
    Match,
    NumericalError,
    SearchConfig,
    SearchResult,
    SearchStats,
    SeriesRecord,
    SeriesStore,
)
from civet.upaa import _upaa_interval_into

_NORM_OK = 0

# One-time validation counters. They are diagnostics, not SearchStats fields.
CALLS = {
    "store_validation": 0,
    "fingerprint": 0,
    "index_audit": 0,
    "envelope_audit": 0,
    "usi_audit": 0,
    "query_preparation": 0,
    "query_validation": 0,
    "upper_evaluations": 0,
}

# Test-only terminal log. Production searches leave this disabled.
RECORD_TERMINALS = False
TERMINALS: list[tuple[str, int, int, int]] = []
RECORD_FRONTIER = False
_UNPROCESSED = 0
_COMPLETED = 1
_NODE_PRUNED = 2


class TopK:
    """Bounded max-heap ordered by the full ``Match.key``.

    A smaller key is better. The heap stores negated Python ints, so
    ``-2**63`` does not overflow. ``threshold2`` is ``+inf`` until ``k``
    matches are retained, then the maximum retained ``upper_d2``. The root is
    the worst key, not the maximum upper bound. ``offer`` is ``O(log K)``
    except when the unique maximum upper is evicted, which recomputes in
    ``O(K)``. ``threshold2`` itself is ``O(1)``.
    """

    def __init__(self, k: int) -> None:
        self.k = _require_k(k)
        self.certified = False
        self._heap: list[tuple[tuple[float, int, int, int], int, tuple[float, int, int, int, float]]] = []
        self._ids: set[tuple[int, int, int]] = set()
        self._serial = 0
        self._max_upper = 0.0
        self._max_count = 0

    def would_accept(self, distance: float, series_id: int, start: int, length: int) -> bool:
        """Return whether this identity would enter the heap.

        A currently retained identity is not accepted again. This does not
        compute ``upper_d2``.
        """
        identity = (int(series_id), int(start), int(length))
        if identity in self._ids:
            return False
        if len(self._heap) < self.k:
            return True
        return _negated_key(distance, series_id, start, length) > self._heap[0][0]

    def offer(self, match: Match, upper_d2: float) -> bool:
        """Insert or replace one match. Return whether the heap changed.

        Re-offering the same identity with the same distance and upper bound
        is ignored. A different distance or upper bound for a retained
        identity raises ``ValueError`` and does not create a second result.
        An identity that has already been evicted may be offered again.
        """
        if type(match) is not Match:
            raise ValueError("match must be a Match")
        upper = _require_upper(upper_d2)
        identity = (match.series_id, match.start, match.length)
        if identity in self._ids:
            stored = self._payload_for(identity)
            if stored[0] == match.distance and stored[4] == upper:
                return False
            raise ValueError("retained candidate was offered with a different distance or upper bound")
        key = _negated_key(match.distance, match.series_id, match.start, match.length)
        payload = (match.distance, match.series_id, match.start, match.length, upper)
        if len(self._heap) < self.k:
            self._push(key, payload)
            return True
        if not key > self._heap[0][0]:
            return False
        _key, _serial, removed = heapq.heappop(self._heap)
        self._ids.remove((removed[1], removed[2], removed[3]))
        zeroed = self._forget_upper(removed[4])
        self._push(key, payload)
        if zeroed:
            self._recompute_upper()
        return True

    def threshold2(self) -> float:
        """Return ``+inf`` when fewer than ``k`` matches are retained."""
        if len(self._heap) < self.k:
            return math.inf
        return self._max_upper

    def sorted(self) -> tuple[Match, ...]:
        """Return the retained matches in ascending ``Match.key`` order."""
        rows = [(item[0], item[1], item[2], item[3]) for _key, _serial, item in self._heap]
        rows.sort()
        return tuple(Match(distance, series_id, start, length) for distance, series_id, start, length in rows)

    def _push(self, key: tuple[float, int, int, int], payload: tuple[float, int, int, int, float]) -> None:
        heapq.heappush(self._heap, (key, self._serial, payload))
        self._serial += 1
        self._ids.add((payload[1], payload[2], payload[3]))
        self._remember_upper(payload[4])

    def _payload_for(self, identity: tuple[int, int, int]) -> tuple[float, int, int, int, float]:
        for _key, _serial, payload in self._heap:
            if (payload[1], payload[2], payload[3]) == identity:
                return payload
        raise RuntimeError("retained identity is missing from the heap")

    def _remember_upper(self, upper: float) -> None:
        if self._max_count == 0 or upper > self._max_upper:
            self._max_upper = upper
            self._max_count = 1
        elif upper == self._max_upper:
            self._max_count += 1

    def _forget_upper(self, upper: float) -> bool:
        if upper == self._max_upper:
            self._max_count -= 1
            return self._max_count == 0
        return False

    def _recompute_upper(self) -> None:
        best = 0.0
        count = 0
        for _key, _serial, payload in self._heap:
            upper = payload[4]
            if count == 0 or upper > best:
                best = upper
                count = 1
            elif upper == best:
                count += 1
        self._max_upper = best
        self._max_count = count


class SearchState:
    """One prepared flat query. Not a public configuration object."""

    def __init__(self) -> None:
        self.store: SeriesStore
        self.index: FlatIndex
        self.search_cfg: SearchConfig
        self.records: dict[int, SeriesRecord] = {}
        self.topk: TopK
        self.vectors: tuple[np.ndarray, ...]
        self.query: object | None = None
        self.qmatrix: np.ndarray
        self.q_lo: int
        self.scratch: np.ndarray
        self.coords: np.ndarray
        self.heap_d: np.ndarray
        self.heap_s: np.ndarray
        self.heap_l: np.ndarray
        self.capacity = _TILE_CAPACITY
        self.pruning = False
        self.total = 0
        self.exact_evaluated = 0
        self.pruned_pair = 0
        self.pruned_block = 0
        self.pruned_env = 0
        self.bound_calls = 0
        self.heap_updates = 0
        self.uncertified_fallbacks = 0
        self.visited_nodes = 0
        self.visited_leaves = 0
        self.visited_envelopes = 0
        self.pruned_node = 0
        self.seed_exact_evaluated = 0
        self.refinement_exact_evaluated = 0
        self.current_phase = "refinement"
        self.upper_evaluations = 0
        self.processed: list[int] | None = None
        self.priority_cache: dict[int, float] = {}
        self.feature_failed = False
        self.events: list[tuple[str, float, int]] = []
        self.seed_keys: tuple[tuple[float, int, int, int], ...] = ()
        self.closed = False
        self.failed = False


def exact_search(
    store: SeriesStore,
    index: FlatIndex | USIIndex,
    q: F64,
    search_cfg: SearchConfig,
) -> SearchResult:
    """Return the exact canonical Top-K for one flat index or trusted USI.

    Preconditions are checked even when there is no legal window. ``method``
    must equal ``index.method``. A flat index does not accept ``usi``.
    ``enhanced_filter=True`` raises ``ValueError``. ``max_visit`` does not
    limit the candidate set. A non-finite distance raises ``NumericalError``
    and does not return a partial result.
    """
    if type(index) is USIIndex:
        state = prepare_usi_search(store, index, q, search_cfg)
        runner = _run_usi
    else:
        state = prepare_flat_search(store, index, q, search_cfg)
        runner = _run_flat
    try:
        runner(state)
    except Exception:
        state.failed = True
        state.closed = True
        raise
    return finish_flat_search(state)


def prepare_flat_search(
    store: SeriesStore,
    index: FlatIndex,
    q: F64,
    search_cfg: SearchConfig,
) -> SearchState:
    """Validate once and prepare query vectors. Does not score candidates."""
    if type(store) is not SeriesStore:
        raise ValueError("store must be a SeriesStore")
    if type(index) is not FlatIndex:
        raise ValueError("index must be a FlatIndex created by build_flat_index")
    if type(search_cfg) is not SearchConfig:
        raise ValueError("search_cfg must be a SearchConfig")
    if search_cfg.method == "usi":
        raise ValueError("usi search requires a USIIndex from build_index")
    if search_cfg.enhanced_filter is True:
        raise ValueError("enhanced filtering is not implemented")
    if search_cfg.method != index.method:
        raise ValueError("search method does not match the flat index")
    CALLS["store_validation"] += 1
    _validate_store_records(store)
    CALLS["fingerprint"] += 1
    fingerprint = fingerprint_validated_store(store)
    if fingerprint != index.content_fingerprint:
        raise ValueError("store content does not match the index fingerprint")
    CALLS["index_audit"] += 1
    verify_flat_index(index, store)
    query = _require_vector("q", q, lo=MIN_LENGTH, hi=MAX_QUERY_LENGTH)
    state = SearchState()
    state.store = store
    state.index = index
    state.search_cfg = search_cfg
    state.records = {record.id: record for record in store}
    state.total = candidate_count(store, index.cfg.lengths)
    if state.total != index.total_candidates:
        raise ValueError("candidate coverage changed during preparation")
    _prepare_vectors(state, query)
    state.topk = TopK(search_cfg.k)
    state.topk.certified = state.pruning
    _allocate_scratch(state)
    if index.method == "envelope":
        envelopes = index.envelopes
        state.processed = [0] * (0 if envelopes is None else envelopes.n_envelopes)
    return state


def prepare_usi_search(
    store: SeriesStore,
    index: USIIndex,
    q: F64,
    search_cfg: SearchConfig,
) -> SearchState:
    """Validate a trusted USI once. Does not score candidates."""
    if type(store) is not SeriesStore:
        raise ValueError("store must be a SeriesStore")
    if type(index) is not USIIndex:
        raise ValueError("index must be a USIIndex created by build_index")
    if type(search_cfg) is not SearchConfig:
        raise ValueError("search_cfg must be a SearchConfig")
    if search_cfg.enhanced_filter is True:
        raise ValueError("enhanced filtering is not implemented")
    if search_cfg.method != "usi":
        raise ValueError("search method does not match the usi index")
    CALLS["store_validation"] += 1
    _validate_store_records(store)
    CALLS["fingerprint"] += 1
    fingerprint = fingerprint_validated_store(store)
    if fingerprint != index.content_fingerprint:
        raise ValueError("store content does not match the index fingerprint")
    CALLS["index_audit"] += 1
    CALLS["envelope_audit"] += 1
    CALLS["usi_audit"] += 1
    verify_usi_index(index, store)
    query = _require_vector("q", q, lo=MIN_LENGTH, hi=MAX_QUERY_LENGTH)
    state = SearchState()
    state.store = store
    state.index = index
    state.search_cfg = search_cfg
    state.records = {record.id: record for record in store}
    state.total = candidate_count(store, index.cfg.lengths)
    if state.total != index.total_candidates:
        raise ValueError("candidate coverage changed during preparation")
    _prepare_vectors(state, query)
    state.topk = TopK(search_cfg.k)
    state.topk.certified = state.pruning
    _allocate_scratch(state)
    state.processed = [0] * index.envelopes.n_envelopes
    return state


def finish_flat_search(state: SearchState) -> SearchResult:
    """Build an exact result after every candidate has one terminal state."""
    if state.failed:
        raise RuntimeError("search state failed and cannot return an exact result")
    if state.closed:
        raise RuntimeError("flat search was already finished")
    _require_live_certification(state)
    state.closed = True
    disposed = (
        state.exact_evaluated
        + state.pruned_pair
        + state.pruned_block
        + state.pruned_env
        + state.pruned_node
    )
    if disposed != state.total:
        raise RuntimeError(
            "candidate accounting mismatch: "
            f"exact={state.exact_evaluated}, pruned_pair={state.pruned_pair}, "
            f"pruned_block={state.pruned_block}, pruned_env={state.pruned_env}, "
            f"pruned_node={state.pruned_node}, total={state.total}"
        )
    if state.seed_exact_evaluated + state.refinement_exact_evaluated != state.exact_evaluated:
        raise RuntimeError("seed and refinement exact counts do not sum to exact_evaluated")
    if state.index.method == "pair" and (
        state.pruned_block or state.pruned_env or state.pruned_node or state.visited_envelopes
    ):
        raise RuntimeError("pair search recorded another mode's pruning")
    if state.index.method == "block" and (
        state.pruned_pair or state.pruned_env or state.pruned_node or state.visited_envelopes
    ):
        raise RuntimeError("block search recorded another mode's pruning")
    if state.index.method == "envelope" and (state.pruned_pair or state.pruned_block or state.pruned_node):
        raise RuntimeError("envelope search recorded another mode's pruning")
    if state.index.method == "usi" and (state.pruned_pair or state.pruned_block):
        raise RuntimeError("usi search recorded a flat mode's pruning")
    if state.index.method != "usi" and (
        state.visited_nodes or state.visited_leaves or state.seed_exact_evaluated
    ):
        raise RuntimeError("flat search recorded a USI seed counter")
    if state.processed is not None and any(flag == _UNPROCESSED for flag in state.processed):
        raise RuntimeError("an envelope has no terminal state")
    matches = state.topk.sorted()
    expected = state.search_cfg.k if state.search_cfg.k < state.total else state.total
    if len(matches) != expected:
        raise RuntimeError("Top-K size does not match min(k, C)")
    stats = SearchStats(
        total_candidates=state.total,
        exact_evaluated=state.exact_evaluated,
        pruned_pair=state.pruned_pair,
        pruned_block=state.pruned_block,
        pruned_env=state.pruned_env,
        pruned_node=state.pruned_node,
        visited_nodes=state.visited_nodes,
        visited_leaves=state.visited_leaves,
        visited_envelopes=state.visited_envelopes,
        bound_calls=state.bound_calls,
        uncertified_fallbacks=state.uncertified_fallbacks,
        heap_updates=state.heap_updates,
        seed_exact_evaluated=state.seed_exact_evaluated,
        refinement_exact_evaluated=state.refinement_exact_evaluated,
    )
    CALLS["upper_evaluations"] += state.upper_evaluations
    return SearchResult(matches, stats, True)


def check_env_once(state: SearchState, eid: int) -> None:
    """Finish one envelope. A repeated id does not score or count again.

    The public search walks ``sequential_env_ids``. A later best-first seed
    can call this function in another order. Repeating an id is a no-op.
    The envelope is marked processed only after a safe prune or a finished
    exact scan. An exception closes the state: later envelopes are refused,
    and ``finish_flat_search`` cannot report an exact result.
    """
    if state.failed or state.closed:
        raise RuntimeError("search state is closed")
    if state.index.method not in ("envelope", "usi") or state.processed is None or state.index.envelopes is None:
        raise ValueError("check_env_once requires an open envelope search")
    try:
        if isinstance(eid, (bool, np.bool_)) or not isinstance(eid, (int, np.integer)):
            raise ValueError("eid must be an integer")
        number = int(eid)
        if number < 0 or number >= len(state.processed):
            raise ValueError("eid is outside the envelope table")
        if state.processed[number] != _UNPROCESSED:
            return
        table = state.index.envelopes
        if RECORD_FRONTIER:
            state.events.append(("env", 0.0, number))
        if _threshold_can_prune(state) and _envelope_prunes(state, number):
            state.processed[number] = _COMPLETED
            state.visited_envelopes += 1
            return
        begin = int(table.env_offsets[number])
        end = int(table.env_offsets[number + 1])
        for row in range(begin, end):
            _score_indexed_block(state, table.refs, row)
        state.processed[number] = _COMPLETED
        state.visited_envelopes += 1
    except Exception:
        state.failed = True
        state.closed = True
        raise


def _run_flat(state: SearchState) -> None:
    if state.total == 0:
        return
    method = state.index.method
    if method == "pair":
        if state.pruning:
            _search_pair_bounded(state)
        else:
            _search_pair_tiles(state)
        return
    if method == "block":
        table = state.index.blocks
        if table is None:
            raise RuntimeError("block index is missing its table")
        for row in range(int(table.refs.shape[0])):
            if _threshold_can_prune(state) and _block_prunes(state, row):
                continue
            _score_indexed_block(state, table.refs, row)
        return
    table = state.index.envelopes
    if table is None:
        raise RuntimeError("envelope index is missing its table")
    for envelope_id in table.sequential_env_ids:
        check_env_once(state, int(envelope_id))


def _run_usi(state: SearchState) -> None:
    """Best-first seed, then exact refinement of every unfinished envelope."""
    if state.failed or state.closed:
        raise RuntimeError("search state is closed")
    if state.total == 0:
        return
    tree = state.index.tree
    if tree.n_envelopes == 0 or int(tree.candidate_counts[0]) != state.total:
        raise RuntimeError("USI coverage does not match the candidate total")
    if state.search_cfg.max_visit != 0:
        state.current_phase = "seed"
        _seed_usi(state)
        if RECORD_FRONTIER:
            state.seed_keys = tuple(match.key for match in state.topk.sorted())
    state.current_phase = "refinement"
    for envelope_id in state.index.envelopes.sequential_env_ids:
        if state.processed[int(envelope_id)] == _UNPROCESSED:
            check_env_once(state, int(envelope_id))


def _seed_usi(state: SearchState) -> None:
    tree = state.index.tree
    frontier: list[tuple[float, int]] = [(0.0, 0)]
    entered = {0}
    if RECORD_FRONTIER:
        state.events.append(("push", 0.0, 0))
    expanded = 0
    limit = state.search_cfg.max_visit
    while frontier and (limit is None or expanded < limit):
        priority, node = heapq.heappop(frontier)
        if not math.isfinite(priority) or priority < 0.0:
            raise RuntimeError("frontier priority is not a nonnegative finite float")
        state.visited_nodes += 1
        if RECORD_FRONTIER:
            state.events.append(("pop", priority, node))
        if _threshold_can_prune(state) and can_prune(priority, state.topk):
            _mark_node_pruned(state, node)
            continue
        begin_edge = int(tree.child_offsets[node])
        end_edge = int(tree.child_offsets[node + 1])
        if end_edge > begin_edge:
            for edge in range(begin_edge, end_edge):
                child = int(tree.child_ids[edge])
                if child in entered or child <= 0 or child >= tree.n_nodes:
                    raise RuntimeError("frontier child is duplicated or illegal")
                entered.add(child)
                child_priority = _node_priority(state, child)
                heapq.heappush(frontier, (child_priority, child))
                if RECORD_FRONTIER:
                    state.events.append(("push", child_priority, child))
            continue
        expanded += 1
        state.visited_leaves += 1
        if RECORD_FRONTIER:
            state.events.append(("leaf", priority, node))
        begin = int(tree.env_begin[node])
        end = int(tree.env_end[node])
        if end <= begin:
            raise RuntimeError("an expanded leaf has no envelopes")
        for index in range(begin, end):
            check_env_once(state, int(tree.leaf_env_ids[index]))


def _node_priority(state: SearchState, node: int) -> float:
    cached = state.priority_cache.get(node)
    if cached is not None:
        return cached
    query = state.query
    if query is None:
        if state.feature_failed:
            state.priority_cache[node] = 0.0
            return 0.0
        raise RuntimeError("USI priority requires the prepared query box")
    value, confirmed = _node_lb2_trusted(state.index.tree, node, query.box.lower, query.box.upper)
    state.bound_calls += 1
    if not confirmed:
        if state.pruning:
            _revoke_pruning(state)
        value = 0.0
    state.priority_cache[node] = value
    return value


def _mark_node_pruned(state: SearchState, node: int) -> None:
    tree = state.index.tree
    table = state.index.envelopes
    begin = int(tree.env_begin[node])
    end = int(tree.env_end[node])
    total = 0
    envelopes: list[int] = []
    for index in range(begin, end):
        envelope_id = int(tree.leaf_env_ids[index])
        if state.processed[envelope_id] != _UNPROCESSED:
            raise RuntimeError("pruned subtree already has a terminal envelope")
        total += int(table.env_counts[envelope_id])
        envelopes.append(envelope_id)
    if total != int(tree.candidate_counts[node]) or not envelopes:
        raise RuntimeError("node candidate count does not match descendant envelopes")
    for envelope_id in envelopes:
        state.processed[envelope_id] = _NODE_PRUNED
        if RECORD_TERMINALS:
            offset = int(table.env_offsets[envelope_id])
            stop = int(table.env_offsets[envelope_id + 1])
            for row in range(offset, stop):
                _remember_block_terminals(state, table.refs, row, "node")
    state.pruned_node += total


def _account_exact(state: SearchState, count: int) -> None:
    state.exact_evaluated += count
    if state.current_phase == "seed":
        state.seed_exact_evaluated += count
    else:
        state.refinement_exact_evaluated += count


def _prepare_vectors(state: SearchState, query: np.ndarray) -> None:
    requested = state.search_cfg.certified_pruning is True
    environment_ok = bounds_module.environment_certified() is True
    # Pair has no stored box, so only the query and the candidate z matter.
    # Block and envelope boxes also require the build-time record.
    if state.index.method == "pair":
        provenance_ok = True
        domain_ok = True
    else:
        provenance_ok = state.index.built_certified is True
        domain_ok = state.index.domain_ok is True
    attempt = requested and environment_ok and provenance_ok and domain_ok
    if requested and not attempt:
        state.uncertified_fallbacks += 1
    config = state.index.cfg
    # USI seed priorities need the query box even when deletion is closed.
    advisory = state.index.method == "usi" and state.search_cfg.max_visit != 0
    CALLS["query_preparation"] += 1
    if attempt or advisory:
        try:
            cache = upaa_module.prepare_query(query, config)
        except upaa_module.QueryFeatureError as exc:
            # Canonical vectors already exist. Only the index feature failed.
            state.vectors = exc.vectors
            state.query = None
            state.feature_failed = True
            if attempt:
                state.uncertified_fallbacks += 1
            attempt = False
            CALLS["query_validation"] += 1
            _require_scaled(state.vectors, config.lengths)
        else:
            CALLS["query_validation"] += 1
            bounds_module._require_query_axes(cache, config.m)
            state.query = cache
            state.vectors = cache.z_by_length
            if not _vectors_in_domain(state.vectors):
                if attempt:
                    state.uncertified_fallbacks += 1
                attempt = False
    else:
        state.vectors = distance_module.prepare_scaled(query, config.lengths)
        CALLS["query_validation"] += 1
        _require_scaled(state.vectors, config.lengths)
        state.query = None
    state.pruning = attempt
    state.qmatrix, state.q_lo = _pack_query_cache(state.vectors)


def _allocate_scratch(state: SearchState) -> None:
    hi = state.index.cfg.lengths.hi
    limit = state.capacity if state.capacity < state.search_cfg.k else state.search_cfg.k
    state.scratch = np.empty(hi, dtype=np.float64)
    state.coords = np.empty((state.capacity, 2), dtype=np.int64)
    state.heap_d = np.empty(limit, dtype=np.float64)
    state.heap_s = np.empty(limit, dtype=np.int64)
    state.heap_l = np.empty(limit, dtype=np.int64)


def _search_pair_tiles(state: SearchState) -> None:
    lengths = state.index.cfg.lengths
    for record in state.store:
        series_length = len(record.values)
        upper = lengths.hi if lengths.hi < series_length else series_length
        if upper < lengths.lo:
            continue
        for length in range(lengths.lo, upper + 1):
            count = series_length - length + 1
            filled = 0
            for start in range(count):
                state.coords[filled, 0] = start
                state.coords[filled, 1] = length
                filled += 1
                if filled == state.capacity:
                    _flush_tile(state, record, state.coords[:filled])
                    filled = 0
            if filled:
                _flush_tile(state, record, state.coords[:filled])


def _search_pair_bounded(state: SearchState) -> None:
    """Score or prune each window from one shared canonical ``z``.

    This is the correctness path. It is not the optimized tile kernel.
    """
    config = state.index.cfg
    segments = config.m
    query = state.query
    if query is None:
        raise RuntimeError("pair pruning requires a prepared query cache")
    member_lower = np.empty(segments, dtype=np.float64)
    member_upper = np.empty(segments, dtype=np.float64)
    for record in state.store:
        values = record.values
        series_length = len(values)
        upper = config.lengths.hi if config.lengths.hi < series_length else series_length
        if upper < config.lengths.lo:
            continue
        for length in range(config.lengths.lo, upper + 1):
            qz = state.vectors[length - config.lengths.lo]
            row_lower = query.lower_by_length[length - config.lengths.lo]
            row_upper = query.upper_by_length[length - config.lengths.lo]
            window_z = np.empty(length, dtype=np.float64)
            for start in range(series_length - length + 1):
                status = _normalize_into(values[start : start + length], window_z)
                if status != _NORM_OK:
                    raise NumericalError("candidate normalization was not finite")
                if state.pruning and float(np.max(np.abs(window_z))) > _DOMAIN_LIMIT:
                    _revoke_pruning(state)
                if _threshold_can_prune(state) and _pair_prunes(
                    state,
                    window_z,
                    row_lower,
                    row_upper,
                    member_lower,
                    member_upper,
                    length,
                    segments,
                ):
                    state.pruned_pair += 1
                    _remember_terminal("pair", record.id, start, length)
                    continue
                _emit_exact(state, record, qz, window_z, start, length)


def _pair_prunes(
    state: SearchState,
    window_z: np.ndarray,
    row_lower: np.ndarray,
    row_upper: np.ndarray,
    member_lower: np.ndarray,
    member_upper: np.ndarray,
    length: int,
    segments: int,
) -> bool:
    status = _upaa_interval_into(window_z, np.int64(segments), member_lower, member_upper)
    # A failed interval is one bound attempt. Its output buffers stay unread.
    if status != _NORM_OK:
        state.bound_calls += 1
        _revoke_pruning(state)
        return False
    gap = float(_down_sum_gap_squares(row_lower, row_upper, member_lower, member_upper))
    state.bound_calls += 1
    if not math.isfinite(gap):
        _revoke_pruning(state)
        return False
    bound = float(_down_ratio_product(length // segments, length, gap))
    return can_prune(bound, state.topk)


def _block_prunes(state: SearchState, row: int) -> bool:
    table = state.index.blocks
    query = state.query
    if table is None or query is None:
        raise RuntimeError("block pruning requires a prepared query and block table")
    length0 = int(table.refs[row, 2])
    segments = state.index.cfg.m
    gap = float(
        _down_sum_gap_squares(
            query.box.lower,
            query.box.upper,
            table.lower[row],
            table.upper[row],
        )
    )
    state.bound_calls += 1
    if not math.isfinite(gap):
        _revoke_pruning(state)
        return False
    coefficient = length0 // segments
    bound = float(_down_ratio_product(coefficient, segments * (coefficient + 1), gap))
    if not can_prune(bound, state.topk):
        return False
    state.pruned_block += int(table.counts[row])
    _remember_block_terminals(state, table.refs, row, "block")
    return True


def _envelope_prunes(state: SearchState, envelope_id: int) -> bool:
    table = state.index.envelopes
    query = state.query
    if table is None or query is None:
        raise RuntimeError("envelope pruning requires a prepared query and envelope table")
    segments = state.index.cfg.m
    lower = np.empty(segments, dtype=np.float64)
    upper = np.empty(segments, dtype=np.float64)
    breaks = table.breakpoints
    for segment in range(segments):
        lower[segment] = float(breaks[int(table.lower_codes[envelope_id, segment])])
        upper[segment] = float(breaks[int(table.upper_codes[envelope_id, segment]) + 1])
    gap = float(_down_sum_gap_squares(query.box.lower, query.box.upper, lower, upper))
    state.bound_calls += 1
    if not math.isfinite(gap):
        _revoke_pruning(state)
        return False
    minimum = int(table.min_lengths[envelope_id])
    coefficient = minimum // segments
    bound = float(_down_ratio_product(coefficient, segments * (coefficient + 1), gap))
    if not can_prune(bound, state.topk):
        return False
    state.pruned_env += int(table.env_counts[envelope_id])
    begin = int(table.env_offsets[envelope_id])
    end = int(table.env_offsets[envelope_id + 1])
    for row in range(begin, end):
        _remember_block_terminals(state, table.refs, row, "env")
    return True


def _score_indexed_block(state: SearchState, refs: np.ndarray, row: int) -> None:
    series_id = int(refs[row, 0])
    record = state.records[series_id]
    _score_rectangle(state, record, int(refs[row, 1]), int(refs[row, 2]))


def _score_rectangle(state: SearchState, record: SeriesRecord, start0: int, length0: int) -> None:
    config = state.index.cfg
    filled = 0
    for start, length in _iter_members(
        len(record.values),
        start0,
        length0,
        config.lengths.lo,
        config.lengths.hi,
        config.W,
        config.H,
    ):
        state.coords[filled, 0] = start
        state.coords[filled, 1] = length
        filled += 1
        if filled == state.capacity:
            _flush_tile(state, record, state.coords[:filled])
            filled = 0
    if filled:
        _flush_tile(state, record, state.coords[:filled])


def _flush_tile(state: SearchState, record: SeriesRecord, coords: np.ndarray) -> None:
    batch = int(coords.shape[0])
    if RECORD_TERMINALS:
        for index in range(batch):
            _remember_terminal("exact", record.id, int(coords[index, 0]), int(coords[index, 1]))
    rows, evaluated, updates = baseline_module._scan_trusted(
        record.values,
        state.qmatrix,
        state.q_lo,
        coords,
        state.search_cfg.k,
        state.scratch,
        state.heap_d,
        state.heap_s,
        state.heap_l,
    )
    if evaluated != batch:
        raise RuntimeError("tile kernel did not score every coordinate")
    _account_exact(state, evaluated)
    state.heap_updates += updates
    _merge_rows(state, record, rows)


def _merge_rows(state: SearchState, record: SeriesRecord, rows: tuple[tuple[float, int, int], ...]) -> None:
    values = record.values
    lo = state.index.cfg.lengths.lo
    for distance, start, length in rows:
        if not state.topk.would_accept(distance, record.id, start, length):
            continue
        window_z = np.empty(length, dtype=np.float64)
        status = _normalize_into(values[start : start + length], window_z)
        if status != _NORM_OK:
            raise NumericalError("candidate normalization was not finite")
        qz = state.vectors[length - lo]
        upper = float(distance_module._upper_d2_kernel(qz, window_z))
        state.upper_evaluations += 1
        if math.isnan(upper) or upper < 0.0:
            raise NumericalError("upper bound was not a nonnegative float")
        if state.topk.offer(Match(distance, record.id, start, length), upper):
            state.heap_updates += 1


def _emit_exact(
    state: SearchState,
    record: SeriesRecord,
    qz: np.ndarray,
    window_z: np.ndarray,
    start: int,
    length: int,
) -> None:
    total = float(_sum_of_squares(qz, window_z))
    distance = float(_finalize_distance(total, length))
    if not math.isfinite(distance):
        raise NumericalError("canonical distance was not finite")
    _account_exact(state, 1)
    _remember_terminal("exact", record.id, start, length)
    if not state.topk.would_accept(distance, record.id, start, length):
        return
    upper = float(distance_module._upper_d2_kernel(qz, window_z))
    state.upper_evaluations += 1
    if math.isnan(upper) or upper < 0.0:
        raise NumericalError("upper bound was not a nonnegative float")
    if state.topk.offer(Match(distance, record.id, start, length), upper):
        state.heap_updates += 1


def _remember_block_terminals(state: SearchState, refs: np.ndarray, row: int, kind: str) -> None:
    if not RECORD_TERMINALS:
        return
    record = state.records[int(refs[row, 0])]
    config = state.index.cfg
    for start, length in _iter_members(
        len(record.values),
        int(refs[row, 1]),
        int(refs[row, 2]),
        config.lengths.lo,
        config.lengths.hi,
        config.W,
        config.H,
    ):
        _remember_terminal(kind, record.id, start, length)


def _remember_terminal(kind: str, series_id: int, start: int, length: int) -> None:
    if RECORD_TERMINALS:
        TERMINALS.append((kind, series_id, start, length))


def _pruned_total(state: SearchState) -> int:
    return state.pruned_pair + state.pruned_block + state.pruned_env + state.pruned_node


def _require_live_certification(state: SearchState) -> None:
    """Refuse an exact result when a prune outlived its certification.

    A check only at the end cannot see a deletion that happened after the
    environment changed. Prune decisions call this first. Finishing calls it
    again so a change after the last deletion is still visible.
    """
    if not state.pruning and _pruned_total(state) == 0:
        return
    if bounds_module.environment_certified() is True:
        return
    if _pruned_total(state):
        raise RuntimeError("runtime certification expired after a prune")
    _revoke_pruning(state)


def _threshold_can_prune(state: SearchState) -> bool:
    """A non-full heap, a dead certificate, or a non-finite threshold cannot prune."""
    if not state.pruning:
        return False
    _require_live_certification(state)
    if not state.pruning:
        return False
    return math.isfinite(state.topk.threshold2())


def _revoke_pruning(state: SearchState) -> None:
    """Stop later pruning after an uncertified numeric event."""
    state.pruning = False
    state.topk.certified = False
    state.uncertified_fallbacks += 1


def _vectors_in_domain(vectors: tuple[np.ndarray, ...]) -> bool:
    for vector in vectors:
        if float(np.max(np.abs(vector))) > _DOMAIN_LIMIT:
            return False
    return True


def _require_scaled(vectors: tuple[np.ndarray, ...], lengths: LengthRange) -> None:
    if type(vectors) is not tuple or len(vectors) != lengths.r:
        raise ValueError("scaled query cache must contain one vector per length")
    for offset, vector in enumerate(vectors):
        _require_vector(f"z[{offset}]", vector, lo=lengths.lo + offset, hi=lengths.lo + offset)


def _require_k(k: object) -> int:
    if isinstance(k, bool) or not isinstance(k, (int, np.integer)):
        raise ValueError("k must be an integer")
    number = int(k)
    if number < 1 or number > INT64_MAX:
        raise ValueError("k must be a positive integer")
    return number


def _require_upper(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, np.floating)):
        raise ValueError("upper_d2 must be a nonnegative float")
    number = float(value)
    if math.isnan(number) or number < 0.0:
        raise ValueError("upper_d2 must be a nonnegative float")
    return number


def _negated_key(distance: float, series_id: int, start: int, length: int) -> tuple[float, int, int, int]:
    return (-float(distance), -int(series_id), -int(start), -int(length))


__all__ = [
    "TopK",
    "exact_search",
    "prepare_flat_search",
    "finish_flat_search",
    "check_env_once",
]
