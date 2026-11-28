"""Trusted flat-index construction. This module is not a USI tree.

``build_flat_index`` is the only constructor that can mark a representation as
built by this process. A matching content fingerprint, a rebuilt checksum, or
``type(table) is EnvelopeTable`` does not by itself authorize pruning.
"""

from __future__ import annotations

import hashlib

import numpy as np

from civet import bounds as bounds_module
from civet.blocks import (
    BlockTable,
    _nonempty_block_count,
    _require_occupied,
    _require_store,
    _validate_store_records,
    build_blocks,
    fingerprint_validated_store,
)
from civet.data import candidate_count
from civet import envelopes as envelopes_module
from civet.envelopes import EnvelopeTable, build_envelopes
from civet.types import IndexConfig, SeriesStore

_BUILD_TOKEN = object()
_METHODS = ("pair", "block", "envelope")


class FlatIndex:
    """In-memory pair, block, or envelope representation for one store.

    Pair mode stores no block or envelope table. Block mode stores the finite
    ``BlockTable`` and no envelope table. Envelope mode stores the compact
    ``EnvelopeTable`` and drops the float block table after the build.
    The raw series are not copied. ``integrity`` detects ordinary metadata
    changes after construction. It is not a signature against arbitrary
    in-process mutation.
    """

    __slots__ = (
        "method",
        "cfg",
        "content_fingerprint",
        "total_candidates",
        "blocks",
        "envelopes",
        "domain_ok",
        "built_certified",
        "integrity",
        "numeric_nbytes",
    )

    def __init__(
        self,
        method: str,
        cfg: IndexConfig,
        content_fingerprint: str,
        total_candidates: int,
        blocks: BlockTable | None,
        envelopes: EnvelopeTable | None,
        domain_ok: bool | None,
        built_certified: bool,
        integrity: str,
        numeric_nbytes: int,
        token: object,
    ) -> None:
        if token is not _BUILD_TOKEN:
            raise ValueError("FlatIndex must be created by build_flat_index")
        if type(built_certified) is not bool:
            raise ValueError("built_certified must be a bool")
        self.method = method
        self.cfg = cfg
        self.content_fingerprint = content_fingerprint
        self.total_candidates = total_candidates
        self.blocks = blocks
        self.envelopes = envelopes
        self.domain_ok = domain_ok
        self.built_certified = built_certified
        self.integrity = integrity
        self.numeric_nbytes = numeric_nbytes


def build_flat_index(store: SeriesStore, cfg: IndexConfig, method: str) -> FlatIndex:
    """Build one flat representation. ``usi`` is rejected and not rewritten.

    Preconditions: ``store`` is a ``SeriesStore``, ``cfg`` is an ``IndexConfig``,
    and ``method`` is ``pair``, ``block``, or ``envelope``. Pair mode does not
    call the block or envelope builders. Envelope mode builds blocks, summarizes
    them, and retains only the envelope table.
    """
    validated = _require_store(store)
    if type(cfg) is not IndexConfig:
        raise ValueError("cfg must be an IndexConfig")
    selected = _require_method(method)
    certified_before = bounds_module.environment_certified() is True
    if selected == "pair":
        _validate_store_records(validated)
        fingerprint = fingerprint_validated_store(validated)
        total = candidate_count(validated, cfg.lengths)
        blocks = None
        envelopes = None
        domain_ok = None
        nbytes = 0
    elif selected == "block":
        blocks = build_blocks(validated, cfg)
        fingerprint = blocks.content_fingerprint
        total = candidate_count(validated, cfg.lengths)
        envelopes = None
        domain_ok = blocks.domain_ok
        nbytes = _block_nbytes(blocks)
    else:
        built = build_blocks(validated, cfg)
        envelopes = build_envelopes(built, cfg)
        fingerprint = envelopes.content_fingerprint
        total = candidate_count(validated, cfg.lengths)
        blocks = None
        domain_ok = envelopes.domain_ok
        nbytes = envelopes.numeric_nbytes()
        del built
    if total != _table_total(selected, blocks, envelopes, total):
        raise RuntimeError("flat index candidate total does not match the store")
    # Both ends of the numeric build must pass. Two booleans are not a
    # runtime certificate. Pair stores the flag and does not use it to prune.
    certified_after = bounds_module.environment_certified() is True
    built_certified = certified_before is True and certified_after is True
    integrity = _integrity(
        selected,
        cfg,
        fingerprint,
        total,
        domain_ok,
        built_certified,
        blocks,
        envelopes,
    )
    return FlatIndex(
        selected,
        cfg,
        fingerprint,
        total,
        blocks,
        envelopes,
        domain_ok,
        built_certified,
        integrity,
        nbytes,
        _BUILD_TOKEN,
    )


def verify_flat_index(index: FlatIndex, store: SeriesStore) -> None:
    """Check structure, coverage, and the build digest once.

    The store is assumed to have passed record validation already. This
    function does not hash the series and does not normalize windows.
    A failure is ``ValueError``. It is not an exact-search fallback.
    """
    if type(index) is not FlatIndex:
        raise ValueError("index must be a FlatIndex created by build_flat_index")
    if type(store) is not SeriesStore:
        raise ValueError("store must be a SeriesStore")
    if index.method not in _METHODS:
        raise ValueError("flat index method is not pair, block, or envelope")
    if type(index.cfg) is not IndexConfig:
        raise ValueError("index cfg must be an IndexConfig")
    total = candidate_count(store, index.cfg.lengths)
    if total != index.total_candidates:
        raise ValueError("index candidate total does not match the store")
    records = {record.id: record for record in store}
    if index.method == "pair":
        if index.blocks is not None or index.envelopes is not None:
            raise ValueError("pair index must not carry a block or envelope table")
    elif index.method == "block":
        if type(index.blocks) is not BlockTable or index.envelopes is not None:
            raise ValueError("block index must carry only a BlockTable")
        if index.blocks.cfg != index.cfg:
            raise ValueError("block table configuration does not match the index")
        if index.blocks.content_fingerprint != index.content_fingerprint:
            raise ValueError("block table fingerprint does not match the index")
        _verify_blocks(store, records, index.blocks, total)
    else:
        if type(index.envelopes) is not EnvelopeTable or index.blocks is not None:
            raise ValueError("envelope index must carry only an EnvelopeTable")
        if index.envelopes.cfg != index.cfg:
            raise ValueError("envelope table configuration does not match the index")
        if index.envelopes.content_fingerprint != index.content_fingerprint:
            raise ValueError("envelope fingerprint does not match the index")
        envelopes_module._audit_table(index.envelopes)
        _verify_envelope_blocks(store, records, index.envelopes, total)
    if type(index.built_certified) is not bool:
        raise ValueError("built_certified must be a bool")
    fresh = _integrity(
        index.method,
        index.cfg,
        index.content_fingerprint,
        index.total_candidates,
        index.domain_ok,
        index.built_certified,
        index.blocks,
        index.envelopes,
    )
    if fresh != index.integrity:
        raise ValueError("index integrity does not match the stored arrays")


def _require_method(method: object) -> str:
    if type(method) is not str:
        raise ValueError("method must be a string")
    if method == "usi":
        raise ValueError("usi index is not implemented")
    if method not in _METHODS:
        raise ValueError("method must be pair, block, or envelope")
    return method


def _table_total(
    method: str,
    blocks: BlockTable | None,
    envelopes: EnvelopeTable | None,
    claimed: int,
) -> int:
    if method == "pair":
        return claimed
    if method == "block" and blocks is not None:
        return _python_sum(blocks.counts)
    if method == "envelope" and envelopes is not None:
        return envelopes.total_candidates
    raise ValueError("flat index is missing its table")


def _verify_blocks(
    store: SeriesStore,
    records: dict[int, object],
    blocks: BlockTable,
    total: int,
) -> None:
    # Reuse the envelope module's BlockTable contract. A dtype or shape
    # rewrite is rejected here, before any bound kernel reads the arrays.
    envelopes_module._require_block_arrays(blocks)
    if int(blocks.refs.shape[0]) != _nonempty_block_count(store, blocks.cfg):
        raise ValueError("block count does not match the nonempty grid")
    if _python_sum(blocks.counts) != total:
        raise ValueError("block counts do not sum to the candidate total")
    _verify_rectangles(records, blocks.refs, blocks.counts, blocks.cfg, total)


def _verify_envelope_blocks(
    store: SeriesStore,
    records: dict[int, object],
    table: EnvelopeTable,
    total: int,
) -> None:
    if int(table.refs.shape[0]) != _nonempty_block_count(store, table.cfg):
        raise ValueError("envelope block count does not match the nonempty grid")
    if _python_sum(table.block_counts) != total or table.total_candidates != total:
        raise ValueError("envelope counts do not sum to the candidate total")
    _verify_rectangles(records, table.refs, table.block_counts, table.cfg, total)
    width = table.cfg.ws
    block_count = int(table.refs.shape[0])
    for envelope_id in range(table.n_envelopes):
        begin = envelope_id * width
        end = begin + width
        if end > block_count:
            end = block_count
        if int(table.env_offsets[envelope_id]) != begin or int(table.env_offsets[envelope_id + 1]) != end:
            raise ValueError("envelope offsets are not the fixed ws grouping")
        shortest: int | None = None
        for row in range(begin, end):
            length0 = int(table.refs[row, 2])
            if shortest is None or length0 < shortest:
                shortest = length0
        if shortest is None or shortest != int(table.min_lengths[envelope_id]):
            raise ValueError("min_lengths is not the shortest member length")


def _verify_rectangles(
    records: dict[int, object],
    refs: np.ndarray,
    counts: np.ndarray,
    cfg: IndexConfig,
    total: int,
) -> None:
    if refs.ndim != 2 or refs.shape[1] != 3 or counts.ndim != 1 or counts.shape[0] != refs.shape[0]:
        raise ValueError("block refs no longer have shape (B, 3)")
    seen: set[tuple[int, int, int]] = set()
    covered = 0
    hi = cfg.lengths.hi
    for row in range(int(refs.shape[0])):
        series_id = int(refs[row, 0])
        start0 = int(refs[row, 1])
        length0 = int(refs[row, 2])
        identity = (series_id, start0, length0)
        if identity in seen:
            raise ValueError("block references are not unique")
        seen.add(identity)
        record = records.get(series_id)
        if record is None:
            raise ValueError("block reference does not name a stored series")
        series_length = len(record.values)  # type: ignore[attr-defined]
        _require_occupied(start0, length0, series_length, cfg)
        rectangle = _rectangle_count(series_length, start0, length0, hi, cfg.W, cfg.H)
        if rectangle != int(counts[row]) or rectangle <= 0:
            raise ValueError("block count does not match the clipped rectangle")
        covered += rectangle
    if covered != total:
        raise ValueError("block rectangles do not cover every legal candidate")


def _rectangle_count(
    series_length: int,
    start0: int,
    length0: int,
    hi: int,
    width: int,
    height: int,
) -> int:
    """Count windows in one clipped rectangle without building candidate ids."""
    total = 0
    start_stop = min(start0 + width, series_length - length0 + 1)
    for start in range(start0, start_stop):
        length_stop = min(length0 + height, hi + 1, series_length - start + 1)
        if length_stop > length0:
            total += length_stop - length0
    return total


def _integrity(
    method: str,
    cfg: IndexConfig,
    fingerprint: str,
    total: int,
    domain_ok: bool | None,
    built_certified: bool,
    blocks: BlockTable | None,
    envelopes: EnvelopeTable | None,
) -> str:
    digest = hashlib.sha256()
    digest.update(b"method=")
    digest.update(method.encode("ascii"))
    digest.update(b"\nfingerprint=")
    digest.update(fingerprint.encode("ascii"))
    digest.update(b"\nbuilt_certified=")
    digest.update(b"1" if built_certified else b"0")
    for name, value in (
        ("lo", cfg.lengths.lo),
        ("hi", cfg.lengths.hi),
        ("m", cfg.m),
        ("W", cfg.W),
        ("H", cfg.H),
        ("ws", cfg.ws),
        ("sax_bits", cfg.sax_bits),
        ("leaf_capacity", cfg.leaf_capacity),
        ("total", total),
    ):
        digest.update(f"\n{name}=".encode("ascii"))
        digest.update(int(value).to_bytes(8, "little", signed=True))
    digest.update(b"\ndomain_ok=")
    if domain_ok is None:
        digest.update(b"none")
    else:
        digest.update(b"1" if domain_ok else b"0")
    if blocks is not None:
        _absorb(digest, "refs", blocks.refs)
        _absorb(digest, "counts", blocks.counts)
        _absorb(digest, "lower", blocks.lower)
        _absorb(digest, "upper", blocks.upper)
        digest.update(b"\nmax_abs_z=")
        digest.update(np.float64(blocks.max_abs_z).tobytes())
    if envelopes is not None:
        _absorb(digest, "refs", envelopes.refs)
        _absorb(digest, "block_counts", envelopes.block_counts)
        _absorb(digest, "env_offsets", envelopes.env_offsets)
        _absorb(digest, "env_counts", envelopes.env_counts)
        _absorb(digest, "min_lengths", envelopes.min_lengths)
        _absorb(digest, "lower_codes", envelopes.lower_codes)
        _absorb(digest, "upper_codes", envelopes.upper_codes)
        _absorb(digest, "sequential_env_ids", envelopes.sequential_env_ids)
        _absorb(digest, "breakpoints", envelopes.breakpoints)
        digest.update(b"\nbreakpoint_sha256=")
        digest.update(envelopes.breakpoint_sha256.encode("ascii"))
        digest.update(b"\nmax_abs_z=")
        digest.update(np.float64(envelopes.max_abs_z).tobytes())
    return digest.hexdigest()


def _absorb(digest: "hashlib._Hash", name: str, array: np.ndarray) -> None:
    """Bind one named array's dtype, rank, shape, layout, and bytes.

    The payload is hashed through a memoryview in chunks. This does not
    allocate a second copy of a large C-contiguous table.
    """
    shape = ",".join(str(int(dim)) for dim in array.shape)
    header = (
        f"\nfield={name}|dtype={array.dtype.str}|ndim={int(array.ndim)}|"
        f"shape={shape}|c_contiguous={int(bool(array.flags.c_contiguous))}|"
        f"writeable={int(bool(array.flags.writeable))}|nbytes={int(array.nbytes)}|"
    )
    digest.update(header.encode("ascii"))
    if int(array.nbytes) == 0:
        return
    if array.flags.c_contiguous:
        raw = memoryview(array).cast("B")
    else:
        raw = memoryview(np.ascontiguousarray(array)).cast("B")
    step = 1 << 20
    for start in range(0, raw.nbytes, step):
        digest.update(raw[start : start + step])


def _block_nbytes(blocks: BlockTable) -> int:
    return blocks.refs.nbytes + blocks.counts.nbytes + blocks.lower.nbytes + blocks.upper.nbytes


def _python_sum(values: np.ndarray) -> int:
    total = 0
    for value in values:
        total += int(value)
    return total


class USIIndex:
    """Trusted static USI built from one SeriesStore.

    ``tree.envs`` is the same object as ``envelopes``. The float block table
    is not retained. ``numeric_nbytes`` counts those shared buffers once.
    A hand-built envelope table or a bare ``USI`` is not this object.
    ``integrity`` detects ordinary metadata changes. It is not a defense
    against arbitrary in-process mutation.
    """

    __slots__ = (
        "method",
        "cfg",
        "content_fingerprint",
        "total_candidates",
        "envelopes",
        "tree",
        "domain_ok",
        "built_certified",
        "integrity",
        "numeric_nbytes",
        "_token",
    )

    def __init__(
        self,
        cfg: IndexConfig,
        content_fingerprint: str,
        total_candidates: int,
        envelopes: EnvelopeTable,
        tree: object,
        domain_ok: bool,
        built_certified: bool,
        integrity: str,
        numeric_nbytes: int,
        token: object,
    ) -> None:
        if token is not _BUILD_TOKEN:
            raise ValueError("USIIndex must be created by build_usi_index")
        if type(built_certified) is not bool or type(domain_ok) is not bool:
            raise ValueError("certification flags must be bools")
        self.method = "usi"
        self.cfg = cfg
        self.content_fingerprint = content_fingerprint
        self.total_candidates = total_candidates
        self.envelopes = envelopes
        self.tree = tree
        self.domain_ok = domain_ok
        self.built_certified = built_certified
        self.integrity = integrity
        self.numeric_nbytes = numeric_nbytes
        self._token = token


def build_index(store: SeriesStore, cfg: IndexConfig, method: str):
    """Build a flat index or a trusted USI index.

    ``pair``, ``block``, and ``envelope`` keep the flat builder. ``usi``
    builds blocks, envelopes, and the tree, then drops the float blocks.
    """
    if type(method) is str and method == "usi":
        return build_usi_index(store, cfg)
    return build_flat_index(store, cfg, method)


def build_usi_index(store: SeriesStore, cfg: IndexConfig) -> USIIndex:
    """Build the only USI object ``exact_search`` will accept."""
    from civet.usi import build_usi

    validated = _require_store(store)
    if type(cfg) is not IndexConfig:
        raise ValueError("cfg must be an IndexConfig")
    certified_before = bounds_module.environment_certified() is True
    _validate_store_records(validated)
    built = build_blocks(validated, cfg)
    envelopes = build_envelopes(built, cfg)
    del built
    tree = build_usi(envelopes, cfg)
    if tree.envs is not envelopes:
        raise RuntimeError("USI tree does not share the envelope table")
    fingerprint = envelopes.content_fingerprint
    total = candidate_count(validated, cfg.lengths)
    if total != envelopes.total_candidates or int(tree.candidate_counts[0]) != total:
        raise RuntimeError("USI candidate total does not match the store")
    certified_after = bounds_module.environment_certified() is True
    built_certified = certified_before is True and certified_after is True
    nbytes = envelopes.numeric_nbytes() + tree.numeric_nbytes
    integrity = _usi_integrity(
        cfg,
        fingerprint,
        total,
        envelopes.domain_ok,
        built_certified,
        tree.integrity,
        nbytes,
    )
    return USIIndex(
        cfg,
        fingerprint,
        total,
        envelopes,
        tree,
        envelopes.domain_ok,
        built_certified,
        integrity,
        nbytes,
        _BUILD_TOKEN,
    )


def verify_usi_index(index: USIIndex, store: SeriesStore) -> None:
    """One structural and identity audit. It does not hash the raw series."""
    from civet.usi import _integrity_of, _verify_structure

    if type(index) is not USIIndex or index._token is not _BUILD_TOKEN:
        raise ValueError("index must be a USIIndex created by build_usi_index")
    if type(store) is not SeriesStore:
        raise ValueError("store must be a SeriesStore")
    if index.method != "usi" or type(index.cfg) is not IndexConfig:
        raise ValueError("USI index metadata is not the trusted shape")
    total = candidate_count(store, index.cfg.lengths)
    if total != index.total_candidates:
        raise ValueError("index candidate total does not match the store")
    table = index.envelopes
    tree = index.tree
    if type(table) is not EnvelopeTable or tree.envs is not table:
        raise ValueError("USI index does not share its envelope table")
    if table.cfg != index.cfg or tree.cfg != index.cfg:
        raise ValueError("USI configuration does not match the envelope table")
    if table.content_fingerprint != index.content_fingerprint:
        raise ValueError("envelope fingerprint does not match the index")
    envelopes_module._audit_table(table)
    records = {record.id: record for record in store}
    _verify_envelope_blocks(store, records, table, total)
    fresh_tree = _integrity_of(tree)
    if fresh_tree != tree.integrity:
        raise ValueError("usi integrity does not match the stored arrays")
    _verify_structure(tree, audit_envelopes=False)
    if int(tree.candidate_counts[0]) != total:
        raise ValueError("root candidate count does not match the store")
    if type(index.built_certified) is not bool or type(index.domain_ok) is not bool:
        raise ValueError("certification flags must be bools")
    if index.domain_ok is not table.domain_ok:
        raise ValueError("index domain flag does not match the envelope table")
    fresh = _usi_integrity(
        index.cfg,
        index.content_fingerprint,
        index.total_candidates,
        index.domain_ok,
        index.built_certified,
        tree.integrity,
        index.numeric_nbytes,
    )
    if fresh != index.integrity:
        raise ValueError("index integrity does not match the stored arrays")
    expected = table.numeric_nbytes() + tree.numeric_nbytes
    if index.numeric_nbytes != expected:
        raise ValueError("numeric_nbytes double-counts or drops a buffer")


def _usi_integrity(
    cfg: IndexConfig,
    fingerprint: str,
    total: int,
    domain_ok: bool,
    built_certified: bool,
    tree_integrity: str,
    nbytes: int,
) -> str:
    digest = hashlib.sha256()
    digest.update(b"usi-index-v1\n")
    digest.update(fingerprint.encode("ascii"))
    digest.update(b"\n")
    digest.update(tree_integrity.encode("ascii"))
    for name, value in (
        ("lo", cfg.lengths.lo),
        ("hi", cfg.lengths.hi),
        ("m", cfg.m),
        ("W", cfg.W),
        ("H", cfg.H),
        ("ws", cfg.ws),
        ("sax_bits", cfg.sax_bits),
        ("leaf_capacity", cfg.leaf_capacity),
        ("total", total),
        ("nbytes", nbytes),
    ):
        digest.update(f"\n{name}=".encode("ascii"))
        digest.update(int(value).to_bytes(8, "little", signed=True))
    digest.update(b"\ndomain=")
    digest.update(b"1" if domain_ok is True else b"0")
    digest.update(b"\nbuilt=")
    digest.update(b"1" if built_certified is True else b"0")
    return digest.hexdigest()


__all__ = [
    "FlatIndex",
    "USIIndex",
    "build_flat_index",
    "build_index",
    "build_usi_index",
    "verify_flat_index",
    "verify_usi_index",
]
