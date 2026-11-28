"""Query sampling, remolding, manifest safety, and tiny exact search."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from civet.baseline import exhaustive_search
from civet.bounds import environment_certified
from civet.data import load_store
from civet.index import build_index
from civet.oracle import oracle_distance, oracle_search
from civet.search import exact_search
from civet.synthetic import publish_random_walk
from civet.types import IndexConfig, LengthRange, SearchConfig, SeriesRecord, SeriesStore
from civet.workload import (
    WorkloadConflict,
    _version,
    aggregate_sha256,
    candidate_at_rank,
    load_workload,
    make_queries,
    remold_window,
    sample_ranks,
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "generate_queries.py"


def _env() -> dict[str, str]:
    env = os.environ.copy()
    env["OMP_NUM_THREADS"] = "1"
    env["MKL_NUM_THREADS"] = "1"
    env["OPENBLAS_NUM_THREADS"] = "1"
    env["NUMBA_NUM_THREADS"] = "1"
    env["PYTHONPATH"] = str(ROOT / "src")
    return env


def _states_equal(left: tuple, right: tuple) -> bool:
    if len(left) != len(right) or left[0] != right[0]:
        return False
    for item, other in zip(left[1:], right[1:]):
        if isinstance(item, np.ndarray) or isinstance(other, np.ndarray):
            if not np.array_equal(item, other):
                return False
        elif item != other:
            return False
    return True


def _ceiling(values: np.ndarray, target: int) -> np.ndarray:
    scaled = np.empty(target, dtype=np.float64)
    source_length = int(values.shape[0])
    for position in range(1, target + 1):
        quotient, remainder = divmod(position * source_length, target)
        if remainder != 0:
            quotient += 1
        scaled[position - 1] = values[quotient - 1]
    return scaled


def _population_std(values: np.ndarray) -> float:
    centered = values - float(np.mean(values))
    return float(np.sqrt(float(np.mean(centered * centered))))


def _publish_small(root: Path, n: int = 80, seed: int = 11) -> dict[str, object]:
    return publish_random_walk(root, n, seed)


def _identity(root: Path, result: dict[str, object]) -> tuple[Path, dict[str, object], str]:
    path = root / str(result["manifest_path"])
    document = json.loads(path.read_text(encoding="utf-8"))
    return path, document, hashlib.sha256(path.read_bytes()).hexdigest()


def _make(root: Path, published: dict[str, object], **overrides: object) -> dict[str, object]:
    path, document, digest = _identity(root, published)
    store = load_store(path)
    arguments = {
        "query_length": 8,
        "noise_ratio": 0.0,
        "dataset_id": document["dataset_id"],
        "source_dataset_version": document["version"],
        "source_manifest_path": str(published["manifest_path"]).replace("\\", "/"),
        "source_manifest_sha256": digest,
        "source_processed_sha256": document["processed_sha256"],
        "out_relative": "data/queries/case",
        "root": root,
        "workload_id": "case",
        "purpose": "core",
    }
    arguments.update(overrides)
    return make_queries(store, LengthRange(4, 6), 3, 19, "remolded", **arguments)


def _rewrite(root: Path, trial: Path, mutate, recompute_version: bool) -> Path:
    import shutil

    shutil.copytree(root / "data", trial / "data")
    path = trial / "data" / "queries" / "case" / "workload.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    mutate(document)
    if recompute_version:
        document["workload_sha256"] = ""
        document["workload_version"] = _version(document)
    document["workload_sha256"] = aggregate_sha256(document)
    text = (json.dumps(document, indent=2, ensure_ascii=True) + "\n").encode("utf-8")
    path.write_bytes(text)
    path.with_name("workload.sha256").write_text(hashlib.sha256(text).hexdigest() + "\n", encoding="ascii")
    return path


def test_review_counterexamples_are_rejected_after_hash_rewrite(tmp_path: Path) -> None:
    published = _publish_small(tmp_path)
    _make(tmp_path, published)

    def duplicate(document: dict) -> None:
        rows = document["compatible_datasets"][0]["queries"]
        rows[1] = dict(rows[0])

    def widen(document: dict) -> None:
        document["source_length_range"] = [32, 64]

    def bogus(document: dict) -> None:
        document["workload_version"] = "bogus"

    def negative_noise(document: dict) -> None:
        document["queries"][0]["noise_std"] = -1.0

    cases = (
        (duplicate, "each query_id once"),
        (widen, "source_length"),
        (bogus, "workload_version"),
        (negative_noise, "noise_std"),
    )
    for index, (mutate, message) in enumerate(cases):
        path = _rewrite(tmp_path, tmp_path / f"trial{index}", mutate, recompute_version=mutate is not bogus)
        with pytest.raises(ValueError, match=message):
            load_workload(path)


def test_bool_does_not_count_as_workload_integer() -> None:
    from civet.workload import _require_int

    with pytest.raises(ValueError, match="integer"):
        _require_int("query_count", True, 0, 10)
    with pytest.raises(ValueError, match="integer"):
        _require_int("schema_version", False, 1, 1)


def test_rank_map_is_exhaustive_and_weighted_by_window_count() -> None:
    store = SeriesStore(
        (
            SeriesRecord(1, np.arange(10, dtype=np.float64)),
            SeriesRecord(2, np.arange(6, dtype=np.float64) + 100.0),
        )
    )
    lengths = LengthRange(4, 5)
    expected: list[tuple[int, int, int]] = []
    for record in store:
        for length in range(4, 6):
            for start in range(len(record.values) - length + 1):
                expected.append((record.id, start, length))
    found = [candidate_at_rank(store, lengths, rank).as_tuple() for rank in range(len(expected))]
    assert found == expected
    assert len(found) == len(set(found))
    assert sum(1 for item in found if item[0] == 1) == 13
    assert sum(1 for item in found if item[0] == 2) == 5
    assert found[0] == (1, 0, 4)
    assert found[7] == (1, 0, 5)
    for series_id, start, length in found:
        record = next(item for item in store if item.id == series_id)
        assert start + length <= len(record.values)


def test_illegal_sampling_arguments_are_rejected() -> None:
    store = SeriesStore((SeriesRecord(1, np.arange(12, dtype=np.float64)),))
    with pytest.raises(ValueError):
        sample_ranks(-1, 3, 1)
    with pytest.raises(ValueError):
        remold_window(np.arange(4, dtype=np.float64), 1, 0.05, 1)
    with pytest.raises(ValueError):
        remold_window(np.arange(4, dtype=np.float64), 4, float("nan"), 1)
    with pytest.raises(ValueError):
        make_queries(
            store,
            LengthRange(4, 4),
            1,
            1,
            "fixed",
            query_length=4,
            noise_ratio=0.0,
            dataset_id="x",
            source_dataset_version="v",
            source_manifest_path="data/manifests/x.json",
            source_manifest_sha256="0" * 64,
            source_processed_sha256="0" * 64,
            out_relative="data/queries/x",
            root=ROOT,
            workload_id="x",
            purpose="core",
        )


def test_endpoints_without_replacement_and_short_candidate_set() -> None:
    store = SeriesStore((SeriesRecord(3, np.arange(10, dtype=np.float64)),))
    lengths = LengthRange(8, 8)
    assert candidate_at_rank(store, lengths, 0).as_tuple() == (3, 0, 8)
    assert candidate_at_rank(store, lengths, 2).as_tuple() == (3, 2, 8)
    drawn = sample_ranks(5, 5, 5)
    assert sorted(drawn) == [0, 1, 2, 3, 4]
    assert len(set(drawn)) == 5
    with pytest.raises(ValueError, match="only 5"):
        sample_ranks(5, 5, 6)


def test_generator_is_local_and_remold_matches_an_independent_reference() -> None:
    original = np.random.get_state()
    try:
        before = np.random.get_state()
        window = np.array([1.0, 2.0, 4.0, 8.0], dtype=np.float64)
        query, noise_std = remold_window(window, 6, 0.05, 31)
        after = np.random.get_state()
        assert _states_equal(before, after)
    finally:
        np.random.set_state(original)
    scaled = _ceiling(window, 6)
    deviation = _population_std(window)
    noise = np.random.Generator(np.random.PCG64(31)).standard_normal(6)
    expected = scaled + noise * (0.05 * deviation)
    assert noise_std == pytest.approx(0.05 * deviation)
    assert np.array_equal(query, expected)
    constant, constant_std = remold_window(np.ones(8, dtype=np.float64), 47, 0.05, 3)
    assert constant_std == 0.0
    assert np.array_equal(constant, np.ones(47, dtype=np.float64))
    silent, silent_std = remold_window(window, 47, 0.0, 9)
    assert silent_std == 0.0
    assert np.array_equal(silent, _ceiling(window, 47))


def test_published_query_bytes_match_the_independent_formula(tmp_path: Path) -> None:
    published = _publish_small(tmp_path)
    result = _make(tmp_path, published, noise_ratio=0.05, query_length=47)
    document = load_workload(tmp_path / str(result["manifest_path"]))
    store = load_store(tmp_path / str(published["manifest_path"]))
    assert document["query_length"] == 47
    assert document["source_length_range"] == [4, 6]
    for item in document["queries"]:
        source = store[0].values[int(item["source_start"]) : int(item["source_start"]) + int(item["source_length"])]
        rebuilt, noise_std = remold_window(source, 47, 0.05, int(item["noise_seed"]))
        saved = np.load(tmp_path / str(item["query_path"]), allow_pickle=False)
        independent = _ceiling(source, 47)
        deviation = _population_std(source)
        noise = np.random.Generator(np.random.PCG64(int(item["noise_seed"]))).standard_normal(47)
        expected = independent + noise * (0.05 * deviation)
        assert noise_std == pytest.approx(float(item["noise_std"]))
        assert np.array_equal(saved, expected)
        assert np.array_equal(saved, rebuilt)
        assert saved.shape == (47,)
        assert int(item["source_length"]) not in {47}


def test_reuse_conflict_tamper_and_identity_mismatch(tmp_path: Path) -> None:
    published = _publish_small(tmp_path)
    first = _make(tmp_path, published)
    second = _make(tmp_path, published)
    assert second["status"] == "reused"
    assert second["workload_sha256"] == first["workload_sha256"]
    manifest_path = tmp_path / str(first["manifest_path"])
    original_manifest = manifest_path.read_bytes()
    document = json.loads(original_manifest.decode("utf-8"))
    query_path = tmp_path / str(document["queries"][0]["query_path"])
    original_query = query_path.read_bytes()
    flipped = bytearray(original_query)
    flipped[-1] ^= 0x01
    query_path.write_bytes(flipped)
    with pytest.raises(WorkloadConflict, match="differs"):
        _make(tmp_path, published)
    assert query_path.read_bytes() == flipped
    assert manifest_path.read_bytes() == original_manifest
    query_path.write_bytes(original_query)
    document["source_processed_sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ValueError, match="processed_sha256|workload_sha256|workload_version"):
        load_workload(manifest_path)
    manifest_path.write_bytes(original_manifest)
    with pytest.raises(ValueError, match="escapes|must be"):
        _make(tmp_path, published, out_relative="data/queries/../outside")


def test_query_directory_junction_is_rejected(tmp_path: Path) -> None:
    published = _publish_small(tmp_path)
    external = tmp_path / "external"
    external.mkdir()
    queries = tmp_path / "data" / "queries"
    queries.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        created = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(queries), str(external)],
            check=False,
            capture_output=True,
            text=True,
        )
        if created.returncode != 0:
            pytest.fail(f"junction was not created: {created.stdout} {created.stderr}")
    else:
        queries.symlink_to(external, target_is_directory=True)
    with pytest.raises(ValueError, match="junction|symlink|escapes"):
        _make(tmp_path, published)
    assert list(external.glob("*.npy")) == []


def test_in_project_workload_alias_junction_is_rejected(tmp_path: Path) -> None:
    published = _publish_small(tmp_path)
    made = _make(tmp_path, published)
    case = tmp_path / "data" / "queries" / "case"
    alias = tmp_path / "data" / "queries" / "alias"
    if os.name == "nt":
        created = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(alias), str(case)],
            check=False,
            capture_output=True,
            text=True,
        )
        if created.returncode != 0:
            pytest.fail(f"junction was not created: {created.stdout} {created.stderr}")
    else:
        alias.symlink_to(case, target_is_directory=True)
    with pytest.raises(ValueError, match="junction|symlink"):
        load_workload(alias / "workload.json")
    assert load_workload(tmp_path / str(made["manifest_path"]))["workload_id"] == "case"


def test_independent_processes_publish_the_same_bytes(tmp_path: Path) -> None:
    left = tmp_path / "left"
    right = tmp_path / "right"
    for root in (left, right):
        _publish_small(root, n=64, seed=4)

    def run(root: Path) -> subprocess.CompletedProcess[str]:
        published = json.loads(next((root / "data" / "manifests").glob("*.json")).read_text(encoding="utf-8"))
        manifest = next((root / "data" / "manifests").glob("*.json"))
        relative = manifest.relative_to(root).as_posix()
        assert published["total_points"] == 64
        return subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--root",
                str(root),
                "--manifest",
                relative,
                "--lo",
                "4",
                "--hi",
                "8",
                "--query-length",
                "8",
                "--count",
                "3",
                "--seed",
                "23",
                "--noise",
                "0.05",
                "--out",
                "data/queries/case",
                "--purpose",
                "core",
            ],
            check=False,
            capture_output=True,
            text=True,
            env=_env(),
        )

    first = run(left)
    second = run(right)
    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    left_files = sorted(path for path in (left / "data" / "queries").rglob("*") if path.is_file())
    right_files = sorted(path for path in (right / "data" / "queries").rglob("*") if path.is_file())
    assert [path.relative_to(left) for path in left_files] == [path.relative_to(right) for path in right_files]
    for left_path, right_path in zip(left_files, right_files, strict=True):
        assert hashlib.sha256(left_path.read_bytes()).hexdigest() == hashlib.sha256(right_path.read_bytes()).hexdigest()


def test_cli_help_and_failure_keep_the_parent_environment(tmp_path: Path) -> None:
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--help"],
        check=False,
        capture_output=True,
        text=True,
        env=_env(),
    )
    assert completed.returncode == 0
    assert "--manifest" in completed.stdout
    failed = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(tmp_path), "--manifest", "missing.json", "--lo", "4", "--hi", "8", "--query-length", "8", "--count", "1", "--seed", "1", "--noise", "0", "--out", "data/queries/missing"],
        check=False,
        capture_output=True,
        text=True,
        env=_env(),
    )
    assert failed.returncode != 0
    assert "status=created" not in failed.stdout


def _support():
    import importlib.util

    loaded = sys.modules.get("civet_support_sort")
    if loaded is None:
        path = Path(__file__).with_name("support_sort.py")
        spec = importlib.util.spec_from_file_location("civet_support_sort", path)
        loaded = importlib.util.module_from_spec(spec)
        sys.modules["civet_support_sort"] = loaded
        spec.loader.exec_module(loaded)
    return loaded


def test_tiny_smoke_matches_canonical_keys() -> None:
    manifest = ROOT / "data" / "manifests" / "tiny_correctness-v1-6317dc63da721bdc.json"
    document = load_workload(ROOT / "data" / "queries" / "tiny_smoke" / "workload.json")
    e0 = [item for item in document["queries"] if item["e0"] is True]
    assert len(e0) == 5
    assert [item["role"] for item in e0] == [
        "constant",
        "nondivisible",
        "shorter-than-range",
        "longer-than-range",
        "motif",
    ]
    assert any(item["role"] == "length-47" and item["e0"] is False for item in document["queries"])
    assert document["search_point_count"] <= 128
    source = load_store(manifest)
    selected = tuple(record for record in source if record.id in set(document["search_series_ids"]))
    store = SeriesStore(selected)
    assert sum(len(record.values) for record in store) == document["search_point_count"]
    lengths = LengthRange(3, 9)
    config = IndexConfig(lengths, m=3, W=3, H=3, ws=1, sax_bits=3, leaf_capacity=4)
    mismatches = 0
    for item in e0:
        query = np.load(ROOT / str(item["query_path"]), allow_pickle=False)
        reference = _support().canonical_full_sort(store, query, lengths, 1)
        oracle = oracle_search(store, query, lengths, 1)
        if oracle[0].candidate_id().as_tuple() != reference[0].candidate_id().as_tuple():
            gap = abs(float(oracle[0].distance) - float(reference[0].distance))
            assert gap <= 1e-10
        else:
            assert abs(float(oracle_distance(query, source_window(store, reference[0]))) - float(reference[0].distance)) <= 1e-10
        assert _keys(exhaustive_search(store, query, lengths, 1)) == _keys(reference)
        for method in ("pair", "block", "envelope", "usi"):
            found = exact_search(
                store,
                build_index(store, config, method),
                query,
                SearchConfig(k=1, method=method, certified_pruning=False, max_visit=None),
            )
            if _keys(found) != _keys(reference):
                mismatches += 1
            assert found.is_exact is True
            stats = found.stats
            terminal = (
                stats.exact_evaluated
                + stats.pruned_pair
                + stats.pruned_block
                + stats.pruned_env
                + stats.pruned_node
                + stats.pruned_start
            )
            assert terminal == stats.total_candidates
            assert len(found.matches) == 1
            assert environment_certified() is False
    assert mismatches == 0


def source_window(store: SeriesStore, match) -> np.ndarray:
    record = next(record for record in store if record.id == match.series_id)
    return record.values[match.start : match.start + match.length]


def _keys(result) -> tuple:
    matches = result.matches if hasattr(result, "matches") else result
    return tuple(item.key for item in matches)


def test_published_core_and_pilot_are_separate_fixed_workloads() -> None:
    syn = load_workload(ROOT / "data" / "queries" / "syn_core" / "workload.json")
    gap = load_workload(ROOT / "data" / "queries" / "gap_core" / "workload.json")
    syn_pilot = load_workload(ROOT / "data" / "queries" / "syn_pilot" / "workload.json")
    gap_pilot = load_workload(ROOT / "data" / "queries" / "gap_pilot" / "workload.json")
    assert syn["query_count"] == gap["query_count"] == 20
    assert syn_pilot["query_count"] == gap_pilot["query_count"] == 5
    assert syn["master_seed"] == gap["master_seed"] == 20261125
    assert syn_pilot["master_seed"] == gap_pilot["master_seed"] == 20261124
    assert syn["purpose"] == "core" and syn_pilot["purpose"] == "pilot"
    core_hashes = {item["query_sha256"] for item in syn["queries"]} | {item["query_sha256"] for item in gap["queries"]}
    pilot_hashes = {item["query_sha256"] for item in syn_pilot["queries"]} | {item["query_sha256"] for item in gap_pilot["queries"]}
    assert core_hashes.isdisjoint(pilot_hashes)
    for document, full_points in ((syn, 5000), (gap, 5000), (syn_pilot, 1000), (gap_pilot, 1000)):
        versions = {item["version"] for item in document["compatible_datasets"]}
        assert document["source_dataset_version"] in versions
        for entry in document["compatible_datasets"]:
            flags = [bool(row["self_match_possible"]) for row in entry["queries"]]
            if int(entry["point_count"]) >= full_points and entry["dataset_id"] == document["dataset_id"]:
                assert all(flags)
            if int(entry["point_count"]) == 1000 and document["purpose"] == "core":
                assert entry["version"] != document["source_dataset_version"]
    for item in list(syn_pilot["queries"]) + list(gap_pilot["queries"]):
        assert int(item["source_start"]) + int(item["source_length"]) <= 1000
    assert syn["source_dataset_version"] != syn_pilot["source_dataset_version"]
