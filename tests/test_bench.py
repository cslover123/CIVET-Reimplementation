"""Supervisor, cache, resource guards, and the published E0 workload."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import subprocess
from pathlib import Path

import numpy as np
import psutil
import pytest

from civet.bench import (
    QUERY_COLUMNS,
    ensure_reference,
    execute_job,
    load_config,
    run_experiment,
    run_job_list,
)
from civet.data import load_store
from civet.synthetic import publish_random_walk
from civet.types import LengthRange, SeriesStore
from civet.workload import load_workload, make_queries

ROOT = Path(__file__).resolve().parents[1]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _published_hashes() -> dict[str, str]:
    found = {}
    for path in (ROOT / "data" / "queries").rglob("*"):
        if path.is_file():
            found[path.relative_to(ROOT).as_posix()] = _sha(path)
    for path in (ROOT / "data" / "manifests").glob("*.json"):
        found[path.relative_to(ROOT).as_posix()] = _sha(path)
    return found


PUBLISHED = _published_hashes()


def _config(root: Path, dataset: str, dataset_sha: str, processed: str, workload: str, workload_file_sha: str, workload_sha: str, methods: list[str]) -> Path:
    document = {
        "schema_version": 1,
        "experiment": "unit",
        "dataset_manifest": dataset,
        "dataset_manifest_sha256": dataset_sha,
        "processed_sha256": processed,
        "workload_manifest": workload,
        "workload_manifest_sha256": workload_file_sha,
        "workload_sha256": workload_sha,
        "query_ids": [1],
        "extra_query_ids": [],
        "search_series_ids": None,
        "lengths": {"lo": 4, "hi": 8},
        "index": {"m": 2, "W": 2, "H": 2, "ws": 1, "sax_bits": 2, "leaf_capacity": 4},
        "search": {"k": [1, 3], "max_visit": 5, "certified_pruning": True, "enhanced_filter": False},
        "methods": methods,
        "repeats": 1,
        "threads": 1,
        "seed": 1,
        "query_timeout_s": 30,
        "build_timeout_s": 30,
        "worker_timeout_s": 60,
        "rss_soft_bytes": 8 * 1024**3,
        "rss_hard_bytes": 12 * 1024**3,
        "available_ram_min_bytes": 1,
        "available_ram_soft_bytes": 1,
        "available_ram_hard_bytes": 1,
        "candidate_cap": 2_000_000,
        "disk_free_min_bytes": 1,
        "oracle_check": False,
        "n_limit": None,
    }
    path = root / "unit_config.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _project(tmp_path: Path):
    published = publish_random_walk(tmp_path, 48, 9)
    manifest = tmp_path / str(published["manifest_path"])
    document = json.loads(manifest.read_text(encoding="utf-8"))
    made = make_queries(
        load_store(manifest),
        LengthRange(4, 8),
        2,
        5,
        "remolded",
        query_length=6,
        noise_ratio=0.0,
        dataset_id=document["dataset_id"],
        source_dataset_version=document["version"],
        source_manifest_path=str(published["manifest_path"]).replace("\\", "/"),
        source_manifest_sha256=_sha(manifest),
        source_processed_sha256=document["processed_sha256"],
        out_relative="data/queries/unit",
        root=tmp_path,
        workload_id="unit",
        purpose="pilot",
    )
    workload_path = tmp_path / str(made["manifest_path"])
    workload = load_workload(workload_path)
    config = _config(
        tmp_path,
        str(published["manifest_path"]).replace("\\", "/"),
        _sha(manifest),
        document["processed_sha256"],
        str(made["manifest_path"]).replace("\\", "/"),
        _sha(workload_path),
        str(workload["workload_sha256"]),
        ["exhaustive", "pair"],
    )
    return config


def test_config_rejects_unknown_fields_and_hash_mismatch(tmp_path: Path) -> None:
    config = _project(tmp_path)
    document = json.loads(config.read_text(encoding="utf-8"))
    document["extra"] = 1
    config.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown"):
        load_config(config)
    document.pop("extra")
    document["processed_sha256"] = "0" * 64
    config.write_text(json.dumps(document), encoding="utf-8")
    assert run_experiment(config, tmp_path / "out", tmp_path) == 2


def test_small_harness_keeps_schema_cache_and_one_build(tmp_path: Path) -> None:
    config = _project(tmp_path)
    code = run_experiment(config, tmp_path / "out", tmp_path)
    assert code == 0
    run = next((tmp_path / "out").iterdir())
    with (run / "queries.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [row["method"] for row in rows] == ["exhaustive", "exhaustive", "pair", "pair"]
    assert {row["k"] for row in rows} == {"1", "3"}
    assert all(row["status"] == "ok" and row["correctness_status"] == "pass" for row in rows)
    assert all(row["pruned_total"] == "0" and row["runtime_certified_at_start"] == "false" for row in rows)
    assert rows[0]["timed_entry"] == "exhaustive_search"
    assert rows[0]["query_ms"] not in {"", "0"}
    assert set(QUERY_COLUMNS) == set(csv.DictReader((run / "queries.csv").open(encoding="utf-8")).fieldnames)
    builds = list(csv.DictReader((run / "builds.csv").open(encoding="utf-8")))
    assert len(builds) == 2
    assert all(row["build_ms"] != "" for row in builds)
    matches = list(csv.DictReader((run / "matches.csv").open(encoding="utf-8")))
    distance = float.fromhex(matches[0]["distance_hex"])
    assert distance.hex() == matches[0]["distance_hex"]
    workload = load_workload(tmp_path / "data" / "queries" / "unit" / "workload.json")
    array_query = workload["queries"][0]
    from civet.bench import bind_inputs

    bound = bind_inputs(tmp_path, json.loads(config.read_text(encoding="utf-8")))
    bound["config"] = json.loads(config.read_text(encoding="utf-8"))
    first = ensure_reference(run / "reference", bound, array_query, 3, tmp_path)
    second = ensure_reference(run / "reference", bound, array_query, 1, tmp_path)
    assert first["cache_hit"] is True and second["cache_hit"] is True
    assert len(second["rows"]) == 1
    cached = Path(first["path"])
    original = cached.read_bytes()
    cached.write_bytes(original + b"{")
    with pytest.raises(ValueError, match="not usable"):
        ensure_reference(run / "reference", bound, array_query, 3, tmp_path)
    assert cached.read_bytes() == original + b"{"


def test_worker_reports_its_pid_and_one_thread(tmp_path: Path) -> None:
    config = _project(tmp_path)
    from civet.bench import run_worker

    outcome = run_worker(config, "exhaustive", tmp_path / "worker", tmp_path)
    hello = outcome["hello"]
    assert hello["numba_threads"] == 1
    assert int(hello["pid"]) == int(outcome["worker_pid"])
    assert outcome["status"] == "ok"
    assert len([item for item in outcome["events"] if item["event"] == "build_end"]) == 1
    assert len([item for item in outcome["events"] if item["event"] == "query_end"]) == 2


def test_timeouts_memory_guards_and_crash(tmp_path: Path) -> None:
    status = tmp_path / "status.jsonl"
    limits = {
        "query_s": 0.3,
        "build_s": 0.3,
        "worker_s": 0.4,
        "rss_soft": 1,
        "rss_hard": 10**15,
        "available_soft": 1,
        "available_hard": 1,
    }
    hang = execute_job({"kind": "hang", "phase": "query", "root": str(tmp_path)}, limits, tmp_path / "hang", status)
    assert hang["status"] == "timeout"
    assert hang["leftovers"] == []
    soft_limits = dict(limits, worker_s=5, query_s=5, build_s=5, rss_hard=10**15)
    jobs = [
        {"kind": "hold_memory", "root": str(tmp_path), "scale_rank": 0, "hold_s": 0.35},
        {"kind": "hang", "phase": "worker", "root": str(tmp_path), "scale_rank": 1},
    ]
    outcomes = run_job_list(jobs, soft_limits, tmp_path / "soft", status)
    assert outcomes[0]["soft"] is True
    assert outcomes[1]["status"] == "skipped"
    hard_limits = dict(soft_limits, rss_hard=1)
    hard = execute_job({"kind": "hold_memory", "root": str(tmp_path), "hold_s": 0.2}, hard_limits, tmp_path / "hard", status)
    assert hard["status"] == "oom_guard"
    assert hard["leftovers"] == []
    child = execute_job({"kind": "child_memory", "root": str(tmp_path), "hold_s": 0.35}, soft_limits, tmp_path / "child", status)
    child_pids = [int(item["pid"]) for item in child["events"] if item["event"] == "child_pid"]
    seen = {pid for sample in child["samples"] for pid in sample["pids"]}
    assert child_pids and child_pids[0] in seen
    assert max(sample["rss"] for sample in child["samples"]) > min(sample["rss"] for sample in child["samples"])
    held = execute_job({"kind": "hold_memory", "root": str(tmp_path), "bytes": 32 * 1024 * 1024, "hold_s": 0.45}, dict(soft_limits, rss_soft=10**15), tmp_path / "hold", status)
    assert held["status"] == "ok"
    assert max(sample["rss"] for sample in held["samples"]) - min(sample["rss"] for sample in held["samples"]) >= 8 * 1024 * 1024
    prior = tmp_path / "kept.csv"
    prior.write_text("status\nok\n", encoding="utf-8")
    crashed = execute_job({"kind": "crash", "root": str(tmp_path)}, soft_limits, tmp_path / "crash", status)
    assert crashed["status"] == "error"
    assert prior.read_text(encoding="utf-8") == "status\nok\n"


def test_correctness_failure_stops_later_methods(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _project(tmp_path)
    import civet.bench as bench

    original = bench._search_job

    def faulty(*args, **kwargs):
        job = original(*args, **kwargs)
        job["fault"] = "bad_result"
        return job

    monkeypatch.setattr(bench, "_search_job", faulty)
    code = run_experiment(config, tmp_path / "bad", tmp_path)
    assert code == 1
    run = next((tmp_path / "bad").iterdir())
    rows = list(csv.DictReader((run / "queries.csv").open(encoding="utf-8")))
    assert rows[0]["correctness_status"] == "fail"
    assert "pair" not in {row["method"] for row in rows if row["status"] == "ok"}
    assert list((run / "failures").glob("*.json"))


def test_formal_directory_is_rejected(tmp_path: Path) -> None:
    config = _project(tmp_path)
    with pytest.raises(ValueError, match="formal"):
        run_experiment(config, tmp_path / "results" / "formal", tmp_path)


def test_e0_three_k_and_length_47(tmp_path: Path) -> None:
    code = run_experiment(ROOT / "configs" / "smoke.json", tmp_path / "e0", ROOT)
    assert code == 0
    run = next((tmp_path / "e0").iterdir())
    rows = list(csv.DictReader((run / "queries.csv").open(encoding="utf-8")))
    timing = [row for row in rows if row["timing_set"] == "true"]
    extra = [row for row in rows if row["timing_set"] == "false"]
    assert len(timing) == 75
    assert {row["k"] for row in timing} == {"1", "3", "100"}
    assert {row["method"] for row in timing} == {"exhaustive", "pair", "block", "envelope", "usi"}
    assert all(row["status"] == "ok" and row["correctness_status"] == "pass" and row["pruned_total"] == "0" for row in rows)
    assert {row["query_id"] for row in extra} == {"6"}
    assert all(row["query_length"] == "47" for row in extra)
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["candidate_count"] == 692
    from civet.bench import _git_identity

    git = _git_identity(ROOT)
    assert manifest["git_commit"] == git["git_commit"]
    assert manifest["repository_status"] == git["repository_status"]


def test_published_query_bytes_stay_unchanged() -> None:
    assert _published_hashes() == PUBLISHED


def _cache_bound(store, lengths):
    from civet.bench_worker import store_fingerprint

    return {
        "store": store,
        "lengths": lengths,
        "dataset": {"version": "v-test"},
        "store_fingerprint": store_fingerprint(store),
        "config": {
            "dataset_manifest_sha256": "ab" * 32,
            "processed_sha256": "cd" * 32,
        },
    }


def _write_cache(cache: Path, bound, query: dict, k: int, document: dict) -> Path:
    from civet.bench import _digest, _reference_key

    key = _reference_key(bound, query, k, cache)
    document = dict(document)
    document["key"] = key
    document["k"] = k
    path = cache / f"{_digest(key)}.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_reference_cache_rejects_the_three_counterexamples(tmp_path: Path) -> None:
    from civet.bench import _match_hash, _read_reference
    from civet.types import SeriesRecord

    values = np.array([0.0, 1.0, 2.0, 3.0], dtype=np.float64)
    store = SeriesStore((SeriesRecord(1, values),))
    lengths = LengthRange(2, 2)
    bound = _cache_bound(store, lengths)
    query = {"query_id": 1, "query_sha256": "ef" * 32}
    rows = [
        {"distance_hex": float(0.1).hex(), "series_id": 1, "start": 0, "length": 2},
        {"distance_hex": float(0.2).hex(), "series_id": 1, "start": 1, "length": 2},
        {"distance_hex": float(0.3).hex(), "series_id": 1, "start": 2, "length": 2},
    ]
    cache = tmp_path / "cache"
    cache.mkdir()
    path = _write_cache(cache, bound, query, 3, {"total_candidates": 3, "matches": rows, "match_hash": _match_hash(rows)})
    original = path.read_bytes()
    accepted = _read_reference(cache, bound, query, 3, tmp_path)
    assert accepted is not None and len(accepted["rows"]) == 3
    document = json.loads(path.read_text(encoding="utf-8"))
    document["key"]["query_sha256"] = "00" * 32
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ValueError, match="not usable"):
        _read_reference(cache, bound, query, 3, tmp_path)
    assert path.read_bytes() != original
    path.write_bytes(original)
    empty = json.loads(original.decode("utf-8"))
    empty["total_candidates"] = 0
    empty["matches"] = []
    empty["match_hash"] = _match_hash([])
    path.write_text(json.dumps(empty), encoding="utf-8")
    with pytest.raises(ValueError, match="not usable"):
        _read_reference(cache, bound, query, 3, tmp_path)
    short = SeriesStore((SeriesRecord(1, np.array([0.0, 1.0], dtype=np.float64)),))
    short_bound = _cache_bound(short, LengthRange(2, 2))
    nan_rows = [{"distance_hex": float("nan").hex(), "series_id": 1, "start": 0, "length": 2}]
    nan_cache = tmp_path / "nan"
    nan_cache.mkdir()
    _write_cache(nan_cache, short_bound, query, 1, {"total_candidates": 1, "matches": nan_rows, "match_hash": _match_hash(nan_rows)})
    with pytest.raises(ValueError, match="not usable"):
        _read_reference(nan_cache, short_bound, query, 1, tmp_path)


def test_query_peak_does_not_borrow_a_later_sample() -> None:
    from civet.bench import _query_peak

    samples = [{"t": 10.2, "rss": 50, "phase": "between_queries", "query_id": None, "k": None}]
    events = [
        {"event": "query_start", "query_id": 1, "k": 1, "_received": 10.0},
        {"event": "query_end", "query_id": 1, "k": 1, "_received": 10.05},
    ]
    assert _query_peak(samples, events, 1, 1) is None


def test_provenance_requires_window_bytes(tmp_path: Path) -> None:
    from civet.bench import _provenance
    from civet.types import SeriesRecord
    from civet.workload import _window_sha

    values = np.array([1.0, 2.0, 3.0, 4.0], dtype=np.float64)
    store = SeriesStore((SeriesRecord(1, values),))
    window = values[0:2]
    query = {"source_series_id": 1, "source_start": 0, "source_length": 2, "source_window_sha256": _window_sha(window)}
    flags = _provenance(query, store, LengthRange(2, 3), [])
    assert flags["source_window_present"] is True and flags["source_candidate_eligible"] is True
    query["source_window_sha256"] = "00" * 32
    denied = _provenance(query, store, LengthRange(2, 3), [])
    assert denied["source_window_present"] is False and denied["source_candidate_eligible"] is False


def test_config_schema_rejects_nested_and_duplicate_fields(tmp_path: Path) -> None:
    config = _project(tmp_path)
    document = json.loads(config.read_text(encoding="utf-8"))
    document["index"]["extra"] = 1
    config.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ValueError, match="index schema"):
        load_config(config)
    document["index"].pop("extra")
    document["methods"] = ["exhaustive", "exhaustive"]
    config.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ValueError, match="unique"):
        load_config(config)
    document["methods"] = ["exhaustive"]
    document["extra_query_ids"] = [1]
    config.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ValueError, match="overlap"):
        load_config(config)


def test_scripted_duplicate_query_stops_and_cleans_up(tmp_path: Path) -> None:
    from civet.bench import BenchFailure

    seen: set[tuple[int, int]] = set()

    def on_event(event: dict) -> None:
        if event.get("event") != "query_end":
            return
        key = (event["query_id"], event["k"])
        if key in seen:
            raise BenchFailure("duplicate")
        seen.add(key)

    outcome = execute_job(
        {
            "kind": "scripted",
            "events": [
                {"event": "query_end", "query_id": 1, "k": 1},
                {"event": "query_end", "query_id": 1, "k": 1},
            ],
        },
        {"query_s": 5, "build_s": 5, "worker_s": 5, "rss_soft": 10**15, "rss_hard": 10**15, "available_soft": 1, "available_hard": 1},
        tmp_path / "scripted",
        tmp_path / "status.jsonl",
        on_event,
    )
    assert outcome["status"] == "error"
    assert outcome["leftovers"] == []
    assert seen == {(1, 1)}


@pytest.mark.parametrize(
    ("fault", "second_status", "worker_status"),
    [
        ("crash_after_first", "error", "error"),
        ("hang_second", "timeout", "timeout"),
        ("bad_second", "error", "error"),
    ],
)
def test_partial_results_survive_the_second_query(tmp_path: Path, fault: str, second_status: str, worker_status: str) -> None:
    import civet.bench as bench

    config = _project(tmp_path)
    document = json.loads(config.read_text(encoding="utf-8"))
    document["methods"] = ["exhaustive", "pair"]
    document["search"]["k"] = [1]
    document["query_ids"] = [1, 2]
    document["query_timeout_s"] = 2
    document["worker_timeout_s"] = 30
    config.write_text(json.dumps(document), encoding="utf-8")
    original = bench._search_job

    def failing(*args, **kwargs):
        job = original(*args, **kwargs)
        job["fault"] = fault
        return job

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(bench, "_search_job", failing)
    try:
        code = run_experiment(config, tmp_path / "partial", tmp_path)
    finally:
        monkeypatch.undo()
    assert code == 1
    run = next(path for path in (tmp_path / "partial").iterdir() if (path / "queries.csv").exists())
    rows = list(csv.DictReader((run / "queries.csv").open(encoding="utf-8")))
    first = [row for row in rows if row["query_id"] == "1" and row["method"] == "exhaustive"]
    second = [row for row in rows if row["query_id"] == "2" and row["method"] == "exhaustive"]
    assert len(first) == 1 and first[0]["status"] == "ok" and first[0]["correctness_status"] == "pass"
    assert len(second) == 1 and second[0]["status"] == second_status
    if fault == "bad_second":
        assert second[0]["correctness_status"] == "fail"
    assert all(row["status"] == "skipped" and row["reason"] == "not_started" for row in rows if row["method"] == "pair")
    keys = [(row["method"], row["query_id"], row["k"]) for row in rows]
    assert len(keys) == len(set(keys)) == 4
    builds = list(csv.DictReader((run / "builds.csv").open(encoding="utf-8")))
    assert builds[0]["status"] == "ok"
    assert builds[0]["worker_status"] == worker_status


def test_reference_worker_timeout_cleans_up(tmp_path: Path) -> None:
    config = _project(tmp_path)
    document = json.loads(config.read_text(encoding="utf-8"))
    workload = load_workload(tmp_path / document["workload_manifest"])
    query = workload["queries"][0]
    from civet.bench import bind_inputs

    bound = bind_inputs(tmp_path, document)
    outcome = execute_job(
        {
            "kind": "reference",
            "fault": "hang_query",
            "root": str(tmp_path.resolve()),
            "dataset_manifest": document["dataset_manifest"],
            "dataset_manifest_sha256": document["dataset_manifest_sha256"],
            "processed_sha256": document["processed_sha256"],
            "store_fingerprint": bound["store_fingerprint"],
            "search_series_ids": None,
            "lo": 4,
            "hi": 8,
            "queries": [{"query_id": 1, "path": query["query_path"], "sha256": query["query_sha256"], "k": 1}],
        },
        {"query_s": 0.4, "build_s": 30, "worker_s": 30, "rss_soft": 10**15, "rss_hard": 10**15, "available_soft": 1, "available_hard": 1},
        tmp_path / "reference",
        tmp_path / "status.jsonl",
    )
    assert outcome["status"] == "timeout"
    assert outcome["reason"] == "query_timeout"
    assert outcome["leftovers"] == []


def test_scale_gate_stops_higher_rank(tmp_path: Path) -> None:
    from civet.bench import run_schedule

    source = _project(tmp_path)
    low = json.loads(source.read_text(encoding="utf-8"))
    low["methods"] = ["exhaustive"]
    low["search"]["k"] = [1]
    low["rss_soft_bytes"] = 1
    low["rss_hard_bytes"] = 10**15
    low["available_ram_min_bytes"] = 1
    first = tmp_path / "low.json"
    second = tmp_path / "high.json"
    first.write_text(json.dumps(low), encoding="utf-8")
    high = dict(low)
    high["rss_soft_bytes"] = 8 * 1024**3
    high["rss_hard_bytes"] = 12 * 1024**3
    second.write_text(json.dumps(high), encoding="utf-8")
    code = run_schedule(
        [{"config": first, "scale_rank": 0}, {"config": second, "scale_rank": 1}],
        tmp_path / "sched",
        tmp_path,
    )
    assert code == 2
    skipped = [path for path in (tmp_path / "sched").iterdir() if "skipped" in path.name]
    assert skipped
    assert "rss_soft_limit" in (skipped[0] / "status.jsonl").read_text(encoding="utf-8")


def test_hard_gate_stops_the_schedule(tmp_path: Path) -> None:
    from civet.bench import run_schedule

    source = _project(tmp_path)
    low = json.loads(source.read_text(encoding="utf-8"))
    low["methods"] = ["exhaustive"]
    low["search"]["k"] = [1]
    low["rss_soft_bytes"] = 1
    low["rss_hard_bytes"] = 1
    low["available_ram_min_bytes"] = 1
    first = tmp_path / "hard.json"
    second = tmp_path / "later.json"
    first.write_text(json.dumps(low), encoding="utf-8")
    second.write_text(json.dumps(low), encoding="utf-8")
    code = run_schedule(
        [{"config": first, "scale_rank": 0}, {"config": second, "scale_rank": 0}],
        tmp_path / "hard-sched",
        tmp_path,
    )
    assert code == 1
    skipped = [path for path in (tmp_path / "hard-sched").iterdir() if "skipped" in path.name]
    assert skipped
    assert "stopped_after_previous_failure" in (skipped[0] / "status.jsonl").read_text(encoding="utf-8")


def test_duplicate_query_ids_are_rejected(tmp_path: Path) -> None:
    config = _project(tmp_path)
    document = json.loads(config.read_text(encoding="utf-8"))
    document["query_ids"] = [1, 1]
    config.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ValueError, match="query_ids contains a duplicate"):
        load_config(config)
    document["query_ids"] = [1]
    document["extra_query_ids"] = [2, 2]
    config.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ValueError, match="extra_query_ids contains a duplicate"):
        load_config(config)


def test_stats_reject_compensating_and_non_integers() -> None:
    from civet.bench import BenchFailure, _check_stats, _finite_query_ms

    total = 3
    stats = {name: 0 for name in (
        "total_candidates", "exact_evaluated", "pruned_pair", "pruned_block", "pruned_env", "pruned_node",
        "pruned_start", "visited_nodes", "visited_leaves", "visited_envelopes", "bound_calls",
        "uncertified_fallbacks", "heap_updates", "seed_exact_evaluated", "refinement_exact_evaluated",
    )}
    stats.update(total_candidates=total, exact_evaluated=total, refinement_exact_evaluated=total, is_exact=True)
    _check_stats(stats, total, False)
    broken = dict(stats)
    broken["pruned_pair"] = 1
    broken["pruned_block"] = -1
    with pytest.raises(BenchFailure, match="non-negative"):
        _check_stats(broken, total, False)
    one_side = dict(stats)
    one_side["pruned_pair"] = 1
    one_side["exact_evaluated"] = total - 1
    one_side["refinement_exact_evaluated"] = total - 1
    with pytest.raises(BenchFailure, match="uncertified"):
        _check_stats(one_side, total, False)
    for bad in (True, 1.0, "1"):
        altered = dict(stats)
        altered["exact_evaluated"] = bad
        with pytest.raises(BenchFailure, match="non-negative"):
            _check_stats(altered, total, False)
    for bad_ms in (float("nan"), -1.0, True, "1"):
        with pytest.raises(BenchFailure, match="query_ms"):
            _finite_query_ms(bad_ms)


def test_stop_skips_a_recycled_pid() -> None:
    from civet.bench import _stop_processes

    before = psutil.Process(os.getpid()).create_time()
    leftovers = _stop_processes({os.getpid(): 1.0})
    assert leftovers == []
    assert psutil.Process(os.getpid()).create_time() == before


def test_bad_json_cleans_up_the_worker(tmp_path: Path) -> None:
    outcome = execute_job(
        {"kind": "scripted", "protocol_fault": "bad_json", "events": []},
        {"query_s": 5, "build_s": 5, "worker_s": 5, "rss_soft": 10**15, "rss_hard": 10**15, "available_soft": 1, "available_hard": 1},
        tmp_path / "protocol",
        tmp_path / "status.jsonl",
    )
    assert outcome["status"] == "error"
    assert outcome["leftovers"] == []
    assert outcome["returncode"] is not None


def test_reference_results_are_not_published_before_identity(tmp_path: Path) -> None:
    import civet.bench as bench
    from civet.bench import BenchFailure, _generate_references, bind_inputs

    config = _project(tmp_path)
    document = json.loads(config.read_text(encoding="utf-8"))
    bound = bind_inputs(tmp_path, document)
    bound["config"] = document
    query = bound["queries"][0]
    cache = tmp_path / "reference"
    original = bench.execute_job

    def early(job, *args, **kwargs):
        job["fault"] = "early_query_end"
        return original(job, *args, **kwargs)

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(bench, "execute_job", early)
    try:
        with pytest.raises(BenchFailure):
            _generate_references(cache, bound, [(query, 1)], tmp_path, {"query_s": 30, "build_s": 30, "worker_s": 30, "rss_soft": 10**15, "rss_hard": 10**15, "available_soft": 1, "available_hard": 1}, tmp_path / "worker", tmp_path / "status.jsonl")
    finally:
        monkeypatch.undo()
    assert list(cache.glob("*.json")) == []


def _git_env() -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "GIT_AUTHOR_NAME": "civet-fixture",
            "GIT_AUTHOR_EMAIL": "civet-fixture@example.com",
            "GIT_COMMITTER_NAME": "civet-fixture",
            "GIT_COMMITTER_EMAIL": "civet-fixture@example.com",
        }
    )
    return env


def _approval(root: Path, config: Path, commit: str, source: str, lock_sha: str, *, source_override: str | None = None, test_fixture: bool = True) -> Path:
    from civet.bench import _config_sha256

    path = root / "docs" / "formal_release_approval.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    document = {
        "schema_version": 1,
        "test_fixture": test_fixture,
        "git_commit": commit,
        "source_tree_sha256": source if source_override is None else source_override,
        "lock_sha256": lock_sha,
        "config_sha256": {config.name: _config_sha256(config)},
        "human_review": "fixture review record for this temporary repository",
        "scope_acceptance": "FUNCTIONAL_NO_PRUNING",
        "api_experiment_freeze": True,
        "known_deviations_accepted": True,
        "runtime_certification": "PENDING",
        "production_pruning": "DISABLED_UNCERTIFIED_ENVIRONMENT",
        "no_paper_pruning_speedup_claim": True,
    }
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _git_init(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init"], cwd=path, check=True, env=_git_env(), capture_output=True)


def test_formal_gate_rejects_missing_and_mismatched_approval(tmp_path: Path) -> None:
    from civet.bench import _sha256_file, _source_tree_sha, formal_release_status

    no_commit = tmp_path / "no-commit"
    _git_init(no_commit)
    status = formal_release_status(no_commit)
    assert status["ready"] is False
    assert "no_head" in status["reasons"]
    assert "missing_approval" in status["reasons"]
    project = tmp_path / "project"
    config = _project(project)
    (project / "src" / "civet").mkdir(parents=True)
    (project / "src" / "civet" / "marker.py").write_text("marker = 1\n", encoding="utf-8")
    lock = project / "requirements-lock.txt"
    lock.write_text("fixture\n", encoding="utf-8")
    (project / "docs").mkdir()
    (project / "docs" / "keep.txt").write_text("tracked\n", encoding="utf-8")
    env = _git_env()
    subprocess.run(["git", "init"], cwd=project, check=True, env=env, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=project, check=True, env=env, capture_output=True)
    subprocess.run(["git", "commit", "-m", "fixture"], cwd=project, check=True, env=env, capture_output=True)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=project, check=True, env=env, capture_output=True, text=True).stdout.strip()
    committed = formal_release_status(project)
    assert committed["ready"] is False
    assert committed["git_commit"] == commit
    assert "missing_approval" in committed["reasons"]
    wrong_commit = _approval(project, config, "0" * 40, _source_tree_sha(project), _sha256_file(lock))
    mismatched_commit = formal_release_status(project, wrong_commit, [config])
    assert mismatched_commit["ready"] is False
    assert "commit_mismatch" in mismatched_commit["reasons"]
    approval = _approval(project, config, commit, _source_tree_sha(project), _sha256_file(lock), source_override="0" * 64)
    mismatched = formal_release_status(project, approval, [config])
    assert mismatched["ready"] is False
    assert "source_mismatch" in mismatched["reasons"]
    live = formal_release_status(ROOT, approval, [config])
    assert live["ready"] is False
    assert "test_fixture_cannot_authorize_project" in live["reasons"]
    single = json.loads(approval.read_text(encoding="utf-8"))
    single["source_tree_sha256"] = _source_tree_sha(project)
    single["review_mode"] = "SINGLE_OWNER"
    single["independent_human_review"] = "NOT_PERFORMED"
    single["human_review"] = "owner scope confirmation for this temporary repository"
    approval.write_text(json.dumps(single), encoding="utf-8")
    incomplete = formal_release_status(project, approval, [config])
    assert incomplete["ready"] is False
    assert "missing_owner_scope_acceptance" in incomplete["reasons"]
    single["owner_scope_acceptance"] = "CONFIRMED"
    approval.write_text(json.dumps(single), encoding="utf-8")
    accepted = formal_release_status(project, approval, [config])
    assert accepted["ready"] is True
    assert accepted["review_mode"] == "SINGLE_OWNER"
    assert accepted["independent_human_review"] == "NOT_PERFORMED"
    single["independent_human_review"] = "PASSED"
    approval.write_text(json.dumps(single), encoding="utf-8")
    claimed = formal_release_status(project, approval, [config])
    assert claimed["ready"] is False
    assert "independent_review_not_recorded" in claimed["reasons"]
    lock.unlink()
    approval.write_text(json.dumps({**json.loads(approval.read_text(encoding="utf-8")), "lock_sha256": None}), encoding="utf-8")
    missing_lock = formal_release_status(project, approval, [config])
    assert missing_lock["ready"] is False
    assert "missing_lock" in missing_lock["reasons"]


def test_matching_fixture_can_enter_a_temporary_formal_directory(tmp_path: Path) -> None:
    from civet.bench import _sha256_file, _source_tree_sha, formal_release_status

    config = _project(tmp_path)
    document = json.loads(config.read_text(encoding="utf-8"))
    document["methods"] = ["exhaustive"]
    document["search"]["k"] = [1]
    document["query_ids"] = [1]
    config.write_text(json.dumps(document), encoding="utf-8")
    (tmp_path / "src" / "civet").mkdir(parents=True)
    (tmp_path / "src" / "civet" / "marker.py").write_text("marker = 1\n", encoding="utf-8")
    lock = tmp_path / "requirements-lock.txt"
    lock.write_text("fixture\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "keep.txt").write_text("tracked\n", encoding="utf-8")
    env = _git_env()
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, env=env, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True, env=env, capture_output=True)
    subprocess.run(["git", "commit", "-m", "fixture"], cwd=tmp_path, check=True, env=env, capture_output=True)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, check=True, env=env, capture_output=True, text=True).stdout.strip()
    approval = _approval(tmp_path, config, commit, _source_tree_sha(tmp_path), _sha256_file(lock))
    status = formal_release_status(tmp_path, approval, [config])
    assert status["ready"] is True
    code = run_experiment(config, tmp_path / "results" / "formal", tmp_path)
    assert code == 0
    runs = [path for path in (tmp_path / "results" / "formal").iterdir() if path.is_dir() and "skipped" not in path.name]
    assert len(runs) == 1
    snapshot = (runs[0] / "approval_snapshot.json").read_bytes()
    assert hashlib.sha256(snapshot).hexdigest() == hashlib.sha256(approval.read_bytes()).hexdigest()
    manifest = json.loads((runs[0] / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["approval_sha256"] == hashlib.sha256(snapshot).hexdigest()
    assert manifest["config_sha256"] != manifest["config_file_sha256"]
    aggregate = json.loads((runs[0] / "aggregate_status.json").read_text(encoding="utf-8"))
    assert aggregate["aggregate_usable"] is True
    ledger = json.loads((tmp_path / "results" / "formal" / "budget_ledger.json").read_text(encoding="utf-8"))
    assert ledger["consumed_s"] > 0.0


def test_formal_gate_stays_closed(tmp_path: Path) -> None:
    from civet.bench import formal_release_status

    project = tmp_path / "closed"
    _git_init(project)
    (project / "src" / "civet").mkdir(parents=True)
    (project / "src" / "civet" / "marker.py").write_text("marker = 1\n", encoding="utf-8")
    (project / "requirements-lock.txt").write_text("fixture\n", encoding="utf-8")
    (project / "docs").mkdir()
    (project / "docs" / "keep.txt").write_text("tracked\n", encoding="utf-8")
    env = _git_env()
    subprocess.run(["git", "add", "-A"], cwd=project, check=True, env=env, capture_output=True)
    subprocess.run(["git", "commit", "-m", "fixture"], cwd=project, check=True, env=env, capture_output=True)
    status = formal_release_status(project)
    assert status["ready"] is False
    assert "missing_approval" in status["reasons"]
    assert "no_head" not in status["reasons"]
    assert status["runtime_certification"] == "PENDING"
    assert status["production_pruning"] == "DISABLED_UNCERTIFIED_ENVIRONMENT"
    assert not (project / "docs" / "formal_release_approval.json").exists()


def test_formal_fault_and_stand_in_do_not_start(tmp_path: Path) -> None:
    from civet.bench import execute_job

    limits = {"query_s": 30, "build_s": 30, "worker_s": 30, "rss_soft": 10**15, "rss_hard": 10**15, "available_soft": 1, "available_hard": 1}
    fault = execute_job({"kind": "search", "formal": True, "fault": "hang_query"}, limits, tmp_path / "fault", tmp_path / "fault.jsonl")
    assert fault["status"] == "error"
    assert fault["reason"] == "formal_fault_injection_rejected"
    assert fault["leftovers"] == []
    assert fault["returncode"] is None
    stand_in = execute_job({"kind": "scripted", "formal": True, "events": []}, limits, tmp_path / "stand", tmp_path / "stand.jsonl")
    assert stand_in["reason"] == "formal_stand_in_rejected"
    assert list(tmp_path.glob("job-*.json")) == []


def test_formal_budget_is_not_reset_by_a_later_schedule(tmp_path: Path) -> None:
    from civet.bench import FORMAL_WALL_CLOCK_BUDGET_S, _read_formal_ledger, _write_formal_ledger, formal_release_status

    config = _project(tmp_path)
    document = json.loads(config.read_text(encoding="utf-8"))
    document["methods"] = ["exhaustive"]
    document["search"]["k"] = [1]
    document["query_ids"] = [1]
    document["experiment"] = "e2"
    config.write_text(json.dumps(document), encoding="utf-8")
    (tmp_path / "src" / "civet").mkdir(parents=True)
    (tmp_path / "src" / "civet" / "marker.py").write_text("marker = 1\n", encoding="utf-8")
    lock = tmp_path / "requirements-lock.txt"
    lock.write_text("fixture\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "keep.txt").write_text("tracked\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("results/\n", encoding="utf-8")
    env = _git_env()
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, env=env, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True, env=env, capture_output=True)
    subprocess.run(["git", "commit", "-m", "fixture"], cwd=tmp_path, check=True, env=env, capture_output=True)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, check=True, env=env, capture_output=True, text=True).stdout.strip()
    from civet.bench import _sha256_file, _source_tree_sha

    _approval(tmp_path, config, commit, _source_tree_sha(tmp_path), _sha256_file(lock))
    out = tmp_path / "results" / "formal"
    _write_formal_ledger(out, float(FORMAL_WALL_CLOCK_BUDGET_S), [])
    code = run_experiment(config, out, tmp_path)
    assert code == 2
    assert _read_formal_ledger(out)["consumed_s"] == float(FORMAL_WALL_CLOCK_BUDGET_S)
    skipped = [path for path in out.iterdir() if path.is_dir() and "skipped" in path.name]
    assert skipped
    assert "wall_clock_budget" in (skipped[0] / "status.jsonl").read_text(encoding="utf-8")
    assert formal_release_status(tmp_path, config_paths=[config])["ready"] is True
    assert list(out.glob("**/job-*.json")) == []


def test_reserved_experiment_releases_only_its_hold() -> None:
    from civet.bench import _active_reserve, _reserve_key

    assert _reserve_key("e2") is None
    assert _active_reserve([]) == 701
    assert _reserve_key("ext001") == "e9"
    assert _active_reserve(["e6", "e9", "e10"]) == 0
    assert _active_reserve(["e10"]) == 684


def test_identity_change_marks_the_formal_run_unusable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from civet import bench
    from civet.bench import _sha256_file, _source_tree_sha

    config = _project(tmp_path)
    document = json.loads(config.read_text(encoding="utf-8"))
    document["methods"] = ["exhaustive"]
    document["search"]["k"] = [1]
    document["query_ids"] = [1]
    config.write_text(json.dumps(document), encoding="utf-8")
    (tmp_path / "src" / "civet").mkdir(parents=True)
    (tmp_path / "src" / "civet" / "marker.py").write_text("marker = 1\n", encoding="utf-8")
    lock = tmp_path / "requirements-lock.txt"
    lock.write_text("fixture\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "keep.txt").write_text("tracked\n", encoding="utf-8")
    env = _git_env()
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, env=env, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True, env=env, capture_output=True)
    subprocess.run(["git", "commit", "-m", "fixture"], cwd=tmp_path, check=True, env=env, capture_output=True)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, check=True, env=env, capture_output=True, text=True).stdout.strip()
    _approval(tmp_path, config, commit, _source_tree_sha(tmp_path), _sha256_file(lock))
    real = bench._formal_identity
    calls = {"n": 0}

    def flip(*args, **kwargs):
        calls["n"] += 1
        current = real(*args, **kwargs)
        if calls["n"] >= 2:
            changed = dict(current)
            changed["source_tree_sha256"] = "f" * 64
            return changed
        return current

    monkeypatch.setattr(bench, "_formal_identity", flip)
    code = run_experiment(config, tmp_path / "results" / "formal", tmp_path)
    assert code == 1
    runs = [path for path in (tmp_path / "results" / "formal").iterdir() if path.is_dir() and "skipped" not in path.name]
    assert len(runs) == 1
    aggregate = json.loads((runs[0] / "aggregate_status.json").read_text(encoding="utf-8"))
    assert aggregate["aggregate_usable"] is False
    assert list(runs[0].glob("job-*.json")) == []


def test_thread_environment_is_one() -> None:
    for name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMBA_NUM_THREADS"):
        assert os.environ.get(name) == "1"
