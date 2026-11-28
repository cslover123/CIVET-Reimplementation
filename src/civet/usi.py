"""Static in-memory iSAX prefix tree.

Leaves store envelope ids. Nodes store a lower-SAX routing prefix and a
conservative prefix of the descendant upper SAX symbols. The tree does not
copy raw series, block references, or the envelope table. ``node_lb2``
evaluates Equation 22 and does not prune. Best-first search lives in
:mod:`civet.search` and does not treat this object as a trusted index.

The split rule is a deterministic engineering choice: the largest number of
distinct lower symbols, then the more balanced next bit, then the smallest
dimension. It is not claimed to be the authors' only heuristic.
"""

from __future__ import annotations

import hashlib
import math
import sys
from collections.abc import Iterator

import numpy as np

from civet import envelopes as envelopes_module
from civet.bounds import DecodedBox, decoded_box_lb2
from civet.envelopes import EnvelopeTable
from civet.index import _absorb
from civet.sax import decode_prefix
from civet.types import IndexConfig, MemoryBudgetExceeded, QueryCache

_MAX_CANDIDATES = 2_000_000
_SOFT_BUDGET_BYTES = 4 * 1024**3
_BUILD_TOKEN = object()


class USI:
    """Readonly static prefix tree over one envelope table.

    ``root_id`` is 0. An empty table is one sentinel root and no envelopes.
    ``certified`` stays false: a well-formed tree is not permission to prune.
    """

    __slots__ = (
        "envs",
        "cfg",
        "lower_prefix",
        "upper_prefix",
        "depths",
        "child_offsets",
        "child_ids",
        "env_begin",
        "env_end",
        "candidate_counts",
        "overflow",
        "leaf_env_ids",
        "integrity",
        "numeric_nbytes",
        "workspace_estimate",
        "certified",
        "_sound",
    )

    def __init__(
        self,
        envs: EnvelopeTable,
        cfg: IndexConfig,
        lower_prefix: np.ndarray,
        upper_prefix: np.ndarray,
        depths: np.ndarray,
        child_offsets: np.ndarray,
        child_ids: np.ndarray,
        env_begin: np.ndarray,
        env_end: np.ndarray,
        candidate_counts: np.ndarray,
        overflow: np.ndarray,
        leaf_env_ids: np.ndarray,
        integrity: str,
        numeric_nbytes: int,
        workspace_estimate: int,
        token: object,
    ) -> None:
        if token is not _BUILD_TOKEN:
            raise ValueError("USI must be created by build_usi")
        self.envs = envs
        self.cfg = cfg
        self.lower_prefix = lower_prefix
        self.upper_prefix = upper_prefix
        self.depths = depths
        self.child_offsets = child_offsets
        self.child_ids = child_ids
        self.env_begin = env_begin
        self.env_end = env_end
        self.candidate_counts = candidate_counts
        self.overflow = overflow
        self.leaf_env_ids = leaf_env_ids
        self.integrity = integrity
        self.numeric_nbytes = numeric_nbytes
        self.workspace_estimate = workspace_estimate
        self.certified = False
        self._sound = ""

    @property
    def n_nodes(self) -> int:
        return int(self.depths.shape[0])

    @property
    def n_envelopes(self) -> int:
        return int(self.leaf_env_ids.shape[0])

    @property
    def root_id(self) -> int:
        return 0


class _Draft:
    __slots__ = ("lower", "depth", "begin", "end", "children", "overflow", "path", "upper_full", "count")

    def __init__(self, lower: list[int], depth: list[int], begin: int, end: int, path: int) -> None:
        self.lower = lower
        self.depth = depth
        self.begin = begin
        self.end = end
        self.children: list[int] = []
        self.overflow = False
        self.path = path
        self.upper_full: list[int] = []
        self.count = 0


def build_usi(envs: EnvelopeTable, cfg: IndexConfig) -> USI:
    """Bulk-build a sparse lower-SAX prefix tree.

    Preconditions: ``envs`` is an ``EnvelopeTable`` and ``cfg`` equals
    ``envs.cfg``. The table is audited. A table that did not come from a
    store can still build a structural tree, and that tree stays uncertified.
    The soft 4 GiB estimate is rejected before the persistent arrays are
    allocated. It is not an RSS measurement.

    Root children are the occupied first-bit keys only. Later splits use an
    explicit stack. Identical full lower codes become one overflow leaf.
    """
    table = _require_table(envs)
    config = _require_cfg(cfg)
    if table.cfg != config:
        raise ValueError("cfg does not match the EnvelopeTable")
    envelopes_module._audit_table(table)
    if table.total_candidates > _MAX_CANDIDATES:
        raise MemoryBudgetExceeded("envelope candidate count exceeds the index cap")
    estimate = _workspace_estimate(table)
    if estimate >= _SOFT_BUDGET_BYTES:
        raise MemoryBudgetExceeded(f"projected {estimate} bytes exceeds soft budget {_SOFT_BUDGET_BYTES}")
    drafts, order = _construct(table, config)
    packed = _pack(table, drafts, order)
    integrity = _integrity(table, config, packed, estimate)
    usi = USI(
        table,
        config,
        packed["lower_prefix"],
        packed["upper_prefix"],
        packed["depths"],
        packed["child_offsets"],
        packed["child_ids"],
        packed["env_begin"],
        packed["env_end"],
        packed["candidate_counts"],
        packed["overflow"],
        packed["leaf_env_ids"],
        integrity,
        _tree_nbytes(packed),
        estimate,
        _BUILD_TOKEN,
    )
    _verify_structure(usi)
    usi._sound = integrity
    return usi


def node_box(usi: USI, node_id: int) -> DecodedBox:
    """Decode one node with the breakpoint table stored on its envelopes."""
    tree = _require_usi(usi)
    _ensure_sound(tree)
    number = _require_node(tree, node_id)
    return _decode_node(tree, number)


def iter_descendant_envs(usi: USI, node_id: int) -> Iterator[int]:
    """Yield envelope ids in the node's half-open permutation range."""
    tree = _require_usi(usi)
    _ensure_sound(tree)
    number = _require_node(tree, node_id)
    begin = int(tree.env_begin[number])
    end = int(tree.env_end[number])
    ids = tree.leaf_env_ids
    return (int(ids[index]) for index in range(begin, end))


def node_lb2(usi: USI, node_id: int, query: QueryCache) -> float:
    """Return Equation 22 for one node. This does not prune or search.

    ``t = floor(cfg.lengths.lo / m)`` is the global shortest length, not a
    descendant ``min_length``. The root box is unbounded and the value is 0.
    """
    tree = _require_usi(usi)
    _ensure_sound(tree)
    number = _require_node(tree, node_id)
    if type(query) is not QueryCache:
        raise ValueError("query must be a QueryCache")
    if query.lengths != tree.cfg.lengths:
        raise ValueError("query cache does not match the USI configuration")
    box = _decode_node(tree, number)
    return float(decoded_box_lb2(query, box, tree.cfg.lengths.lo, tree.cfg.m))


def _node_lb2_trusted(
    usi: USI,
    node_id: int,
    query_lower: np.ndarray,
    query_upper: np.ndarray,
) -> tuple[float, bool]:
    """Equation 22 on an already audited tree. No hash and no structure walk.

    The root's known constant ``0`` does not run the gap kernel. The returned
    flag is true when that kernel ran. A non-finite gap becomes ``0.0`` and
    the second flag is false, so the caller can refuse to prune. The numeric
    value matches ``node_lb2`` on the same audited input.
    """
    segments = usi.cfg.m
    bits = usi.cfg.sax_bits
    breaks = usi.envs.breakpoints
    lower = np.empty(segments, dtype=np.float64)
    upper = np.empty(segments, dtype=np.float64)
    ran = False
    for dim in range(segments):
        depth = int(usi.depths[node_id, dim])
        if depth != 0:
            ran = True
        left, _ = _prefix_bounds(int(usi.lower_prefix[node_id, dim]), depth, bits, breaks)
        _, right = _prefix_bounds(int(usi.upper_prefix[node_id, dim]), depth, bits, breaks)
        lower[dim] = left
        upper[dim] = right
    if not ran:
        return 0.0, False
    from civet.bounds import _down_ratio_product, _down_sum_gap_squares

    gap = float(_down_sum_gap_squares(query_lower, query_upper, lower, upper))
    if not math.isfinite(gap):
        return 0.0, False
    coefficient = usi.cfg.lengths.lo // segments
    value = float(_down_ratio_product(coefficient, segments * (coefficient + 1), gap))
    if not math.isfinite(value) or value < 0.0:
        return 0.0, False
    return value, True


def verify_usi(usi: USI) -> None:
    """Check metadata, identity, and tree invariants. A failure is ``ValueError``."""
    tree = _require_usi(usi)
    fresh = _integrity_of(tree)
    if fresh != tree.integrity:
        raise ValueError("usi integrity does not match the stored arrays")
    _verify_structure(tree)
    tree._sound = fresh


def describe_usi(usi: USI) -> dict[str, int | bool]:
    """Summarize node counts. The empty root is neither a leaf nor an internal node."""
    tree = _require_usi(usi)
    nodes = tree.n_nodes
    envelopes = tree.n_envelopes
    leaves = 0
    internal = 0
    overflow = 0
    max_occupancy = 0
    max_prefix = 0
    for node in range(nodes):
        width = int(tree.env_end[node]) - int(tree.env_begin[node])
        child_count = int(tree.child_offsets[node + 1]) - int(tree.child_offsets[node])
        prefix = int(np.max(tree.depths[node])) if tree.cfg.m else 0
        if prefix > max_prefix:
            max_prefix = prefix
        if child_count == 0 and width > 0:
            leaves += 1
            if width > max_occupancy:
                max_occupancy = width
            if bool(tree.overflow[node]):
                overflow += 1
        elif child_count > 0:
            internal += 1
    return {
        "nodes": nodes,
        "envelopes": envelopes,
        "leaves": leaves,
        "internal": internal,
        "overflow_leaves": overflow,
        "max_occupancy": max_occupancy,
        "max_prefix_depth": max_prefix,
        "max_path_depth": _path_depth(tree),
        "root_children": int(tree.child_offsets[1]) - int(tree.child_offsets[0]),
        "empty_sentinel": envelopes == 0 and nodes == 1,
        "tree_bytes": tree.numeric_nbytes,
        "envelope_bytes": tree.envs.numeric_nbytes(),
        "combined_bytes": tree.numeric_nbytes + tree.envs.numeric_nbytes(),
        "workspace_estimate": tree.workspace_estimate,
    }


def _construct(table: EnvelopeTable, cfg: IndexConfig) -> tuple[list[_Draft], list[int]]:
    segments = cfg.m
    bits = cfg.sax_bits
    capacity = cfg.leaf_capacity
    count = table.n_envelopes
    lower = table.lower_codes
    if count == 0:
        return [_Draft([0] * segments, [0] * segments, 0, 0, 0)], []
    groups: dict[tuple[int, ...], list[int]] = {}
    for envelope_id in range(count):
        key = tuple((int(lower[envelope_id, dim]) >> (bits - 1)) for dim in range(segments))
        groups.setdefault(key, []).append(envelope_id)
    order: list[int] = []
    root = _Draft([0] * segments, [0] * segments, 0, count, 0)
    drafts = [root]
    for key in sorted(groups):
        begin = len(order)
        order.extend(groups[key])
        child = _Draft(list(key), [1] * segments, begin, len(order), 1)
        drafts.append(child)
        root.children.append(len(drafts) - 1)
    stack = list(reversed(root.children))
    steps = 0
    limit = count * segments * bits + count + 2
    while stack:
        steps += 1
        if steps > limit:
            raise RuntimeError("prefix split did not terminate")
        _resolve(drafts, stack, order, lower, bits, capacity, segments)
    _reduce(drafts, order, table)
    return drafts, order


def _resolve(
    drafts: list[_Draft],
    stack: list[int],
    order: list[int],
    lower: np.ndarray,
    bits: int,
    capacity: int,
    segments: int,
) -> None:
    node = drafts[stack.pop()]
    guard = 0
    while True:
        guard += 1
        if guard > segments * bits + 2:
            raise RuntimeError("common-bit compression did not terminate")
        if node.end - node.begin <= capacity or _identical(order, node.begin, node.end, lower):
            node.overflow = node.end - node.begin > capacity
            return
        dimension = _choose_split(order, node, lower, bits, segments)
        if dimension is not None:
            _split(drafts, stack, order, node, lower, bits, dimension)
            return
        if not _compress(order, node, lower, bits, segments):
            node.overflow = True
            return


def _choose_split(
    order: list[int],
    node: _Draft,
    lower: np.ndarray,
    bits: int,
    segments: int,
) -> int | None:
    best_rank: tuple[int, int, int] | None = None
    best_dim = -1
    for dim in range(segments):
        depth = node.depth[dim]
        if depth >= bits:
            continue
        shift = bits - depth - 1
        symbols: set[int] = set()
        zeros = 0
        ones = 0
        for index in range(node.begin, node.end):
            code = int(lower[order[index], dim])
            symbols.add(code)
            if (code >> shift) & 1:
                ones += 1
            else:
                zeros += 1
        if zeros == 0 or ones == 0:
            continue
        rank = (len(symbols), min(zeros, ones), -dim)
        if best_rank is None or rank > best_rank:
            best_rank = rank
            best_dim = dim
    if best_dim < 0:
        return None
    return best_dim


def _split(
    drafts: list[_Draft],
    stack: list[int],
    order: list[int],
    node: _Draft,
    lower: np.ndarray,
    bits: int,
    dimension: int,
) -> None:
    shift = bits - node.depth[dimension] - 1
    left: list[int] = []
    right: list[int] = []
    for index in range(node.begin, node.end):
        envelope_id = order[index]
        if (int(lower[envelope_id, dimension]) >> shift) & 1:
            right.append(envelope_id)
        else:
            left.append(envelope_id)
    if not left or not right:
        raise RuntimeError("binary split produced an empty child")
    order[node.begin : node.end] = left + right
    midpoint = node.begin + len(left)
    left_id = _spawn(drafts, node, dimension, 0, node.begin, midpoint)
    right_id = _spawn(drafts, node, dimension, 1, midpoint, node.end)
    node.children = [left_id, right_id]
    stack.append(right_id)
    stack.append(left_id)


def _spawn(drafts: list[_Draft], parent: _Draft, dimension: int, bit: int, begin: int, end: int) -> int:
    prefix = list(parent.lower)
    depth = list(parent.depth)
    prefix[dimension] = prefix[dimension] * 2 + bit
    depth[dimension] = depth[dimension] + 1
    if prefix[dimension] > 255 or depth[dimension] > 255:
        raise RuntimeError("iSAX prefix does not fit in uint8")
    drafts.append(_Draft(prefix, depth, begin, end, parent.path + 1))
    return len(drafts) - 1


def _compress(order: list[int], node: _Draft, lower: np.ndarray, bits: int, segments: int) -> bool:
    progressed = False
    for dim in range(segments):
        depth = node.depth[dim]
        if depth >= bits:
            continue
        shift = bits - depth - 1
        bit = (int(lower[order[node.begin], dim]) >> shift) & 1
        shared = True
        for index in range(node.begin + 1, node.end):
            if ((int(lower[order[index], dim]) >> shift) & 1) != bit:
                shared = False
                break
        if not shared:
            continue
        node.lower[dim] = node.lower[dim] * 2 + bit
        node.depth[dim] = depth + 1
        if node.lower[dim] > 255:
            raise RuntimeError("compressed prefix does not fit in uint8")
        progressed = True
    return progressed


def _identical(order: list[int], begin: int, end: int, lower: np.ndarray) -> bool:
    if end - begin <= 1:
        return True
    first = order[begin]
    for index in range(begin + 1, end):
        if not np.array_equal(lower[order[index]], lower[first]):
            return False
    return True


def _reduce(drafts: list[_Draft], order: list[int], table: EnvelopeTable) -> None:
    upper = table.upper_codes
    counts = table.env_counts
    segments = table.cfg.m
    pending = [(0, False)]
    while pending:
        node_id, done = pending.pop()
        node = drafts[node_id]
        if not done:
            pending.append((node_id, True))
            for child in reversed(node.children):
                pending.append((child, False))
            continue
        if node.children:
            full = [0] * segments
            total = 0
            for child in node.children:
                other = drafts[child]
                total += other.count
                for dim in range(segments):
                    if other.upper_full[dim] > full[dim]:
                        full[dim] = other.upper_full[dim]
            node.upper_full = full
            node.count = total
            continue
        full = [0] * segments
        total = 0
        for index in range(node.begin, node.end):
            envelope_id = order[index]
            total += int(counts[envelope_id])
            for dim in range(segments):
                code = int(upper[envelope_id, dim])
                if code > full[dim]:
                    full[dim] = code
        node.upper_full = full
        node.count = total


def _pack(table: EnvelopeTable, drafts: list[_Draft], order: list[int]) -> dict[str, np.ndarray]:
    nodes = len(drafts)
    segments = table.cfg.m
    bits = table.cfg.sax_bits
    lower_prefix = np.zeros((nodes, segments), dtype=np.uint8)
    upper_prefix = np.zeros((nodes, segments), dtype=np.uint8)
    depths = np.zeros((nodes, segments), dtype=np.uint8)
    env_begin = np.zeros(nodes, dtype=np.int64)
    env_end = np.zeros(nodes, dtype=np.int64)
    candidate_counts = np.zeros(nodes, dtype=np.int64)
    overflow = np.zeros(nodes, dtype=np.bool_)
    child_offsets = np.zeros(nodes + 1, dtype=np.int64)
    child_ids = np.zeros(nodes - 1, dtype=np.int64)
    cursor = 0
    for node_id, node in enumerate(drafts):
        for dim in range(segments):
            lower_prefix[node_id, dim] = node.lower[dim]
            depths[node_id, dim] = node.depth[dim]
            depth = node.depth[dim]
            if depth == 0:
                upper_prefix[node_id, dim] = 0
            else:
                upper_prefix[node_id, dim] = node.upper_full[dim] >> (bits - depth)
        env_begin[node_id] = node.begin
        env_end[node_id] = node.end
        if node.count > np.iinfo(np.int64).max:
            raise OverflowError("candidate count does not fit in int64")
        candidate_counts[node_id] = node.count
        overflow[node_id] = node.overflow
        child_offsets[node_id] = cursor
        for child in node.children:
            child_ids[cursor] = child
            cursor += 1
    child_offsets[nodes] = cursor
    if cursor != nodes - 1:
        raise RuntimeError("tree edge count is not V-1")
    leaf_env_ids = np.asarray(order, dtype=np.int64)
    arrays = {
        "lower_prefix": lower_prefix,
        "upper_prefix": upper_prefix,
        "depths": depths,
        "child_offsets": child_offsets,
        "child_ids": child_ids,
        "env_begin": env_begin,
        "env_end": env_end,
        "candidate_counts": candidate_counts,
        "overflow": overflow,
        "leaf_env_ids": leaf_env_ids,
    }
    return {name: _lock(values) for name, values in arrays.items()}


def _decode_node(usi: USI, node_id: int) -> DecodedBox:
    segments = usi.cfg.m
    breaks = usi.envs.breakpoints
    lower = np.empty(segments, dtype=np.float64)
    upper = np.empty(segments, dtype=np.float64)
    for dim in range(segments):
        depth = int(usi.depths[node_id, dim])
        lower[dim] = decode_prefix(int(usi.lower_prefix[node_id, dim]), depth, breaks)[0]
        upper[dim] = decode_prefix(int(usi.upper_prefix[node_id, dim]), depth, breaks)[1]
    return DecodedBox(lower, upper)


def _ensure_sound(usi: USI) -> None:
    fresh = _integrity_of(usi)
    if fresh != usi.integrity:
        raise ValueError("usi integrity does not match the stored arrays")
    if usi.certified is not False:
        raise ValueError("USI cannot certify pruning")
    if usi._sound == fresh:
        return
    _verify_structure(usi)
    usi._sound = fresh


def _verify_structure(usi: USI, *, audit_envelopes: bool = True) -> None:
    if usi.cfg != usi.envs.cfg:
        raise ValueError("cfg does not match the EnvelopeTable")
    if usi.certified is not False or usi.envs.certified is not False:
        raise ValueError("USI cannot certify pruning")
    if audit_envelopes:
        envelopes_module._audit_table(usi.envs)
    nodes = usi.n_nodes
    if nodes < 1:
        raise ValueError("a USI tree must contain the root")
    segments = usi.cfg.m
    bits = usi.cfg.sax_bits
    envelopes = usi.envs.n_envelopes
    _require_view("lower_prefix", usi.lower_prefix, np.uint8, (nodes, segments))
    _require_view("upper_prefix", usi.upper_prefix, np.uint8, (nodes, segments))
    _require_view("depths", usi.depths, np.uint8, (nodes, segments))
    _require_view("child_offsets", usi.child_offsets, np.int64, (nodes + 1,))
    _require_view("child_ids", usi.child_ids, np.int64, (nodes - 1,))
    _require_view("env_begin", usi.env_begin, np.int64, (nodes,))
    _require_view("env_end", usi.env_end, np.int64, (nodes,))
    _require_view("candidate_counts", usi.candidate_counts, np.int64, (nodes,))
    _require_view("overflow", usi.overflow, np.bool_, (nodes,))
    _require_view("leaf_env_ids", usi.leaf_env_ids, np.int64, (envelopes,))
    if int(usi.child_offsets[0]) != 0 or int(usi.child_offsets[nodes]) != nodes - 1:
        raise ValueError("child offsets do not span V-1 edges")
    parents = [-1] * nodes
    seen_children: set[int] = set()
    for node in range(nodes):
        begin_edge = int(usi.child_offsets[node])
        end_edge = int(usi.child_offsets[node + 1])
        if begin_edge > end_edge or begin_edge < 0 or end_edge > nodes - 1:
            raise ValueError("child offset range is illegal")
        span = end_edge - begin_edge
        if node != 0 and span not in (0, 2):
            raise ValueError("a non-root internal node must have two children")
        for edge in range(begin_edge, end_edge):
            child = int(usi.child_ids[edge])
            if child <= 0 or child >= nodes or child in seen_children:
                raise ValueError("child id is duplicated, cyclic, or outside the tree")
            seen_children.add(child)
            parents[child] = node
        if int(usi.env_begin[node]) < 0 or int(usi.env_end[node]) > envelopes:
            raise ValueError("descendant range is outside the envelope permutation")
        if int(usi.env_begin[node]) > int(usi.env_end[node]):
            raise ValueError("descendant range is inverted")
    if any(parents[node] < 0 for node in range(1, nodes)):
        raise ValueError("a non-root node has no parent")
    reached = _reachable(usi)
    if reached != nodes:
        raise ValueError("not every node is reachable from the root")
    found = [int(value) for value in usi.leaf_env_ids]
    if sorted(found) != list(range(envelopes)) or len(found) != len(set(found)):
        raise ValueError("leaf_env_ids is not a permutation of the envelopes")
    if int(usi.env_begin[0]) != 0 or int(usi.env_end[0]) != envelopes:
        raise ValueError("the root does not cover every envelope")
    if int(usi.candidate_counts[0]) != usi.envs.total_candidates:
        raise ValueError("root candidate count does not match the envelope table")
    if np.any(usi.depths[0] != 0) or np.any(usi.lower_prefix[0] != 0) or np.any(usi.upper_prefix[0] != 0):
        raise ValueError("the root prefix must be the unbounded zero-depth cell")
    if envelopes == 0 and (nodes != 1 or int(usi.child_offsets[1]) != 0 or int(usi.env_end[0]) != 0):
        raise ValueError("an empty tree must be a single sentinel root")
    lower_codes = usi.envs.lower_codes
    upper_codes = usi.envs.upper_codes
    env_counts = usi.envs.env_counts
    for node in range(nodes):
        begin = int(usi.env_begin[node])
        end = int(usi.env_end[node])
        child_begin = int(usi.child_offsets[node])
        child_end = int(usi.child_offsets[node + 1])
        children = [int(usi.child_ids[edge]) for edge in range(child_begin, child_end)]
        if children and bool(usi.overflow[node]):
            raise ValueError("an internal node cannot be an overflow leaf")
        if not children and envelopes > 0 and begin == end:
            raise ValueError("a nonempty tree contains an empty leaf")
        if node != 0:
            _require_extension(usi, parents[node], node, bits)
        if children:
            cursor = begin
            spans = sorted((int(usi.env_begin[child]), int(usi.env_end[child])) for child in children)
            for left, right in spans:
                if left != cursor or right <= left:
                    raise ValueError("child descendant ranges are not a partition")
                cursor = right
            if cursor != end:
                raise ValueError("child ranges do not cover the parent range")
            total = 0
            for child in children:
                total += int(usi.candidate_counts[child])
            if total != int(usi.candidate_counts[node]):
                raise ValueError("parent candidate count is not the sum of its children")
        else:
            total = 0
            for index in range(begin, end):
                total += int(env_counts[int(usi.leaf_env_ids[index])])
            if total != int(usi.candidate_counts[node]):
                raise ValueError("leaf candidate count does not match its envelopes")
            width = end - begin
            if bool(usi.overflow[node]) != (width > usi.cfg.leaf_capacity):
                raise ValueError("overflow flag does not match the leaf occupancy")
            if not bool(usi.overflow[node]) and width > usi.cfg.leaf_capacity:
                raise ValueError("a normal leaf exceeds leaf_capacity")
            if bool(usi.overflow[node]):
                _require_identical_lower(usi, begin, end)
        for dim in range(segments):
            depth = int(usi.depths[node, dim])
            if depth > bits:
                raise ValueError("prefix depth exceeds sax_bits")
            routed = int(usi.lower_prefix[node, dim])
            if depth == 0:
                if routed != 0 or int(usi.upper_prefix[node, dim]) != 0:
                    raise ValueError("a zero-depth prefix must be 0")
            limit = 1 << depth
            if routed >= limit or int(usi.upper_prefix[node, dim]) >= limit:
                raise ValueError("prefix does not fit in its depth")
            maximum = 0
            for index in range(begin, end):
                envelope_id = int(usi.leaf_env_ids[index])
                code = int(lower_codes[envelope_id, dim])
                if (code >> (bits - depth)) != routed:
                    raise ValueError("lower code is outside the routing prefix")
                other = int(upper_codes[envelope_id, dim])
                if other > maximum:
                    maximum = other
            expected = 0 if depth == 0 else maximum >> (bits - depth)
            if int(usi.upper_prefix[node, dim]) != expected:
                raise ValueError("upper prefix is not the descendant maximum")
    if envelopes == 0 and bool(usi.overflow[0]):
        raise ValueError("the empty root is not an overflow leaf")
    _require_distinct_root_keys(usi)


def _prefix_bounds(symbol: int, depth: int, bits: int, breaks: np.ndarray) -> tuple[float, float]:
    """Decode one stored prefix from an already audited breakpoint table."""
    if depth == 0:
        return float("-inf"), float("inf")
    shift = bits - depth
    left = symbol << shift
    right = (symbol + 1) << shift
    return float(breaks[left]), float(breaks[right])


def _require_extension(usi: USI, parent: int, child: int, bits: int) -> None:
    breaks = usi.envs.breakpoints
    for dim in range(usi.cfg.m):
        parent_depth = int(usi.depths[parent, dim])
        child_depth = int(usi.depths[child, dim])
        if child_depth < parent_depth:
            raise ValueError("child prefix is shallower than its parent")
        parent_prefix = int(usi.lower_prefix[parent, dim])
        child_prefix = int(usi.lower_prefix[child, dim])
        if child_depth == parent_depth:
            if child_prefix != parent_prefix:
                raise ValueError("child prefix does not extend its parent")
        elif (child_prefix >> (child_depth - parent_depth)) != parent_prefix:
            raise ValueError("child prefix does not extend its parent")
        parent_lower, _ = _prefix_bounds(parent_prefix, parent_depth, bits, breaks)
        child_lower, _ = _prefix_bounds(child_prefix, child_depth, bits, breaks)
        _, parent_upper = _prefix_bounds(int(usi.upper_prefix[parent, dim]), parent_depth, bits, breaks)
        _, child_upper = _prefix_bounds(int(usi.upper_prefix[child, dim]), child_depth, bits, breaks)
        if not (parent_lower <= child_lower and child_upper <= parent_upper):
            raise ValueError("parent box does not cover the child")


def _require_identical_lower(usi: USI, begin: int, end: int) -> None:
    if end <= begin:
        raise ValueError("an overflow leaf is empty")
    codes = usi.envs.lower_codes
    first = int(usi.leaf_env_ids[begin])
    for index in range(begin + 1, end):
        other = int(usi.leaf_env_ids[index])
        if not np.array_equal(codes[other], codes[first]):
            raise ValueError("overflow leaf lower codes are not identical")


def _require_distinct_root_keys(usi: USI) -> None:
    begin = int(usi.child_offsets[0])
    end = int(usi.child_offsets[1])
    seen: set[tuple[int, ...]] = set()
    for edge in range(begin, end):
        child = int(usi.child_ids[edge])
        key: list[int] = []
        for dim in range(usi.cfg.m):
            depth = int(usi.depths[child, dim])
            if depth < 1:
                raise ValueError("a root child must keep its first routing bit")
            bit = (int(usi.lower_prefix[child, dim]) >> (depth - 1)) & 1
            key.append(bit)
        identity = tuple(key)
        if identity in seen:
            raise ValueError("root children share a first-bit routing key")
        seen.add(identity)


def _reachable(usi: USI) -> int:
    stack = [0]
    seen: set[int] = set()
    while stack:
        node = stack.pop()
        if node in seen:
            raise ValueError("tree walk found a cycle")
        seen.add(node)
        begin = int(usi.child_offsets[node])
        end = int(usi.child_offsets[node + 1])
        for edge in range(begin, end):
            stack.append(int(usi.child_ids[edge]))
    return len(seen)


def _path_depth(usi: USI) -> int:
    best = 0
    stack = [(0, 0)]
    seen: set[int] = set()
    while stack:
        node, depth = stack.pop()
        if node in seen:
            break
        seen.add(node)
        if depth > best:
            best = depth
        begin = int(usi.child_offsets[node])
        end = int(usi.child_offsets[node + 1])
        for edge in range(begin, end):
            stack.append((int(usi.child_ids[edge]), depth + 1))
    return best


def _workspace_estimate(table: EnvelopeTable) -> int:
    """Known live objects during construction. Not RSS and not a hard bound."""
    envelopes = table.n_envelopes
    segments = table.cfg.m
    nodes = 1 if envelopes == 0 else 2 * envelopes + 1
    tree = (
        3 * nodes * segments
        + 8 * (nodes + 1)
        + 8 * max(nodes - 1, 0)
        + 24 * nodes
        + nodes
        + 8 * envelopes
    )
    pointer = 8
    sample_int = sys.getsizeof(0)
    sample_list = sys.getsizeof([])
    sample_tuple = sys.getsizeof((0,))
    draft = sys.getsizeof(_Draft([0], [0], 0, 0, 0))
    # Mutable arrays and their bytes snapshots are alive together.
    snapshot = tree
    draft_lists = nodes * (sample_list + 3 * segments * sample_int + pointer)
    grouping = envelopes * (sample_tuple + segments * sample_int)
    order = envelopes * (sample_int + pointer)
    partitions = envelopes * (sample_int + pointer)
    stack = nodes * (sample_int + pointer)
    audit = nodes * 4 * sample_int + envelopes * sample_int
    temporary = (
        envelopes * (sample_int + pointer)
        + nodes * (draft + 2 * segments * sample_int)
        + snapshot
        + draft_lists
        + grouping
        + order
        + partitions
        + stack
        + audit
    )
    return table.numeric_nbytes() + tree + temporary


def _integrity(
    table: EnvelopeTable,
    cfg: IndexConfig,
    packed: dict[str, np.ndarray],
    estimate: int,
) -> str:
    digest = hashlib.sha256()
    digest.update(b"usi-v2\n")
    digest.update(table.content_fingerprint.encode("ascii"))
    digest.update(b"\n")
    digest.update(table.breakpoint_sha256.encode("ascii"))
    digest.update(b"\ndomain=")
    digest.update(b"1" if table.domain_ok is True else b"0")
    digest.update(b"\nmax_abs_z=")
    digest.update(np.float64(table.max_abs_z).tobytes())
    for name, value in (
        ("lo", cfg.lengths.lo),
        ("hi", cfg.lengths.hi),
        ("m", cfg.m),
        ("W", cfg.W),
        ("H", cfg.H),
        ("ws", cfg.ws),
        ("sax_bits", cfg.sax_bits),
        ("leaf_capacity", cfg.leaf_capacity),
        ("env_lo", table.cfg.lengths.lo),
        ("env_hi", table.cfg.lengths.hi),
        ("env_m", table.cfg.m),
        ("env_W", table.cfg.W),
        ("env_H", table.cfg.H),
        ("env_ws", table.cfg.ws),
        ("env_bits", table.cfg.sax_bits),
        ("env_capacity", table.cfg.leaf_capacity),
        ("estimate", estimate),
    ):
        digest.update(f"\n{name}=".encode("ascii"))
        digest.update(int(value).to_bytes(8, "little", signed=True))
    for name in (
        "lower_prefix",
        "upper_prefix",
        "depths",
        "child_offsets",
        "child_ids",
        "env_begin",
        "env_end",
        "candidate_counts",
        "overflow",
        "leaf_env_ids",
    ):
        _absorb(digest, name, packed[name])
    for name in (
        "refs",
        "block_counts",
        "env_offsets",
        "env_counts",
        "min_lengths",
        "lower_codes",
        "upper_codes",
        "sequential_env_ids",
        "breakpoints",
    ):
        _absorb(digest, "env." + name, getattr(table, name))
    return digest.hexdigest()


def _integrity_of(usi: USI) -> str:
    packed = {
        "lower_prefix": usi.lower_prefix,
        "upper_prefix": usi.upper_prefix,
        "depths": usi.depths,
        "child_offsets": usi.child_offsets,
        "child_ids": usi.child_ids,
        "env_begin": usi.env_begin,
        "env_end": usi.env_end,
        "candidate_counts": usi.candidate_counts,
        "overflow": usi.overflow,
        "leaf_env_ids": usi.leaf_env_ids,
    }
    return _integrity(usi.envs, usi.cfg, packed, usi.workspace_estimate)


def _tree_nbytes(packed: dict[str, np.ndarray]) -> int:
    total = 0
    for values in packed.values():
        total += int(values.nbytes)
    return total


def _lock(values: np.ndarray) -> np.ndarray:
    payload = memoryview(values).cast("B")
    raw = payload.tobytes()
    locked = np.frombuffer(raw, dtype=values.dtype).reshape(values.shape)
    if locked.flags.writeable or not locked.flags.c_contiguous:
        raise ValueError("USI snapshot must be read-only and C-contiguous")
    return locked


def _require_view(name: str, values: object, dtype: np.dtype, shape: tuple[int, ...]) -> None:
    if not isinstance(values, np.ndarray) or values.dtype != dtype or values.shape != shape:
        raise ValueError(f"{name} does not match the USI contract")
    if not values.flags.c_contiguous or values.flags.writeable:
        raise ValueError(f"{name} must be read-only and C-contiguous")


def _require_table(envs: object) -> EnvelopeTable:
    if type(envs) is not EnvelopeTable:
        raise ValueError("envs must be an EnvelopeTable")
    return envs


def _require_cfg(cfg: object) -> IndexConfig:
    if type(cfg) is not IndexConfig:
        raise ValueError("cfg must be an IndexConfig")
    return cfg


def _require_usi(usi: object) -> USI:
    if type(usi) is not USI:
        raise ValueError("usi must be a USI created by build_usi")
    return usi


def _require_node(usi: USI, node_id: object) -> int:
    if isinstance(node_id, (bool, np.bool_)) or not isinstance(node_id, (int, np.integer)):
        raise ValueError("node_id must be an integer")
    number = int(node_id)
    if number < 0 or number >= usi.n_nodes:
        raise ValueError("node_id is outside the tree")
    return number


__all__ = [
    "USI",
    "build_usi",
    "describe_usi",
    "iter_descendant_envs",
    "node_box",
    "node_lb2",
    "verify_usi",
]
