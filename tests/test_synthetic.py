"""DATA-002 generator, manifest, and tiny exactness checks."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from civet.baseline import exhaustive_search
from civet.bounds import environment_certified
from civet.data import candidate_count, load_store
from civet.distance import distance_ed
from civet.index import build_index
from civet.oracle import oracle_distance
from civet.search import exact_search
from civet.synthetic import (
    MOTIF,
    SyntheticConflict,
    generate,
    independent_candidate_count,
    planted_plan,
    population_std,
    publish_random_walk,
    publish_tiny,
    tiny_rows,
)
from civet.types import IndexConfig, LengthRange, SearchConfig, SeriesRecord, SeriesStore

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "generate_synthetic.py"
EXPECTED_C = {5000: 163449, 20000: 658449, 50000: 1648449}


def _independent_scale(values: np.ndarray, target: int) -> np.ndarray:
    scaled = np.empty(target, dtype=np.float64)
    source_length = int(values.shape[0])
    for position in range(1, target + 1):
        quotient, remainder = divmod(position * source_length, target)
        if remainder != 0:
            quotient += 1
        scaled[position - 1] = values[quotient - 1]
    return scaled


def _keys(result) -> tuple:
    return tuple(item.key for item in result.matches)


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


def _child_env() -> dict[str, str]:
    env = os.environ.copy()
    env["OMP_NUM_THREADS"] = "1"
    env["MKL_NUM_THREADS"] = "1"
    env["OPENBLAS_NUM_THREADS"] = "1"
    env["NUMBA_NUM_THREADS"] = "1"
    env["PYTHONPATH"] = str(ROOT / "src")
    return env


def _rng_states_equal(left: tuple, right: tuple) -> bool:
    if len(left) != len(right) or left[0] != right[0]:
        return False
    for item, other in zip(left[1:], right[1:]):
        if isinstance(item, np.ndarray) or isinstance(other, np.ndarray):
            if not np.array_equal(item, other):
                return False
        elif item != other:
            return False
    return True


def test_generator_is_deterministic_and_local() -> None:
    original = np.random.get_state()
    try:
        before = np.random.get_state()
        first = generate("random_walk", 32, 20261125)
        after = np.random.get_state()
        assert _rng_states_equal(before, after)
    finally:
        np.random.set_state(original)
    second = generate("random_walk", 32, 20261125)
    other = generate("random_walk", 32, 20261126)
    assert first.dtype == np.float64
    assert first.shape == (32,)
    assert first.flags.c_contiguous
    assert np.isfinite(first).all()
    assert np.array_equal(first, second)
    assert not np.array_equal(first, other)
    increments = np.random.Generator(np.random.PCG64(20261125)).standard_normal(32)
    assert np.array_equal(first, np.cumsum(increments, dtype=np.float64))
    short = generate("random_walk", 8, 7)
    long = generate("random_walk", 20, 7)
    assert np.array_equal(short, long[:8])


def test_invalid_generator_arguments_are_rejected() -> None:
    with pytest.raises(ValueError):
        generate("missing", 4, 1)
    with pytest.raises(ValueError):
        generate("random_walk", True, 1)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        generate("random_walk", 0, 1)
    with pytest.raises(ValueError):
        generate("random_walk", 4, -1)
    with pytest.raises(ValueError):
        generate("random_walk", 4, True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        generate("ar1", 4, 1)


def test_ar1_reuses_innovations_and_matches_iid_at_rho_zero() -> None:
    epsilon = generate("iid_gaussian", 17, 99)
    zero = generate("ar1", 17, 99, rho=0.0)
    paired = generate("ar1", 17, 99, rho=0.7)
    assert np.array_equal(zero, epsilon)
    assert zero[0] == paired[0] == epsilon[0]
    assert not np.array_equal(zero, paired)


def test_candidate_counts_match_the_independent_sum(tmp_path: Path) -> None:
    for size, expected in EXPECTED_C.items():
        assert independent_candidate_count(size) == expected
        result = publish_random_walk(tmp_path, size, 20261125)
        store = load_store(tmp_path / str(result["manifest_path"]))
        assert candidate_count(store, LengthRange(32, 64)) == expected
        assert result["candidate_count"] == expected
        assert result["total_points"] == size
        assert len(store) == 1


def test_manifest_round_trip_and_conflict(tmp_path: Path) -> None:
    first = publish_random_walk(tmp_path, 32, 5)
    manifest = tmp_path / str(first["manifest_path"])
    store = load_store(manifest)
    assert store[0].values.shape == (32,)
    assert np.isfinite(store[0].values).all()
    second = publish_random_walk(tmp_path, 32, 5)
    assert second["status"] == "reused"
    assert second["processed_sha256"] == first["processed_sha256"]
    array_path = tmp_path / "data" / "processed" / "syn_rw" / str(first["version"]) / "series_000001.npy"
    original = array_path.read_bytes()
    damaged = bytearray(original)
    damaged[-1] ^= 0x01
    array_path.write_bytes(damaged)
    with pytest.raises(SyntheticConflict):
        publish_random_walk(tmp_path, 32, 5)
    assert array_path.read_bytes() == damaged
    with pytest.raises(ValueError, match="sha256"):
        load_store(manifest)
    array_path.write_bytes(original)
    assert load_store(manifest)[0].id == 1


def test_independent_processes_match(tmp_path: Path) -> None:
    def run(target: Path) -> str:
        completed = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--root",
                str(target),
                "--kind",
                "random_walk",
                "--n",
                "64",
                "--seed",
                "20261125",
                "--out",
                "data/processed/syn_rw",
            ],
            check=False,
            capture_output=True,
            text=True,
            env=_child_env(),
        )
        assert completed.returncode == 0, completed.stderr
        return completed.stdout

    left = tmp_path / "left"
    right = tmp_path / "right"
    first = run(left)
    second = run(right)
    assert "status=created" in first
    assert "status=created" in second
    left_files = sorted((left / "data").rglob("*"))
    right_files = sorted((right / "data").rglob("*"))
    assert [path.relative_to(left) for path in left_files if path.is_file()] == [
        path.relative_to(right) for path in right_files if path.is_file()
    ]
    for left_path, right_path in zip(
        (path for path in left_files if path.is_file()),
        (path for path in right_files if path.is_file()),
        strict=True,
    ):
        assert hashlib.sha256(left_path.read_bytes()).hexdigest() == hashlib.sha256(right_path.read_bytes()).hexdigest()


def test_cli_rejects_bad_output_and_failed_runs(tmp_path: Path) -> None:
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--root",
            str(tmp_path),
            "--kind",
            "random_walk",
            "--n",
            "8",
            "--seed",
            "1",
            "--out",
            "data/processed/../outside",
        ],
        check=False,
        capture_output=True,
        text=True,
        env=_child_env(),
    )
    assert completed.returncode != 0
    assert "status=created" not in completed.stdout
    with pytest.raises(ValueError, match="escapes|must be"):
        publish_random_walk(tmp_path, 8, 1, "data/processed/../outside")


def test_processed_link_is_rejected(tmp_path: Path) -> None:
    external = tmp_path / "external"
    external.mkdir()
    processed = tmp_path / "data" / "processed"
    processed.parent.mkdir(parents=True)
    if os.name == "nt":
        created = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(processed), str(external)],
            check=False,
            capture_output=True,
            text=True,
        )
        if created.returncode != 0:
            pytest.fail(f"junction was not created: {created.stdout} {created.stderr}")
    else:
        processed.symlink_to(external, target_is_directory=True)
    with pytest.raises(ValueError, match="junction|symlink|escapes"):
        publish_random_walk(tmp_path, 8, 1)


def test_tiny_fixtures_cover_the_requested_cases(tmp_path: Path) -> None:
    rows = dict(tiny_rows())
    assert rows[1].shape == (17,)
    assert np.all(rows[1] == rows[1][0])
    assert rows[11].shape == (1,)
    assert rows[12].shape == (2,)
    assert rows[13].shape == (5,)
    assert rows[3].shape == (64,)
    assert rows[6].shape == (128,)
    assert np.array_equal(rows[5], rows[10])
    assert rows[5] is not rows[10]
    lengths = {int(array.shape[0]) for array in rows.values()}
    assert {1, 2, 5, 17, 64, 128} <= lengths
    results = publish_tiny(tmp_path)
    filled = load_store(tmp_path / str(results[0]["manifest_path"]))
    empty = load_store(tmp_path / str(results[1]["manifest_path"]))
    assert len(filled) == len(rows)
    assert len(empty) == 0
    assert empty_total(empty) == 0
    assert results[0]["series_count"] == len(rows)


def empty_total(store: SeriesStore) -> int:
    return candidate_count(store, LengthRange(32, 64))


def test_planted_windows_match_the_integer_scale_reference() -> None:
    rows = dict(tiny_rows())
    seen_roles = set()
    for item in planted_plan():
        seen_roles.add(item["role"])
        series = rows[int(item["series_id"])]
        start = int(item["start"])
        length = int(item["length"])
        assert 0 <= start <= len(series) - length
        clean = float(item["amplitude"]) * _independent_scale(MOTIF, length) + float(item["offset"])
        window = series[start : start + length]
        if float(item["noise_ratio"]) == 0.0:
            assert np.array_equal(window, clean)
        else:
            deviation = population_std(clean)
            noise = np.random.Generator(np.random.PCG64(int(item["noise_seed"]))).standard_normal(length)
            expected = clean + noise * (float(item["noise_ratio"]) * deviation)
            assert np.array_equal(window, expected)
        query_distance = float(distance_ed(MOTIF, window))
        if item["role"] == "negative-affine":
            assert abs(query_distance - 2.0) < 1e-8
        elif float(item["noise_ratio"]) == 0.0 and float(item["amplitude"]) > 0.0:
            assert query_distance < 1e-8
    assert {"first", "last", "middle", "repeat", "shorter-than-motif", "equal-to-motif", "longer-than-motif"} <= seen_roles
    noisy = [item for item in planted_plan() if item["role"] == "noise-0.05"]
    again = dict(tiny_rows())[int(noisy[0]["series_id"])]
    assert np.array_equal(again, rows[int(noisy[0]["series_id"])])


def test_planted_rank_is_separate_from_the_canonical_top() -> None:
    series = dict(tiny_rows())[20]
    store = SeriesStore((SeriesRecord(20, series),))
    lengths = LengthRange(8, 8)
    reference = _support().canonical_full_sort(store, MOTIF, lengths, 1)
    assert reference[0].start == 0
    assert reference[0].length == 8
    assert reference[0].distance < 1e-8
    query = MOTIF
    cfg = IndexConfig(lengths, m=2, W=1, H=1, ws=1, sax_bits=2, leaf_capacity=1)
    exhaustive = exhaustive_search(store, query, lengths, 1)
    assert _keys(exhaustive) == tuple(item.key for item in reference)
    for method in ("pair", "block", "envelope", "usi"):
        index = build_index(store, cfg, method)
        result = exact_search(
            store,
            index,
            query,
            SearchConfig(k=1, method=method, certified_pruning=False, max_visit=None),
        )
        assert _keys(result) == tuple(item.key for item in reference)
        assert environment_certified() is False
    oracle = float(oracle_distance(query, series[:8]))
    assert abs(oracle - reference[0].distance) <= 1e-10


def test_tiny_multiseries_methods_match_canonical_keys() -> None:
    chosen = [row for row in tiny_rows() if row[0] in (3, 4, 5)]
    store = SeriesStore(tuple(SeriesRecord(series_id, values) for series_id, values in chosen))
    query = chosen[0][1][:8]
    lengths = LengthRange(4, 8)
    reference = _support().canonical_full_sort(store, query, lengths, 3)
    cfg = IndexConfig(lengths, m=2, W=2, H=2, ws=1, sax_bits=2, leaf_capacity=2)
    assert _keys(exhaustive_search(store, query, lengths, 3)) == tuple(item.key for item in reference)
    mismatches = 0
    for method in ("pair", "block", "envelope"):
        result = exact_search(
            store,
            build_index(store, cfg, method),
            query,
            SearchConfig(k=3, method=method, certified_pruning=False),
        )
        if _keys(result) != tuple(item.key for item in reference):
            mismatches += 1
    usi = exact_search(
        store,
        build_index(store, cfg, "usi"),
        query,
        SearchConfig(k=3, method="usi", certified_pruning=False, max_visit=1),
    )
    if _keys(usi) != tuple(item.key for item in reference):
        mismatches += 1
    assert mismatches == 0
    for item in reference:
        record = next(record for record in store if record.id == item.series_id)
        window = record.values[item.start : item.start + item.length]
        oracle = float(oracle_distance(query, window))
        assert abs(oracle - item.distance) <= 1e-10
