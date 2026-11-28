"""Validated series storage and lazy candidate enumeration.

Problem 1 asks for every legal window of one sequence. This module also
accepts several independent series, which is a project extension: a window
never crosses two records. Enumeration order is ``(series_id, start, length)``.

Manifest paths, file hashes and the aggregate ``processed_sha256`` follow
``docs/data_manifest.md``. Those rules are an engineering contract, not a
paper formula. This module does not download data, normalize globally, or
search.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
from bisect import bisect_left
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

import numpy as np

from civet.types import F64, CandidateID, LengthRange, SeriesRecord, SeriesStore

_CHUNK_BYTES = 1 << 20
_SHA256_HEX = 64
_TOP_LEVEL_FIELDS = (
    "dataset_id",
    "version",
    "source_url",
    "source_citation",
    "license",
    "download_utc",
    "raw_sha256",
    "processed_sha256",
    "parser_git_commit",
    "channel",
    "units",
    "sampling_interval",
    "transform",
    "series",
    "total_points",
    "missing_rows",
    "split_count",
    "seed",
    "notes",
)
_NULLABLE_TEXT = (
    "source_url",
    "source_citation",
    "license",
    "download_utc",
    "parser_git_commit",
    "channel",
    "units",
    "sampling_interval",
    "transform",
    "notes",
)
_SERIES_FIELDS = ("series_id", "path", "n", "start_time", "end_time", "sha256")


def _processed_sha256(entries: list[list[object]]) -> str:
    """Hash the ordered ``[series_id, n, file_sha256]`` list.

    The JSON encoding uses ASCII and no extra spaces, so indentation of the
    manifest file does not affect the digest. This is not a concatenation of
    the ``.npy`` bytes.
    """
    encoded = json.dumps(entries, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _sha256_file(path: Path) -> str:
    """Hash the raw file bytes in fixed-size chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            block = handle.read(_CHUNK_BYTES)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def _fail(manifest: Path, message: str) -> ValueError:
    return ValueError(f"{manifest}: {message}")


def _require_object(manifest: Path, document: object) -> dict[str, object]:
    if type(document) is not dict:
        raise _fail(manifest, "manifest JSON must be an object")
    unknown = sorted(set(document) - set(_TOP_LEVEL_FIELDS))
    if unknown:
        raise _fail(manifest, f"unknown manifest fields: {', '.join(unknown)}")
    missing = [name for name in _TOP_LEVEL_FIELDS if name not in document]
    if missing:
        raise _fail(manifest, f"missing manifest fields: {', '.join(missing)}")
    return document


def _require_text(manifest: Path, document: dict[str, object], name: str) -> str:
    value = document[name]
    if not isinstance(value, str) or value == "":
        raise _fail(manifest, f"{name} must be a non-empty string")
    return value


def _optional_text(manifest: Path, document: dict[str, object], name: str) -> None:
    value = document[name]
    if value is not None and not isinstance(value, str):
        raise _fail(manifest, f"{name} must be a string or null")


def _json_int(manifest: Path, value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _fail(manifest, f"{name} must be an integer")
    return value


def _hex_digest(manifest: Path, value: object, name: str) -> str:
    if not isinstance(value, str) or len(value) != _SHA256_HEX or any(
        character not in "0123456789abcdef" for character in value
    ):
        raise _fail(manifest, f"{name} must be 64 lowercase hex characters")
    return value


def _project_root(manifest: Path) -> tuple[Path, Path]:
    """Return the resolved manifest path and the project root.

    A legal manifest lives at ``<project>/data/manifests/<name>.json``. The
    root is derived from that location, not from the process working directory.
    """
    if not isinstance(manifest, Path):
        raise ValueError("manifest must be a pathlib.Path")
    try:
        resolved = manifest.resolve(strict=True)
    except FileNotFoundError as exc:
        raise ValueError(f"manifest does not exist: {manifest}") from exc
    if resolved.suffix != ".json":
        raise _fail(resolved, "manifest path must end with .json")
    if resolved.parent.name != "manifests" or resolved.parent.parent.name != "data":
        raise _fail(resolved, "manifest must live in <project>/data/manifests/")
    return resolved, resolved.parent.parent.parent


def _processed_file(manifest: Path, project_root: Path, relative: object) -> Path:
    """Resolve one series path and refuse anything outside ``data/processed``."""
    if not isinstance(relative, str) or relative == "":
        raise _fail(manifest, "series path must be a non-empty string")
    if relative.startswith("/") or "\\" in relative or ":" in relative:
        raise _fail(manifest, f"series path must be relative POSIX: {relative}")
    pure = PurePosixPath(relative)
    if pure.is_absolute() or ".." in pure.parts:
        raise _fail(manifest, f"series path escapes data/processed: {relative}")
    if (
        len(pure.parts) < 4
        or pure.parts[0] != "data"
        or pure.parts[1] != "processed"
        or pure.suffix != ".npy"
    ):
        raise _fail(manifest, f"series path must be data/processed/.../*.npy: {relative}")
    data_dir = project_root / "data"
    processed = data_dir / "processed"
    if _is_reparse_point(data_dir) or _is_reparse_point(processed):
        raise _fail(manifest, "data/processed must not be a symlink or junction")
    project_real = project_root.resolve()
    allowed = processed.resolve()
    if not allowed.is_relative_to(project_real):
        raise _fail(manifest, "processed root escapes the project")
    try:
        resolved = project_root.joinpath(*pure.parts).resolve(strict=True)
    except FileNotFoundError as exc:
        raise _fail(manifest, f"series file does not exist: {relative}") from exc
    if not resolved.is_file() or not resolved.is_relative_to(allowed):
        raise _fail(manifest, f"series path escapes data/processed: {relative}")
    return resolved


def _is_reparse_point(path: Path) -> bool:
    """True for a symlink or a Windows directory junction."""
    try:
        if path.is_symlink():
            return True
    except OSError:
        return False
    if os.name != "nt" or not path.exists():
        return False
    attributes = ctypes.windll.kernel32.GetFileAttributesW(str(path))
    if attributes == 0xFFFFFFFF:
        return False
    return bool(attributes & 0x400)


def _load_array(manifest: Path, series_id: int, path: Path, declared_n: int) -> np.ndarray:
    try:
        loaded = np.load(path, allow_pickle=False)
    except (ValueError, OSError) as exc:
        raise _fail(manifest, f"series {series_id}: cannot load {path.name}: {exc}") from exc
    if not isinstance(loaded, np.ndarray):
        raise _fail(manifest, f"series {series_id}: file is not a numeric array")
    if loaded.dtype != np.float64:
        raise _fail(manifest, f"series {series_id}: dtype is {loaded.dtype}, expected float64")
    if loaded.ndim != 1:
        raise _fail(manifest, f"series {series_id}: ndim is {loaded.ndim}, expected 1")
    if loaded.shape[0] != declared_n:
        raise _fail(
            manifest,
            f"series {series_id}: length is {loaded.shape[0]}, manifest declares {declared_n}",
        )
    return loaded


def _series_record(manifest: Path, project_root: Path, item: object) -> tuple[SeriesRecord, str]:
    if type(item) is not dict:
        raise _fail(manifest, "each series entry must be an object")
    unknown = sorted(set(item) - set(_SERIES_FIELDS))
    if unknown:
        raise _fail(manifest, f"unknown series fields: {', '.join(unknown)}")
    missing = [name for name in _SERIES_FIELDS if name not in item]
    if missing:
        raise _fail(manifest, f"missing series fields: {', '.join(missing)}")
    series_id = _json_int(manifest, item["series_id"], "series_id")
    declared_n = _json_int(manifest, item["n"], "n")
    if declared_n < 1:
        raise _fail(manifest, f"series {series_id}: n must be positive")
    for name in ("start_time", "end_time"):
        if item[name] is not None and not isinstance(item[name], str):
            raise _fail(manifest, f"series {series_id}: {name} must be a string or null")
    expected_hash = _hex_digest(manifest, item["sha256"], f"series {series_id} sha256")
    file_path = _processed_file(manifest, project_root, item["path"])
    actual_hash = _sha256_file(file_path)
    if actual_hash != expected_hash:
        raise _fail(
            manifest,
            f"series {series_id}: sha256 is {actual_hash}, manifest declares {expected_hash}",
        )
    loaded = _load_array(manifest, series_id, file_path, declared_n)
    try:
        record = SeriesRecord(series_id, loaded)
    except ValueError as exc:
        raise _fail(manifest, f"series {series_id}: {exc}") from exc
    return record, actual_hash


def load_store(manifest: Path) -> SeriesStore:
    """Load and verify one dataset manifest.

    Preconditions: ``manifest`` is a ``pathlib.Path`` to a JSON file at
    ``<project>/data/manifests/<name>.json``. Every listed series file must
    match its SHA256, float64 layout and declared length. Provenance fields
    may be null; they are not replaced with invented values.

    Postconditions: the result is a ``SeriesStore`` in the manifest's series
    order. Each record holds an independent read-only snapshot. An empty
    ``series`` list is an empty store. A damaged file raises ``ValueError``
    and does not omit that record.

    ``raw_sha256`` is checked only as an optional digest string. This function
    does not open a raw download. Complexity is ``O(N)`` bytes of input and
    ``O(N)`` stored points, plus ``O(A)`` manifest records.
    """
    resolved, project_root = _project_root(manifest)
    try:
        document = json.loads(resolved.read_text(encoding="utf-8"))
    except UnicodeError as exc:
        raise _fail(resolved, f"manifest is not UTF-8: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise _fail(resolved, f"invalid JSON: {exc}") from exc
    payload = _require_object(resolved, document)
    _require_text(resolved, payload, "dataset_id")
    _require_text(resolved, payload, "version")
    for name in _NULLABLE_TEXT:
        _optional_text(resolved, payload, name)
    if payload["raw_sha256"] is not None:
        _hex_digest(resolved, payload["raw_sha256"], "raw_sha256")
    declared_processed = _hex_digest(resolved, payload["processed_sha256"], "processed_sha256")
    series = payload["series"]
    if type(series) is not list:
        raise _fail(resolved, "series must be a list")
    total_points = _json_int(resolved, payload["total_points"], "total_points")
    if total_points < 0:
        raise _fail(resolved, "total_points must be >= 0")
    for name in ("missing_rows", "split_count", "seed"):
        if payload[name] is not None:
            number = _json_int(resolved, payload[name], name)
            if name != "seed" and number < 0:
                raise _fail(resolved, f"{name} must be >= 0 or null")

    records: list[SeriesRecord] = []
    entries: list[list[object]] = []
    previous: int | None = None
    point_total = 0
    for item in series:
        record, file_hash = _series_record(resolved, project_root, item)
        if previous is not None and record.id <= previous:
            raise _fail(resolved, f"series_id {record.id} is not strictly increasing")
        previous = record.id
        point_total += len(record.values)
        records.append(record)
        entries.append([record.id, len(record.values), file_hash])
    if point_total != total_points:
        raise _fail(
            resolved,
            f"total_points is {total_points}, series lengths sum to {point_total}",
        )
    actual_processed = _processed_sha256(entries)
    if actual_processed != declared_processed:
        raise _fail(
            resolved,
            f"processed_sha256 is {actual_processed}, manifest declares {declared_processed}",
        )
    return SeriesStore(records)


def _require_store(store: object) -> SeriesStore:
    if type(store) is not SeriesStore:
        raise ValueError("store must be a SeriesStore")
    return store


def _require_lengths(lengths: object) -> LengthRange:
    if type(lengths) is not LengthRange:
        raise ValueError("lengths must be a LengthRange")
    return lengths


def _window_count(series_length: int, lengths: LengthRange) -> int:
    """Exact legal-window count for one series, using Python integers."""
    upper = lengths.hi if lengths.hi < series_length else series_length
    if upper < lengths.lo:
        return 0
    widths = upper - lengths.lo + 1
    return widths * (series_length + 1) - (lengths.lo + upper) * widths // 2


def candidate_count(store: SeriesStore, lengths: LengthRange) -> int:
    """Return the exact number of legal windows.

    Preconditions: ``store`` is a ``SeriesStore`` and ``lengths`` is a
    ``LengthRange``. A series shorter than ``lengths.lo`` contributes zero.
    The closed form is the truncated sum from Problem 1; it does not enumerate
    identifiers or read window values.

    Postcondition: the result is a Python ``int`` and equals the number of
    items produced by :func:`iter_candidates`. An empty store returns 0.
    Time is ``O(A)`` for ``A`` records. Extra memory is ``O(1)``.
    """
    validated_store = _require_store(store)
    validated_lengths = _require_lengths(lengths)
    total = 0
    for record in validated_store:
        total += _window_count(len(record.values), validated_lengths)
    return total


def iter_candidates(store: SeriesStore, lengths: LengthRange) -> Iterator[CandidateID]:
    """Yield every legal window in ``(series_id, start, length)`` order.

    Preconditions match :func:`candidate_count`. Each identifier satisfies
    ``start >= 0`` and ``start + length <= len(record)``. Records are never
    concatenated, including when their values look continuous.

    The result is a lazy generator. Time is ``O(A + C)`` if the caller consumes
    every item. Creating the generator and the store itself use ``O(1)`` extra
    memory beyond the stored series. Invalid arguments raise ``ValueError``
    before the first yield.
    """
    validated_store = _require_store(store)
    validated_lengths = _require_lengths(lengths)
    for record in validated_store:
        series_length = len(record.values)
        for start in range(max(0, series_length - validated_lengths.lo + 1)):
            last_length = min(validated_lengths.hi, series_length - start)
            for length in range(validated_lengths.lo, last_length + 1):
                yield CandidateID(record.id, start, length)


def _record_by_id(store: SeriesStore, series_id: int) -> SeriesRecord:
    index = bisect_left(store, series_id, key=lambda record: record.id)
    if index >= len(store) or store[index].id != series_id:
        raise ValueError(f"series_id {series_id} is not in the store")
    return store[index]


def get_slice(store: SeriesStore, id: CandidateID) -> F64:
    """Return a read-only view of one stored window.

    Preconditions: ``id`` is a ``CandidateID`` and its series exists. The
    half-open interval ``[start, start + length)`` must lie inside that
    record. This function does not take a ``LengthRange`` and does not apply
    a second length filter beyond the identifier's own length.

    Postconditions: the result has shape ``(id.length,)``, dtype float64, and
    shares memory with the stored series. It is not a copied candidate. A
    missing series or an endpoint past the record raises ``ValueError``;
    Python slicing is not allowed to shorten the window instead. Lookup is
    ``O(log A)`` and creating the view is ``O(1)``.
    """
    validated_store = _require_store(store)
    if type(id) is not CandidateID:
        raise ValueError("id must be a CandidateID")
    record = _record_by_id(validated_store, id.series_id)
    end = id.start + id.length
    series_length = len(record.values)
    if end > series_length:
        raise ValueError(
            f"series {id.series_id}: window [{id.start}, {end}) exceeds length {series_length}"
        )
    window = record.values[id.start:end]
    if window.shape != (id.length,):
        raise ValueError(
            f"series {id.series_id}: slice length {window.shape[0]} is not {id.length}"
        )
    return window
