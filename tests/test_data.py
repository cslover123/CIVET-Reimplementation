"""DATA-001: store ownership, exact candidate counts, and manifest checks.

The count and enumeration references below are direct sums and Cartesian
filters. They do not call the production closed form or the production
generator.
"""

from __future__ import annotations

import hashlib
import inspect
import itertools
import json
import subprocess
import tracemalloc
from pathlib import Path, PurePosixPath
from types import MappingProxyType

import numpy as np
import pytest
from hypothesis import given, seed, settings
from hypothesis import strategies as st

from civet.data import candidate_count, get_slice, iter_candidates, load_store
from civet.distance import _sum_of_squares, distance_ed
from civet.types import CandidateID, LengthRange, SeriesRecord, SeriesStore

CI = settings(derandomize=True, max_examples=100, deadline=None)


def _record(series_id: int, values: list[float]) -> SeriesRecord:
    return SeriesRecord(series_id, np.asarray(values, dtype=np.float64))


def _store(pairs: list[tuple[int, list[float]]]) -> SeriesStore:
    return SeriesStore(tuple(_record(series_id, values) for series_id, values in pairs))


def _independent_count(lengths_n: list[int], lo: int, hi: int) -> int:
    total = 0
    for series_length in lengths_n:
        for width in range(lo, hi + 1):
            total += max(series_length - width + 1, 0)
    return total


def _independent_ids(
    pairs: list[tuple[int, int]],
    lo: int,
    hi: int,
) -> list[tuple[int, int, int]]:
    found: list[tuple[int, int, int]] = []
    for series_id, series_length in pairs:
        for start in range(series_length):
            for width in range(lo, hi + 1):
                if start + width <= series_length:
                    found.append((series_id, start, width))
    return found


def _digest(entries: list[list[object]]) -> str:
    encoded = json.dumps(entries, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _save_array(root: Path, relative: str, values: np.ndarray) -> str:
    path = root.joinpath(*PurePosixPath(relative).parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    np.save(path, values)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest(series: list[dict[str, object]], **overrides: object) -> dict[str, object]:
    entries = [[item["series_id"], item["n"], item["sha256"]] for item in series]
    document: dict[str, object] = {
        "dataset_id": "tiny",
        "version": "v1",
        "source_url": None,
        "source_citation": None,
        "license": None,
        "download_utc": None,
        "raw_sha256": None,
        "processed_sha256": _digest(entries),
        "parser_git_commit": None,
        "channel": None,
        "units": None,
        "sampling_interval": None,
        "transform": None,
        "series": series,
        "total_points": sum(int(item["n"]) for item in series),
        "missing_rows": None,
        "split_count": None,
        "seed": None,
        "notes": None,
    }
    document.update(overrides)
    return document


def _write_manifest(root: Path, document: dict[str, object], name: str = "tiny-v1.json") -> Path:
    path = root / "data" / "manifests" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _series_row(series_id: int, relative: str, digest: str, count: int) -> dict[str, object]:
    return {
        "series_id": series_id,
        "path": relative,
        "n": count,
        "start_time": None,
        "end_time": None,
        "sha256": digest,
    }


@pytest.mark.parametrize(
    ("series_length", "lo", "hi", "expected"),
    [
        (1, 2, 4, 0),
        (2, 2, 2, 1),
        (3, 2, 3, 3),
        (5, 2, 4, 9),
        (7, 3, 5, 12),
        (10, 3, 3, 8),
    ],
)
def test_group_a_table_counts(series_length: int, lo: int, hi: int, expected: int) -> None:
    values = [float(index) for index in range(series_length)]
    store = _store([(0, values)])
    lengths = LengthRange(lo, hi)
    assert candidate_count(store, lengths) == expected
    assert candidate_count(store, lengths) == _independent_count([series_length], lo, hi)


def test_group_a_edges_and_multiple_series() -> None:
    assert candidate_count(SeriesStore(()), LengthRange(2, 4)) == 0
    short = _store([(1, [1.0])])
    assert candidate_count(short, LengthRange(2, 4)) == 0
    exact = _store([(1, [1.0, 2.0])])
    assert candidate_count(exact, LengthRange(2, 2)) == 1
    between = _store([(1, [1.0, 2.0, 3.0, 4.0])])
    assert candidate_count(between, LengthRange(2, 6)) == _independent_count([4], 2, 6)
    at_hi = _store([(1, [float(index) for index in range(8)])])
    assert candidate_count(at_hi, LengthRange(4, 8)) == _independent_count([8], 4, 8)
    above = _store([(1, [float(index) for index in range(20)])])
    assert candidate_count(above, LengthRange(3, 5)) == _independent_count([20], 3, 5)
    single = _store([(1, [float(index) for index in range(6)])])
    assert candidate_count(single, LengthRange(4, 4)) == 3
    cap = _store([(1, [float(index) for index in range(513)])])
    assert candidate_count(cap, LengthRange(512, 512)) == 2
    mixed = _store([(1, [1.0, 2.0]), (2, [1.0, 2.0, 3.0, 4.0])])
    assert candidate_count(mixed, LengthRange(2, 3)) == _independent_count([2, 4], 2, 3)


def test_group_b_n7_enumeration_matches_cartesian_reference() -> None:
    store = _store([(0, [float(index) for index in range(7)])])
    lengths = LengthRange(3, 5)
    expected = [
        (0, 0, 3),
        (0, 0, 4),
        (0, 0, 5),
        (0, 1, 3),
        (0, 1, 4),
        (0, 1, 5),
        (0, 2, 3),
        (0, 2, 4),
        (0, 2, 5),
        (0, 3, 3),
        (0, 3, 4),
        (0, 4, 3),
    ]
    actual = [item.as_tuple() for item in iter_candidates(store, lengths)]
    assert actual == expected
    assert actual == _independent_ids([(0, 7)], 3, 5)
    assert len(actual) == len(set(actual)) == 12
    assert candidate_count(store, lengths) == 12
    for series_id, start, length in actual:
        assert start + length <= 7
        window = get_slice(store, CandidateID(series_id, start, length))
        assert window.tolist() == [float(index) for index in range(start, start + length)]


def test_group_c_records_stay_separate() -> None:
    store = _store([(10, [1.0, 2.0, 3.0]), (25, [4.0, 5.0, 6.0])])
    lengths = LengthRange(2, 4)
    actual = [item.as_tuple() for item in iter_candidates(store, lengths)]
    assert actual == [
        (10, 0, 2),
        (10, 0, 3),
        (10, 1, 2),
        (25, 0, 2),
        (25, 0, 3),
        (25, 1, 2),
    ]
    assert candidate_count(store, lengths) == 6
    values = [get_slice(store, CandidateID(*item)).tolist() for item in actual]
    assert [2.0, 3.0, 4.0] not in values
    assert [3.0, 4.0, 5.0] not in values
    negative = _store([(-2, [1.0, 2.0]), (5, [1.0, 2.0])])
    assert [item.as_tuple() for item in iter_candidates(negative, LengthRange(2, 2))] == [
        (-2, 0, 2),
        (5, 0, 2),
    ]
    constant = _store([(1, [8.0, 8.0, 8.0]), (4, [8.0, 8.0, 8.0])])
    duplicated = [item.as_tuple() for item in iter_candidates(constant, LengthRange(2, 3))]
    assert len(duplicated) == len(set(duplicated)) == 6
    assert candidate_count(SeriesStore(()), LengthRange(2, 3)) == 0
    assert list(iter_candidates(SeriesStore(()), LengthRange(2, 3))) == []


def test_group_d_slice_is_a_read_only_view() -> None:
    store = _store([(4, [1.0, 2.0, 3.0, 4.0]), (9, [8.0, 7.0, 6.0])])
    first = get_slice(store, CandidateID(4, 0, 2))
    last = get_slice(store, CandidateID(9, 1, 2))
    whole = get_slice(store, CandidateID(4, 0, 4))
    assert first.tolist() == [1.0, 2.0]
    assert last.tolist() == [7.0, 6.0]
    assert whole.tolist() == [1.0, 2.0, 3.0, 4.0]
    for window in (first, last, whole):
        assert window.dtype == np.float64
        assert window.flags.c_contiguous is True
        assert window.flags.writeable is False
    assert np.shares_memory(whole, store[0].values) is True
    assert whole.shape == (4,)
    with pytest.raises(ValueError):
        whole[0] = 0.0
    with pytest.raises(ValueError, match="not in the store"):
        get_slice(store, CandidateID(5, 0, 2))
    with pytest.raises(ValueError, match="exceeds"):
        get_slice(store, CandidateID(4, 3, 2))
    with pytest.raises(ValueError, match="exceeds"):
        get_slice(store, CandidateID(9, 0, 4))
    with pytest.raises(ValueError, match="not in the store"):
        get_slice(SeriesStore(()), CandidateID(4, 0, 2))
    exact_end = get_slice(store, CandidateID(4, 2, 2))
    assert exact_end.tolist() == [3.0, 4.0]


def test_group_e_buffer_ownership() -> None:
    source = np.array([1.0, 2.0, 3.0], dtype=np.float64)
    writeable = bool(source.flags.writeable)
    record = SeriesRecord(0, source)
    source[0] = 50.0
    assert source.flags.writeable is writeable
    assert record.values.tolist() == [1.0, 2.0, 3.0]
    assert np.shares_memory(record.values, source) is False
    assert isinstance(record.values.base, bytes)
    with pytest.raises(ValueError):
        record.values[0] = 1.0
    with pytest.raises(ValueError):
        record.values.setflags(write=True)
    store = SeriesStore((record,))
    window = get_slice(store, CandidateID(0, 0, 2))
    assert np.shares_memory(window, record.values) is True
    with pytest.raises(ValueError):
        window[0] = 1.0
    with pytest.raises(ValueError):
        window.setflags(write=True)

    def _local_record() -> SeriesRecord:
        local = np.array([4.0, 5.0], dtype=np.float64)
        return SeriesRecord(3, local)

    survived = _local_record()
    assert survived.values.tolist() == [4.0, 5.0]
    frozen = np.array([9.0, 8.0], dtype=np.float64)
    frozen.setflags(write=False)
    frozen_record = SeriesRecord(6, frozen)
    assert frozen.flags.writeable is False
    assert frozen_record.values.tolist() == [9.0, 8.0]
    assert len(store[0].values.base) == store[0].values.nbytes


def test_group_f_metadata_snapshot() -> None:
    source = {"unit": "kW"}
    record = SeriesRecord(0, np.array([1.0, 2.0], dtype=np.float64), source)
    source["unit"] = "W"
    assert record.metadata["unit"] == "kW"
    proxied_source = {"unit": "kW"}
    proxy = MappingProxyType(proxied_source)
    proxied = SeriesRecord(1, np.array([1.0, 2.0], dtype=np.float64), proxy)
    proxied_source["unit"] = "W"
    assert proxied.metadata["unit"] == "kW"
    with pytest.raises(TypeError):
        record.metadata["other"] = 1  # type: ignore[index]
    with pytest.raises(ValueError, match="metadata"):
        SeriesRecord(2, np.array([1.0, 2.0], dtype=np.float64), [("unit", "kW")])  # type: ignore[arg-type]
    nested = {"tags": ["a"]}
    nested_record = SeriesRecord(3, np.array([1.0, 2.0], dtype=np.float64), nested)
    nested["tags"].append("b")
    assert nested_record.metadata["tags"] == ["a", "b"]


def test_group_g_valid_manifest_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    first_path = "data/processed/tiny/v1/series_000.npy"
    second_path = "data/processed/tiny/v1/series_001.npy"
    first = np.array([1.0, 2.0, 3.0], dtype=np.float64)
    second = np.array([4.0, 5.0], dtype=np.float64)
    rows = [
        _series_row(0, first_path, _save_array(tmp_path, first_path, first), 3),
        _series_row(2, second_path, _save_array(tmp_path, second_path, second), 2),
    ]
    manifest = _write_manifest(tmp_path, _manifest(rows))
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir()
    monkeypatch.chdir(unrelated)
    store = load_store(manifest)
    assert [record.id for record in store] == [0, 2]
    assert store[0].values.tolist() == [1.0, 2.0, 3.0]
    assert store[1].values.tolist() == [4.0, 5.0]
    assert sum(len(record.values) for record in store) == 5
    first[0] = 99.0
    assert store[0].values.tolist() == [1.0, 2.0, 3.0]
    again = load_store(manifest)
    assert [record.values.tolist() for record in again] == [record.values.tolist() for record in store]


def test_group_h_rejects_bad_manifests(tmp_path: Path) -> None:
    relative = "data/processed/tiny/v1/series_000.npy"
    digest = _save_array(tmp_path, relative, np.array([1.0, 2.0], dtype=np.float64))
    row = _series_row(1, relative, digest, 2)
    valid = _manifest([row])
    with pytest.raises(ValueError, match="does not exist"):
        load_store(tmp_path / "data" / "manifests" / "missing.json")
    broken = _write_manifest(tmp_path, valid, "broken-v1.json")
    broken.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid JSON"):
        load_store(broken)
    missing = dict(valid)
    missing.pop("dataset_id")
    with pytest.raises(ValueError, match="missing manifest fields"):
        load_store(_write_manifest(tmp_path, missing, "missing-v1.json"))
    incomplete = _manifest([row])
    incomplete["series"] = [{"series_id": 1}]
    with pytest.raises(ValueError, match="missing series fields"):
        load_store(_write_manifest(tmp_path, incomplete, "bad-series-v1.json"))
    duplicate = _manifest([row, _series_row(1, relative, digest, 2)])
    with pytest.raises(ValueError, match="strictly increasing"):
        load_store(_write_manifest(tmp_path, duplicate, "duplicate-v1.json"))
    reversed_rows = _manifest([
        _series_row(2, relative, digest, 2),
        _series_row(1, relative, digest, 2),
    ])
    with pytest.raises(ValueError, match="strictly increasing"):
        load_store(_write_manifest(tmp_path, reversed_rows, "reversed-v1.json"))
    non_integer = _manifest([{**row, "series_id": True}])
    with pytest.raises(ValueError, match="series_id"):
        load_store(_write_manifest(tmp_path, non_integer, "bool-v1.json"))
    absent = _manifest([_series_row(1, "data/processed/tiny/v1/missing.npy", digest, 2)])
    with pytest.raises(ValueError, match="does not exist"):
        load_store(_write_manifest(tmp_path, absent, "absent-v1.json"))
    wrong_hash = _manifest([{**row, "sha256": "0" * 64}])
    with pytest.raises(ValueError, match="sha256"):
        load_store(_write_manifest(tmp_path, wrong_hash, "hash-v1.json"))
    wrong_processed = dict(valid)
    wrong_processed["processed_sha256"] = "1" * 64
    with pytest.raises(ValueError, match="processed_sha256"):
        load_store(_write_manifest(tmp_path, wrong_processed, "processed-v1.json"))
    wrong_total = dict(valid)
    wrong_total["total_points"] = 1
    with pytest.raises(ValueError, match="total_points"):
        load_store(_write_manifest(tmp_path, wrong_total, "total-v1.json"))
    wrong_n = _manifest([{**row, "n": 3}])
    with pytest.raises(ValueError, match="length"):
        load_store(_write_manifest(tmp_path, wrong_n, "length-v1.json"))
    empty = _manifest([{**row, "n": 0}])
    with pytest.raises(ValueError, match="n must be positive"):
        load_store(_write_manifest(tmp_path, empty, "empty-v1.json"))


@pytest.mark.parametrize(
    ("values", "message"),
    [
        (np.array([1.0, 2.0], dtype=np.float32), "float64"),
        (np.array([1, 2], dtype=np.int64), "float64"),
        (np.array([[1.0, 2.0], [3.0, 4.0]], dtype=np.float64), "ndim"),
        (np.array([1.0, np.nan], dtype=np.float64), "finite"),
        (np.array([1.0, np.inf], dtype=np.float64), "finite"),
        (np.array([1.0, -np.inf], dtype=np.float64), "finite"),
    ],
)
def test_group_h_rejects_bad_arrays(tmp_path: Path, values: np.ndarray, message: str) -> None:
    relative = "data/processed/tiny/v1/series_000.npy"
    digest = _save_array(tmp_path, relative, values)
    count = int(values.shape[0]) if values.ndim == 1 else int(values.size)
    row = _series_row(1, relative, digest, count)
    with pytest.raises(ValueError, match=message):
        load_store(_write_manifest(tmp_path, _manifest([row]), f"{message}-v1.json"))


def test_group_h_rejects_object_arrays_and_escaped_paths(tmp_path: Path) -> None:
    relative = "data/processed/tiny/v1/object.npy"
    digest = _save_array(tmp_path, relative, np.array(["a", "b"], dtype=object))
    row = _series_row(1, relative, digest, 2)
    with pytest.raises(ValueError, match="cannot load"):
        load_store(_write_manifest(tmp_path, _manifest([row]), "object-v1.json"))
    outside = tmp_path / "secret.npy"
    np.save(outside, np.array([1.0, 2.0], dtype=np.float64))
    outside_digest = hashlib.sha256(outside.read_bytes()).hexdigest()
    absolute = _manifest([
        _series_row(1, outside.resolve().as_posix(), outside_digest, 2),
    ])
    with pytest.raises(ValueError, match="relative POSIX"):
        load_store(_write_manifest(tmp_path, absolute, "absolute-v1.json"))
    escaped = _manifest([
        _series_row(1, "data/processed/tiny/../../secret.npy", outside_digest, 2),
    ])
    with pytest.raises(ValueError, match="escapes"):
        load_store(_write_manifest(tmp_path, escaped, "escape-v1.json"))


def test_group_h_rejects_symlink_that_leaves_processed(tmp_path: Path) -> None:
    outside = tmp_path / "secret.npy"
    np.save(outside, np.array([1.0, 2.0], dtype=np.float64))
    link = tmp_path / "data" / "processed" / "tiny" / "v1" / "linked.npy"
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        link.symlink_to(outside)
    except OSError as exc:
        pytest.skip(f"symlink was not created: {exc}")
    linked_digest = hashlib.sha256(link.read_bytes()).hexdigest()
    linked = _manifest([_series_row(1, "data/processed/tiny/v1/linked.npy", linked_digest, 2)])
    with pytest.raises(ValueError, match="escapes"):
        load_store(_write_manifest(tmp_path, linked, "link-v1.json"))


def test_processed_directory_junction_cannot_leave_the_project(tmp_path: Path) -> None:
    external = tmp_path / "external_processed"
    destination = external / "tiny" / "v1"
    destination.mkdir(parents=True)
    array_path = destination / "values.npy"
    np.save(array_path, np.array([1.0, 2.0], dtype=np.float64))
    processed = tmp_path / "data" / "processed"
    processed.parent.mkdir(parents=True)
    created = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(processed), str(external)],
        capture_output=True,
        text=True,
        check=False,
    )
    if created.returncode != 0:
        pytest.fail(f"junction was not created: {created.stdout} {created.stderr}")
    digest = hashlib.sha256(array_path.read_bytes()).hexdigest()
    document = _manifest([
        _series_row(1, "data/processed/tiny/v1/values.npy", digest, 2),
    ])
    with pytest.raises(ValueError, match="processed"):
        load_store(_write_manifest(tmp_path, document, "junction-v1.json"))


@CI
@seed(20261125)
@given(
    specs=st.lists(
        st.tuples(
            st.integers(min_value=-30, max_value=40),
            st.integers(min_value=1, max_value=12),
        ),
        min_size=0,
        max_size=4,
        unique_by=lambda item: item[0],
    ),
    lo=st.integers(min_value=2, max_value=6),
    span=st.integers(min_value=0, max_value=4),
)
def test_group_i_property_candidates(
    specs: list[tuple[int, int]],
    lo: int,
    span: int,
) -> None:
    hi = lo + span
    ordered = tuple(sorted(specs))
    store = SeriesStore(
        tuple(
            SeriesRecord(series_id, np.arange(series_length, dtype=np.float64))
            for series_id, series_length in ordered
        )
    )
    lengths = LengthRange(lo, hi)
    reference = _independent_ids(list(ordered), lo, hi)
    assert candidate_count(store, lengths) == _independent_count(
        [series_length for _, series_length in ordered],
        lo,
        hi,
    )
    actual = [item.as_tuple() for item in iter_candidates(store, lengths)]
    assert len(actual) == candidate_count(store, lengths)
    assert actual == reference
    assert len(actual) == len(set(actual))
    for series_id, start, length in actual:
        record = next(record for record in store if record.id == series_id)
        window = get_slice(store, CandidateID(series_id, start, length))
        assert window.shape == (length,)
        assert np.array_equal(window, record.values[start : start + length])
        assert start + length <= len(record.values)


def test_group_j_count_and_iterator_stay_lazy() -> None:
    series_length = 50_000
    store = SeriesStore((SeriesRecord(0, np.arange(series_length, dtype=np.float64)),))
    lengths = LengthRange(32, 64)
    assert candidate_count(store, lengths) == _independent_count([series_length], 32, 64)
    iterator = iter_candidates(store, lengths)
    assert inspect.isgenerator(iterator)
    tracemalloc.start()
    traced_before = tracemalloc.get_traced_memory()[1]
    head = list(itertools.islice(iterator, 3))
    traced_after = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert head == [(CandidateID(0, 0, 32)), (CandidateID(0, 0, 33)), (CandidateID(0, 0, 34))]
    assert traced_after - traced_before < 5_000_000


def test_group_k_readonly_window_matches_known_distance() -> None:
    query = np.array([1.0, 2.0], dtype=np.float64)
    query_copy = query.copy()
    same = SeriesRecord(7, np.array([4.0, 4.0, 7.0, 7.0], dtype=np.float64))
    flipped = SeriesRecord(8, np.array([7.0, 7.0, 4.0, 4.0], dtype=np.float64))
    store = SeriesStore((same, flipped))
    same_window = get_slice(store, CandidateID(7, 0, 4))
    flipped_window = get_slice(store, CandidateID(8, 0, 4))
    assert same_window.flags.writeable is False
    assert isinstance(same.values.base, bytes)
    assert distance_ed(query, same_window) == 0.0
    assert distance_ed(query, flipped_window) == 2.0
    assert np.array_equal(query, query_copy)
    assert len(_sum_of_squares.nopython_signatures) >= 1
    assert _sum_of_squares.targetoptions["fastmath"] is False
