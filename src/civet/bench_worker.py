"""One benchmark worker process.

The parent supervisor owns timeouts and RSS limits. This process reports its
own pid, loads data, warms a separate fixture, builds the formal index once,
and times each selected query. ``if __name__ == "__main__"`` guards spawn.
"""

from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

from civet.baseline import exhaustive_search
from civet.bounds import environment_certified
from civet.data import load_store
from civet.index import build_index
from civet.search import exact_search
from civet.types import IndexConfig, LengthRange, SearchConfig, SeriesRecord, SeriesStore
from civet.workload import _sha256_file


def _emit(kind: str, **payload: object) -> None:
    message = {"event": kind, **payload}
    sys.stdout.write(json.dumps(message, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def describe_built_index(method: str, index: object) -> dict[str, int | None]:
    """Return C/B/E/V and unique numeric bytes. Missing layers stay null."""
    if method == "pair":
        return {"C": int(index.total_candidates), "B": None, "E": None, "V": None, "index_bytes": int(index.numeric_nbytes)}
    if method == "block":
        return {
            "C": int(index.total_candidates),
            "B": int(index.blocks.refs.shape[0]),
            "E": None,
            "V": None,
            "index_bytes": int(index.numeric_nbytes),
        }
    if method == "envelope":
        return {
            "C": int(index.total_candidates),
            "B": int(index.envelopes.n_blocks),
            "E": int(index.envelopes.n_envelopes),
            "V": None,
            "index_bytes": int(index.numeric_nbytes),
        }
    if method == "usi":
        return {
            "C": int(index.total_candidates),
            "B": int(index.envelopes.n_blocks),
            "E": int(index.envelopes.n_envelopes),
            "V": int(index.tree.n_nodes),
            "index_bytes": int(index.numeric_nbytes),
        }
    raise ValueError(f"no built index description for {method}")


def _ms(started: int) -> float:
    return (time.perf_counter_ns() - started) / 1_000_000


def store_fingerprint(store: SeriesStore) -> str:
    """Hash series id, length, dtype and values. Boundaries stay visible."""
    hasher = hashlib.sha256()
    for record in store:
        values = np.ascontiguousarray(record.values, dtype=np.float64)
        hasher.update(struct.pack("<q", int(record.id)))
        hasher.update(struct.pack("<q", int(values.shape[0])))
        hasher.update(np.dtype(values.dtype).str.encode("ascii"))
        hasher.update(b"\0")
        hasher.update(values.tobytes())
        hasher.update(b"\0")
    return hasher.hexdigest()


def _check_identity(job: dict[str, object], store: SeriesStore) -> None:
    root = Path(str(job["root"]))
    manifest = root / str(job["dataset_manifest"])
    if _sha256_file(manifest) != job["dataset_manifest_sha256"]:
        raise RuntimeError("dataset manifest bytes changed after the parent check")
    document = json.loads(manifest.read_text(encoding="utf-8"))
    if document.get("processed_sha256") != job["processed_sha256"]:
        raise RuntimeError("processed_sha256 changed after the parent check")
    fingerprint = store_fingerprint(store)
    if fingerprint != job["store_fingerprint"]:
        raise RuntimeError("search store fingerprint changed after the parent check")
    for item in job["queries"]:
        if _sha256_file(root / str(item["path"])) != item["sha256"]:
            raise RuntimeError(f"query {item['query_id']} bytes changed after the parent check")
    _emit("input_identity", store_fingerprint=fingerprint, dataset_manifest_sha256=job["dataset_manifest_sha256"])


def _store_for(root: Path, manifest: str, series_ids: list[int] | None) -> SeriesStore:
    store = load_store(root / manifest)
    if series_ids is None:
        return store
    selected = {int(item) for item in series_ids}
    records = tuple(record for record in store if record.id in selected)
    if [record.id for record in records] != [int(item) for item in series_ids]:
        raise ValueError("search series ids are not an ordered subset of the store")
    return SeriesStore(records)


def _warmup(method: str, lo: int, hi: int, index: dict[str, int], certified: bool) -> None:
    count = max(hi + 8, 24)
    values = np.linspace(-1.0, 1.0, count, dtype=np.float64)
    values.setflags(write=False)
    store = SeriesStore((SeriesRecord(1, values),))
    query = np.array(values[: max(lo, 2)], dtype=np.float64, copy=True)
    query.setflags(write=False)
    lengths = LengthRange(lo, hi)
    if method == "exhaustive":
        exhaustive_search(store, query, lengths, 1)
        return
    cfg = IndexConfig(
        lengths,
        m=int(index["m"]),
        W=int(index["W"]),
        H=int(index["H"]),
        ws=int(index["ws"]),
        sax_bits=int(index["sax_bits"]),
        leaf_capacity=int(index["leaf_capacity"]),
    )
    built = build_index(store, cfg, method)
    exact_search(
        store,
        built,
        query,
        SearchConfig(
            k=1,
            max_visit=int(index.get("max_visit", 5)),
            method=method,
            certified_pruning=certified,
            enhanced_filter=False,
        ),
    )
    del built


def _match_payload(result) -> list[dict[str, object]]:
    rows = []
    for item in result.matches:
        rows.append(
            {
                "distance_hex": float(item.distance).hex(),
                "series_id": int(item.series_id),
                "start": int(item.start),
                "length": int(item.length),
            }
        )
    return rows


def _stats_payload(result) -> dict[str, int | bool]:
    stats = result.stats
    names = (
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
    payload: dict[str, int | bool] = {name: int(getattr(stats, name)) for name in names}
    payload["is_exact"] = bool(result.is_exact)
    return payload


def _search(job: dict[str, object]) -> None:
    import numba

    threads = int(numba.get_num_threads())
    _emit(
        "worker_hello",
        pid=os.getpid(),
        ppid=os.getppid(),
        numba_threads=threads,
        runtime_certified=environment_certified() is True,
    )
    if threads != 1:
        raise RuntimeError(f"numba threads are {threads}, expected 1")
    root = Path(str(job["root"]))
    method = str(job["method"])
    lo = int(job["lo"])
    hi = int(job["hi"])
    started = time.perf_counter_ns()
    _emit("load_start")
    store = _store_for(root, str(job["dataset_manifest"]), job.get("search_series_ids"))
    queries = []
    for item in job["queries"]:
        array = np.load(root / str(item["path"]), allow_pickle=False)
        array.setflags(write=False)
        queries.append((item, array))
    _emit("load_end", load_ms=_ms(started))
    _check_identity(job, store)
    started = time.perf_counter_ns()
    _emit("warmup_start")
    _warmup(method, lo, hi, dict(job["index"]), bool(job["certified_pruning"]))
    _emit("warmup_end", jit_warmup_ms=_ms(started), formal_index_built=False)
    lengths = LengthRange(lo, hi)
    index = None
    started = time.perf_counter_ns()
    _emit("build_start")
    if method == "exhaustive":
        build_ms = 0.0
        description = {"C": None, "B": None, "E": None, "V": None, "index_bytes": None}
    else:
        cfg = IndexConfig(
            lengths,
            m=int(job["index"]["m"]),
            W=int(job["index"]["W"]),
            H=int(job["index"]["H"]),
            ws=int(job["index"]["ws"]),
            sax_bits=int(job["index"]["sax_bits"]),
            leaf_capacity=int(job["index"]["leaf_capacity"]),
        )
        index = build_index(store, cfg, method)
        build_ms = _ms(started)
        description = describe_built_index(method, index)
    _emit("build_end", build_ms=build_ms, **description)
    if job.get("fault") == "bad_result":
        for item, _array in queries:
            for k in item["k_values"]:
                _emit("query_start", query_id=int(item["query_id"]), k=int(k))
                _emit(
                    "query_end",
                    query_id=int(item["query_id"]),
                    k=int(k),
                    query_ms=0.1,
                    timed_entry="injected_bad_result",
                    matches=[{"distance_hex": float(0.0).hex(), "series_id": 999999, "start": 0, "length": 3}],
                    stats={
                        "total_candidates": 1,
                        "exact_evaluated": 1,
                        "pruned_pair": 0,
                        "pruned_block": 0,
                        "pruned_env": 0,
                        "pruned_node": 0,
                        "pruned_start": 0,
                        "visited_nodes": 0,
                        "visited_leaves": 0,
                        "visited_envelopes": 0,
                        "bound_calls": 0,
                        "uncertified_fallbacks": 0,
                        "heap_updates": 0,
                        "seed_exact_evaluated": 0,
                        "refinement_exact_evaluated": 1,
                        "is_exact": True,
                    },
                )
        _emit("worker_done")
        return
    for query_index, (item, array) in enumerate(queries):
        fault = job.get("fault")
        if query_index > 0 and fault == "crash_after_first":
            os._exit(3)
        if query_index > 0 and fault == "hang_second":
            _emit("query_start", query_id=int(item["query_id"]), k=int(item["k_values"][0]))
            time.sleep(30)
            return
        if query_index > 0 and fault == "bad_second":
            _emit("query_start", query_id=int(item["query_id"]), k=int(item["k_values"][0]))
            _emit(
                "query_end",
                query_id=int(item["query_id"]),
                k=int(item["k_values"][0]),
                query_ms=0.1,
                timed_entry="injected_bad_result",
                matches=[{"distance_hex": float(0.0).hex(), "series_id": 999999, "start": 0, "length": 3}],
                stats=_stats_payload_bad(),
            )
            continue
        for k in item["k_values"]:
            _emit("query_start", query_id=int(item["query_id"]), k=int(k))
            started = time.perf_counter_ns()
            if method == "exhaustive":
                result = exhaustive_search(store, array, lengths, int(k))
                entry = "exhaustive_search"
            else:
                result = exact_search(
                    store,
                    index,
                    array,
                    SearchConfig(
                        k=int(k),
                        max_visit=None if job["max_visit"] is None else int(job["max_visit"]),
                        method=method,
                        certified_pruning=bool(job["certified_pruning"]),
                        enhanced_filter=False,
                    ),
                )
                entry = "exact_search"
            _emit(
                "query_end",
                query_id=int(item["query_id"]),
                k=int(k),
                query_ms=_ms(started),
                timed_entry=entry,
                matches=_match_payload(result),
                stats=_stats_payload(result),
            )
    _emit("worker_done")


def _stats_payload_bad() -> dict[str, int | bool]:
    return {
        "total_candidates": 1,
        "exact_evaluated": 1,
        "pruned_pair": 0,
        "pruned_block": 0,
        "pruned_env": 0,
        "pruned_node": 0,
        "pruned_start": 0,
        "visited_nodes": 0,
        "visited_leaves": 0,
        "visited_envelopes": 0,
        "bound_calls": 0,
        "uncertified_fallbacks": 0,
        "heap_updates": 0,
        "seed_exact_evaluated": 0,
        "refinement_exact_evaluated": 1,
        "is_exact": True,
    }


def _reference(job: dict[str, object]) -> None:
    """Score missing references with the real exhaustive search."""
    import numba

    threads = int(numba.get_num_threads())
    _emit(
        "worker_hello",
        pid=os.getpid(),
        ppid=os.getppid(),
        numba_threads=threads,
        runtime_certified=environment_certified() is True,
    )
    if threads != 1:
        raise RuntimeError(f"numba threads are {threads}, expected 1")
    root = Path(str(job["root"]))
    lo = int(job["lo"])
    hi = int(job["hi"])
    started = time.perf_counter_ns()
    _emit("load_start")
    store = _store_for(root, str(job["dataset_manifest"]), job.get("search_series_ids"))
    loaded = []
    for item in job["queries"]:
        array = np.load(root / str(item["path"]), allow_pickle=False)
        array.setflags(write=False)
        loaded.append((item, array))
    _emit("load_end", load_ms=_ms(started))
    if job.get("fault") == "early_query_end":
        item = job["queries"][0]
        _emit("query_end", query_id=int(item["query_id"]), k=int(item["k"]), query_ms=0.1, matches=[], stats=_stats_payload_bad())
        _emit("worker_done")
        return
    _check_identity(job, store)
    if job.get("fault") == "duplicate_query_end":
        item = job["queries"][0]
        payload = {"query_id": int(item["query_id"]), "k": int(item["k"]), "query_ms": 0.1, "matches": [], "stats": _stats_payload_bad()}
        _emit("query_end", **payload)
        _emit("query_end", **payload)
        _emit("worker_done")
        return
    started = time.perf_counter_ns()
    _emit("warmup_start")
    _warmup("exhaustive", lo, hi, {"max_visit": 5}, False)
    _emit("warmup_end", jit_warmup_ms=_ms(started), formal_index_built=False)
    lengths = LengthRange(lo, hi)
    _emit("build_start")
    _emit("build_end", build_ms=0.0, C=None, B=None, E=None, V=None, index_bytes=None)
    if job.get("fault") == "hang_query":
        item = loaded[0][0]
        _emit("query_start", query_id=int(item["query_id"]), k=int(item["k"]))
        time.sleep(30)
        return
    for item, array in loaded:
        k = int(item["k"])
        _emit("query_start", query_id=int(item["query_id"]), k=k)
        started = time.perf_counter_ns()
        result = exhaustive_search(store, array, lengths, k)
        _emit(
            "query_end",
            query_id=int(item["query_id"]),
            k=k,
            query_ms=_ms(started),
            timed_entry="exhaustive_search",
            matches=_match_payload(result),
            stats=_stats_payload(result),
            reference=True,
        )
    _emit("worker_done")


def _hold(job: dict[str, object]) -> None:
    import numba

    _emit("worker_hello", pid=os.getpid(), ppid=os.getppid(), numba_threads=int(numba.get_num_threads()), runtime_certified=False)
    size = int(job.get("bytes", 32 * 1024 * 1024))
    _emit("load_start")
    block = bytearray(size)
    for offset in range(0, size, 4096):
        block[offset] = 1
    _emit("load_end", load_ms=0.0)
    _emit("warmup_start")
    _emit("warmup_end", jit_warmup_ms=0.0, formal_index_built=False)
    _emit("build_start")
    time.sleep(float(job.get("hold_s", 0.45)))
    _emit("build_end", build_ms=0.0, C=None, B=None, E=None, V=None, index_bytes=None)
    _emit("worker_done", held_bytes=size)
    del block


def _child(job: dict[str, object]) -> None:
    import numba

    _emit("worker_hello", pid=os.getpid(), ppid=os.getppid(), numba_threads=int(numba.get_num_threads()), runtime_certified=False)
    code = (
        "import time\n"
        "block=bytearray(32*1024*1024)\n"
        "for i in range(0,len(block),4096):\n"
        "    block[i]=1\n"
        "time.sleep(0.6)\n"
    )
    child = subprocess.Popen([sys.executable, "-c", code])
    _emit("child_pid", pid=int(child.pid))
    time.sleep(float(job.get("hold_s", 0.45)))
    child.terminate()
    child.wait(timeout=3)
    _emit("worker_done")


def _hang(job: dict[str, object]) -> None:
    import numba

    _emit("worker_hello", pid=os.getpid(), ppid=os.getppid(), numba_threads=int(numba.get_num_threads()), runtime_certified=False)
    phase = str(job.get("phase", "worker"))
    if phase == "worker":
        time.sleep(30)
        return
    _emit("load_start")
    _emit("load_end", load_ms=0.0)
    _emit("warmup_start")
    _emit("warmup_end", jit_warmup_ms=0.0, formal_index_built=False)
    _emit("build_start")
    if phase == "build":
        time.sleep(30)
        return
    _emit("build_end", build_ms=0.0, C=None, B=None, E=None, V=None, index_bytes=None)
    _emit("query_start", query_id=1, k=1)
    time.sleep(30)


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    job = json.loads(Path(arguments[0]).read_text(encoding="utf-8"))
    kind = str(job.get("kind", "search"))
    try:
        if kind == "search":
            _search(job)
        elif kind == "reference":
            _reference(job)
        elif kind == "scripted":
            if job.get("protocol_fault") == "bad_json":
                print("{", flush=True)
                return 0
            for item in job["events"]:
                if type(item) is not dict or type(item.get("event")) is not str:
                    raise ValueError("scripted event is invalid")
                payload = {key: value for key, value in item.items() if key != "event"}
                _emit(str(item["event"]), **payload)
        elif kind == "hold_memory":
            _hold(job)
        elif kind == "child_memory":
            _child(job)
        elif kind == "hang":
            _hang(job)
        elif kind == "crash":
            import numba

            _emit("worker_hello", pid=os.getpid(), ppid=os.getppid(), numba_threads=int(numba.get_num_threads()), runtime_certified=False)
            os._exit(3)
        else:
            raise ValueError(f"unknown worker kind: {kind}")
    except Exception as exc:
        _emit("worker_error", error=type(exc).__name__, message=str(exc))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
