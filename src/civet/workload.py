"""Fixed query workloads for later experiments.

``make_queries(store, lengths, num, seed, mode)`` matches the positional
contract in the project specification. Keyword-only arguments carry dataset
identity, query length, noise, and the output path. That extension is
provisional: the public API is not frozen.

Sampling draws uniformly without replacement over legal windows in
``(series_id, length, start)`` order. It does not build one object per
candidate. Remolded queries stay on the original scale; z-normalization
happens later, inside the distance routine.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path, PurePosixPath

import numpy as np

from civet.data import _is_reparse_point, _sha256_file, get_slice, load_store
from civet.distance import scale_uniform
from civet.synthetic import _npy_bytes, population_std
from civet.types import INT64_MAX, INT64_MIN, CandidateID, LengthRange, SeriesRecord, SeriesStore

SCHEMA_VERSION = 1
RANK_ORDER = "series_id,length,start"
SAMPLING_WITHOUT_REPLACEMENT = "uniform_without_replacement"
SAMPLING_EXPLICIT = "explicit"
RNG_NAME = "PCG64"
CONSTRUCTION = (
    "scaled = Definition4(source_window, query_length); "
    "noise_std = noise_ratio * population_std(source_window); "
    "query = scaled when noise_std == 0, otherwise scaled + standard_normal(query_length) * noise_std"
)
MODES = ("remolded", "fixed", "paired_ar1")
PURPOSES = ("core", "pilot", "smoke", "extension")
_TOP_FIELDS = (
    "schema_version",
    "workload_id",
    "workload_version",
    "purpose",
    "mode",
    "dataset_id",
    "source_dataset_version",
    "source_manifest_path",
    "source_manifest_sha256",
    "source_processed_sha256",
    "source_length_range",
    "search_length_range",
    "master_seed",
    "rng",
    "numpy_version",
    "python_version",
    "generator_source_sha256",
    "generator_git_commit",
    "query_count",
    "query_length",
    "noise_ratio",
    "sampling",
    "rank_order",
    "construction",
    "queries",
    "workload_sha256",
    "compatible_datasets",
    "search_series_ids",
    "search_point_count",
    "notes",
)
_OPTIONAL_TOP_FIELDS = ("extension",)
_OPTIONAL_QUERY_FIELDS = ("generation",)
_QUERY_FIELDS = (
    "query_id",
    "role",
    "e0",
    "source_series_id",
    "source_start",
    "source_length",
    "source_window_sha256",
    "query_length",
    "noise_ratio",
    "noise_std",
    "noise_seed",
    "query_path",
    "query_sha256",
    "self_match_possible",
)
_COMPAT_FIELDS = (
    "dataset_id",
    "version",
    "manifest_path",
    "manifest_sha256",
    "processed_sha256",
    "point_count",
    "role",
    "queries",
)


class WorkloadConflict(FileExistsError):
    """An existing query file or manifest has different bytes."""


def _require_int(name: str, value: object, lo: int, hi: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if value < lo or (hi is not None and value > hi):
        raise ValueError(f"{name} is outside [{lo}, {hi}]")
    return value


def _require_finite(name: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, np.floating)):
        raise ValueError(f"{name} must be a finite number")
    number = float(value)
    if not np.isfinite(number):
        raise ValueError(f"{name} must be finite")
    return number


def _generator_sha256() -> str:
    return _sha256_file(Path(__file__).resolve())


def _git_head(root: Path) -> str | None:
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        return None
    if completed.returncode != 0:
        return None
    text = completed.stdout.strip()
    if len(text) != 40 or any(character not in "0123456789abcdef" for character in text):
        return None
    return text


def _project_path(root: Path, relative: str) -> Path:
    pure = PurePosixPath(relative)
    if pure.is_absolute() or ".." in pure.parts or "\\" in relative or ":" in relative:
        raise ValueError(f"path escapes the project: {relative}")
    return root.joinpath(*pure.parts)


def _guard(root: Path, relative: str) -> Path:
    path = _project_path(root, relative)
    for name in ("data", "data/queries", "data/processed", "data/manifests"):
        candidate = _project_path(root, name)
        if candidate.exists() and _is_reparse_point(candidate):
            raise ValueError(f"{name} must not be a symlink or junction")
    if path.exists() and _is_reparse_point(path):
        raise ValueError(f"path is a symlink or junction: {relative}")
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError(f"path escapes the project: {relative}")
    return path


def _window_groups(store: SeriesStore, lengths: LengthRange) -> list[tuple[int, int, int, int]]:
    """Return ``(series_id, length, count, cumulative_end)`` without listing starts."""
    if type(store) is not SeriesStore:
        raise ValueError("store must be a SeriesStore")
    if type(lengths) is not LengthRange:
        raise ValueError("lengths must be a LengthRange")
    groups: list[tuple[int, int, int, int]] = []
    total = 0
    for record in store:
        series_length = len(record.values)
        for length in range(lengths.lo, lengths.hi + 1):
            count = max(0, series_length - length + 1)
            if count == 0:
                continue
            total += count
            groups.append((record.id, length, count, total))
    return groups


def candidate_at_rank(store: SeriesStore, lengths: LengthRange, rank: int) -> CandidateID:
    """Map one zero-based rank to a single legal window.

    Groups run in store order, then increasing length. Inside a group, start
    runs from 0. A window never crosses two series.
    """
    position = _require_int("rank", rank, 0)
    groups = _window_groups(store, lengths)
    if not groups or position >= groups[-1][3]:
        raise ValueError("rank is outside the legal candidate range")
    previous = 0
    for series_id, length, count, cumulative in groups:
        if position < cumulative:
            start = position - previous
            if start < 0 or start >= count:
                raise RuntimeError("rank mapping left its group")
            return CandidateID(series_id, start, length)
        previous = cumulative
    raise RuntimeError("rank mapping missed every group")


def sample_ranks(seed: int, total: int, num: int) -> tuple[int, ...]:
    """Draw ``num`` distinct ranks from ``[0, total)`` without replacement."""
    stream = _require_int("seed", seed, 0, 2**64 - 1)
    count = _require_int("total", total, 0)
    chosen_count = _require_int("num", num, 1)
    if chosen_count > count:
        raise ValueError(f"requested {chosen_count} queries but only {count} legal windows exist")
    generator = np.random.Generator(np.random.PCG64(stream))
    chosen: list[int] = []
    seen: set[int] = set()
    while len(chosen) < chosen_count:
        rank = int(generator.integers(0, count, dtype=np.int64))
        if rank in seen:
            continue
        seen.add(rank)
        chosen.append(rank)
    return tuple(chosen)


def remold_window(
    window: np.ndarray,
    query_length: int,
    noise_ratio: float,
    noise_seed: int,
) -> tuple[np.ndarray, float]:
    """Scale one source window and add Gaussian noise on that original scale.

    ``noise_std`` uses the population standard deviation of the unscaled
    source window. A zero standard deviation produces the scaled window
    unchanged; the noise generator is not applied.
    """
    source = np.ascontiguousarray(window, dtype=np.float64)
    if source.ndim != 1 or not np.isfinite(source).all():
        raise ValueError("source window must be a finite 1-d float64 vector")
    width = _require_int("query_length", query_length, 2, 512)
    ratio = _require_finite("noise_ratio", noise_ratio)
    if ratio < 0.0:
        raise ValueError("noise_ratio must be >= 0")
    seed = _require_int("noise_seed", noise_seed, 0, 2**63 - 1)
    scaled = scale_uniform(source, width)
    deviation = population_std(source)
    noise_std = ratio * deviation
    if noise_std == 0.0:
        return np.ascontiguousarray(scaled, dtype=np.float64), 0.0
    noise = np.random.Generator(np.random.PCG64(seed)).standard_normal(width)
    query = np.ascontiguousarray(scaled + noise * noise_std, dtype=np.float64)
    if not np.isfinite(query).all():
        raise ValueError("remolded query is not finite")
    return query, float(noise_std)


def _window_sha(values: np.ndarray) -> str:
    return hashlib.sha256(np.ascontiguousarray(values, dtype=np.float64).tobytes()).hexdigest()


def _draw_noise_seed(generator: np.random.Generator) -> int:
    return int(generator.integers(0, np.iinfo(np.int64).max, dtype=np.int64, endpoint=True))


def _version(document: dict[str, object]) -> str:
    body = {key: value for key, value in document.items() if key not in {"workload_version", "workload_sha256"}}
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


def aggregate_sha256(document: dict[str, object]) -> str:
    """Hash the workload contents, excluding only the aggregate field itself."""
    body = {key: value for key, value in document.items() if key != "workload_sha256"}
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _publish_new(path: Path, payload: bytes) -> str:
    """Publish bytes with a unique temporary name.

    An existing equal file is reused. Different bytes are left untouched.
    ``os.link`` publishes the finished temporary file under the final name
    and does not replace an existing name. If this process cannot create a
    hard link, it falls back to ``O_CREAT|O_EXCL``. That fallback is a
    single-writer path: the final name can become visible before the write
    and ``fsync`` finish, so a crash can leave a partial file. A partial
    file is not a workload. The manifest and its sidecar are written only
    after every query file is rehashed, and a failed load deletes a manifest
    created by this call.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if _is_reparse_point(path):
            raise ValueError(f"path is a symlink or junction: {path}")
        if path.read_bytes() == payload:
            return "reused"
        raise WorkloadConflict(f"existing file differs: {path}")
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.partial")
    temporary.write_bytes(payload)
    try:
        try:
            os.link(temporary, path)
        except FileExistsError:
            if path.read_bytes() == payload:
                return "reused"
            raise WorkloadConflict(f"existing file differs: {path}") from None
        except OSError:
            flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
            if hasattr(os, "O_BINARY"):
                flags |= os.O_BINARY
            try:
                descriptor = os.open(path, flags)
            except FileExistsError:
                if path.read_bytes() == payload:
                    return "reused"
                raise WorkloadConflict(f"existing file differs: {path}") from None
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
        return "created"
    finally:
        if temporary.exists() and not _is_reparse_point(temporary):
            temporary.unlink(missing_ok=True)


def _series_map(store: SeriesStore) -> dict[int, SeriesRecord]:
    return {record.id: record for record in store}


def _take_window(store: SeriesStore, series_id: int, start: int, length: int) -> np.ndarray:
    return np.ascontiguousarray(get_slice(store, CandidateID(series_id, start, length)), dtype=np.float64)


def _compatibility(
    queries: list[dict[str, object]],
    windows: dict[int, np.ndarray],
    manifest_path: Path,
    role: str,
) -> dict[str, object]:
    document = json.loads(manifest_path.read_text(encoding="utf-8"))
    store = load_store(manifest_path)
    records = _series_map(store)
    rows = []
    for query in queries:
        query_id = int(query["query_id"])
        series_id = int(query["source_series_id"])
        start = int(query["source_start"])
        length = int(query["source_length"])
        source = windows[query_id]
        record = records.get(series_id)
        possible = False
        if record is not None and start + length <= len(record.values):
            possible = bool(np.array_equal(source, record.values[start : start + length]))
        rows.append({"query_id": query_id, "self_match_possible": possible})
    return {
        "dataset_id": document["dataset_id"],
        "version": document["version"],
        "manifest_path": _relative_manifest(manifest_path),
        "manifest_sha256": _sha256_file(manifest_path),
        "processed_sha256": document["processed_sha256"],
        "point_count": int(document["total_points"]),
        "role": role,
        "queries": rows,
    }


def _relative_manifest(path: Path) -> str:
    parts = path.resolve().parts
    for index, name in enumerate(parts):
        if name == "data" and index + 2 < len(parts) and parts[index + 1] == "manifests":
            return PurePosixPath(*parts[index:]).as_posix()
    raise ValueError(f"manifest is not under data/manifests: {path}")


def _query_record(
    query_id: int,
    role: str,
    e0: bool,
    series_id: int,
    start: int,
    source_length: int,
    source: np.ndarray,
    query: np.ndarray,
    noise_ratio: float,
    noise_std: float,
    noise_seed: int | None,
    relative_dir: str,
) -> tuple[dict[str, object], bytes]:
    payload = _npy_bytes(query)
    return (
        {
            "query_id": query_id,
            "role": role,
            "e0": e0,
            "source_series_id": series_id,
            "source_start": start,
            "source_length": source_length,
            "source_window_sha256": _window_sha(source),
            "query_length": int(query.shape[0]),
            "noise_ratio": noise_ratio,
            "noise_std": noise_std,
            "noise_seed": noise_seed,
            "query_path": f"{relative_dir}/query_{query_id:06d}.npy",
            "query_sha256": hashlib.sha256(payload).hexdigest(),
            "self_match_possible": True,
        },
        payload,
    )


def make_queries(
    store: SeriesStore,
    lengths: LengthRange,
    num: int,
    seed: int,
    mode: str,
    *,
    query_length: int,
    noise_ratio: float,
    dataset_id: str,
    source_dataset_version: str,
    source_manifest_path: str,
    source_manifest_sha256: str,
    source_processed_sha256: str,
    out_relative: str,
    root: Path,
    workload_id: str,
    purpose: str,
    compatible_manifests: tuple[Path, ...] = (),
    notes: str = "",
) -> dict[str, object]:
    """Sample and publish one remolded workload.

    The positional arguments are the specification contract. The keyword
    arguments are provisional because a query manifest has to name its source
    dataset, length, noise, and directory, and the API is not frozen.
    """
    if mode != "remolded":
        raise ValueError("make_queries mode must be remolded")
    if purpose not in PURPOSES:
        raise ValueError("purpose must be core, pilot, or smoke")
    count = _require_int("num", num, 1)
    master_seed = _require_int("seed", seed, 0, 2**64 - 1)
    width = _require_int("query_length", query_length, 2, 512)
    ratio = _require_finite("noise_ratio", noise_ratio)
    if ratio < 0.0:
        raise ValueError("noise_ratio must be >= 0")
    groups = _window_groups(store, lengths)
    total = 0 if not groups else groups[-1][3]
    if count > total:
        raise ValueError(f"requested {count} queries but only {total} legal windows exist")
    master = np.random.Generator(np.random.PCG64(master_seed))
    ranks: list[int] = []
    seen: set[int] = set()
    while len(ranks) < count:
        rank = int(master.integers(0, total, dtype=np.int64))
        if rank in seen:
            continue
        seen.add(rank)
        ranks.append(rank)
    relative_dir = out_relative.replace("\\", "/").rstrip("/")
    _guard(root, relative_dir)
    drafted: list[tuple[dict[str, object], bytes]] = []
    windows: dict[int, np.ndarray] = {}
    for query_id, rank in enumerate(ranks, start=1):
        identifier = candidate_at_rank(store, lengths, rank)
        source = _take_window(store, identifier.series_id, identifier.start, identifier.length)
        noise_seed = _draw_noise_seed(master)
        query, noise_std = remold_window(source, width, ratio, noise_seed)
        record, payload = _query_record(
            query_id,
            "remolded",
            False,
            identifier.series_id,
            identifier.start,
            identifier.length,
            source,
            query,
            ratio,
            noise_std,
            noise_seed,
            relative_dir,
        )
        drafted.append((record, payload))
        windows[query_id] = source
    source_path = _guard(root, source_manifest_path)
    compatible = [
        _compatibility([item for item, _payload in drafted], windows, source_path, "source")
    ]
    for extra in compatible_manifests:
        compatible.append(
            _compatibility([item for item, _payload in drafted], windows, extra, "scale_target")
        )
    document = _base_document(
        workload_id=workload_id,
        purpose=purpose,
        mode="remolded",
        dataset_id=dataset_id,
        source_dataset_version=source_dataset_version,
        source_manifest_path=source_manifest_path,
        source_manifest_sha256=source_manifest_sha256,
        source_processed_sha256=source_processed_sha256,
        source_length_range=[lengths.lo, lengths.hi],
        search_length_range=None,
        master_seed=master_seed,
        query_length=width,
        noise_ratio=ratio,
        sampling=SAMPLING_WITHOUT_REPLACEMENT,
        queries=[item for item, _payload in drafted],
        compatible=compatible,
        search_series_ids=None,
        search_point_count=None,
        notes=notes,
        root=root,
    )
    return _publish_document(root, relative_dir, document, drafted)


def _base_document(
    *,
    workload_id: str,
    purpose: str,
    mode: str,
    dataset_id: str,
    source_dataset_version: str,
    source_manifest_path: str,
    source_manifest_sha256: str,
    source_processed_sha256: str,
    source_length_range: list[int] | None,
    search_length_range: list[int] | None,
    master_seed: int | None,
    query_length: int | None,
    noise_ratio: float | None,
    sampling: str,
    queries: list[dict[str, object]],
    compatible: list[dict[str, object]],
    search_series_ids: list[int] | None,
    search_point_count: int | None,
    notes: str,
    root: Path,
    construction: str | None = None,
    extension: dict[str, object] | None = None,
) -> dict[str, object]:
    document: dict[str, object] = {
        "schema_version": SCHEMA_VERSION,
        "workload_id": workload_id,
        "workload_version": "",
        "purpose": purpose,
        "mode": mode,
        "dataset_id": dataset_id,
        "source_dataset_version": source_dataset_version,
        "source_manifest_path": source_manifest_path,
        "source_manifest_sha256": source_manifest_sha256,
        "source_processed_sha256": source_processed_sha256,
        "source_length_range": source_length_range,
        "search_length_range": search_length_range,
        "master_seed": master_seed,
        "rng": RNG_NAME if master_seed is not None else "none",
        "numpy_version": np.__version__,
        "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "generator_source_sha256": _generator_sha256(),
        "generator_git_commit": _git_head(root),
        "query_count": len(queries),
        "query_length": query_length,
        "noise_ratio": noise_ratio,
        "sampling": sampling,
        "rank_order": RANK_ORDER if sampling == SAMPLING_WITHOUT_REPLACEMENT else "explicit",
        "construction": CONSTRUCTION if construction is None else construction,
        "queries": queries,
        "workload_sha256": "",
        "compatible_datasets": compatible,
        "search_series_ids": search_series_ids,
        "search_point_count": search_point_count,
        "notes": notes,
    }
    if extension is not None:
        document["extension"] = extension
    document["workload_version"] = _version(document)
    document["workload_sha256"] = aggregate_sha256(document)
    return document


def _publish_document(
    root: Path,
    relative_dir: str,
    document: dict[str, object],
    drafted: list[tuple[dict[str, object], bytes]],
) -> dict[str, object]:
    manifest_relative = f"{relative_dir}/workload.json"
    sidecar_relative = f"{relative_dir}/workload.sha256"
    planned: list[tuple[Path, bytes]] = []
    for record, payload in drafted:
        path = _guard(root, str(record["query_path"]))
        if path.exists() and path.read_bytes() != payload:
            raise WorkloadConflict(f"existing file differs: {path}")
        planned.append((path, payload))
    text = (json.dumps(document, indent=2, ensure_ascii=True) + "\n").encode("utf-8")
    manifest_path = _guard(root, manifest_relative)
    sidecar_path = _guard(root, sidecar_relative)
    sidecar = (hashlib.sha256(text).hexdigest() + "\n").encode("ascii")
    if manifest_path.exists() and manifest_path.read_bytes() != text:
        raise WorkloadConflict(f"existing file differs: {manifest_path}")
    if sidecar_path.exists() and sidecar_path.read_bytes() != sidecar:
        raise WorkloadConflict(f"existing file differs: {sidecar_path}")
    statuses = [_publish_new(path, payload) for path, payload in planned]
    for record, payload in drafted:
        path = root.joinpath(*PurePosixPath(str(record["query_path"])).parts)
        if hashlib.sha256(path.read_bytes()).hexdigest() != record["query_sha256"]:
            raise RuntimeError("published query bytes do not match the manifest hash")
        if payload != path.read_bytes() and not path.exists():
            raise RuntimeError("query file disappeared before manifest publication")
    manifest_status = _publish_new(manifest_path, text)
    sidecar_status = _publish_new(sidecar_path, sidecar)
    statuses.extend((manifest_status, sidecar_status))
    try:
        loaded = load_workload(manifest_path)
    except ValueError:
        if manifest_status == "created":
            manifest_path.unlink(missing_ok=True)
        if sidecar_status == "created":
            sidecar_path.unlink(missing_ok=True)
        raise
    if loaded["workload_sha256"] != document["workload_sha256"]:
        raise RuntimeError("loader aggregate hash does not match the published workload")
    status = "reused" if all(item == "reused" for item in statuses) else "created"
    return {
        "workload_id": document["workload_id"],
        "workload_version": document["workload_version"],
        "manifest_path": manifest_relative,
        "query_count": document["query_count"],
        "source_processed_sha256": document["source_processed_sha256"],
        "workload_sha256": document["workload_sha256"],
        "manifest_sha256": hashlib.sha256(text).hexdigest(),
        "status": status,
        "purpose": document["purpose"],
        "dataset_id": document["dataset_id"],
    }


def _walk_reparse(path: Path) -> None:
    """Reject a symlink or junction on the path as given, before resolving it."""
    cursor = path
    while True:
        if cursor.exists() and _is_reparse_point(cursor):
            raise ValueError(f"path is a symlink or junction: {cursor}")
        parent = cursor.parent
        if parent == cursor:
            break
        cursor = parent


def _length_pair(name: str, value: object, *, required: bool) -> tuple[int, int] | None:
    if value is None:
        if required:
            raise ValueError(f"{name} is required")
        return None
    if type(value) is not list or len(value) != 2:
        raise ValueError(f"{name} must be a pair of integers or null")
    lo = _require_int(f"{name}.lo", value[0], 2, 512)
    hi = _require_int(f"{name}.hi", value[1], 2, 512)
    if lo > hi:
        raise ValueError(f"{name} is reversed")
    return lo, hi


def _validate_workload_document(document: dict[str, object]) -> None:
    """Check types, ranges, and the stored version without regenerating queries."""
    _require_int("schema_version", document["schema_version"], SCHEMA_VERSION, SCHEMA_VERSION)
    if document["mode"] not in MODES or document["purpose"] not in PURPOSES:
        raise ValueError("workload mode or purpose is invalid")
    if type(document["workload_id"]) is not str or not document["workload_id"] or "/" in document["workload_id"]:
        raise ValueError("workload_id must be a single path segment")
    queries = document["queries"]
    count = _require_int("query_count", document["query_count"], 1)
    if type(queries) is not list or len(queries) != count:
        raise ValueError("query_count does not match queries")
    mode = str(document["mode"])
    source_range = _length_pair("source_length_range", document["source_length_range"], required=mode == "remolded")
    _length_pair("search_length_range", document["search_length_range"], required=False)
    if mode == "remolded":
        if document["sampling"] != SAMPLING_WITHOUT_REPLACEMENT or document["rank_order"] != RANK_ORDER:
            raise ValueError("remolded sampling or rank order is inconsistent")
        if document["rng"] != RNG_NAME:
            raise ValueError("remolded rng must be PCG64")
        _require_int("master_seed", document["master_seed"], 0, 2**64 - 1)
        width = _require_int("query_length", document["query_length"], 2, 512)
        ratio = _require_finite("noise_ratio", document["noise_ratio"])
        if ratio < 0.0:
            raise ValueError("noise_ratio must be >= 0")
    elif mode == "paired_ar1":
        if document["sampling"] != SAMPLING_EXPLICIT or document["rank_order"] != "explicit" or document["rng"] != RNG_NAME:
            raise ValueError("paired_ar1 sampling, rank order, or rng is inconsistent")
        _require_int("master_seed", document["master_seed"], 0, 2**64 - 1)
        _require_int("query_length", document["query_length"], 2, 512)
        if document["noise_ratio"] != 0.0:
            raise ValueError("paired_ar1 noise_ratio must be 0")
        extension = document.get("extension")
        if type(extension) is not dict:
            raise ValueError("paired_ar1 workload requires an extension record")
        if extension.get("paired_innovations") is not True or extension.get("query_burn_in") != 0:
            raise ValueError("paired_ar1 extension record is incomplete")
    else:
        if document["sampling"] != SAMPLING_EXPLICIT or document["rank_order"] != "explicit" or document["rng"] != "none":
            raise ValueError("fixed sampling, rank order, or rng is inconsistent")
        if document["master_seed"] is not None or document["query_length"] is not None or document["noise_ratio"] is not None:
            raise ValueError("fixed workload must not carry a remolded generator configuration")
        width = None
        ratio = None
    if type(document["generator_source_sha256"]) is not str or len(document["generator_source_sha256"]) != 64:
        raise ValueError("generator_source_sha256 must be 64 hexadecimal characters")
    commit = document["generator_git_commit"]
    if commit is not None and (type(commit) is not str or len(commit) != 40):
        raise ValueError("generator_git_commit must be null or 40 hexadecimal characters")
    expected_path_prefix = f"data/queries/{document['workload_id']}/"
    for item in queries:
        if type(item) is not dict:
            raise ValueError("each query must be an object")
        query_id = _require_int("query_id", item["query_id"], 1)
        source_length = _require_int("source_length", item["source_length"], 2, 512)
        if source_range is not None and not source_range[0] <= source_length <= source_range[1]:
            raise ValueError(f"query {query_id}: source_length is outside source_length_range")
        query_length = _require_int("query_length", item["query_length"], 2, 512)
        noise_std = _require_finite("noise_std", item["noise_std"])
        if noise_std < 0.0:
            raise ValueError(f"query {query_id}: noise_std must be >= 0")
        if mode == "remolded":
            if query_length != width or float(item["noise_ratio"]) != float(ratio):
                raise ValueError(f"query {query_id}: length or noise_ratio does not match the workload")
            _require_int("noise_seed", item["noise_seed"], 0, 2**63 - 1)
            if item["role"] != "remolded" or item["e0"] is not False:
                raise ValueError(f"query {query_id}: remolded role is inconsistent")
        elif mode == "paired_ar1":
            if item.get("generation") != "paired_ar1" or item["role"] != "paired_ar1" or item["e0"] is not False:
                raise ValueError(f"query {query_id}: paired_ar1 generation is inconsistent")
            if item["self_match_possible"] is not False:
                raise ValueError(f"query {query_id}: an independent query is not a source window")
            if query_length != int(document["query_length"]) or item["noise_seed"] is not None:
                raise ValueError(f"query {query_id}: paired_ar1 length or noise seed is inconsistent")
            item_ratio = _require_finite("noise_ratio", item["noise_ratio"])
            if item_ratio != 0.0 or noise_std != 0.0:
                raise ValueError(f"query {query_id}: paired_ar1 has no added noise")
        else:
            if item.get("generation") is not None:
                raise ValueError(f"query {query_id}: generation is only used by paired_ar1")
            item_ratio = _require_finite("noise_ratio", item["noise_ratio"])
            if item_ratio < 0.0:
                raise ValueError(f"query {query_id}: noise_ratio must be >= 0")
            if item_ratio == 0.0 and noise_std != 0.0:
                raise ValueError(f"query {query_id}: zero noise_ratio requires zero noise_std")
            if item["noise_seed"] is not None:
                _require_int("noise_seed", item["noise_seed"], 0, 2**63 - 1)
        if type(item["self_match_possible"]) is not bool or type(item["e0"]) is not bool:
            raise ValueError(f"query {query_id}: flags must be booleans")
        relative = str(item["query_path"])
        expected = f"{expected_path_prefix}query_{query_id:06d}.npy"
        if relative != expected:
            raise ValueError(f"query {query_id}: query_path must be {expected}")
    seen_targets: set[tuple[str, str]] = set()
    for entry in document["compatible_datasets"]:
        if type(entry) is not dict:
            raise ValueError("compatible dataset entry must be an object")
        identity = (str(entry.get("dataset_id")), str(entry.get("version")))
        if identity in seen_targets:
            raise ValueError("compatible dataset version is repeated")
        seen_targets.add(identity)
        rows = entry.get("queries")
        if type(rows) is not list:
            raise ValueError("compatibility rows must be a list")
        found: list[int] = []
        for row in rows:
            if type(row) is not dict:
                raise ValueError("compatibility row must be an object")
            found.append(_require_int("query_id", row["query_id"], 1))
        if sorted(found) != list(range(1, count + 1)) or len(found) != len(set(found)):
            raise ValueError("compatibility rows must contain each query_id once")
    if document["workload_version"] != _version(document):
        raise ValueError("workload_version does not match the manifest contents")


def load_workload(manifest: Path) -> dict[str, object]:
    """Load one query manifest and verify files, hashes, and source windows."""
    if not isinstance(manifest, Path):
        raise ValueError("manifest must be a pathlib.Path")
    raw = manifest if manifest.is_absolute() else manifest.absolute()
    _walk_reparse(raw)
    if raw.name != "workload.json" or raw.parent.parent.name != "queries" or raw.parent.parent.parent.name != "data":
        raise ValueError("workload manifest must live in <project>/data/queries/<name>/workload.json")
    root = raw.parent.parent.parent.parent
    _walk_reparse(root / "data")
    _walk_reparse(root / "data" / "queries")
    document = json.loads(raw.read_text(encoding="utf-8"))
    if type(document) is not dict:
        raise ValueError("workload manifest must be an object")
    unknown = sorted(set(document) - set(_TOP_FIELDS) - set(_OPTIONAL_TOP_FIELDS))
    if unknown:
        raise ValueError("unknown workload fields: " + ", ".join(unknown))
    missing = [name for name in _TOP_FIELDS if name not in document]
    if missing:
        raise ValueError("missing workload fields: " + ", ".join(missing))
    queries = document["queries"]
    _validate_workload_document(document)
    if aggregate_sha256(document) != document["workload_sha256"]:
        raise ValueError("workload_sha256 does not match the manifest contents")
    sidecar = raw.with_name("workload.sha256")
    if not sidecar.exists():
        raise ValueError("workload.sha256 is required")
    if _is_reparse_point(sidecar):
        raise ValueError("workload.sha256 must not be a symlink or junction")
    recorded = sidecar.read_text(encoding="ascii").strip()
    actual = hashlib.sha256(raw.read_bytes()).hexdigest()
    if recorded != actual:
        raise ValueError("workload manifest file sha256 does not match workload.sha256")
    if document["workload_id"] != raw.parent.name:
        raise ValueError("workload_id does not match the workload directory")
    source_manifest = _guard(root, str(document["source_manifest_path"]))
    if _sha256_file(source_manifest) != document["source_manifest_sha256"]:
        raise ValueError("source manifest sha256 does not match")
    source_document = json.loads(source_manifest.read_text(encoding="utf-8"))
    if source_document["dataset_id"] != document["dataset_id"]:
        raise ValueError("source dataset_id does not match")
    if source_document["version"] != document["source_dataset_version"]:
        raise ValueError("source dataset version does not match")
    if source_document["processed_sha256"] != document["source_processed_sha256"]:
        raise ValueError("source processed_sha256 does not match")
    source_store = load_store(source_manifest)
    seen: set[int] = set()
    expected_id = 1
    for item in queries:
        if type(item) is not dict:
            raise ValueError("each query must be an object")
        unknown_query = sorted(set(item) - set(_QUERY_FIELDS) - set(_OPTIONAL_QUERY_FIELDS))
        if unknown_query:
            raise ValueError("unknown query fields: " + ", ".join(unknown_query))
        query_id = _require_int("query_id", item["query_id"], 1)
        if query_id != expected_id or query_id in seen:
            raise ValueError("query ids must be unique and start at 1")
        seen.add(query_id)
        expected_id += 1
        _load_query_file(root, item)
        if document["mode"] == "paired_ar1":
            if item.get("generation") != "paired_ar1" or item["self_match_possible"] is not False:
                raise ValueError(f"query {query_id}: paired_ar1 provenance is inconsistent")
            window_sha = item["source_window_sha256"]
            if type(window_sha) is not str or len(window_sha) != 64:
                raise ValueError(f"query {query_id}: innovation sha256 is missing")
        else:
            if item.get("generation") is not None:
                raise ValueError(f"query {query_id}: generation is only used by paired_ar1")
            source = _take_window(
                source_store,
                _require_int("source_series_id", item["source_series_id"], INT64_MIN, INT64_MAX),
                _require_int("source_start", item["source_start"], 0),
                _require_int("source_length", item["source_length"], 2),
            )
            if _window_sha(source) != item["source_window_sha256"]:
                raise ValueError(f"query {query_id}: source window sha256 does not match")
            if item["self_match_possible"] is not True:
                raise ValueError(f"query {query_id}: source window is present, so self_match_possible is true")
    _check_search_subset(document, source_store)
    for entry in document["compatible_datasets"]:
        _check_compatible(root, entry, queries, source_store)
    return document


def _load_query_file(root: Path, item: dict[str, object]) -> np.ndarray:
    relative = str(item["query_path"])
    path = _guard(root, relative)
    if not path.is_file():
        raise ValueError(f"query file does not exist: {relative}")
    if _sha256_file(path) != item["query_sha256"]:
        raise ValueError(f"query sha256 does not match: {relative}")
    loaded = np.load(path, allow_pickle=False)
    if not isinstance(loaded, np.ndarray) or loaded.dtype != np.float64 or loaded.ndim != 1:
        raise ValueError(f"query file must be a 1-d float64 array: {relative}")
    if loaded.shape[0] != item["query_length"] or not np.isfinite(loaded).all():
        raise ValueError(f"query length or values are invalid: {relative}")
    return loaded


def _check_search_subset(document: dict[str, object], store: SeriesStore) -> None:
    series_ids = document["search_series_ids"]
    if series_ids is None:
        return
    if type(series_ids) is not list or any(isinstance(item, bool) or not isinstance(item, int) for item in series_ids):
        raise ValueError("search_series_ids must be a list of integers or null")
    if len(series_ids) != len(set(series_ids)):
        raise ValueError("search_series_ids contains a duplicate")
    order = [record.id for record in store]
    positions = []
    for series_id in series_ids:
        if series_id not in order:
            raise ValueError(f"search series {series_id} is not in the source store")
        positions.append(order.index(series_id))
    if positions != sorted(positions):
        raise ValueError("search_series_ids must follow the source store order")
    records = _series_map(store)
    total = 0
    for series_id in series_ids:
        total += len(records[series_id].values)
    if document["search_point_count"] != total:
        raise ValueError("search_point_count does not match the selected series")
    if total > 128:
        raise ValueError("smoke search subset exceeds 128 points")


def _check_compatible(
    root: Path,
    entry: object,
    queries: list[dict[str, object]],
    source_store: SeriesStore,
) -> None:
    if type(entry) is not dict:
        raise ValueError("compatible dataset entry must be an object")
    unknown = sorted(set(entry) - set(_COMPAT_FIELDS))
    if unknown:
        raise ValueError("unknown compatibility fields: " + ", ".join(unknown))
    path = _guard(root, str(entry["manifest_path"]))
    if _sha256_file(path) != entry["manifest_sha256"]:
        raise ValueError("compatible manifest sha256 does not match")
    document = json.loads(path.read_text(encoding="utf-8"))
    if document["dataset_id"] != entry["dataset_id"] or document["version"] != entry["version"]:
        raise ValueError("compatible dataset identity does not match")
    if document["processed_sha256"] != entry["processed_sha256"]:
        raise ValueError("compatible processed_sha256 does not match")
    if document["total_points"] != entry["point_count"]:
        raise ValueError("compatible point_count does not match")
    rows = entry["queries"]
    if type(rows) is not list or len(rows) != len(queries):
        raise ValueError("compatibility rows do not match the query list")
    target = _series_map(load_store(path))
    by_id = {int(item["query_id"]): item for item in queries}
    for row in rows:
        if type(row) is not dict:
            raise ValueError("compatibility row must be an object")
        query_id = _require_int("query_id", row["query_id"], 1)
        claimed = row["self_match_possible"]
        if not isinstance(claimed, bool):
            raise ValueError("self_match_possible must be a boolean")
        item = by_id[query_id]
        if item.get("generation") == "paired_ar1":
            if claimed is not False:
                raise ValueError(f"query {query_id}: paired_ar1 query is not a stored source window")
            continue
        source = _take_window(
            source_store,
            int(item["source_series_id"]),
            int(item["source_start"]),
            int(item["source_length"]),
        )
        record = target.get(int(item["source_series_id"]))
        actual = False
        if record is not None and int(item["source_start"]) + len(source) <= len(record.values):
            actual = bool(
                np.array_equal(
                    source,
                    record.values[int(item["source_start"]) : int(item["source_start"]) + len(source)],
                )
            )
        if actual != claimed:
            raise ValueError(f"query {query_id}: recorded target self-match does not match the stored window")


def publish_fixed_queries(
    root: Path,
    *,
    source_manifest: Path,
    queries: list[dict[str, object]],
    out_relative: str,
    workload_id: str,
    purpose: str,
    search_length_range: list[int] | None,
    search_series_ids: list[int] | None,
    notes: str,
) -> dict[str, object]:
    """Publish explicitly chosen queries. This path does not sample candidates."""
    source_relative = _relative_manifest(source_manifest)
    source_document = json.loads(source_manifest.read_text(encoding="utf-8"))
    store = load_store(source_manifest)
    relative_dir = out_relative.replace("\\", "/").rstrip("/")
    drafted: list[tuple[dict[str, object], bytes]] = []
    windows: dict[int, np.ndarray] = {}
    for item in queries:
        source = _take_window(store, int(item["source_series_id"]), int(item["source_start"]), int(item["source_length"]))
        array = np.ascontiguousarray(item["values"], dtype=np.float64)
        record, payload = _query_record(
            int(item["query_id"]),
            str(item["role"]),
            bool(item["e0"]),
            int(item["source_series_id"]),
            int(item["source_start"]),
            int(item["source_length"]),
            source,
            array,
            float(item["noise_ratio"]),
            float(item["noise_std"]),
            None if item["noise_seed"] is None else int(item["noise_seed"]),
            relative_dir,
        )
        drafted.append((record, payload))
        windows[int(item["query_id"])] = source
    point_count = None
    if search_series_ids is not None:
        records = _series_map(store)
        point_count = sum(len(records[series_id].values) for series_id in search_series_ids)
    document = _base_document(
        workload_id=workload_id,
        purpose=purpose,
        mode="fixed",
        dataset_id=str(source_document["dataset_id"]),
        source_dataset_version=str(source_document["version"]),
        source_manifest_path=source_relative,
        source_manifest_sha256=_sha256_file(source_manifest),
        source_processed_sha256=str(source_document["processed_sha256"]),
        source_length_range=None,
        search_length_range=search_length_range,
        master_seed=None,
        query_length=None,
        noise_ratio=None,
        sampling=SAMPLING_EXPLICIT,
        queries=[item for item, _payload in drafted],
        compatible=[_compatibility([item for item, _payload in drafted], windows, source_manifest, "source")],
        search_series_ids=search_series_ids,
        search_point_count=point_count,
        notes=notes,
        root=root,
    )
    return _publish_document(root, relative_dir, document, drafted)


def make_tiny_smoke(root: Path, source_manifest: Path) -> dict[str, object]:
    """Five E0 queries plus one length-47 correctness query from tiny series."""
    store = load_store(source_manifest)
    records = _series_map(store)
    chosen = (
        ("constant", True, 1, 0, 4, records[1].values[:4]),
        ("nondivisible", True, 20, 0, 8, scale_uniform(records[20].values[:8], 5)),
        ("shorter-than-range", True, 12, 0, 2, records[12].values[:2]),
        ("longer-than-range", True, 4, 0, 16, records[4].values[:16]),
        ("motif", True, 20, 0, 8, records[20].values[:8]),
        ("length-47", False, 4, 0, 32, scale_uniform(records[4].values[:32], 47)),
    )
    queries = []
    for query_id, (role, e0, series_id, start, length, values) in enumerate(chosen, start=1):
        queries.append(
            {
                "query_id": query_id,
                "role": role,
                "e0": e0,
                "source_series_id": series_id,
                "source_start": start,
                "source_length": length,
                "values": values,
                "noise_ratio": 0.0,
                "noise_std": 0.0,
                "noise_seed": None,
            }
        )
    return publish_fixed_queries(
        root,
        source_manifest=source_manifest,
        queries=queries,
        out_relative="data/queries/tiny_smoke",
        workload_id="tiny_smoke",
        purpose="smoke",
        search_length_range=[3, 9],
        search_series_ids=[1, 4, 12, 13, 20],
        notes=(
            "E0 uses the five queries with e0=true on series 1, 4, 12, 13, and 20. "
            "Their stored lengths sum to 120, which is at most 128. "
            "The length-47 query is a correctness fixture and is not part of the E0 timing set or any core workload. "
            "Queries are explicit, not a uniform sample. Source windows outside LengthRange(3, 9) remain legal."
        ),
    )
