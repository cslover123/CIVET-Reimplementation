"""Benchmark supervisor, ground-truth cache, and raw result writer.

Workers are separate processes. This module does not change distance, bounds,
indexes, or search. Certified pruning may be requested; the runtime certificate
is read from ``environment_certified`` and is not patched.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import platform
import queue
import statistics
import struct
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import numpy as np
import psutil

from civet.bench_worker import describe_built_index, store_fingerprint
from civet.bounds import environment_certified
from civet.data import candidate_count, load_store
from civet.types import IndexConfig, LengthRange, SearchConfig, SeriesStore
from civet.workload import _sha256_file, _window_sha, load_workload

CODE_ROOT = Path(__file__).resolve().parents[2]
TIE_POLICY = "Match.key=(distance,series_id,start,length); strict ascending; no rounding"
PRODUCTION_PRUNING = "DISABLED_UNCERTIFIED_ENVIRONMENT"
QUERY_COLUMNS = (
    "experiment_id", "attempt_id", "timestamp_utc", "git_commit", "algorithm_version", "method",
    "dataset_id", "dataset_hash", "n_total", "series_count", "query_id", "query_hash", "seed", "repeat",
    "lo", "hi", "query_length", "k", "m", "W", "H", "ws", "sax_bits", "leaf_capacity", "max_visit",
    "build_id", "query_ms", "prepare_query_ms", "search_ms", "peak_rss_bytes", "index_bytes",
    "total_candidates", "exact_evaluated", "pruned_pair", "pruned_block", "pruned_env", "pruned_node",
    "pruned_start", "pruned_total", "pruning_ratio", "visited_nodes", "visited_leaves", "visited_envelopes",
    "bound_calls", "uncertified_fallbacks", "correctness_status", "is_exact", "status", "timeout", "reason",
    "workload_sha256", "dataset_manifest_sha256", "actual_search_store_fingerprint",
    "certified_pruning_requested", "runtime_certified_at_start", "production_pruning_status",
    "source_window_present", "source_candidate_eligible", "source_candidate_in_topk",
    "seed_exact_evaluated", "refinement_exact_evaluated", "reference_cache_hit", "timed_entry", "timing_set",
)
BUILD_COLUMNS = (
    "build_id", "config_sha256", "dataset_id", "method", "attempt_id", "seed", "repeat",
    "build_ms", "load_ms", "jit_warmup_ms", "C", "B", "E", "V", "index_bytes",
    "temporary_array_bytes_est", "rss_before", "rss_peak", "rss_after", "rss_worker_peak",
    "status", "reason", "worker_status", "worker_reason",
)
MATCH_COLUMNS = (
    "experiment_id", "attempt_id", "build_id", "query_id", "k", "method", "repeat", "rank",
    "distance_hex", "series_id", "start", "length", "canonical_match_hash",
)
_CONFIG_FIELDS = (
    "schema_version", "experiment", "dataset_manifest", "dataset_manifest_sha256", "processed_sha256",
    "workload_manifest", "workload_manifest_sha256", "workload_sha256", "query_ids", "extra_query_ids",
    "search_series_ids", "lengths", "index", "search", "methods", "repeats", "threads", "seed",
    "query_timeout_s", "build_timeout_s", "worker_timeout_s", "rss_soft_bytes", "rss_hard_bytes",
    "available_ram_min_bytes", "available_ram_soft_bytes", "available_ram_hard_bytes",
    "candidate_cap", "disk_free_min_bytes", "oracle_check", "n_limit",
)
_METHODS = ("exhaustive", "pair", "block", "envelope", "usi")
_NOT_APPLICABLE = {
    "exhaustive": {"visited_nodes", "visited_leaves", "visited_envelopes", "bound_calls", "index_bytes"},
    "pair": {"visited_nodes", "visited_leaves", "visited_envelopes"},
    "block": {"visited_nodes", "visited_leaves", "visited_envelopes"},
    "envelope": {"visited_nodes", "visited_leaves"},
    "usi": set(),
}


class BenchFailure(RuntimeError):
    """A correctness failure. Earlier rows stay on disk."""


def index_bytes(index: object) -> dict[str, int | None]:
    """Logical nbytes of one built index. Shared envelope bytes are counted once."""
    method = getattr(index, "method", None)
    if method not in {"pair", "block", "envelope", "usi"}:
        raise ValueError("index_bytes expects a pair, block, envelope, or usi index")
    return describe_built_index(str(method), index)


def measure_peak(pid: int) -> dict[str, object]:
    """One sampled RSS of a process and its recursive children, with pid de-duplication."""
    total, pids, failures = _tree_rss([pid])
    return {"pid": pid, "rss_bytes": total, "pids": pids, "sampled": True, "sample_failures": failures}


def _require_int(name: str, value: object, lo: int, hi: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if value < lo or (hi is not None and value > hi):
        raise ValueError(f"{name} is outside its legal range")
    return value


def _hex64(name: str, value: object) -> str:
    if type(value) is not str or len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
        raise ValueError(f"{name} must be 64 lowercase hexadecimal characters")
    return value


def load_config(path: Path) -> dict[str, object]:
    """Read one strict benchmark config. Unknown fields are rejected."""
    document = json.loads(path.read_text(encoding="utf-8"))
    if type(document) is not dict:
        raise ValueError("config must be an object")
    unknown = sorted(set(document) - set(_CONFIG_FIELDS))
    if unknown:
        raise ValueError("unknown config fields: " + ", ".join(unknown))
    missing = [name for name in _CONFIG_FIELDS if name not in document]
    if missing:
        raise ValueError("missing config fields: " + ", ".join(missing))
    _require_int("schema_version", document["schema_version"], 1, 1)
    if type(document["experiment"]) is not str or not document["experiment"]:
        raise ValueError("experiment must be a name")
    for name in ("dataset_manifest", "workload_manifest"):
        if type(document[name]) is not str or document[name].startswith("/") or ".." in Path(document[name]).parts:
            raise ValueError(f"{name} must be a project-relative path")
    _hex64("dataset_manifest_sha256", document["dataset_manifest_sha256"])
    _hex64("processed_sha256", document["processed_sha256"])
    _hex64("workload_manifest_sha256", document["workload_manifest_sha256"])
    _hex64("workload_sha256", document["workload_sha256"])
    if document["n_limit"] is not None:
        _require_int("n_limit", document["n_limit"], 1)
    if type(document["oracle_check"]) is not bool:
        raise ValueError("oracle_check must be a boolean")
    search = document["search"]
    if type(search) is not dict or search.get("enhanced_filter") is not False:
        raise ValueError("enhanced_filter must be false")
    _require_int("threads", document["threads"], 1, 1)
    _require_int("repeats", document["repeats"], 1)
    _require_int("seed", document["seed"], 0)
    for name in (
        "query_timeout_s", "build_timeout_s", "worker_timeout_s", "rss_soft_bytes", "rss_hard_bytes",
        "available_ram_min_bytes", "available_ram_soft_bytes", "available_ram_hard_bytes",
        "candidate_cap", "disk_free_min_bytes",
    ):
        _require_int(name, document[name], 1)
    if document["rss_soft_bytes"] > document["rss_hard_bytes"]:
        raise ValueError("rss soft limit is above the hard limit")
    methods = document["methods"]
    if type(methods) is not list or not methods or any(item not in _METHODS for item in methods):
        raise ValueError("methods must list exhaustive, pair, block, envelope, or usi")
    if len(methods) != len(set(methods)):
        raise ValueError("methods must be unique")
    query_ids = _id_list("query_ids", document["query_ids"])
    extra_ids = _id_list("extra_query_ids", document["extra_query_ids"])
    if not query_ids:
        raise ValueError("query_ids must be non-empty")
    if set(query_ids) & set(extra_ids):
        raise ValueError("query_ids and extra_query_ids overlap")
    series_ids = document["search_series_ids"]
    if series_ids is not None:
        if type(series_ids) is not list:
            raise ValueError("search_series_ids must be a list or null")
        parsed = [_require_int("search_series_ids", item, -2**63, 2**63 - 1) for item in series_ids]
        if len(parsed) != len(set(parsed)):
            raise ValueError("search_series_ids contains a duplicate")
    _validate_nested(document)
    return document


def _id_list(name: str, value: object) -> list[int]:
    if type(value) is not list:
        raise ValueError(f"{name} must be a list")
    parsed = [_require_int(name, item, 1) for item in value]
    if len(parsed) != len(set(parsed)):
        raise ValueError(f"{name} contains a duplicate")
    return parsed


def _validate_nested(document: dict[str, object]) -> None:
    lengths = document["lengths"]
    index = document["index"]
    search = document["search"]
    if type(lengths) is not dict or set(lengths) != {"lo", "hi"}:
        raise ValueError("lengths schema is invalid")
    if type(index) is not dict or set(index) != {"m", "W", "H", "ws", "sax_bits", "leaf_capacity"}:
        raise ValueError("index schema is invalid")
    if type(search) is not dict or set(search) != {"k", "max_visit", "certified_pruning", "enhanced_filter"}:
        raise ValueError("search schema is invalid")
    lo = _require_int("lo", lengths["lo"], 2, 512)
    hi = _require_int("hi", lengths["hi"], 2, 512)
    if lo > hi:
        raise ValueError("length range is reversed")
    for name in ("m", "W", "H", "ws", "sax_bits", "leaf_capacity"):
        _require_int(name, index[name], 1)
    IndexConfig(
        LengthRange(lo, hi),
        m=int(index["m"]),
        W=int(index["W"]),
        H=int(index["H"]),
        ws=int(index["ws"]),
        sax_bits=int(index["sax_bits"]),
        leaf_capacity=int(index["leaf_capacity"]),
    )
    if type(search["certified_pruning"]) is not bool or search["enhanced_filter"] is not False:
        raise ValueError("search flags are invalid")
    k_values = search["k"]
    if type(k_values) is not list or not k_values:
        raise ValueError("search.k must be a non-empty list")
    parsed = [_require_int("k", item, 1) for item in k_values]
    if len(parsed) != len(set(parsed)):
        raise ValueError("search.k contains a duplicate")
    if search["max_visit"] is not None:
        _require_int("max_visit", search["max_visit"], 0)
    for method in document["methods"]:
        if method == "exhaustive":
            continue
        SearchConfig(
            k=parsed[0],
            max_visit=None if search["max_visit"] is None else int(search["max_visit"]),
            method=str(method),
            certified_pruning=bool(search["certified_pruning"]),
            enhanced_filter=False,
        )


def _project_file(root: Path, relative: str) -> Path:
    if type(relative) is not str or relative.startswith(("/", "\\")) or ".." in Path(relative).parts:
        raise ValueError(f"path escapes the project: {relative}")
    path = root.joinpath(*Path(relative).parts)
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError(f"path escapes the project: {relative}")
    if not resolved.is_file():
        raise ValueError(f"missing file: {relative}")
    return resolved


def bind_inputs(root: Path, config: dict[str, object]) -> dict[str, object]:
    """Check published identities and build the actual search store."""
    dataset_path = _project_file(root, str(config["dataset_manifest"]))
    workload_path = _project_file(root, str(config["workload_manifest"]))
    if _sha256_file(dataset_path) != config["dataset_manifest_sha256"]:
        raise ValueError("dataset manifest sha256 does not match the config")
    if _sha256_file(workload_path) != config["workload_manifest_sha256"]:
        raise ValueError("workload manifest file sha256 does not match the config")
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    if dataset["processed_sha256"] != config["processed_sha256"]:
        raise ValueError("processed_sha256 does not match the config")
    if config["n_limit"] is not None and int(config["n_limit"]) != int(dataset["total_points"]):
        raise ValueError("n_limit must name an existing manifest of that size; this phase does not truncate a store")
    workload = load_workload(workload_path)
    if workload["workload_sha256"] != config["workload_sha256"]:
        raise ValueError("workload_sha256 does not match the config")
    if workload["dataset_id"] != dataset["dataset_id"]:
        raise ValueError("workload dataset_id does not match the dataset manifest")
    compatible = [
        entry
        for entry in workload["compatible_datasets"]
        if entry["dataset_id"] == dataset["dataset_id"] and entry["version"] == dataset["version"]
    ]
    if len(compatible) != 1:
        raise ValueError("dataset version is not declared once in the workload compatibility table")
    full = load_store(dataset_path)
    series_ids = config["search_series_ids"]
    if series_ids is None:
        store = full
    else:
        if type(series_ids) is not list:
            raise ValueError("search_series_ids must be a list or null")
        wanted = [_require_int("search_series_ids", item, -2**63, 2**63 - 1) for item in series_ids]
        records = tuple(record for record in full if record.id in set(wanted))
        if [record.id for record in records] != wanted:
            raise ValueError("search_series_ids are not an ordered subset")
        store = SeriesStore(records)
    lengths = config["lengths"]
    lo = _require_int("lo", lengths["lo"], 2, 512)
    hi = _require_int("hi", lengths["hi"], 2, 512)
    if lo > hi:
        raise ValueError("length range is reversed")
    length_range = LengthRange(lo, hi)
    index = config["index"]
    search = config["search"]
    if search.get("enhanced_filter") is not False:
        raise ValueError("enhanced_filter must be false")
    k_values = search.get("k")
    if type(k_values) is not list or not k_values:
        raise ValueError("search.k must be a non-empty list")
    ks = [_require_int("k", item, 1) for item in k_values]
    by_id = {int(item["query_id"]): item for item in workload["queries"]}
    selected = []
    for query_id in list(config["query_ids"]) + list(config["extra_query_ids"]):
        number = _require_int("query_id", query_id, 1)
        if number not in by_id:
            raise ValueError(f"query {number} is not in the workload")
        item = by_id[number]
        if _sha256_file(root / str(item["query_path"])) != item["query_sha256"]:
            raise ValueError(f"query {number} file sha256 does not match the workload")
        selected.append(item)
    timing_ids = {int(item) for item in config["query_ids"]}
    total = candidate_count(store, length_range)
    if total > int(config["candidate_cap"]):
        raise ValueError(f"candidate count {total} exceeds the cap")
    return {
        "dataset": dataset,
        "dataset_path": dataset_path,
        "workload": workload,
        "store": store,
        "lengths": length_range,
        "queries": selected,
        "timing_ids": timing_ids,
        "k_values": ks,
        "candidate_count": total,
        "store_fingerprint": store_fingerprint(store),
        "max_visit": None if search.get("max_visit") is None else _require_int("max_visit", search["max_visit"], 0),
        "certified_pruning": search.get("certified_pruning") is True,
    }


def _source_tree_sha(root: Path) -> str:
    hasher = hashlib.sha256()
    for path in sorted((root / "src" / "civet").glob("*.py")):
        hasher.update(path.relative_to(root).as_posix().encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(path.read_bytes())
        hasher.update(b"\0")
    return hasher.hexdigest()


def _git_identity(root: Path) -> dict[str, str | None]:
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        completed = None
    tree = _source_tree_sha(root)
    if completed is None:
        return {"git_commit": None, "repository_status": "GIT_CHECK_FAILED", "dirty": None, "source_tree_sha256": tree}
    if completed.returncode != 0:
        return {"git_commit": None, "repository_status": "NO_INITIAL_COMMIT", "dirty": None, "source_tree_sha256": tree}
    try:
        status = subprocess.run(["git", "status", "--porcelain"], cwd=root, check=False, capture_output=True, text=True)
    except OSError:
        status = None
    if status is None or status.returncode != 0:
        return {"git_commit": completed.stdout.strip(), "repository_status": "GIT_CHECK_FAILED", "dirty": None, "source_tree_sha256": tree}
    dirty = bool(status.stdout.strip())
    return {
        "git_commit": completed.stdout.strip(),
        "repository_status": "DIRTY" if dirty else "CLEAN",
        "dirty": dirty,
        "source_tree_sha256": tree,
    }


def _runtime_identity() -> str:
    import numba

    return f"python={sys.version.split()[0]}|numpy={np.__version__}|numba={numba.__version__}"


def _reference_key(bound: dict[str, object], query: dict[str, object], k: int, root: Path) -> dict[str, object]:
    del root
    import llvmlite
    import llvmlite.binding as binding

    folder = Path(__file__).resolve().parent
    lengths: LengthRange = bound["lengths"]
    llvm = ".".join(str(part) for part in binding.llvm_version_info)
    return {
        "reference_cache_schema": 2,
        "reference_algorithm_version": f"exhaustive_search:{_sha256_file(folder / 'baseline.py')}",
        "reference_source_fingerprint": _sha256_file(folder / "distance.py"),
        "reference_worker_fingerprint": _sha256_file(folder / "bench_worker.py"),
        "runtime_identity": _runtime_identity(),
        "os": sys.platform,
        "cpu_arch": platform.machine(),
        "llvmlite": llvmlite.__version__,
        "llvm": llvm,
        "runtime_certified": environment_certified() is True,
        "dataset_manifest_sha256": bound["config"]["dataset_manifest_sha256"],
        "processed_sha256": bound["config"]["processed_sha256"],
        "dataset_version": bound["dataset"]["version"],
        "actual_search_store_fingerprint": bound["store_fingerprint"],
        "query_sha256": query["query_sha256"],
        "lo": lengths.lo,
        "hi": lengths.hi,
        "k": k,
        "canonical_distance_and_tie_policy": TIE_POLICY,
    }


def _digest(key: dict[str, object]) -> str:
    raw = json.dumps(key, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _match_hash(rows: list[dict[str, object]]) -> str:
    hasher = hashlib.sha256()
    for row in rows:
        hasher.update(
            struct.pack(
                "<dqqq",
                float.fromhex(str(row["distance_hex"])),
                int(row["series_id"]),
                int(row["start"]),
                int(row["length"]),
            )
        )
    return hasher.hexdigest()


def _rows_from_result(result) -> list[dict[str, object]]:
    return [
        {
            "distance_hex": float(item.distance).hex(),
            "series_id": int(item.series_id),
            "start": int(item.start),
            "length": int(item.length),
        }
        for item in result.matches
    ]


def _strict_int(name: str, value: object) -> int:
    if type(value) is not int:
        raise ValueError(f"{name} must be an integer")
    return value


def _distance_of(row: dict[str, object]) -> float:
    text = row.get("distance_hex")
    if type(text) is not str:
        raise ValueError("distance_hex must be a string")
    value = float.fromhex(text)
    if not math.isfinite(value) or value < 0.0:
        raise ValueError("distance must be finite and non-negative")
    return value


def _row_key(row: dict[str, object]) -> tuple[float, int, int, int]:
    return (
        _distance_of(row),
        _strict_int("series_id", row.get("series_id")),
        _strict_int("start", row.get("start")),
        _strict_int("length", row.get("length")),
    )


def _legal(store: SeriesStore, lengths: LengthRange, row: dict[str, object]) -> bool:
    _distance, series_id, start, length = _row_key(row)
    record = next((item for item in store if item.id == series_id), None)
    if record is None or length < lengths.lo or length > lengths.hi:
        return False
    return 0 <= start and start + length <= len(record.values)


def _ordered(rows: list[dict[str, object]]) -> bool:
    previous = None
    seen: set[tuple[int, int, int]] = set()
    for row in rows:
        key = _row_key(row)
        identity = key[1:]
        if identity in seen or (previous is not None and not key > previous):
            return False
        seen.add(identity)
        previous = key
    return True


def _verify_reference(document: dict[str, object], store: SeriesStore, lengths: LengthRange, k: int, key: dict[str, object], path: Path) -> list[dict[str, object]]:
    if type(document.get("key")) is not dict or document["key"] != key:
        raise ValueError("reference key does not match the request")
    if path.stem != _digest(document["key"]):
        raise ValueError("reference filename does not match its key")
    stored_k = _strict_int("k", document.get("k"))
    if stored_k != _strict_int("k", document["key"].get("k")) or stored_k < k:
        raise ValueError("reference k does not match")
    actual = candidate_count(store, lengths)
    claimed = _strict_int("total_candidates", document.get("total_candidates"))
    if claimed != actual:
        raise ValueError("reference candidate count does not match the store")
    rows = document.get("matches")
    if type(rows) is not list or document.get("match_hash") != _match_hash(rows):
        raise ValueError("reference match hash does not match")
    if len(rows) != min(stored_k, actual) or not _ordered(rows):
        raise ValueError("reference ranking is incomplete or unordered")
    if any(not _legal(store, lengths, row) for row in rows):
        raise ValueError("reference contains a candidate outside the search store")
    kept = rows[: min(k, actual)]
    if len(kept) != min(k, actual):
        raise ValueError("reference prefix does not cover the requested k")
    return kept


def _reference_payload(rows: list[dict[str, object]], key: dict[str, object], total: int, reference_ms: float | None, path: Path, hit: bool, derived: str | None, worker_pid: int | None, status: str) -> dict[str, object]:
    return {
        "rows": rows,
        "cache_hit": hit,
        "path": path.as_posix(),
        "reference_ms": reference_ms,
        "total_candidates": total,
        "derived_from": derived,
        "worker_pid": worker_pid,
        "status": status,
        "k": key["k"],
    }


def _read_reference(cache: Path, bound: dict[str, object], query: dict[str, object], k: int, root: Path) -> dict[str, object] | None:
    key = _reference_key(bound, query, k, root)
    path = cache / f"{_digest(key)}.json"
    if path.exists():
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            rows = _verify_reference(document, bound["store"], bound["lengths"], k, key, path)
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise ValueError("reference cache is not usable") from exc
        actual = candidate_count(bound["store"], bound["lengths"])
        return _reference_payload(rows, key, actual, None, path, True, None, None, "ok")
    return _larger_reference(cache, key, bound, k)


def ensure_reference(cache: Path, bound: dict[str, object], query: dict[str, object], k: int, root: Path) -> dict[str, object]:
    """Load a verified reference or create a new file through a supervised worker."""
    cache.mkdir(parents=True, exist_ok=True)
    found = _read_reference(cache, bound, query, k, root)
    if found is not None:
        return found
    produced = _generate_references(cache, bound, [(query, k)], root, _limits_from(bound), cache / "_worker", cache / "status.jsonl")
    return produced[(int(query["query_id"]), k)]


def _larger_reference(cache: Path, key: dict[str, object], bound: dict[str, object], k: int) -> dict[str, object] | None:
    wanted = {name: value for name, value in key.items() if name != "k"}
    actual = candidate_count(bound["store"], bound["lengths"])
    for path in sorted(cache.glob("*.json")):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            stored = document["key"]
            if type(stored) is not dict or type(stored.get("k")) is not int or stored["k"] < k:
                continue
            if {name: stored.get(name) for name in wanted} != wanted or path.stem != _digest(stored):
                continue
            rows = _verify_reference(document, bound["store"], bound["lengths"], stored["k"], stored, path)
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
            continue
        return _reference_payload(rows[: min(k, actual)], stored, actual, None, path, True, path.name, None, "ok")
    return None


def _limits_from(bound: dict[str, object]) -> dict[str, int]:
    config = bound.get("config") or {}
    return {
        "query_s": int(config.get("query_timeout_s", 60)),
        "build_s": int(config.get("build_timeout_s", 300)),
        "worker_s": int(config.get("worker_timeout_s", 1200)),
        "rss_soft": int(config.get("rss_soft_bytes", 4 * 1024**3)),
        "rss_hard": int(config.get("rss_hard_bytes", 6 * 1024**3)),
        "available_soft": int(config.get("available_ram_soft_bytes", 4 * 1024**3)),
        "available_hard": int(config.get("available_ram_hard_bytes", 3 * 1024**3)),
    }


def _blank(columns: tuple[str, ...]) -> dict[str, object]:
    return {name: None for name in columns}


def _cell(value: object) -> str:
    if value is None:
        return ""
    if value is True:
        return "true"
    if value is False:
        return "false"
    return str(value)


class _Table:
    def __init__(self, path: Path, columns: tuple[str, ...]) -> None:
        self.columns = columns
        new = not path.exists()
        self.handle = path.open("a", encoding="utf-8", newline="")
        self.writer = csv.DictWriter(self.handle, fieldnames=columns, lineterminator="\n", extrasaction="raise")
        if new or path.stat().st_size == 0:
            self.writer.writeheader()
            self._sync()

    def write(self, row: dict[str, object]) -> None:
        self.writer.writerow({name: _cell(row.get(name)) for name in self.columns})
        self._sync()

    def _sync(self) -> None:
        self.handle.flush()
        os.fsync(self.handle.fileno())

    def close(self) -> None:
        self.handle.close()


def _append_jsonl(path: Path, event: dict[str, object]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, separators=(",", ":"), default=str) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _tree_rss(pids: list[int]) -> tuple[int, list[int], int]:
    found: dict[int, psutil.Process] = {}
    failures = 0
    for pid in pids:
        try:
            root = psutil.Process(pid)
        except psutil.Error:
            failures += 1
            continue
        pending = [root]
        while pending:
            proc = pending.pop()
            if proc.pid in found:
                continue
            found[proc.pid] = proc
            try:
                pending.extend(proc.children())
            except psutil.Error:
                failures += 1
                continue
    total = 0
    alive: list[int] = []
    for pid, proc in found.items():
        try:
            total += int(proc.memory_info().rss)
            alive.append(pid)
        except psutil.Error:
            failures += 1
            continue
    return total, sorted(alive), failures


def _matching_process(pid: int, create_time: float | None) -> psutil.Process | None:
    """Return the process only when its creation time is the one we recorded."""
    if create_time is None:
        return None
    try:
        proc = psutil.Process(pid)
        if abs(float(proc.create_time()) - float(create_time)) > 0.05:
            return None
    except psutil.Error:
        return None
    return proc


def _stop_processes(identities: dict[int, float | None], launcher: subprocess.Popen[bytes] | None = None) -> list[int]:
    """Stop processes we started. A recycled PID with a different create_time is left alone."""
    if launcher is not None and launcher.poll() is None:
        launcher.terminate()
        try:
            launcher.wait(timeout=3)
        except subprocess.TimeoutExpired:
            launcher.kill()
            try:
                launcher.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
    procs: list[psutil.Process] = []
    for pid, created in identities.items():
        proc = _matching_process(pid, created)
        if proc is None:
            continue
        procs.append(proc)
        try:
            procs.extend(proc.children(recursive=True))
        except psutil.Error:
            continue
    unique = {proc.pid: proc for proc in procs}
    for proc in unique.values():
        try:
            proc.terminate()
        except psutil.Error:
            continue
    _gone, alive = psutil.wait_procs(list(unique.values()), timeout=3)
    for proc in alive:
        try:
            proc.kill()
        except psutil.Error:
            continue
    _gone, alive = psutil.wait_procs(alive, timeout=3)
    return [proc.pid for proc in alive]


def _living_processes(identities: dict[int, float | None]) -> list[int]:
    return [pid for pid, created in identities.items() if _matching_process(pid, created) is not None]


def _thread_env() -> dict[str, str]:
    env = os.environ.copy()
    for name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMBA_NUM_THREADS"):
        env[name] = "1"
    env["PYTHONPATH"] = str(CODE_ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    return env


def _formal_job_rejected(job: dict[str, object]) -> str | None:
    """Formal runs accept only a real search or reference worker."""
    if job.get("formal") is not True:
        return None
    if job.get("fault") or job.get("protocol_fault"):
        return "formal_fault_injection_rejected"
    if str(job.get("kind", "search")) not in {"search", "reference"}:
        return "formal_stand_in_rejected"
    return None


def _refused_outcome(reason: str) -> dict[str, object]:
    return {
        "status": "error",
        "reason": reason,
        "launcher_pid": None,
        "launcher_create_time": None,
        "worker_pid": None,
        "worker_create_time": None,
        "hello": None,
        "events": [],
        "samples": [],
        "sample_failures": 0,
        "sample_intervals": [],
        "soft": False,
        "leftovers": [],
        "returncode": None,
        "stderr": "",
        "rss_worker_peak": None,
    }


def execute_job(job: dict[str, object], limits: dict[str, int], run_dir: Path, status_path: Path, on_event=None) -> dict[str, object]:
    """Run one worker and enforce monotonic deadlines and RSS limits."""
    rejected = _formal_job_rejected(job)
    if rejected is not None:
        return _refused_outcome(rejected)
    run_dir.mkdir(parents=True, exist_ok=True)
    job_path = run_dir / f"job-{uuid.uuid4().hex}.json"
    job_path.write_text(json.dumps(job), encoding="utf-8")
    process = subprocess.Popen(
        [sys.executable, "-m", "civet.bench_worker", str(job_path)],
        cwd=str(CODE_ROOT),
        env=_thread_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        launcher_create_time = psutil.Process(process.pid).create_time()
    except psutil.Error:
        launcher_create_time = None
    identities: dict[int, float | None] = {process.pid: launcher_create_time}
    events: list[dict[str, object]] = []
    samples: list[dict[str, object]] = []
    failures = 0
    phase = {"name": "startup", "query_id": None, "k": None}
    watched = {"pids": [process.pid]}
    stop = threading.Event()
    hard = threading.Event()
    soft = threading.Event()
    lines: queue.Queue[str] = queue.Queue()

    def _read_stdout() -> None:
        assert process.stdout is not None
        for raw in process.stdout:
            lines.put(raw.decode("utf-8", errors="replace"))
        lines.put("")

    def _read_stderr() -> None:
        assert process.stderr is not None
        chunks: list[bytes] = []
        for raw in process.stderr:
            chunks.append(raw)
            if sum(len(item) for item in chunks) > 8192:
                chunks = chunks[-4:]
        phase["stderr"] = b"".join(chunks).decode("utf-8", errors="replace")

    def _sample() -> None:
        previous = time.perf_counter()
        while not stop.is_set():
            time.sleep(0.05)
            now = time.perf_counter()
            interval = now - previous
            previous = now
            try:
                rss, pids, tree_failures = _tree_rss(list(watched["pids"]))
                available = int(psutil.virtual_memory().available)
            except psutil.Error:
                nonlocal_failures[0] += 1
                continue
            if tree_failures:
                nonlocal_failures[0] += tree_failures
            if not pids:
                continue
            sample = {"t": now, "interval_s": interval, "rss": rss, "pids": pids, "phase": phase["name"], "query_id": phase["query_id"], "k": phase["k"], "available": available}
            samples.append(sample)
            if rss >= limits["rss_hard"] or available < limits["available_hard"]:
                hard.set()
            elif rss >= limits["rss_soft"] or available < limits["available_soft"]:
                soft.set()

    nonlocal_failures = [0]
    threads = [
        threading.Thread(target=_read_stdout, daemon=True),
        threading.Thread(target=_read_stderr, daemon=True),
        threading.Thread(target=_sample, daemon=True),
    ]
    for thread in threads:
        thread.start()
    started = time.monotonic()
    worker_deadline = started + limits["worker_s"]
    phase_deadline = None
    outcome = "ok"
    reason = ""
    launcher = process.pid
    worker_pid = None
    hello = None
    try:
        while True:
            now = time.monotonic()
            if now >= worker_deadline:
                outcome, reason = "timeout", "worker_timeout"
                break
            if phase_deadline is not None and now >= phase_deadline:
                outcome, reason = "timeout", f"{phase['name']}_timeout"
                break
            if hard.is_set():
                outcome, reason = "oom_guard", "rss_or_available_ram_hard_limit"
                break
            try:
                line = lines.get(timeout=0.05)
            except queue.Empty:
                if process.poll() is not None and lines.empty():
                    outcome, reason = "error", f"worker_exit_{process.returncode}"
                    break
                continue
            if line == "":
                if process.poll() is not None:
                    if not any(item.get("event") == "worker_done" for item in events):
                        outcome, reason = "error", f"worker_exit_{process.returncode}"
                    break
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                outcome, reason = "error", f"protocol:{exc}"
                break
            event["_received"] = time.perf_counter()
            events.append(event)
            try:
                _append_jsonl(status_path, {"source": "worker", **event})
                event["_samples"] = samples
                event["_events"] = events
                if on_event is not None:
                    on_event(event)
            except Exception as exc:
                outcome, reason = "error", f"{type(exc).__name__}: {exc}"
                break
            name = event.get("event")
            if name == "worker_hello":
                hello = event
                if job.get("formal") is True and event.get("runtime_certified") is True:
                    outcome, reason = "error", "runtime_certified_outside_scope"
                    break
                worker_pid = int(event["pid"])
                if worker_pid not in watched["pids"]:
                    watched["pids"].append(worker_pid)
                try:
                    event["create_time"] = psutil.Process(worker_pid).create_time()
                except psutil.Error:
                    event["create_time"] = None
                identities[worker_pid] = None if event["create_time"] is None else float(event["create_time"])
            elif name == "child_pid":
                child_pid = int(event["pid"])
                watched["pids"].append(child_pid)
                try:
                    identities[child_pid] = float(psutil.Process(child_pid).create_time())
                except psutil.Error:
                    identities[child_pid] = None
            elif name == "build_start":
                phase["name"] = "build"
                phase_deadline = time.monotonic() + limits["build_s"]
            elif name == "build_end":
                phase["name"] = "after_build"
                phase_deadline = None
            elif name == "query_start":
                phase["name"] = "query"
                phase["query_id"] = event.get("query_id")
                phase["k"] = event.get("k")
                phase_deadline = time.monotonic() + limits["query_s"]
            elif name == "query_end":
                phase["name"] = "between_queries"
                phase_deadline = None
            elif name == "input_identity" and job.get("formal") is True and event.get("store_fingerprint") != job.get("store_fingerprint"):
                outcome, reason = "error", "input_identity_mismatch"
                break
            elif name == "worker_done":
                if job.get("formal") is True and not any(
                    item.get("event") == "input_identity" and item.get("store_fingerprint") == job.get("store_fingerprint") for item in events
                ):
                    outcome, reason = "error", "input_identity_unconfirmed"
                    break
                outcome, reason = "ok", ""
                break
            elif name == "worker_error":
                outcome, reason = "error", str(event.get("message"))
                break
    except Exception as exc:
        outcome, reason = "error", f"{type(exc).__name__}: {exc}"
    finally:
        stop.set()
        leftovers: list[int] = []
        try:
            if outcome != "ok":
                leftovers = _stop_processes(identities, process)
            else:
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    leftovers = _stop_processes(identities, process)
                    outcome, reason = "error", "worker_did_not_exit"
                else:
                    children = {pid: created for pid, created in identities.items() if pid != process.pid}
                    leftovers = _living_processes(children)
                    if leftovers:
                        leftovers = _stop_processes(identities, process)
                        outcome, reason = "error", "worker_left_processes"
            if outcome == "ok" and (process.returncode != 0 or leftovers):
                outcome, reason = "error", f"worker_exit_{process.returncode}"
        finally:
            if process.poll() is None:
                leftovers = _stop_processes(identities, process)
                if outcome == "ok":
                    outcome, reason = "error", "worker_still_running"
            for thread in threads:
                thread.join(timeout=1)
    intervals = [float(sample["interval_s"]) for sample in samples]
    failures = nonlocal_failures[0]
    return {
        "status": outcome,
        "reason": reason,
        "launcher_pid": launcher,
        "launcher_create_time": launcher_create_time,
        "worker_pid": worker_pid,
        "worker_create_time": None if hello is None else hello.get("create_time"),
        "hello": hello,
        "events": events,
        "samples": samples,
        "sample_failures": failures,
        "sample_intervals": intervals,
        "soft": soft.is_set(),
        "leftovers": leftovers,
        "returncode": process.returncode,
        "stderr": phase.get("stderr", ""),
        "rss_worker_peak": None if not samples else max(int(sample["rss"]) for sample in samples),
    }


def _query_peak(samples: list[dict[str, object]], events: list[dict[str, object]], query_id: object, k: object) -> int | None:
    starts = [item for item in events if item.get("event") == "query_start" and item.get("query_id") == query_id and item.get("k") == k]
    ends = [item for item in events if item.get("event") == "query_end" and item.get("query_id") == query_id and item.get("k") == k]
    if not starts or not ends or "_received" not in starts[0] or "_received" not in ends[0]:
        return None
    window = [int(sample["rss"]) for sample in samples if float(starts[0]["_received"]) <= float(sample["t"]) <= float(ends[0]["_received"])]
    if not window:
        return None
    return max(window)


def _peak(samples: list[dict[str, object]], phase: str | None = None, query_id: object = None, k: object = None) -> int | None:
    chosen = []
    for sample in samples:
        if phase is not None and sample["phase"] != phase:
            continue
        if query_id is not None and sample["query_id"] != query_id:
            continue
        if k is not None and sample["k"] != k:
            continue
        chosen.append(int(sample["rss"]))
    if not chosen:
        return None
    return max(chosen)


def _provenance(query: dict[str, object], store: SeriesStore, lengths: LengthRange, rows: list[dict[str, object]]) -> dict[str, bool]:
    series_id = _strict_int("source_series_id", query["source_series_id"])
    start = _strict_int("source_start", query["source_start"])
    length = _strict_int("source_length", query["source_length"])
    record = next((item for item in store if item.id == series_id), None)
    present = False
    if record is not None and 0 <= start and start + length <= len(record.values):
        window = np.ascontiguousarray(record.values[start : start + length], dtype=np.float64)
        present = _window_sha(window) == query.get("source_window_sha256")
    eligible = present and lengths.lo <= length <= lengths.hi
    in_top = False
    for row in rows:
        try:
            _distance, row_series, row_start, row_length = _row_key(row)
        except ValueError:
            continue
        if row_series == series_id and row_start == start and row_length == length:
            in_top = True
    return {"source_window_present": present, "source_candidate_eligible": eligible, "source_candidate_in_topk": in_top}


_STAT_FIELDS = (
    "total_candidates",
    "exact_evaluated",
    "pruned_pair",
    "pruned_block",
    "pruned_env",
    "pruned_node",
    "pruned_start",
    "visited_nodes",
    "visited_leaves",
    "visited_envelopes",
    "bound_calls",
    "uncertified_fallbacks",
    "heap_updates",
    "seed_exact_evaluated",
    "refinement_exact_evaluated",
)
_PRUNE_FIELDS = ("pruned_pair", "pruned_block", "pruned_env", "pruned_node", "pruned_start")


def _count_field(stats: dict[str, object], name: str) -> int:
    value = stats.get(name)
    if type(value) is not int or value < 0:
        raise BenchFailure(f"{name} must be a non-negative integer")
    return value


def _finite_query_ms(value: object) -> float:
    if isinstance(value, bool) or type(value) not in (int, float):
        raise BenchFailure("query_ms must be a finite non-negative number")
    number = float(value)
    if not math.isfinite(number) or number < 0.0:
        raise BenchFailure("query_ms must be a finite non-negative number")
    return number


def _check_stats(stats: dict[str, object], total: int, certified_at_start: bool) -> None:
    counts = {name: _count_field(stats, name) for name in _STAT_FIELDS}
    pruned = sum(counts[name] for name in _PRUNE_FIELDS)
    exact = counts["exact_evaluated"]
    if exact + pruned != counts["total_candidates"] or counts["total_candidates"] != total:
        raise BenchFailure("candidate accounting does not match C")
    if counts["seed_exact_evaluated"] + counts["refinement_exact_evaluated"] != exact:
        raise BenchFailure("seed and refinement counts do not add up to exact_evaluated")
    if stats.get("is_exact") is not True:
        raise BenchFailure("is_exact is not true")
    if certified_at_start is not True and (exact != total or any(counts[name] != 0 for name in _PRUNE_FIELDS)):
        raise BenchFailure("uncertified runtime pruned candidates or skipped exact evaluation")


def _visible_stats(method: str, stats: dict[str, object]) -> dict[str, object]:
    hidden = _NOT_APPLICABLE[method]
    visible = dict(stats)
    for name in hidden:
        visible[name] = None
    pruned = sum(_count_field(stats, name) for name in _PRUNE_FIELDS)
    total = _count_field(stats, "total_candidates")
    visible["pruned_total"] = pruned
    visible["pruning_ratio"] = None if total == 0 else pruned / total
    return visible


def _keys(rows: list[dict[str, object]]) -> list[tuple[float, int, int, int]]:
    return [_row_key(row) for row in rows]


def _save_failure(run_dir: Path, query_id: int, k: int, reference: list, observed: list) -> None:
    folder = run_dir / "failures"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"query_{query_id}_k{k}.json").write_text(
        json.dumps({"reference": reference, "observed": observed}, indent=2) + "\n",
        encoding="utf-8",
    )


def _oracle_check(bound: dict[str, object], queries: list[dict[str, object]], k: int, root: Path) -> dict[str, int]:
    import importlib.util

    path = CODE_ROOT / "tests" / "support_sort.py"
    spec = importlib.util.spec_from_file_location("civet_bench_support_sort", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    from civet.oracle import oracle_search

    full = max(int(k), int(bound["candidate_count"]))
    for query in queries:
        array = np.load(root / str(query["query_path"]), allow_pickle=False)
        oracle = oracle_search(bound["store"], array, bound["lengths"], full)
        canonical = module.canonical_full_sort(bound["store"], array, bound["lengths"], full)
        try:
            module.assert_rankings(oracle, canonical, k)
        except AssertionError as exc:
            raise AssertionError(f"query_id={query['query_id']} k={k}") from exc
    return dict(module.DIAG)


def validate_config(config_path: Path, root: Path | None = None) -> dict[str, object]:
    """Validate a config and, for a tiny oracle request, compare K=1 rankings."""
    project = Path.cwd() if root is None else root
    config = load_config(config_path)
    bound = bind_inputs(project, config)
    bound["config"] = config
    checked = {"candidate_count": bound["candidate_count"], "queries": len(bound["queries"])}
    if config["oracle_check"] is True and sum(len(record.values) for record in bound["store"]) <= 128:
        _oracle_check(bound, bound["queries"], 1, project)
        checked["oracle"] = "pass"
    return checked


def _is_formal(path: Path) -> bool:
    parts = {part.lower() for part in path.resolve().parts}
    return "results" in parts and "formal" in parts


def _config_sha256(path: Path) -> str:
    document = load_config(path)
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _resource_snapshot(config: dict[str, object], path: Path) -> tuple[bool, int, int]:
    available = int(psutil.virtual_memory().available)
    free = int(psutil.disk_usage(str(path)).free)
    ok = available >= int(config["available_ram_min_bytes"]) and free >= int(config["disk_free_min_bytes"])
    return ok, available, free


# Planning hold: E6 about 239 s, EXT-001 minimum about 445 s, E10 about 17 s.
# It keeps a formal core run from consuming that later reserved matrix.
FORMAL_WALL_CLOCK_BUDGET_S = 4 * 60 * 60
FORMAL_RESERVED_AFTER_CORE_S = 701


def _worktree_has_unapproved_changes(root: Path, approval_path: Path) -> bool:
    """Dirty code or config fails the gate. The approval record itself is outside the commit."""
    try:
        status = subprocess.run(["git", "status", "--porcelain"], cwd=root, check=False, capture_output=True, text=True)
    except OSError:
        return True
    if status.returncode != 0:
        return True
    allowed: set[str] = set()
    try:
        allowed.add(approval_path.resolve().relative_to(root.resolve()).as_posix())
    except ValueError:
        pass
    for line in status.stdout.splitlines():
        entry = line[3:].strip().replace("\\", "/")
        if " -> " in entry:
            entry = entry.split(" -> ")[-1].strip()
        if entry in allowed:
            continue
        if any(allowed_path.startswith(entry.rstrip("/") + "/") for allowed_path in allowed):
            continue
        return True
    return False


def formal_release_status(root: Path | None = None, approval_path: Path | None = None, config_paths: list[Path] | None = None) -> dict[str, object]:
    """Compute the formal gate. A missing or mismatched approval stays closed."""
    project = CODE_ROOT if root is None else root
    git = _git_identity(project)
    reasons: list[str] = []
    path = project / "docs" / "formal_release_approval.json" if approval_path is None else approval_path
    if git["repository_status"] == "GIT_CHECK_FAILED":
        reasons.append("git_check_failed")
    if git["git_commit"] is None:
        reasons.append("no_head")
    elif _worktree_has_unapproved_changes(project, path):
        reasons.append("unapproved_worktree_changes")
    approval: dict[str, object] | None = None
    if not path.is_file():
        reasons.append("missing_approval")
    else:
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            loaded = None
        if type(loaded) is not dict or loaded.get("role") == "template":
            reasons.append("approval_is_not_a_record")
        else:
            approval = loaded
            if approval.get("test_fixture") is True and project.resolve() == CODE_ROOT.resolve():
                reasons.append("test_fixture_cannot_authorize_project")
            if approval.get("git_commit") != git["git_commit"]:
                reasons.append("commit_mismatch")
            if approval.get("source_tree_sha256") != git["source_tree_sha256"]:
                reasons.append("source_mismatch")
            lock = project / "requirements-lock.txt"
            if not lock.is_file():
                reasons.append("missing_lock")
            elif approval.get("lock_sha256") != _sha256_file(lock):
                reasons.append("lock_mismatch")
            review_mode = approval.get("review_mode", "INDEPENDENT_REVIEW")
            review = approval.get("human_review")
            review_ok = type(review) is str and bool(review.strip()) and review.strip().upper() not in {"PENDING", "TEMPLATE", "APPROVED"}
            if review_mode == "SINGLE_OWNER":
                if approval.get("independent_human_review") != "NOT_PERFORMED":
                    reasons.append("independent_review_not_recorded")
                if approval.get("owner_scope_acceptance") != "CONFIRMED":
                    reasons.append("missing_owner_scope_acceptance")
                if not review_ok:
                    reasons.append("missing_owner_scope_record")
            elif review_mode == "INDEPENDENT_REVIEW":
                if not review_ok:
                    reasons.append("missing_human_review")
            else:
                reasons.append("unknown_review_mode")
            if approval.get("scope_acceptance") != "FUNCTIONAL_NO_PRUNING":
                reasons.append("missing_scope_acceptance")
            if approval.get("api_experiment_freeze") is not True or approval.get("known_deviations_accepted") is not True:
                reasons.append("missing_experiment_freeze")
            if approval.get("runtime_certification") != "PENDING":
                reasons.append("runtime_certification_not_recorded")
            if approval.get("production_pruning") != PRODUCTION_PRUNING:
                reasons.append("production_pruning_outside_approval")
            if approval.get("no_paper_pruning_speedup_claim") is not True:
                reasons.append("missing_pruning_claim_limit")
            if environment_certified():
                reasons.append("runtime_certified_outside_scope")
            configs = approval.get("config_sha256")
            if type(configs) is not dict:
                reasons.append("missing_config_identity")
            elif config_paths:
                for config_path in config_paths:
                    try:
                        digest = _config_sha256(config_path)
                    except (OSError, ValueError, json.JSONDecodeError):
                        reasons.append("config_unreadable")
                        continue
                    try:
                        relative = config_path.resolve().relative_to(project.resolve()).as_posix()
                    except ValueError:
                        relative = config_path.name
                    if configs.get(relative) != digest and configs.get(config_path.name) != digest:
                        reasons.append("config_mismatch")
            if config_paths:
                for config_path in config_paths:
                    try:
                        document = load_config(config_path)
                    except (OSError, ValueError, json.JSONDecodeError):
                        continue
                    ok, _available, _free = _resource_snapshot(document, project)
                    if not ok:
                        reasons.append("resource_gate")
                        break
    ready = approval is not None and not reasons
    return {
        "ready": ready,
        "reasons": reasons,
        "git_commit": git["git_commit"],
        "repository_status": git["repository_status"],
        "dirty": git["dirty"],
        "source_tree_sha256": git["source_tree_sha256"],
        "human_review": None if approval is None else approval.get("human_review"),
        "review_mode": None if approval is None else approval.get("review_mode", "INDEPENDENT_REVIEW"),
        "independent_human_review": None if approval is None else approval.get("independent_human_review"),
        "owner_scope_acceptance": None if approval is None else approval.get("owner_scope_acceptance"),
        "api_freeze": "NOT_FROZEN",
        "scope_acceptance": None if approval is None else approval.get("scope_acceptance"),
        "runtime_certification": "PENDING",
        "production_pruning": PRODUCTION_PRUNING,
        "formal_directory": "OPEN" if ready else "REJECTED_UNTIL_GATE",
        "approval_path": None if not path.is_file() else str(path),
    }


def _publish_reference(cache: Path, bound: dict[str, object], key: dict[str, object], rows: list[dict[str, object]], reference_ms: float) -> dict[str, object]:
    actual = candidate_count(bound["store"], bound["lengths"])
    document = {"key": key, "k": key["k"], "total_candidates": actual, "matches": rows, "match_hash": _match_hash(rows), "derived_from": None, "reference_ms": reference_ms}
    digest = _digest(key)
    path = cache / f"{digest}.json"
    _verify_reference(document, bound["store"], bound["lengths"], key["k"], key, path)
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        kept = _verify_reference(existing, bound["store"], bound["lengths"], key["k"], key, path)
        return _reference_payload(kept, key, actual, None, path, True, None, None, "ok")
    temporary = cache / f".{digest}.{os.getpid()}.{uuid.uuid4().hex}.partial"
    temporary.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    try:
        os.link(temporary, path)
    except FileExistsError:
        existing = json.loads(path.read_text(encoding="utf-8"))
        rows = _verify_reference(existing, bound["store"], bound["lengths"], key["k"], key, path)
    finally:
        temporary.unlink(missing_ok=True)
    return _reference_payload(rows, key, actual, reference_ms, path, False, None, None, "ok")


def _accept_generated(stats: dict[str, object], total: int, certified: bool, rows: list[dict[str, object]], store: SeriesStore, lengths: LengthRange, k: int) -> None:
    if stats.get("is_exact") is not True:
        raise BenchFailure("reference is_exact is not true")
    _check_stats(stats, total, certified)
    if len(rows) != min(k, total) or not _ordered(rows) or any(not _legal(store, lengths, row) for row in rows):
        raise BenchFailure("reference result failed identity checks")


def _generate_references(cache: Path, bound: dict[str, object], pairs: list[tuple[dict[str, object], int]], root: Path, limits: dict[str, int], run_dir: Path, status_path: Path, gate: dict[str, object] | None = None, scale_rank: int = 0, formal: bool = False) -> dict[tuple[int, int], dict[str, object]]:
    """Generate missing references in one supervised worker. Cached files are not replaced."""
    cache.mkdir(parents=True, exist_ok=True)
    ready: dict[tuple[int, int], dict[str, object]] = {}
    missing: dict[int, list[int]] = {}
    queries: dict[int, dict[str, object]] = {}
    for query, k in pairs:
        query_id = int(query["query_id"])
        queries[query_id] = query
        found = _read_reference(cache, bound, query, k, root)
        if found is not None:
            ready[(query_id, k)] = found
        else:
            missing.setdefault(query_id, []).append(k)
    if not missing:
        return ready
    generate = [(queries[query_id], max(values)) for query_id, values in missing.items()]
    job_queries = [
        {"query_id": int(query["query_id"]), "path": query["query_path"], "sha256": query["query_sha256"], "k": k}
        for query, k in generate
    ]
    job = {
        "kind": "reference",
        "root": str(root.resolve()),
        "dataset_manifest": bound["config"]["dataset_manifest"],
        "dataset_manifest_sha256": bound["config"]["dataset_manifest_sha256"],
        "processed_sha256": bound["config"]["processed_sha256"],
        "store_fingerprint": bound["store_fingerprint"],
        "search_series_ids": bound["config"]["search_series_ids"],
        "queries": job_queries,
        "lo": bound["lengths"].lo,
        "hi": bound["lengths"].hi,
        "formal": formal,
    }
    certified = {"value": False}
    identified = {"value": False}
    expected = {(int(query["query_id"]), k) for query, k in generate}
    seen: set[tuple[int, int]] = set()
    pending: dict[tuple[int, int], tuple[dict[str, object], list[dict[str, object]], float]] = {}

    def _on_event(event: dict[str, object]) -> None:
        if event.get("event") == "worker_hello":
            certified["value"] = event.get("runtime_certified") is True
        if event.get("event") == "input_identity" and event.get("store_fingerprint") == bound["store_fingerprint"]:
            identified["value"] = True
        if event.get("event") != "query_end":
            return
        if not identified["value"]:
            raise BenchFailure("reference result arrived before input_identity")
        query_id = _strict_int("query_id", event.get("query_id"))
        k = _strict_int("k", event.get("k"))
        key_id = (query_id, k)
        if key_id not in expected or key_id in seen:
            raise BenchFailure(f"unexpected or duplicate reference result {query_id} k={k}")
        seen.add(key_id)
        query = queries[query_id]
        key = _reference_key(bound, query, k, root)
        rows = event["matches"]
        if type(rows) is not list:
            raise BenchFailure("reference matches are not a list")
        actual = candidate_count(bound["store"], bound["lengths"])
        _accept_generated(event["stats"], actual, certified["value"], rows, bound["store"], bound["lengths"], k)
        pending[key_id] = (key, rows, _finite_query_ms(event.get("query_ms")))

    outcome = execute_job(job, limits, run_dir, status_path, _on_event)
    _append_rss(status_path, outcome)
    if gate is not None and outcome["soft"] and "soft_rank" not in gate:
        gate["soft_rank"] = scale_rank
        _append_jsonl(status_path, {"event": "reference_gate", "soft": True, "status": outcome["status"], "reason": "rss_soft_limit"})
    if gate is not None and (outcome["status"] == "oom_guard" or outcome["leftovers"]):
        gate["stop"] = True
        _append_jsonl(status_path, {"event": "reference_gate", "hard": True, "status": outcome["status"], "reason": outcome["reason"]})
    confirmed = identified["value"] and any(
        item.get("event") == "input_identity" and item.get("store_fingerprint") == bound["store_fingerprint"]
        for item in outcome["events"]
    )
    if outcome["status"] != "ok" or outcome["returncode"] != 0 or outcome["leftovers"] or not confirmed:
        raise BenchFailure(outcome["reason"] or "reference worker failed")
    written: dict[tuple[int, int], dict[str, object]] = {}
    for query_id, k in pending:
        key, rows, reference_ms = pending[(query_id, k)]
        written[(query_id, k)] = _publish_reference(cache, bound, key, rows, reference_ms)
    for query_id, values in missing.items():
        top = max(values)
        if (query_id, top) not in written:
            raise BenchFailure(f"reference query {query_id} k={top} was not produced")
        produced = written[(query_id, top)]
        produced["worker_pid"] = outcome["worker_pid"]
        produced["rss_worker_peak"] = outcome["rss_worker_peak"]
        ready[(query_id, top)] = produced
        for k in values:
            if k == top:
                continue
            found = _read_reference(cache, bound, queries[query_id], k, root)
            if found is None:
                raise BenchFailure(f"reference query {query_id} k={k} could not be derived")
            found["worker_pid"] = outcome["worker_pid"]
            ready[(query_id, k)] = found
    return ready


def run_experiment(config_path: Path, out: Path, root: Path | None = None, gate: dict[str, object] | None = None, scale_rank: int = 0) -> int:
    """Run one config into a new directory under ``out`` and return a process status."""
    project = Path.cwd() if root is None else root
    if _is_formal(out):
        release = formal_release_status(project, config_paths=[config_path])
        if not release["ready"]:
            raise ValueError("formal release gate rejected: " + ",".join(str(item) for item in release["reasons"]))
    if gate is not None and gate.get("stop"):
        _note_skip(out, "stopped_after_previous_failure")
        return 2
    if gate is not None and gate.get("soft_rank") is not None and scale_rank > int(gate["soft_rank"]):
        _note_skip(out, "rss_soft_limit")
        return 2
    config = load_config(config_path)
    formal = _is_formal(out)
    budget_track: dict[str, object] | None = None
    if formal:
        ledger = _read_formal_ledger(out)
        released = [str(item) for item in ledger["released"]]
        reserve_key = _reserve_key(config.get("experiment"))
        trial = list(released)
        if reserve_key is not None and reserve_key not in trial:
            trial.append(reserve_key)
        reserve = _active_reserve(trial)
        consumed0 = float(ledger["consumed_s"])
        if consumed0 + reserve >= float(FORMAL_WALL_CLOCK_BUDGET_S):
            _note_skip(out, "wall_clock_budget")
            if gate is not None:
                gate["stop"] = True
            return 2
        _write_formal_ledger(out, consumed0, trial)
        budget_track = {"consumed0": consumed0, "started": time.monotonic(), "released": trial, "reserve": reserve}

    def _persist_budget() -> None:
        if budget_track is None:
            return
        elapsed = time.monotonic() - float(budget_track["started"])
        _write_formal_ledger(out, float(budget_track["consumed0"]) + elapsed, list(budget_track["released"]))

    def _worker_limits(base: dict[str, int]) -> dict[str, float] | None:
        if budget_track is None:
            return {name: float(value) for name, value in base.items()}
        elapsed = time.monotonic() - float(budget_track["started"])
        remaining = float(FORMAL_WALL_CLOCK_BUDGET_S) - float(budget_track["consumed0"]) - elapsed - float(budget_track["reserve"])
        if remaining < 1.0:
            return None
        capped = {name: float(value) for name, value in base.items()}
        capped["worker_s"] = min(float(base["worker_s"]), remaining)
        return capped

    canonical = json.dumps(config, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    config_sha = hashlib.sha256(canonical).hexdigest()
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    run_id = f"{stamp}_{config_sha[:8]}_{uuid.uuid4().hex[:8]}"
    run_dir = out / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    status_path = run_dir / "status.jsonl"
    git = _git_identity(CODE_ROOT)
    tree = _source_tree_sha(CODE_ROOT)
    environment = {
        "run_id": run_id,
        "os": sys.platform,
        "platform": sys.platform,
        "cpu_logical": psutil.cpu_count(logical=True),
        "cpu_physical": psutil.cpu_count(logical=False),
        "ram_bytes": int(psutil.virtual_memory().total),
        "available_ram_bytes": int(psutil.virtual_memory().available),
        "python": sys.version,
        "numpy": np.__version__,
        "numba": __import__("numba").__version__,
        "llvmlite": __import__("llvmlite").__version__,
        "scipy": __import__("scipy").__version__,
        "threads": {name: os.environ.get(name) for name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMBA_NUM_THREADS")},
        "source_tree_sha256": tree,
        "source_tree_note": "development tree fingerprint, not a git commit",
        "lock_sha256": _sha256_file(CODE_ROOT / "requirements-lock.txt") if (CODE_ROOT / "requirements-lock.txt").is_file() else None,
        "git_commit": git["git_commit"],
        "repository_status": git["repository_status"],
        "dirty": git["dirty"],
        "utc": stamp,
        "launcher_pid": os.getpid(),
    }
    (run_dir / "config.json").write_bytes(canonical)
    (run_dir / "environment.json").write_text(json.dumps(environment, indent=2) + "\n", encoding="utf-8")
    pinned_tree = _source_tree_sha(CODE_ROOT)
    pinned_config = hashlib.sha256(config_path.read_bytes()).hexdigest()

    def _identity_holds() -> bool:
        return _source_tree_sha(CODE_ROOT) == pinned_tree and hashlib.sha256(config_path.read_bytes()).hexdigest() == pinned_config

    ok, available, free = _resource_snapshot(config, out)
    if not ok:
        _append_jsonl(status_path, {"event": "preflight_failed", "available": available, "disk_free": free, "status": "skipped"})
        _persist_budget()
        return 2
    try:
        bound = bind_inputs(project, config)
    except ValueError as exc:
        _append_jsonl(status_path, {"event": "bind_failed", "error": str(exc), "status": "error"})
        _persist_budget()
        return 2
    bound["config"] = config
    manifest = {
        "run_id": run_id,
        "config_sha256": config_sha,
        "dataset_manifest_sha256": config["dataset_manifest_sha256"],
        "processed_sha256": config["processed_sha256"],
        "workload_sha256": config["workload_sha256"],
        "workload_manifest_sha256": config["workload_manifest_sha256"],
        "store_fingerprint": bound["store_fingerprint"],
        "candidate_count": bound["candidate_count"],
        "queries": [
            {"query_id": int(item["query_id"]), "query_sha256": item["query_sha256"], "timing_set": int(item["query_id"]) in bound["timing_ids"]}
            for item in bound["queries"]
        ],
        "source_tree_sha256": tree,
        "git_commit": git["git_commit"],
        "repository_status": git["repository_status"],
        "dirty": git["dirty"],
    }
    approval_path = project / "docs" / "formal_release_approval.json"
    pinned_identity: dict[str, object] | None = None
    if formal:
        snapshot = approval_path.read_bytes()
        (run_dir / "approval_snapshot.json").write_bytes(snapshot)
        approval_sha256 = hashlib.sha256(snapshot).hexdigest()
        pinned_identity = _formal_identity(project, config_path, config, bound, approval_path)
        manifest["config_file_sha256"] = pinned_identity["config_file_sha256"]
        manifest["approval_sha256"] = approval_sha256
        manifest["lock_sha256"] = pinned_identity["lock_sha256"]
        manifest["formal_identity"] = pinned_identity
        environment["config_sha256"] = config_sha
        environment["config_file_sha256"] = pinned_identity["config_file_sha256"]
        environment["approval_sha256"] = approval_sha256
        environment["formal_identity"] = pinned_identity
        (run_dir / "environment.json").write_text(json.dumps(environment, indent=2) + "\n", encoding="utf-8")
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    queries_table = _Table(run_dir / "queries.csv", QUERY_COLUMNS)
    builds_table = _Table(run_dir / "builds.csv", BUILD_COLUMNS)
    matches_table = _Table(run_dir / "matches.csv", MATCH_COLUMNS)
    diagnostics = _Table(run_dir / "diagnostics.csv", ("experiment_id", "name", "query_id", "k", "value", "note"))
    cache = run_dir / "reference"
    references: dict[tuple[int, int], dict[str, object]] = {}
    try:
        if config["oracle_check"] is True and sum(len(record.values) for record in bound["store"]) <= 128:
            try:
                diag = _oracle_check(bound, bound["queries"], max(bound["k_values"]), project)
            except AssertionError as exc:
                _append_jsonl(status_path, {"event": "oracle_failed", "error": str(exc), "status": "error"})
                return 1
            diagnostics.write({"experiment_id": run_id, "name": "oracle_diag", "query_id": "", "k": "", "value": json.dumps(diag), "note": "TEST-001 ranking contract"})
        plans = _reference_plans(bound)
        try:
            if not _identity_holds() or (pinned_identity is not None and not _same_identity(pinned_identity, _formal_identity(project, config_path, config, bound, approval_path))):
                raise BenchFailure("code or config identity changed")
            reference_limits = _worker_limits(_limits_from(bound))
            if reference_limits is None:
                raise BenchFailure("wall_clock_budget")
            ok, available, free = _resource_snapshot(config, out)
            if not ok:
                raise BenchFailure(f"preflight_failed available={available} disk_free={free}")
            references = _generate_references(cache, bound, plans, project, reference_limits, run_dir / "reference_worker", status_path, gate, scale_rank, formal)
            _persist_budget()
        except (BenchFailure, ValueError) as exc:
            failed = True
            _append_jsonl(status_path, {"event": "reference_failed", "error": str(exc), "status": "error"})
        else:
            failed = False
            for query_id, k in references:
                reference = references[(query_id, k)]
                diagnostics.write(
                    {
                        "experiment_id": run_id,
                        "name": "reference_ms",
                        "query_id": query_id,
                        "k": k,
                        "value": "" if reference["reference_ms"] is None else reference["reference_ms"],
                        "note": "cache_hit" if reference["cache_hit"] else f"generated pid={reference.get('worker_pid')} rss_worker_peak={reference.get('rss_worker_peak')} status=ok",
                    }
                )
        methods = list(config["methods"])
        limits = _limits_from(bound)
        for repeat in range(int(config["repeats"])):
            if failed:
                _fill_skipped(queries_table, run_id, tree, git, config, bound, "not_started", repeat)
                continue
            shift = repeat % len(methods)
            ordered = methods[shift:] + methods[:shift]
            for method in ordered:
                if failed:
                    _fill_method(queries_table, run_id, tree, git, config, bound, method, repeat, "skipped", "not_started")
                    continue
                if not _identity_holds() or (pinned_identity is not None and not _same_identity(pinned_identity, _formal_identity(project, config_path, config, bound, approval_path))):
                    failed = True
                    if gate is not None:
                        gate["stop"] = True
                    _mark_aggregate(run_dir, status_path, False, "identity_changed")
                    _append_jsonl(status_path, {"event": "code_identity_changed", "status": "error"})
                    _fill_method(queries_table, run_id, tree, git, config, bound, method, repeat, "skipped", "code_identity_changed")
                    continue
                method_limits = _worker_limits(limits)
                if method_limits is None:
                    failed = True
                    if gate is not None:
                        gate["stop"] = True
                    _append_jsonl(status_path, {"event": "wall_clock_budget", "status": "skipped"})
                    _fill_method(queries_table, run_id, tree, git, config, bound, method, repeat, "skipped", "wall_clock_budget")
                    continue
                ok, available, free = _resource_snapshot(config, out)
                if not ok:
                    failed = True
                    _append_jsonl(status_path, {"event": "preflight_failed", "available": available, "disk_free": free, "status": "skipped"})
                    _fill_method(queries_table, run_id, tree, git, config, bound, method, repeat, "skipped", "preflight")
                    continue
                done: dict[tuple[int, int], str] = {}
                job = _search_job(project, config, bound, method, repeat)
                if formal:
                    job["formal"] = True
                build_id = uuid.uuid4().hex

                def _on_event(event: dict[str, object], done: dict[tuple[int, int], str] = done, method: str = method, repeat: int = repeat, build_id: str = build_id) -> None:
                    if event.get("event") != "query_end":
                        return
                    _finite_query_ms(event.get("query_ms"))
                    query_id = _strict_int("query_id", event.get("query_id"))
                    k = _strict_int("k", event.get("k"))
                    key = (query_id, k)
                    planned = _method_keys(bound)
                    if key in done or key not in planned:
                        raise BenchFailure(f"unexpected or duplicate query result {query_id} k={k}")
                    hello = next((item for item in event.get("_events", []) if item.get("event") == "worker_hello"), {})
                    snapshot = {"events": event.get("_events", []), "samples": event.get("_samples", []), "hello": hello, "build_id": build_id}
                    _record_one(queries_table, matches_table, status_path, run_id, tree, git, config, bound, method, repeat, snapshot, event, references, run_dir, done)

                outcome = execute_job(job, method_limits, run_dir, status_path, _on_event)
                _persist_budget()
                outcome["build_id"] = build_id
                confirmed = any(item.get("event") == "input_identity" and item.get("store_fingerprint") == bound["store_fingerprint"] for item in outcome["events"])
                if outcome["status"] == "ok" and (outcome["returncode"] != 0 or outcome["leftovers"] or not confirmed or set(done) != set(_method_keys(bound))):
                    outcome["status"] = "error"
                    outcome["reason"] = outcome["reason"] or "incomplete_or_unconfirmed_worker"
                _record_build(builds_table, run_id, config_sha, config, bound, method, repeat, outcome)
                _append_rss(status_path, outcome)
                _fill_method_gaps(queries_table, run_id, tree, git, config, bound, method, repeat, outcome, done)
                if outcome["soft"] and gate is not None and "soft_rank" not in gate:
                    gate["soft_rank"] = scale_rank
                    _append_jsonl(status_path, {"event": "scale_expansion_stopped", "status": "skipped", "reason": "rss_soft_limit"})
                if outcome["status"] != "ok":
                    failed = True
                    if outcome["status"] == "oom_guard" or outcome["leftovers"]:
                        if gate is not None:
                            gate["stop"] = True
                    _append_jsonl(status_path, {"event": "worker_finished", "status": outcome["status"], "reason": outcome["reason"], "leftovers": outcome["leftovers"], "stderr": str(outcome.get("stderr", ""))[:1000]})
                    if any(value == "fail" for value in done.values()):
                        _append_jsonl(status_path, {"event": "correctness_failed", "status": "error"})
                        if gate is not None:
                            gate["stop"] = True
        if formal and pinned_identity is not None:
            usable = _same_identity(pinned_identity, _formal_identity(project, config_path, config, bound, approval_path))
            if not usable:
                failed = True
                if gate is not None:
                    gate["stop"] = True
            if not (run_dir / "aggregate_status.json").is_file():
                _mark_aggregate(run_dir, status_path, usable, "" if usable else "identity_changed")
        _write_summary(run_dir)
        diagnostics.write(
            {
                "experiment_id": run_id,
                "name": "rss_samples",
                "query_id": "",
                "k": "",
                "value": "",
                "note": "per-worker sample counts are in status.jsonl",
            }
        )
    finally:
        queries_table.close()
        builds_table.close()
        matches_table.close()
        diagnostics.close()
        _persist_budget()
    return 1 if failed else 0


def _search_job(root: Path, config: dict[str, object], bound: dict[str, object], method: str, repeat: int) -> dict[str, object]:
    queries = []
    for item in bound["queries"]:
        ks = bound["k_values"] if int(item["query_id"]) in bound["timing_ids"] else [bound["k_values"][0]]
        queries.append({"query_id": int(item["query_id"]), "path": item["query_path"], "sha256": item["query_sha256"], "k_values": ks})
    return {
        "kind": "search",
        "root": str(root.resolve()),
        "dataset_manifest": config["dataset_manifest"],
        "dataset_manifest_sha256": config["dataset_manifest_sha256"],
        "processed_sha256": config["processed_sha256"],
        "store_fingerprint": bound["store_fingerprint"],
        "search_series_ids": config["search_series_ids"],
        "queries": queries,
        "method": method,
        "lo": bound["lengths"].lo,
        "hi": bound["lengths"].hi,
        "index": config["index"],
        "max_visit": bound["max_visit"],
        "certified_pruning": bound["certified_pruning"],
        "repeat": repeat,
    }


def _record_build(table: _Table, run_id: str, config_sha: str, config: dict[str, object], bound: dict[str, object], method: str, repeat: int, outcome: dict[str, object]) -> None:
    build_id = str(outcome["build_id"]) if outcome.get("build_id") else uuid.uuid4().hex
    outcome["build_id"] = build_id
    build = next((item for item in outcome["events"] if item.get("event") == "build_end"), None)
    load = next((item for item in outcome["events"] if item.get("event") == "load_end"), None)
    warm = next((item for item in outcome["events"] if item.get("event") == "warmup_end"), None)
    row = _blank(BUILD_COLUMNS)
    row.update(
        {
            "build_id": build_id,
            "config_sha256": config_sha,
            "dataset_id": bound["dataset"]["dataset_id"],
            "method": method,
            "attempt_id": build_id,
            "seed": config["seed"],
            "repeat": repeat,
            "build_ms": None if build is None else build.get("build_ms"),
            "load_ms": None if load is None else load.get("load_ms"),
            "jit_warmup_ms": None if warm is None else warm.get("jit_warmup_ms"),
            "C": bound["candidate_count"] if build is not None else None,
            "B": None if build is None else build.get("B"),
            "E": None if build is None else build.get("E"),
            "V": None if build is None else build.get("V"),
            "index_bytes": None if build is None else build.get("index_bytes"),
            "temporary_array_bytes_est": None,
            "rss_before": _peak(outcome["samples"], "startup"),
            "rss_peak": _peak(outcome["samples"], "build"),
            "rss_after": _peak(outcome["samples"], "after_build"),
            "rss_worker_peak": outcome.get("rss_worker_peak"),
            "status": "ok" if build is not None else outcome["status"],
            "reason": "" if build is not None else outcome["reason"],
            "worker_status": outcome["status"],
            "worker_reason": outcome["reason"],
        }
    )
    table.write(row)


def _record_queries(queries_table, matches_table, status_path, run_id, tree, git, config, bound, method, repeat, outcome, references, run_dir) -> None:
    hello = outcome["hello"] or {}
    certified = hello.get("runtime_certified") is True
    build_id = outcome["build_id"]
    for event in outcome["events"]:
        if event.get("event") != "query_end":
            continue
        query_id = int(event["query_id"])
        k = int(event["k"])
        query = next(item for item in bound["queries"] if int(item["query_id"]) == query_id)
        reference = references[(query_id, k)]
        observed = event["matches"]
        stats = event["stats"]
        status = "ok"
        correctness = "pass"
        reason = ""
        try:
            if _keys(observed) != _keys(reference["rows"]):
                _save_failure(run_dir, query_id, k, reference["rows"], observed)
                raise BenchFailure(f"query {query_id} k={k} keys differ from the reference")
            if len(observed) != min(k, int(reference["total_candidates"])):
                raise BenchFailure("result count is not min(k, C)")
            if any(not _legal(bound["store"], bound["lengths"], row) for row in observed):
                raise BenchFailure("result candidate is outside the search store")
            _check_stats(stats, int(reference["total_candidates"]), certified)
        except BenchFailure:
            status = "error"
            correctness = "fail"
            reason = "correctness"
            _write_query_row(queries_table, run_id, tree, git, config, bound, method, repeat, outcome, event, query, reference, status, correctness, reason, certified, build_id)
            raise
        _write_query_row(queries_table, run_id, tree, git, config, bound, method, repeat, outcome, event, query, reference, status, correctness, reason, certified, build_id)
        match_hash = _match_hash(observed)
        for rank, row in enumerate(observed, start=1):
            matches_table.write(
                {
                    "experiment_id": run_id,
                    "attempt_id": build_id,
                    "build_id": build_id,
                    "query_id": query_id,
                    "k": k,
                    "method": method,
                    "repeat": repeat,
                    "rank": rank,
                    "distance_hex": row["distance_hex"],
                    "series_id": row["series_id"],
                    "start": row["start"],
                    "length": row["length"],
                    "canonical_match_hash": match_hash,
                }
            )
        _append_jsonl(status_path, {"event": "result_verified", "query_id": query_id, "k": k, "method": method, "status": "ok"})


def _write_query_row(table, run_id, tree, git, config, bound, method, repeat, outcome, event, query, reference, status, correctness, reason, certified, build_id) -> None:
    stats = _visible_stats(method, event["stats"]) if status == "ok" else {name: None for name in ("total_candidates", "exact_evaluated", "pruned_pair", "pruned_block", "pruned_env", "pruned_node", "pruned_start", "pruned_total", "pruning_ratio", "visited_nodes", "visited_leaves", "visited_envelopes", "bound_calls", "uncertified_fallbacks", "seed_exact_evaluated", "refinement_exact_evaluated")}
    flags = _provenance(query, bound["store"], bound["lengths"], event["matches"] if status == "ok" else [])
    build = next((item for item in outcome["events"] if item.get("event") == "build_end"), {})
    row = _blank(QUERY_COLUMNS)
    row.update(
        {
            "experiment_id": run_id,
            "attempt_id": build_id,
            "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "git_commit": git["git_commit"],
            "algorithm_version": tree,
            "method": method,
            "dataset_id": bound["dataset"]["dataset_id"],
            "dataset_hash": config["processed_sha256"],
            "n_total": sum(len(record.values) for record in bound["store"]),
            "series_count": len(bound["store"]),
            "query_id": int(query["query_id"]),
            "query_hash": query["query_sha256"],
            "seed": config["seed"],
            "repeat": repeat,
            "lo": bound["lengths"].lo,
            "hi": bound["lengths"].hi,
            "query_length": int(query["query_length"]),
            "k": int(event["k"]),
            "m": config["index"]["m"],
            "W": config["index"]["W"],
            "H": config["index"]["H"],
            "ws": config["index"]["ws"],
            "sax_bits": config["index"]["sax_bits"],
            "leaf_capacity": config["index"]["leaf_capacity"],
            "max_visit": bound["max_visit"],
            "build_id": build_id,
            "query_ms": event.get("query_ms"),
            "prepare_query_ms": None,
            "search_ms": None,
            "peak_rss_bytes": _query_peak(outcome["samples"], outcome["events"], event.get("query_id"), event.get("k")),
            "index_bytes": build.get("index_bytes"),
            "correctness_status": correctness,
            "is_exact": True if status == "ok" else None,
            "status": status,
            "timeout": status == "timeout",
            "reason": reason,
            "workload_sha256": config["workload_sha256"],
            "dataset_manifest_sha256": config["dataset_manifest_sha256"],
            "actual_search_store_fingerprint": bound["store_fingerprint"],
            "certified_pruning_requested": bound["certified_pruning"],
            "runtime_certified_at_start": certified,
            "production_pruning_status": PRODUCTION_PRUNING,
            "reference_cache_hit": reference["cache_hit"],
            "timed_entry": event.get("timed_entry"),
            "timing_set": int(query["query_id"]) in bound["timing_ids"],
        }
    )
    row.update(stats)
    row.update(flags)
    table.write(row)


def _write_summary(run_dir: Path) -> None:
    path = run_dir / "queries.csv"
    if not path.exists():
        return
    counts: dict[str, int] = {}
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            counts[row.get("status", "")] = counts.get(row.get("status", ""), 0) + 1
    with (run_dir / "summary.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=("status", "rows"), lineterminator="\n")
        writer.writeheader()
        for status, rows in sorted(counts.items()):
            writer.writerow({"status": status, "rows": rows})


def _method_keys(bound: dict[str, object]) -> list[tuple[int, int]]:
    keys: list[tuple[int, int]] = []
    for item in bound["queries"]:
        values = bound["k_values"] if int(item["query_id"]) in bound["timing_ids"] else [bound["k_values"][0]]
        keys.extend((int(item["query_id"]), int(k)) for k in values)
    return keys


def _reference_plans(bound: dict[str, object]) -> list[tuple[dict[str, object], int]]:
    plans = []
    seen: set[tuple[int, int]] = set()
    for query_id, k in _method_keys(bound):
        if (query_id, k) in seen:
            continue
        seen.add((query_id, k))
        query = next(item for item in bound["queries"] if int(item["query_id"]) == query_id)
        plans.append((query, k))
    return plans


def _record_one(queries_table, matches_table, status_path, run_id, tree, git, config, bound, method, repeat, outcome, event, references, run_dir, done) -> None:
    hello = outcome["hello"] or {}
    certified = hello.get("runtime_certified") is True
    build_id = outcome["build_id"]
    query_id = _strict_int("query_id", event.get("query_id"))
    k = _strict_int("k", event.get("k"))
    query = next(item for item in bound["queries"] if int(item["query_id"]) == query_id)
    reference = references[(query_id, k)]
    observed = event["matches"]
    stats = event["stats"]
    try:
        _finite_query_ms(event.get("query_ms"))
        if type(observed) is not list or _keys(observed) != _keys(reference["rows"]):
            _save_failure(run_dir, query_id, k, reference["rows"], observed if type(observed) is list else [])
            raise BenchFailure(f"query {query_id} k={k} keys differ from the reference")
        if len(observed) != min(k, int(reference["total_candidates"])):
            raise BenchFailure("result count is not min(k, C)")
        if any(not _legal(bound["store"], bound["lengths"], row) for row in observed):
            raise BenchFailure("result candidate is outside the search store")
        _check_stats(stats, int(reference["total_candidates"]), certified)
    except BenchFailure:
        done[(query_id, k)] = "fail"
        _write_query_row(queries_table, run_id, tree, git, config, bound, method, repeat, outcome, event, query, reference, "error", "fail", "correctness", certified, build_id)
        raise
    done[(query_id, k)] = "pass"
    _write_query_row(queries_table, run_id, tree, git, config, bound, method, repeat, outcome, event, query, reference, "ok", "pass", "", certified, build_id)
    match_hash = _match_hash(observed)
    for rank, row in enumerate(observed, start=1):
        matches_table.write(
            {
                "experiment_id": run_id,
                "attempt_id": build_id,
                "build_id": build_id,
                "query_id": query_id,
                "k": k,
                "method": method,
                "repeat": repeat,
                "rank": rank,
                "distance_hex": row["distance_hex"],
                "series_id": row["series_id"],
                "start": row["start"],
                "length": row["length"],
                "canonical_match_hash": match_hash,
            }
        )
    _append_jsonl(status_path, {"event": "result_verified", "query_id": query_id, "k": k, "method": method, "status": "ok"})


def _gap_outcome(outcome: dict[str, object] | None, build_id: str | None) -> dict[str, object]:
    if outcome is None:
        return {"events": [], "samples": [], "hello": {}, "build_id": build_id}
    return outcome


def _write_gap(queries_table, run_id, tree, git, config, bound, method, repeat, query_id, k, status, reason, outcome=None) -> None:
    query = next(item for item in bound["queries"] if int(item["query_id"]) == query_id)
    event = {"query_id": query_id, "k": k, "query_ms": None, "matches": [], "timed_entry": None}
    snapshot = _gap_outcome(outcome, None if outcome is None else outcome.get("build_id"))
    _write_query_row(
        queries_table, run_id, tree, git, config, bound, method, repeat, snapshot, event, query,
        {"cache_hit": False, "rows": []}, status, "not_verified", reason, False, snapshot.get("build_id"),
    )


def _fill_method(queries_table, run_id, tree, git, config, bound, method, repeat, status, reason, done=None, outcome=None) -> None:
    for query_id, k in _method_keys(bound):
        if done is not None and (query_id, k) in done:
            continue
        _write_gap(queries_table, run_id, tree, git, config, bound, method, repeat, query_id, k, status, reason, outcome)
        if done is not None:
            done[(query_id, k)] = status


def _fill_method_gaps(queries_table, run_id, tree, git, config, bound, method, repeat, outcome, done) -> None:
    missing = [key for key in _method_keys(bound) if key not in done]
    recorded_failure = any(value == "fail" for value in done.values())
    for index, (query_id, k) in enumerate(missing):
        if index == 0 and outcome["status"] != "ok" and not recorded_failure:
            status, reason = outcome["status"], outcome["reason"] or "missing_result"
        else:
            status, reason = "skipped", "not_started"
        _write_gap(queries_table, run_id, tree, git, config, bound, method, repeat, query_id, k, status, reason, outcome)
        done[(query_id, k)] = status


def _fill_skipped(queries_table, run_id, tree, git, config, bound, reason, repeat) -> None:
    for method in config["methods"]:
        _fill_method(queries_table, run_id, tree, git, config, bound, method, repeat, "skipped", reason)


def _append_rss(status_path: Path, outcome: dict[str, object]) -> None:
    intervals = [float(item) for item in outcome.get("sample_intervals", [])]
    _append_jsonl(
        status_path,
        {
            "event": "rss_summary",
            "samples": len(outcome["samples"]),
            "sample_failures": outcome["sample_failures"],
            "interval_s_median": None if not intervals else statistics.median(intervals),
            "phases": sorted({str(sample["phase"]) for sample in outcome["samples"]}),
            "launcher_pid": outcome["launcher_pid"],
            "launcher_create_time": outcome.get("launcher_create_time"),
            "worker_pid": outcome["worker_pid"],
            "worker_create_time": outcome.get("worker_create_time"),
            "rss_worker_peak": outcome.get("rss_worker_peak"),
            "pids": sorted({pid for sample in outcome["samples"] for pid in sample["pids"]}),
        },
    )


def _note_skip(out: Path, reason: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    run_dir = out / f"{stamp}_skipped_{uuid.uuid4().hex[:8]}"
    run_dir.mkdir()
    _append_jsonl(run_dir / "status.jsonl", {"event": "schedule_skipped", "status": "skipped", "reason": reason})


_RESERVE_SECONDS = {"e6": 239.0, "e9": 445.0, "e10": 17.0}


def _formal_ledger_path(out: Path) -> Path:
    return out / "budget_ledger.json"


def _read_formal_ledger(out: Path) -> dict[str, object]:
    """Load the persisted formal wall clock. A new file starts at zero and does not erase history."""
    path = _formal_ledger_path(out)
    if not path.is_file():
        return {"schema_version": 1, "budget_s": float(FORMAL_WALL_CLOCK_BUDGET_S), "consumed_s": 0.0, "released": []}
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BenchFailure("formal budget ledger is unreadable") from exc
    consumed = document.get("consumed_s") if type(document) is dict else None
    released = document.get("released") if type(document) is dict else None
    if isinstance(consumed, bool) or type(consumed) not in (int, float) or type(released) is not list:
        raise BenchFailure("formal budget ledger is invalid")
    return {
        "schema_version": 1,
        "budget_s": float(FORMAL_WALL_CLOCK_BUDGET_S),
        "consumed_s": float(consumed),
        "released": [str(item) for item in released],
    }


def _write_formal_ledger(out: Path, consumed_s: float, released: list[str]) -> None:
    path = _formal_ledger_path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "budget_s": float(FORMAL_WALL_CLOCK_BUDGET_S),
        "consumed_s": consumed_s,
        "released": released,
        "updated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    temporary = path.with_name(f".{path.name}.{os.getpid()}.partial")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _reserve_key(experiment: object) -> str | None:
    name = str(experiment)
    if name in {"e9", "ext001"}:
        return "e9"
    if name in _RESERVE_SECONDS:
        return name
    return None


def _active_reserve(released: list[str]) -> float:
    held = float(FORMAL_RESERVED_AFTER_CORE_S)
    for key in dict.fromkeys(released):
        held -= _RESERVE_SECONDS.get(key, 0.0)
    return max(0.0, held)


def _formal_identity(project: Path, config_path: Path, config: dict[str, object], bound: dict[str, object], approval_path: Path) -> dict[str, object]:
    """Re-read the identities a formal run is allowed to aggregate."""
    git = _git_identity(project)
    lock = project / "requirements-lock.txt"
    try:
        dataset = project / str(config["dataset_manifest"])
        workload = project / str(config["workload_manifest"])
        document = json.loads(dataset.read_text(encoding="utf-8"))
        workload_body = json.loads(workload.read_text(encoding="utf-8"))
        series_hashes = [_sha256_file(project / str(series["path"])) for series in document["series"]]
        query_hashes = {}
        for item in bound["queries"]:
            query_file = Path(str(item["query_path"]))
            if not query_file.is_absolute():
                query_file = project / query_file
            query_hashes[str(int(item["query_id"]))] = _sha256_file(query_file)
        readable = True
        dataset_manifest_sha256 = _sha256_file(dataset)
        workload_manifest_sha256 = _sha256_file(workload)
        processed_sha256 = document.get("processed_sha256")
        workload_sha256 = workload_body.get("workload_sha256")
        approval_sha256 = _sha256_file(approval_path) if approval_path.is_file() else None
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
        readable = False
        series_hashes = []
        query_hashes = {}
        dataset_manifest_sha256 = None
        workload_manifest_sha256 = None
        processed_sha256 = None
        workload_sha256 = None
        approval_sha256 = None
    return {
        "readable": readable,
        "git_commit": git["git_commit"],
        "repository_status": git["repository_status"],
        "source_tree_sha256": _source_tree_sha(project),
        "lock_sha256": _sha256_file(lock) if lock.is_file() else None,
        "config_sha256": _config_sha256(config_path),
        "config_file_sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
        "dataset_manifest_sha256": dataset_manifest_sha256,
        "processed_sha256": processed_sha256,
        "series_sha256": series_hashes,
        "workload_manifest_sha256": workload_manifest_sha256,
        "workload_sha256": workload_sha256,
        "query_sha256": query_hashes,
        "store_fingerprint": bound["store_fingerprint"],
        "approval_sha256": approval_sha256,
    }


def _same_identity(pinned: dict[str, object], current: dict[str, object]) -> bool:
    if current.get("readable") is not True or pinned.get("readable") is not True:
        return False
    return {key: pinned[key] for key in pinned if key != "readable"} == {key: current[key] for key in current if key != "readable"}


def _mark_aggregate(run_dir: Path, status_path: Path, usable: bool, reason: str) -> None:
    (run_dir / "aggregate_status.json").write_text(
        json.dumps({"aggregate_usable": usable, "reason": reason}, indent=2) + "\n",
        encoding="utf-8",
    )
    _append_jsonl(status_path, {"event": "aggregate_status", "aggregate_usable": usable, "reason": reason})


def run_schedule(entries: list[dict[str, object]], out: Path, root: Path | None = None, budget_s: float | None = None, reserve_s: float = 0.0) -> int:
    """Run configs in order. A soft trip blocks higher scale ranks; a hard stop blocks the rest."""
    formal = _is_formal(out)
    gate: dict[str, object] = {}
    codes: list[int] = []
    started = time.monotonic()
    for entry in entries:
        if not formal and budget_s is not None and time.monotonic() - started + reserve_s >= budget_s:
            _note_skip(out, "wall_clock_budget")
            codes.append(2)
            gate["stop"] = True
            continue
        code = run_experiment(Path(str(entry["config"])), out, root, gate=gate, scale_rank=int(entry["scale_rank"]))
        codes.append(code)
        if code == 1:
            gate["stop"] = True
    if any(code == 1 for code in codes):
        return 1
    if any(code == 2 for code in codes):
        return 2
    return 0


def run_job_list(jobs: list[dict[str, object]], limits: dict[str, int], run_dir: Path, status_path: Path) -> list[dict[str, object]]:
    """Run jobs in order. A soft RSS trip skips later jobs with a higher scale rank."""
    blocked = False
    outcomes: list[dict[str, object]] = []
    for job in jobs:
        rank = int(job.get("scale_rank", 0))
        if blocked and rank > 0:
            skipped = {"status": "skipped", "reason": "rss_soft_limit", "events": [], "samples": [], "soft": True, "leftovers": []}
            outcomes.append(skipped)
            _append_jsonl(status_path, {"event": "scale_skipped", "status": "skipped", "reason": "rss_soft_limit"})
            continue
        outcome = execute_job(job, limits, run_dir, status_path)
        outcomes.append(outcome)
        if outcome["soft"]:
            blocked = True
        if outcome["status"] == "oom_guard":
            break
    return outcomes


def run_worker(config_path: Path, method: str, out: Path, root: Path | None = None) -> dict[str, object]:
    """Run one method worker for an already validated config. Used by tests and the supervisor."""
    project = Path.cwd() if root is None else root
    config = load_config(config_path)
    bound = bind_inputs(project, config)
    bound["config"] = config
    out.mkdir(parents=True, exist_ok=True)
    status_path = out / "status.jsonl"
    job = _search_job(project, config, bound, method, 0)
    limits = {
        "query_s": int(config["query_timeout_s"]),
        "build_s": int(config["build_timeout_s"]),
        "worker_s": int(config["worker_timeout_s"]),
        "rss_soft": int(config["rss_soft_bytes"]),
        "rss_hard": int(config["rss_hard_bytes"]),
        "available_soft": int(config["available_ram_soft_bytes"]),
        "available_hard": int(config["available_ram_hard_bytes"]),
    }
    return execute_job(job, limits, out, status_path)
