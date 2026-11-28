"""Offline DATA-003 parser, archive, and manifest checks.

These tests build small files in a temporary directory. They do not download
the UCI archive and do not require the published raw zip.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from civet.data import candidate_count, load_store
from civet.real_data import (
    APPLIANCES_DATASET,
    GAP_DATASET,
    GAP_MEMBER,
    GAP_ZIP_NAME,
    PROVENANCE_NAME,
    FetchError,
    RealDataConflict,
    fetch_gap,
    independent_candidate_count,
    inspect_zip,
    prepare_appliances,
    prepare_gap,
    prepare_scales,
)
from civet.types import LengthRange

ROOT = Path(__file__).resolve().parents[1]
FETCH_SCRIPT = ROOT / "scripts" / "fetch_gap.py"
PREPARE_SCRIPT = ROOT / "scripts" / "prepare_data.py"
GAP_HEADER = "Date;Time;Global_active_power\n"
FIXTURE_A = """16/12/2006;17:24:00;1.0
16/12/2006;17:25:00;2.0
16/12/2006;17:26:00;?
16/12/2006;17:27:00;3.0
16/12/2006;17:28:00;4.0
16/12/2006;17:30:00;5.0
16/12/2006;17:31:00;6.0
"""


def _env() -> dict[str, str]:
    env = os.environ.copy()
    env["OMP_NUM_THREADS"] = "1"
    env["MKL_NUM_THREADS"] = "1"
    env["OPENBLAS_NUM_THREADS"] = "1"
    env["NUMBA_NUM_THREADS"] = "1"
    env["PYTHONPATH"] = str(ROOT / "src")
    return env


def _write_gap(root: Path, body: str) -> Path:
    path = root / "household_power_consumption.txt"
    path.write_text(GAP_HEADER + body, encoding="utf-8")
    return path


def _store(root: Path, result: dict[str, object]):
    return load_store(root / str(result["manifest_path"]))


def _audit(root: Path, result: dict[str, object]) -> dict[str, object]:
    manifest = json.loads((root / str(result["manifest_path"])).read_text(encoding="utf-8"))
    version = manifest["version"]
    path = root / "data" / "processed" / str(manifest["dataset_id"]) / version / "segment_audit.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _zip_bytes(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, payload in members.items():
            archive.writestr(name, payload)
    return buffer.getvalue()


class _Response:
    def __init__(self, payload: bytes, status: int = 200, url: str = "https://example.invalid/final.zip") -> None:
        self._payload = io.BytesIO(payload)
        self.status = status
        self.headers: dict[str, str] = {}
        self._url = url

    def read(self, size: int = -1) -> bytes:
        return self._payload.read(size)

    def geturl(self) -> str:
        return self._url

    def getcode(self) -> int:
        return self.status

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *args: object) -> bool:
        return False


def test_missing_and_gap_rows_stay_separate_segments(tmp_path: Path) -> None:
    result = prepare_gap(_write_gap(tmp_path, FIXTURE_A), tmp_path, 6)
    store = _store(tmp_path, result)
    assert [record.values.tolist() for record in store] == [[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]]
    counted = candidate_count(store, LengthRange(2, 2))
    assert counted == 3
    assert counted != 5
    assert independent_candidate_count([2, 2, 2], 2, 2) == 3
    audit = _audit(tmp_path, result)
    assert audit["missing_rows"] == 1
    assert audit["timestamp_gap_events"] == 2
    assert audit["split_count"] == 2
    assert audit["series"][0]["source_row_start"] == 2
    assert audit["series"][0]["source_row_end"] == 3
    assert result["total_points"] == 6
    manifest = json.loads((tmp_path / str(result["manifest_path"])).read_text(encoding="utf-8"))
    assert manifest["seed"] is None
    assert manifest["parser_git_commit"] is None
    assert manifest["channel"] == "Global_active_power"
    assert manifest["units"] == "kW"
    assert manifest["sampling_interval"] == "60s"
    assert "locally computed" in manifest["notes"]
    assert "publisher-provided checksum: none" in manifest["notes"]
    assert "not the paper GAP" in manifest["notes"]
    start = datetime.strptime(str(manifest["series"][0]["start_time"]), "%d/%m/%Y %H:%M:%S")
    end = datetime.strptime(str(manifest["series"][0]["end_time"]), "%d/%m/%Y %H:%M:%S")
    assert end - start == timedelta(seconds=60)


def test_invalid_rows_end_the_segment_and_keep_later_order(tmp_path: Path) -> None:
    body = """16/12/2006;17:24:00;1.0
16/12/2006;17:25:00;nan
16/12/2006;17:26:00;2.0
16/12/2006;17:27:00;inf
16/12/2006;17:28:00;3.0
16/12/2006;17:29:00;
16/12/2006;17:30:00;abc
16/12/2006;17:31:00;4.0
32/13/2006;17:32:00;5.0
16/12/2006;17:33:00;6.0
16/12/2006;17:33:00;7.0
16/12/2006;17:32:00;8.0
16/12/2006;17:34:00;9.0
"""
    result = prepare_gap(_write_gap(tmp_path, body), tmp_path, 20)
    store = _store(tmp_path, result)
    assert [record.values.tolist() for record in store] == [[1.0], [2.0], [3.0], [4.0], [6.0], [9.0]]
    audit = _audit(tmp_path, result)
    assert audit["missing_rows"] == 3
    assert audit["invalid_rows"] == 2
    assert audit["duplicate_rows"] == 1
    assert audit["out_of_order_rows"] == 1
    assert audit["timestamp_gap_events"] == 4
    stamps = [record_time(item) for item in json.loads((tmp_path / str(result["manifest_path"])).read_text(encoding="utf-8"))["series"]]
    assert stamps == sorted(stamps)
    assert len(set(stamps)) == len(stamps)


def record_time(item: dict[str, object]) -> datetime:
    return datetime.strptime(str(item["start_time"]), "%d/%m/%Y %H:%M:%S")


def test_missing_header_and_bad_column_count_are_rejected(tmp_path: Path) -> None:
    bad_header = tmp_path / "bad.txt"
    bad_header.write_text("Date;Time;Voltage\n16/12/2006;17:24:00;1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing target header"):
        prepare_gap(bad_header, tmp_path, 5)
    assert list((tmp_path / "data" / "manifests").glob("*.json")) == []
    body = """16/12/2006;17:24:00;1.0
16/12/2006;17:25:00;2.0;EXTRA
16/12/2006;17:26:00;3.0
"""
    result = prepare_gap(_write_gap(tmp_path, body), tmp_path, 5)
    store = _store(tmp_path, result)
    assert [record.values.tolist() for record in store] == [[1.0], [3.0]]
    assert _audit(tmp_path, result)["invalid_rows"] == 1


def test_nested_prefixes_keep_ids_and_truncate_only_the_last_segment(tmp_path: Path) -> None:
    body = """16/12/2006;17:24:00;1
16/12/2006;17:25:00;2
16/12/2006;17:26:00;3
16/12/2006;17:27:00;?
16/12/2006;17:28:00;4
16/12/2006;17:29:00;5
16/12/2006;17:30:00;6
16/12/2006;17:31:00;7
"""
    raw = _write_gap(tmp_path, body)
    small, large = prepare_scales(raw, tmp_path, GAP_DATASET, (5, 7))
    short = _store(tmp_path, small)
    full = _store(tmp_path, large)
    assert [len(record.values) for record in short] == [3, 2]
    assert [len(record.values) for record in full] == [3, 4]
    assert np.array_equal(short[0].values, full[0].values)
    assert np.array_equal(short[1].values, full[1].values[:2])
    assert [record.id for record in short] == [1, 2]
    assert candidate_count(full, LengthRange(2, 2)) == 5
    assert candidate_count(short, LengthRange(2, 2)) == 3
    again = prepare_gap(raw, tmp_path, 5)
    assert again["status"] == "reused"
    assert again["version"] == small["version"]
    assert np.array_equal(_store(tmp_path, again)[1].values, short[1].values)


def test_length_one_segment_is_kept_and_empty_input_is_not_published(tmp_path: Path) -> None:
    result = prepare_gap(_write_gap(tmp_path, "16/12/2006;17:24:00;1.5\n"), tmp_path, 5)
    store = _store(tmp_path, result)
    assert len(store) == 1
    assert len(store[0].values) == 1
    assert candidate_count(store, LengthRange(2, 2)) == 0
    assert result["total_points"] == 1
    empty = tmp_path / "empty.txt"
    empty.write_text(GAP_HEADER + "16/12/2006;17:24:00;?\n", encoding="utf-8")
    before = list((tmp_path / "data" / "manifests").glob("*.json"))
    with pytest.raises(ValueError, match="no valid points"):
        prepare_gap(empty, tmp_path, 5)
    assert list((tmp_path / "data" / "manifests").glob("*.json")) == before


def test_manifest_tamper_conflict_and_path_escape(tmp_path: Path) -> None:
    raw = _write_gap(tmp_path, FIXTURE_A)
    result = prepare_gap(raw, tmp_path, 6)
    manifest_path = tmp_path / str(result["manifest_path"])
    original_manifest = manifest_path.read_bytes()
    series_path = tmp_path / "data" / "processed" / GAP_DATASET / str(result["version"]) / "series_000001.npy"
    original_series = series_path.read_bytes()
    flipped = bytearray(original_series)
    flipped[-1] ^= 0x01
    series_path.write_bytes(flipped)
    with pytest.raises(RealDataConflict, match="differs"):
        prepare_gap(raw, tmp_path, 6)
    assert series_path.read_bytes() == flipped
    assert manifest_path.read_bytes() == original_manifest
    with pytest.raises(ValueError, match="sha256"):
        load_store(manifest_path)
    series_path.write_bytes(original_series)
    document = json.loads(original_manifest.decode("utf-8"))
    document["processed_sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="processed_sha256"):
        load_store(manifest_path)
    manifest_path.write_bytes(original_manifest)
    outside = tmp_path.parent / "outside-gap"
    with pytest.raises(ValueError):
        fetch_gap(outside, root=tmp_path, opener=lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError()))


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
        prepare_gap(_write_gap(tmp_path, FIXTURE_A), tmp_path, 6)
    assert list(external.glob("*")) == []


def test_download_retries_rejects_unsafe_archives_and_hash_conflicts(tmp_path: Path) -> None:
    payload = _zip_bytes({GAP_MEMBER: (GAP_HEADER + "16/12/2006;17:24:00;1.0\n").encode("utf-8")})
    calls: list[str] = []

    def fail_once(request, timeout=None):
        calls.append(request.full_url)
        if len(calls) == 1:
            raise TimeoutError("timed out")
        return _Response(payload, url="https://example.invalid/final.zip")

    dest = tmp_path / "data" / "raw" / "gap_uci"
    fetched = fetch_gap(
        dest,
        root=tmp_path,
        url="https://example.invalid/start.zip",
        opener=fail_once,
        attempts=2,
        timeout=1,
    )
    assert fetched.name == GAP_ZIP_NAME
    assert len(calls) == 2
    provenance = json.loads((dest / PROVENANCE_NAME).read_text(encoding="utf-8"))
    assert provenance["final_url"] == "https://example.invalid/final.zip"
    assert provenance["publisher_checksum"] is None
    assert provenance["locally_computed"] is True
    assert provenance["zip_sha256"] == hashlib.sha256(fetched.read_bytes()).hexdigest()
    assert provenance["acquisition"] == "downloaded"
    assert provenance["download_utc"] is not None
    saved_utc = provenance["download_utc"]

    def forbid(request, timeout=None):
        raise AssertionError("cached raw file was downloaded again")

    again = fetch_gap(dest, root=tmp_path, opener=forbid, attempts=2)
    assert again == fetched
    assert json.loads((dest / PROVENANCE_NAME).read_text(encoding="utf-8"))["download_utc"] == saved_utc
    original = fetched.read_bytes()
    fetched.write_bytes(original + b"x")
    with pytest.raises(RealDataConflict, match="does not match"):
        fetch_gap(dest, root=tmp_path, opener=forbid, attempts=2)
    assert fetched.read_bytes() == original + b"x"
    fetched.write_bytes(original)
    provenance_path = dest / PROVENANCE_NAME
    document = json.loads(provenance_path.read_text(encoding="utf-8"))
    document["zip_sha256"] = "a" * 64
    provenance_path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(RealDataConflict, match="does not match"):
        fetch_gap(dest, root=tmp_path, opener=forbid, attempts=2)
    assert fetched.read_bytes() == original


def test_corrupt_traversal_duplicate_and_oversize_archives_leave_no_manifest(tmp_path: Path) -> None:
    dest = tmp_path / "data" / "raw" / "gap_uci"

    def serve(payload: bytes):
        def opener(request, timeout=None):
            return _Response(payload)

        return opener

    with pytest.raises(FetchError):
        fetch_gap(dest, root=tmp_path, opener=serve(b"<html>nope</html>"), attempts=2, max_bytes=1000)
    assert not (dest / GAP_ZIP_NAME).exists()
    assert list((tmp_path / "data").glob("manifests/*.json")) == []
    traversal = _zip_bytes({"../evil.txt": b"bad", GAP_MEMBER: b"Date;Time;Global_active_power\n"})
    with pytest.raises(FetchError, match="unsafe"):
        fetch_gap(dest, root=tmp_path, opener=serve(traversal), attempts=2)
    assert not (tmp_path / "evil.txt").exists()
    duplicate_buffer = io.BytesIO()
    with zipfile.ZipFile(duplicate_buffer, "w") as archive:
        archive.writestr(GAP_MEMBER, b"a")
        archive.writestr(GAP_MEMBER, b"b")
    with pytest.raises(FetchError, match="duplicate"):
        fetch_gap(dest, root=tmp_path, opener=serve(duplicate_buffer.getvalue()), attempts=2)
    link_buffer = io.BytesIO()
    with zipfile.ZipFile(link_buffer, "w") as archive:
        info = zipfile.ZipInfo(GAP_MEMBER)
        info.create_system = 3
        info.external_attr = 0o120777 << 16
        archive.writestr(info, b"link")
    with pytest.raises(FetchError, match="symlink|unsafe"):
        fetch_gap(dest, root=tmp_path, opener=serve(link_buffer.getvalue()), attempts=2)
    small = tmp_path / "small.zip"
    small.write_bytes(_zip_bytes({GAP_MEMBER: b"0123456789"}))
    with pytest.raises(ValueError, match="size budget"):
        inspect_zip(small, GAP_MEMBER, max_member_bytes=4)
    calls = {"count": 0}

    def always_fail(request, timeout=None):
        calls["count"] += 1
        raise TimeoutError("down")

    with pytest.raises(FetchError, match="2 attempts"):
        fetch_gap(dest, root=tmp_path, opener=always_fail, attempts=2)
    assert calls["count"] == 2
    assert not (dest / (GAP_ZIP_NAME + ".part")).exists()


def test_appliances_parser_uses_its_own_channel_and_interval(tmp_path: Path) -> None:
    raw = tmp_path / "energydata_complete.csv"
    raw.write_text(
        "date,Appliances\n"
        "2016-01-11 17:00:00,10\n"
        "2016-01-11 17:10:00,20\n"
        "2016-01-11 17:20:00,\n"
        "2016-01-11 17:30:00,30\n"
        "2016-01-11 17:40:00,40\n",
        encoding="utf-8",
    )
    result = prepare_appliances(raw, tmp_path, 4)
    store = _store(tmp_path, result)
    assert result["dataset_id"] == APPLIANCES_DATASET
    assert result["dataset_id"] != GAP_DATASET
    assert [record.values.tolist() for record in store] == [[10.0, 20.0], [30.0, 40.0]]
    manifest = json.loads((tmp_path / str(result["manifest_path"])).read_text(encoding="utf-8"))
    assert manifest["channel"] == "Appliances"
    assert manifest["units"] == "Wh"
    assert manifest["sampling_interval"] == "600s"
    start = datetime.strptime(manifest["series"][1]["start_time"], "%Y-%m-%d %H:%M:%S")
    end = datetime.strptime(manifest["series"][1]["end_time"], "%Y-%m-%d %H:%M:%S")
    assert end - start == timedelta(seconds=600)
    assert candidate_count(store, LengthRange(2, 2)) == 2


def test_cli_help_and_failed_prepare_keep_the_parent_environment(tmp_path: Path) -> None:
    for script in (FETCH_SCRIPT, PREPARE_SCRIPT):
        completed = subprocess.run(
            [sys.executable, str(script), "--help"],
            check=False,
            capture_output=True,
            text=True,
            env=_env(),
        )
        assert completed.returncode == 0
        assert "usage" in completed.stdout.lower()
    failed = subprocess.run(
        [sys.executable, str(PREPARE_SCRIPT), "--dataset", "gap_uci", "--max-points", "5", "--root", str(tmp_path)],
        check=False,
        capture_output=True,
        text=True,
        env=_env(),
    )
    assert failed.returncode != 0
    assert "status=created" not in failed.stdout


def test_default_candidate_formula_matches_the_loader(tmp_path: Path) -> None:
    lines = []
    stamp = datetime(2006, 12, 16, 17, 24)
    for index in range(40):
        lines.append(f"{stamp.strftime('%d/%m/%Y;%H:%M:%S')};{index + 1}")
        stamp += timedelta(seconds=60)
    result = prepare_gap(_write_gap(tmp_path, "\n".join(lines) + "\n"), tmp_path, 40)
    store = _store(tmp_path, result)
    assert result["candidate_count"] == 45
    assert result["candidate_count"] == candidate_count(store, LengthRange(32, 64))
    assert result["candidate_count"] == independent_candidate_count([40])
    assert result["candidate_count"] <= 2_000_000
