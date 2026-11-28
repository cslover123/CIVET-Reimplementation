"""Download and segment the UCI household-power subset used as real data.

The published series are a chronological prefix of ``Global_active_power``.
They are not the paper's GAP 10M file and they are not padded to that length.
Appliances Energy Prediction is a separate fallback dataset.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

import numpy as np

from civet.data import _is_reparse_point, _processed_sha256, _sha256_file, candidate_count, load_store
from civet.synthetic import SyntheticConflict, _atomic_bytes, _npy_bytes, _project_path
from civet.types import LengthRange

GAP_DATASET = "gap_uci"
APPLIANCES_DATASET = "appliances_uci"
GAP_PAGE = "https://archive.ics.uci.edu/dataset/235/individual+household+electric+power+consumption"
GAP_URL = "https://archive.ics.uci.edu/static/public/235/individual%2Bhousehold%2Belectric%2Bpower%2Bconsumption.zip"
GAP_DOI = "https://doi.org/10.24432/C58K54"
GAP_CITATION = "Hebrail, G., & Berard, A. Individual Household Electric Power Consumption. UCI Machine Learning Repository."
GAP_LICENSE = "CC BY 4.0"
GAP_ZIP_NAME = "household_power_consumption.zip"
GAP_MEMBER = "household_power_consumption.txt"
APPLIANCES_PAGE = "https://archive.ics.uci.edu/dataset/374/appliances-energy-prediction"
APPLIANCES_URL = "https://archive.ics.uci.edu/static/public/374/appliances+energy+prediction.zip"
APPLIANCES_DOI = "https://doi.org/10.24432/C5VC8G"
APPLIANCES_CITATION = "Candanedo, L. (2017). Appliances Energy Prediction. UCI Machine Learning Repository."
APPLIANCES_LICENSE = "CC BY 4.0"
APPLIANCES_ZIP_NAME = "appliances_energy_prediction.zip"
APPLIANCES_MEMBER = "energydata_complete.csv"
PARSER_SCHEMA = "real-parser-v1"
MISSING_POLICY = "end-segment-drop-value"
TIME_POLICY = "reject-duplicate-and-reversal-end-segment"
DEFAULT_LO = 32
DEFAULT_HI = 64
CANDIDATE_CAP = 2_000_000
GAP_SIZES = (5000, 20000, 50000)
APPLIANCES_SIZES = (5000, 10000, 19000)
MAX_ZIP_BYTES = 40 * 1024 * 1024
MAX_MEMBER_BYTES = 400 * 1024 * 1024
DOWNLOAD_ATTEMPTS = 2
REQUEST_TIMEOUT_SECONDS = 60
DOWNLOAD_BUDGET_SECONDS = 180
USER_AGENT = "CIVET-DATA-003/1.0"
PROVENANCE_NAME = "provenance.json"
SPLIT_DEFINITION = (
    "split_count counts segment closures caused by a missing measurement, "
    "invalid row, duplicate timestamp, reversed timestamp, or non-interval gap "
    "while selecting this prefix. Truncation at max_points and EOF do not count. "
    "missing_rows counts only missing or non-finite target measurements. "
    "timestamp_gap_events counts accepted points whose timestamp is not exactly "
    "one sampling interval after the previous accepted timestamp."
)


class FetchError(RuntimeError):
    """The remote file could not be downloaded and verified."""


class RealDataConflict(SyntheticConflict):
    """An existing raw or processed file has different bytes."""


class _TransientDownload(RuntimeError):
    """One attempt failed and another attempt is allowed."""


@dataclass(frozen=True)
class _Point:
    value: float
    stamp: datetime
    row: int
    text: str
    new_segment: bool


@dataclass(frozen=True)
class _Event:
    kind: str
    selected_before: int
    row: int
    closed_segment: bool


@dataclass(frozen=True)
class _Parse:
    accepted: tuple[_Point, ...]
    events: tuple[_Event, ...]
    requested: int
    exhausted: bool


@dataclass(frozen=True)
class _Spec:
    dataset_id: str
    delimiter: str
    time_fields: tuple[str, ...]
    value_field: str
    time_format: str
    interval_seconds: int
    channel: str
    units: str
    citation: str
    license_name: str
    page: str
    doi: str
    member_name: str


GAP_SPEC = _Spec(
    GAP_DATASET,
    ";",
    ("Date", "Time"),
    "Global_active_power",
    "%d/%m/%Y %H:%M:%S",
    60,
    "Global_active_power",
    "kW",
    GAP_CITATION,
    GAP_LICENSE,
    GAP_PAGE,
    GAP_DOI,
    GAP_MEMBER,
)
APPLIANCES_SPEC = _Spec(
    APPLIANCES_DATASET,
    ",",
    ("date",),
    "Appliances",
    "%Y-%m-%d %H:%M:%S",
    600,
    "Appliances",
    "Wh",
    APPLIANCES_CITATION,
    APPLIANCES_LICENSE,
    APPLIANCES_PAGE,
    APPLIANCES_DOI,
    APPLIANCES_MEMBER,
)


def _spec(dataset_id: str) -> _Spec:
    if dataset_id == GAP_DATASET:
        return GAP_SPEC
    if dataset_id == APPLIANCES_DATASET:
        return APPLIANCES_SPEC
    raise ValueError(f"unknown dataset: {dataset_id}")


def _guard(root: Path, relative: str) -> Path:
    path = _project_path(root, relative)
    for name in ("data", "data/raw", "data/processed", "data/manifests"):
        candidate = _project_path(root, name)
        if candidate.exists() and _is_reparse_point(candidate):
            raise ValueError(f"{name} must not be a symlink or junction")
    if path.exists() and _is_reparse_point(path):
        raise ValueError(f"path is a symlink or junction: {relative}")
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError(f"path escapes the project: {relative}")
    return path


def _publish_bytes(path: Path, payload: bytes) -> str:
    try:
        return _atomic_bytes(path, payload)
    except SyntheticConflict as exc:
        raise RealDataConflict(str(exc)) from exc


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _parser_sha256() -> str:
    return _sha256_file(Path(__file__).resolve())


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_json(path: Path) -> dict[str, object] | None:
    if not path.is_file():
        return None
    document = json.loads(path.read_text(encoding="utf-8"))
    if type(document) is not dict:
        raise ValueError(f"provenance must be an object: {path}")
    return document


def _member_is_link(info: zipfile.ZipInfo) -> bool:
    mode = info.external_attr >> 16
    return (mode & 0o170000) == 0o120000


def _reject_member_name(name: str) -> None:
    if name == "" or "\\" in name or ":" in name:
        raise ValueError(f"unsafe zip member: {name}")
    pure = PurePosixPath(name)
    if pure.is_absolute() or ".." in pure.parts or name.startswith("/"):
        raise ValueError(f"unsafe zip member: {name}")


def inspect_zip(path: Path, member_name: str, *, max_member_bytes: int = MAX_MEMBER_BYTES) -> str:
    """Return the unique safe member path for ``member_name``.

    The archive is not extracted. Declared sizes, duplicate names, absolute
    paths, parent segments and symlink members are rejected first.
    """
    if not zipfile.is_zipfile(path):
        raise ValueError(f"not a zip file: {path}")
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise ValueError(f"zip file is damaged: {path}") from exc
    with archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise ValueError("zip contains a duplicate member name")
        matches: list[str] = []
        for info in archive.infolist():
            _reject_member_name(info.filename)
            if info.flag_bits & 0x1:
                raise ValueError(f"encrypted zip member: {info.filename}")
            if _member_is_link(info):
                raise ValueError(f"symlink zip member: {info.filename}")
            if info.file_size > max_member_bytes or info.compress_size > MAX_ZIP_BYTES:
                raise ValueError(f"zip member exceeds the size budget: {info.filename}")
            if info.is_dir():
                continue
            if PurePosixPath(info.filename).name == member_name:
                matches.append(info.filename)
        if len(matches) != 1:
            raise ValueError(f"expected one {member_name} member, found {len(matches)}")
        return matches[0]


def _hash_member(path: Path, member: str, *, max_member_bytes: int = MAX_MEMBER_BYTES) -> tuple[str, int]:
    digest = hashlib.sha256()
    total = 0
    with zipfile.ZipFile(path) as archive:
        with archive.open(member, "r") as handle:
            while True:
                block = handle.read(1 << 20)
                if not block:
                    break
                total += len(block)
                if total > max_member_bytes:
                    raise ValueError("uncompressed member exceeds the size budget")
                digest.update(block)
    return digest.hexdigest(), total


def _cleanup_part(part: Path) -> None:
    if part.is_file() and not _is_reparse_point(part):
        part.unlink()


def _download_once(
    url: str,
    part: Path,
    *,
    opener,
    timeout: int,
    max_bytes: int,
    max_seconds: int,
) -> tuple[str, str]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    started = time.monotonic()
    try:
        response = opener(request, timeout=timeout)
    except TypeError:
        response = opener(request)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise _TransientDownload(str(exc)) from exc
    with response:
        status = getattr(response, "status", None)
        if status is None:
            status = response.getcode()
        if int(status) != 200:
            raise _TransientDownload(f"HTTP status {status}")
        final_url = str(response.geturl())
        header = getattr(response, "headers", None)
        if header is not None and header.get("Content-Length"):
            promised = int(header.get("Content-Length"))
            if promised > max_bytes:
                raise _TransientDownload("Content-Length exceeds the byte budget")
        digest = hashlib.sha256()
        total = 0
        with part.open("wb") as handle:
            while True:
                if time.monotonic() - started > max_seconds:
                    raise _TransientDownload("download exceeded the time budget")
                try:
                    block = response.read(1 << 16)
                except (urllib.error.URLError, TimeoutError, OSError) as exc:
                    raise _TransientDownload(str(exc)) from exc
                if not block:
                    break
                total += len(block)
                if total > max_bytes:
                    raise _TransientDownload("download exceeded the byte budget")
                digest.update(block)
                handle.write(block)
        if total == 0:
            raise _TransientDownload("download was empty")
        return digest.hexdigest(), final_url


def _write_provenance(directory: Path, payload: dict[str, object]) -> None:
    text = json.dumps(payload, indent=2, ensure_ascii=True, sort_keys=True) + "\n"
    _publish_bytes(directory / PROVENANCE_NAME, text.encode("utf-8"))


def fetch_archive(
    dest: Path,
    *,
    root: Path,
    url: str,
    zip_name: str,
    member_name: str,
    dataset_id: str,
    opener=None,
    attempts: int = DOWNLOAD_ATTEMPTS,
    timeout: int = REQUEST_TIMEOUT_SECONDS,
    max_bytes: int = MAX_ZIP_BYTES,
    max_seconds: int = DOWNLOAD_BUDGET_SECONDS,
    max_member_bytes: int = MAX_MEMBER_BYTES,
) -> Path:
    """Download one zip into ``dest`` and return the published file."""
    if attempts < 1 or attempts > DOWNLOAD_ATTEMPTS:
        raise ValueError("attempts must be 1 or 2")
    relative_dir = PurePosixPath(dest.resolve().relative_to(root.resolve())).as_posix()
    directory = _guard(root, relative_dir)
    directory.mkdir(parents=True, exist_ok=True)
    final = _guard(root, str(PurePosixPath(relative_dir, zip_name)))
    provenance_path = directory / PROVENANCE_NAME
    if final.is_file():
        digest = _sha256_file(final)
        saved = _read_json(provenance_path)
        if saved is not None and (saved.get("zip_sha256") != digest or saved.get("dataset_id") != dataset_id):
            raise RealDataConflict(f"existing raw file does not match provenance: {final}")
        member = inspect_zip(final, member_name, max_member_bytes=max_member_bytes)
        if saved is not None:
            return final
        member_sha, member_bytes = _hash_member(final, member, max_member_bytes=max_member_bytes)
        _write_provenance(
            directory,
            _provenance_document(
                dataset_id,
                acquisition="preexisting",
                final_url=None,
                download_utc=None,
                zip_sha256=digest,
                zip_bytes=final.stat().st_size,
                member_name=member,
                member_sha256=member_sha,
                member_bytes=member_bytes,
            ),
        )
        return final
    opener = opener or urllib.request.urlopen
    part = _guard(root, str(PurePosixPath(relative_dir, zip_name + ".part")))
    last_error: Exception | None = None
    for _attempt in range(attempts):
        try:
            if part.exists():
                _cleanup_part(part)
            digest, final_url = _download_once(
                url,
                part,
                opener=opener,
                timeout=timeout,
                max_bytes=max_bytes,
                max_seconds=max_seconds,
            )
            member = inspect_zip(part, member_name, max_member_bytes=max_member_bytes)
            member_sha, member_bytes = _hash_member(part, member, max_member_bytes=max_member_bytes)
            if final.exists():
                existing = _sha256_file(final)
                _cleanup_part(part)
                if existing != digest:
                    raise RealDataConflict(f"existing raw file differs: {final}")
                return final
            os.replace(part, final)
            _write_provenance(
                directory,
                _provenance_document(
                    dataset_id,
                    acquisition="downloaded",
                    final_url=final_url,
                    download_utc=_utc_now(),
                    zip_sha256=digest,
                    zip_bytes=final.stat().st_size,
                    member_name=member,
                    member_sha256=member_sha,
                    member_bytes=member_bytes,
                ),
            )
            return final
        except _TransientDownload as exc:
            last_error = exc
            _cleanup_part(part)
        except (ValueError, zipfile.BadZipFile) as exc:
            _cleanup_part(part)
            message = str(exc)
            if "not a zip" in message or "damaged" in message:
                last_error = exc
                continue
            raise FetchError(message) from exc
    raise FetchError(f"download failed after {attempts} attempts: {last_error}")


def _provenance_document(
    dataset_id: str,
    *,
    acquisition: str,
    final_url: str | None,
    download_utc: str | None,
    zip_sha256: str,
    zip_bytes: int,
    member_name: str,
    member_sha256: str,
    member_bytes: int,
) -> dict[str, object]:
    return {
        "acquisition": acquisition,
        "dataset_id": dataset_id,
        "download_utc": download_utc,
        "final_url": final_url,
        "locally_computed": True,
        "member_bytes": member_bytes,
        "member_name": member_name,
        "member_sha256": member_sha256,
        "publisher_checksum": None,
        "zip_bytes": zip_bytes,
        "zip_sha256": zip_sha256,
    }


def fetch_gap(
    dest: Path,
    *,
    root: Path | None = None,
    url: str = GAP_URL,
    opener=None,
    attempts: int = DOWNLOAD_ATTEMPTS,
    timeout: int = REQUEST_TIMEOUT_SECONDS,
    max_bytes: int = MAX_ZIP_BYTES,
    max_seconds: int = DOWNLOAD_BUDGET_SECONDS,
    max_member_bytes: int = MAX_MEMBER_BYTES,
) -> Path:
    """Download the UCI household zip into ``dest`` and return its path."""
    project = dest if root is None else root
    if root is None:
        project = _find_root(dest)
    return fetch_archive(
        dest,
        root=project,
        url=url,
        zip_name=GAP_ZIP_NAME,
        member_name=GAP_MEMBER,
        dataset_id=GAP_DATASET,
        opener=opener,
        attempts=attempts,
        timeout=timeout,
        max_bytes=max_bytes,
        max_seconds=max_seconds,
        max_member_bytes=max_member_bytes,
    )


def fetch_appliances(
    dest: Path,
    *,
    root: Path,
    url: str = APPLIANCES_URL,
    opener=None,
    attempts: int = DOWNLOAD_ATTEMPTS,
    timeout: int = REQUEST_TIMEOUT_SECONDS,
    max_bytes: int = MAX_ZIP_BYTES,
    max_seconds: int = DOWNLOAD_BUDGET_SECONDS,
) -> Path:
    """Download the appliances fallback zip. This does not create GAP data."""
    return fetch_archive(
        dest,
        root=root,
        url=url,
        zip_name=APPLIANCES_ZIP_NAME,
        member_name=APPLIANCES_MEMBER,
        dataset_id=APPLIANCES_DATASET,
        opener=opener,
        attempts=attempts,
        timeout=timeout,
        max_bytes=max_bytes,
        max_seconds=max_seconds,
    )


def _find_root(dest: Path) -> Path:
    resolved = dest.resolve()
    for parent in (resolved, *resolved.parents):
        if parent.name == "raw" and parent.parent.name == "data":
            return parent.parent.parent
    return resolved.parent


def _measurement(text: str | None) -> tuple[str, float | None]:
    if text is None:
        return "invalid", None
    stripped = text.strip()
    if stripped in {"", "?"}:
        return "missing", None
    try:
        value = float(stripped)
    except ValueError:
        return "invalid", None
    if not math.isfinite(value):
        return "missing", None
    return "ok", value


def _timestamp(spec: _Spec, row: dict[str, str | None]) -> tuple[datetime | None, str]:
    parts: list[str] = []
    for field in spec.time_fields:
        value = row.get(field)
        if value is None or value.strip() == "":
            return None, ""
        parts.append(value.strip())
    text = " ".join(parts)
    try:
        stamp = datetime.strptime(text, spec.time_format)
    except ValueError:
        return None, text
    return stamp, text


def parse_rows(stream: io.TextIOBase, spec: _Spec, max_points: int) -> _Parse:
    """Split one text stream into accepted points and anomaly events.

    Rows stay in source order. A missing or invalid measurement ends the
    current segment and is not stored. A later legal row starts a new segment.
    """
    if isinstance(max_points, bool) or not isinstance(max_points, int) or max_points < 1:
        raise ValueError("max_points must be a positive integer")
    reader = csv.DictReader(stream, delimiter=spec.delimiter, restkey="_extra", restval=None)
    header = list(reader.fieldnames or [])
    if any(name is None or name.strip() == "" for name in header):
        raise ValueError("header contains an empty field")
    names = [name.strip() for name in header]
    if len(names) != len(set(names)):
        raise ValueError("header contains a duplicate field")
    required = (*spec.time_fields, spec.value_field)
    missing = [name for name in required if name not in names]
    if missing:
        raise ValueError("missing target header: " + ", ".join(missing))
    reader.fieldnames = names
    accepted: list[_Point] = []
    events: list[_Event] = []
    open_segment = False
    last: datetime | None = None
    step = timedelta(seconds=spec.interval_seconds)
    exhausted = True
    for row in reader:
        if len(accepted) >= max_points:
            exhausted = False
            break
        row_number = int(reader.line_num)
        extra = row.get("_extra")
        if extra:
            _record_event(events, "invalid", len(accepted), row_number, open_segment)
            open_segment = False
            continue
        if any(row.get(name) is None for name in names):
            _record_event(events, "invalid", len(accepted), row_number, open_segment)
            open_segment = False
            continue
        stamp, text = _timestamp(spec, row)
        if stamp is None:
            _record_event(events, "invalid", len(accepted), row_number, open_segment)
            open_segment = False
            continue
        kind, value = _measurement(row.get(spec.value_field))
        if kind != "ok" or value is None:
            _record_event(events, kind, len(accepted), row_number, open_segment)
            open_segment = False
            continue
        if last is not None and stamp == last:
            _record_event(events, "duplicate", len(accepted), row_number, open_segment)
            open_segment = False
            continue
        if last is not None and stamp < last:
            _record_event(events, "out_of_order", len(accepted), row_number, open_segment)
            open_segment = False
            continue
        if last is not None and stamp - last != step:
            _record_event(events, "gap", len(accepted), row_number, open_segment)
            open_segment = False
        accepted.append(_Point(value, stamp, row_number, text, not open_segment))
        open_segment = True
        last = stamp
    return _Parse(tuple(accepted), tuple(events), max_points, exhausted)


def _record_event(events: list[_Event], kind: str, selected_before: int, row: int, open_segment: bool) -> None:
    events.append(_Event(kind, selected_before, row, open_segment))


def _counts(parsed: _Parse, selected: int) -> dict[str, int]:
    relevant = [event for event in parsed.events if event.selected_before < selected]
    return {
        "missing_rows": sum(event.kind == "missing" for event in relevant),
        "invalid_rows": sum(event.kind == "invalid" for event in relevant),
        "timestamp_gap_events": sum(event.kind == "gap" for event in relevant),
        "duplicate_rows": sum(event.kind == "duplicate" for event in relevant),
        "out_of_order_rows": sum(event.kind == "out_of_order" for event in relevant),
        "split_count": sum(event.closed_segment for event in relevant),
    }


def _segments(parsed: _Parse, selected: int) -> list[list[_Point]]:
    chosen = parsed.accepted[:selected]
    groups: list[list[_Point]] = []
    current: list[_Point] = []
    for point in chosen:
        if point.new_segment and current:
            groups.append(current)
            current = []
        current.append(point)
    if current:
        groups.append(current)
    return [group for group in groups if group]


def _check_segment(group: list[_Point], interval: int) -> None:
    start = group[0].stamp
    end = group[-1].stamp
    if end - start != timedelta(seconds=interval * (len(group) - 1)):
        raise ValueError("segment duration does not match its length")
    for previous, point in zip(group, group[1:]):
        if point.stamp - previous.stamp != timedelta(seconds=interval):
            raise ValueError("segment contains a timestamp hole")
    if not all(math.isfinite(point.value) for point in group):
        raise ValueError("segment contains a non-finite value")


def independent_candidate_count(lengths: list[int], lo: int = DEFAULT_LO, hi: int = DEFAULT_HI) -> int:
    """Count windows without crossing a segment boundary."""
    total = 0
    for length_n in lengths:
        for width in range(lo, hi + 1):
            total += max(0, length_n - width + 1)
    return total


def _version(source_sha: str, config: str) -> str:
    config_sha = _sha256_bytes(config.encode("utf-8"))
    return f"{source_sha[:12]}-{config_sha[:12]}"


def _config_text(spec: _Spec, max_points: int, actual: int, member_sha: str) -> str:
    fields = (
        ("schema", PARSER_SCHEMA),
        ("dataset_id", spec.dataset_id),
        ("channel", spec.channel),
        ("interval_seconds", str(spec.interval_seconds)),
        ("time_format", spec.time_format),
        ("missing_policy", MISSING_POLICY),
        ("time_policy", TIME_POLICY),
        ("requested_max_points", str(max_points)),
        ("actual_points", str(actual)),
        ("dtype", "float64"),
        ("parser_sha256", _parser_sha256()),
        ("numpy", np.__version__),
        ("python", f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"),
        ("member_sha256", member_sha),
    )
    return "|".join(f"{name}={value}" for name, value in fields)


def _open_text(raw: Path, spec: _Spec):
    if zipfile.is_zipfile(raw):
        member = inspect_zip(raw, spec.member_name)
        archive = zipfile.ZipFile(raw)
        handle = archive.open(member, "r")
        text = io.TextIOWrapper(handle, encoding="utf-8-sig", newline="")
        return _ZipText(archive, text, member)
    return _PlainText(raw.open("r", encoding="utf-8-sig", newline=""), raw.name)


class _ZipText:
    def __init__(self, archive: zipfile.ZipFile, text: io.TextIOWrapper, member: str) -> None:
        self.archive = archive
        self.text = text
        self.member = member

    def __enter__(self) -> io.TextIOWrapper:
        return self.text

    def __exit__(self, *args: object) -> None:
        self.text.close()
        self.archive.close()


class _PlainText:
    def __init__(self, text: io.TextIOWrapper, member: str) -> None:
        self.text = text
        self.member = member

    def __enter__(self) -> io.TextIOWrapper:
        return self.text

    def __exit__(self, *args: object) -> None:
        self.text.close()


def _source_record(raw: Path, spec: _Spec) -> dict[str, object]:
    raw_sha = _sha256_file(raw)
    provenance = _read_json(raw.parent / PROVENANCE_NAME)
    if zipfile.is_zipfile(raw):
        member = inspect_zip(raw, spec.member_name)
        if provenance is not None:
            if provenance.get("zip_sha256") != raw_sha:
                raise RealDataConflict("raw zip does not match the saved SHA256")
            member_sha = provenance.get("member_sha256")
            member_bytes = provenance.get("member_bytes")
            if not isinstance(member_sha, str) or not isinstance(member_bytes, int):
                member_sha, member_bytes = _hash_member(raw, member)
            download_utc = provenance.get("download_utc")
            final_url = provenance.get("final_url")
            acquisition = provenance.get("acquisition")
        else:
            member_sha, member_bytes = _hash_member(raw, member)
            download_utc = None
            final_url = None
            acquisition = "supplied_without_provenance"
        return {
            "raw_sha256": raw_sha,
            "member_name": member,
            "member_sha256": member_sha,
            "member_bytes": member_bytes,
            "download_utc": download_utc if isinstance(download_utc, str) else None,
            "final_url": final_url if isinstance(final_url, str) else None,
            "acquisition": acquisition if isinstance(acquisition, str) else "unknown",
            "zip_bytes": raw.stat().st_size,
        }
    return {
        "raw_sha256": raw_sha,
        "member_name": raw.name,
        "member_sha256": raw_sha,
        "member_bytes": raw.stat().st_size,
        "download_utc": None,
        "final_url": None,
        "acquisition": "text_fixture" if provenance is None else provenance.get("acquisition"),
        "zip_bytes": raw.stat().st_size,
    }


def prepare_dataset(raw: Path, dest: Path, dataset_id: str, max_points: int) -> dict[str, object]:
    """Parse ``raw`` and publish one chronological prefix."""
    return prepare_scales(raw, dest, dataset_id, (max_points,))[0]


def prepare_gap(raw: Path, dest: Path, max_points: int) -> dict[str, object]:
    """Publish one GAP-source prefix. ``dest`` is the project root."""
    return prepare_dataset(raw, dest, GAP_DATASET, max_points)


def prepare_appliances(raw: Path, dest: Path, max_points: int) -> dict[str, object]:
    """Publish one appliances prefix. The dataset id is never ``gap_uci``."""
    return prepare_dataset(raw, dest, APPLIANCES_DATASET, max_points)


def prepare_scales(raw: Path, dest: Path, dataset_id: str, sizes: tuple[int, ...] | list[int]) -> list[dict[str, object]]:
    """Parse once through the largest requested prefix, then publish each size."""
    spec = _spec(dataset_id)
    ordered = tuple(int(size) for size in sizes)
    if not ordered or any(size < 1 for size in ordered):
        raise ValueError("at least one positive max_points is required")
    root = dest.resolve()
    source = _source_record(raw, spec)
    with _open_text(raw, spec) as stream:
        parsed = parse_rows(stream, spec, max(ordered))
    results = []
    for size in ordered:
        results.append(_publish_one(root, spec, parsed, size, source))
    return results


def _publish_one(
    root: Path,
    spec: _Spec,
    parsed: _Parse,
    requested: int,
    source: dict[str, object],
) -> dict[str, object]:
    available = len(parsed.accepted)
    selected = min(requested, available)
    if selected < 1:
        raise ValueError(f"{spec.dataset_id} has no valid points in the scanned prefix")
    groups = _segments(parsed, selected)
    if not groups:
        raise ValueError("parser produced no segment")
    for group in groups:
        _check_segment(group, spec.interval_seconds)
    lengths = [len(group) for group in groups]
    counted = independent_candidate_count(lengths)
    if counted > CANDIDATE_CAP:
        raise ValueError(f"candidate count {counted} exceeds {CANDIDATE_CAP}")
    counts = _counts(parsed, selected)
    member_sha = str(source["member_sha256"])
    version = _version(str(source["raw_sha256"]), _config_text(spec, requested, selected, member_sha))
    relative_dir = f"data/processed/{spec.dataset_id}/{version}"
    _guard(root, relative_dir)
    complete = selected == requested
    rows = []
    audit_series = []
    for index, group in enumerate(groups, start=1):
        values = np.asarray([point.value for point in group], dtype=np.float64)
        rows.append((index, values))
        audit_series.append(
            {
                "series_id": index,
                "n": len(group),
                "start_time": group[0].text,
                "end_time": group[-1].text,
                "source_row_start": group[0].row,
                "source_row_end": group[-1].row,
            }
        )
    notes = _notes(spec, requested, selected, complete, source, counts, relative_dir)
    document = _manifest(spec, version, source, notes, counts["missing_rows"], counts["split_count"])
    staged: list[tuple[Path, bytes, dict[str, object]]] = []
    entries: list[list[object]] = []
    series_payload: list[dict[str, object]] = []
    for series_id, values in rows:
        relative = f"{relative_dir}/series_{series_id:06d}.npy"
        path = _guard(root, relative)
        payload = _npy_bytes(values)
        if path.exists() and path.read_bytes() != payload:
            raise RealDataConflict(f"existing file differs: {path}")
        item = {
            "series_id": series_id,
            "path": relative,
            "n": int(values.shape[0]),
            "start_time": audit_series[series_id - 1]["start_time"],
            "end_time": audit_series[series_id - 1]["end_time"],
            "sha256": _sha256_bytes(payload),
        }
        staged.append((path, payload, item))
        series_payload.append(item)
        entries.append([series_id, int(values.shape[0]), item["sha256"]])
    document["series"] = series_payload
    document["total_points"] = selected
    document["processed_sha256"] = _processed_sha256(entries)
    audit = {
        "dataset_id": spec.dataset_id,
        "version": version,
        "statistics_scope": "chronological_prefix",
        "scan_complete_file": bool(parsed.exhausted and selected == available),
        "requested_max_points": requested,
        "valid_points_selected": selected,
        "raw_rows_scanned": parsed.accepted[selected - 1].row,
        "segments": len(groups),
        "publisher_checksum": None,
        "locally_computed_raw_sha256": source["raw_sha256"],
        "member_sha256": member_sha,
        "member_name": source["member_name"],
        "parser_source_sha256": _parser_sha256(),
        "split_count_definition": SPLIT_DEFINITION,
        **counts,
        "series": audit_series,
    }
    audit_path = _guard(root, f"{relative_dir}/segment_audit.json")
    audit_bytes = (json.dumps(audit, indent=2, ensure_ascii=True) + "\n").encode("utf-8")
    if audit_path.exists() and audit_path.read_bytes() != audit_bytes:
        raise RealDataConflict(f"existing file differs: {audit_path}")
    manifest_relative = f"data/manifests/{spec.dataset_id}-{version}.json"
    manifest_path = _guard(root, manifest_relative)
    text = (json.dumps(document, indent=2, ensure_ascii=True) + "\n").encode("utf-8")
    if manifest_path.exists() and manifest_path.read_bytes() != text:
        raise RealDataConflict(f"existing file differs: {manifest_path}")
    statuses = [_publish_bytes(path, payload) for path, payload, _item in staged]
    statuses.append(_publish_bytes(audit_path, audit_bytes))
    statuses.append(_publish_bytes(manifest_path, text))
    try:
        loaded = load_store(manifest_path)
    except ValueError:
        if statuses[-1] == "created":
            manifest_path.unlink()
        raise
    produced = candidate_count(loaded, LengthRange(DEFAULT_LO, DEFAULT_HI))
    if produced != counted:
        if statuses[-1] == "created":
            manifest_path.unlink()
        raise RuntimeError("candidate_count does not match the independent segment sum")
    if sum(len(record.values) for record in loaded) != selected:
        raise RuntimeError("loaded point count does not match the prefix")
    status = "reused" if all(item == "reused" for item in statuses) else "created"
    return {
        "dataset_id": spec.dataset_id,
        "version": version,
        "manifest_path": manifest_relative,
        "series_count": len(groups),
        "total_points": selected,
        "requested_max_points": requested,
        "complete": complete,
        "processed_sha256": document["processed_sha256"],
        "candidate_count": produced,
        "status": status,
        "raw_sha256": source["raw_sha256"],
        "manifest_sha256": _sha256_file(manifest_path),
        "download_utc": source["download_utc"],
        "raw_rows_scanned": parsed.accepted[selected - 1].row,
        **counts,
    }


def _notes(
    spec: _Spec,
    requested: int,
    selected: int,
    complete: bool,
    source: dict[str, object],
    counts: dict[str, int],
    relative_dir: str,
) -> str:
    return (
        f"{spec.dataset_id} chronological prefix of {spec.channel} ({spec.units}). "
        f"DOI {spec.doi}. Landing page {spec.page}. "
        "raw_sha256 is locally computed; publisher-provided checksum: none. "
        f"acquisition={source['acquisition']}. "
        f"requested_max_points={requested}. valid_points_selected={selected}. "
        f"complete={str(complete).lower()}. statistics_scope=chronological_prefix. "
        "This is not the paper GAP 10M file, not a pointwise copy of the paper data, "
        "and not a reproduced large-scale experiment. No interpolation, fill, "
        "global z-normalization, or cross-segment concatenation. "
        f"{SPLIT_DEFINITION} "
        f"missing_rows={counts['missing_rows']}. invalid_rows={counts['invalid_rows']}. "
        f"timestamp_gap_events={counts['timestamp_gap_events']}. "
        f"duplicate_rows={counts['duplicate_rows']}. out_of_order_rows={counts['out_of_order_rows']}. "
        f"Audit sidecar: {relative_dir}/segment_audit.json."
    )


def _manifest(
    spec: _Spec,
    version: str,
    source: dict[str, object],
    notes: str,
    missing_rows: int,
    split_count: int,
) -> dict[str, object]:
    return {
        "dataset_id": spec.dataset_id,
        "version": version,
        "source_url": source["final_url"],
        "source_citation": spec.citation,
        "license": spec.license_name,
        "download_utc": source["download_utc"],
        "raw_sha256": source["raw_sha256"],
        "processed_sha256": "",
        "parser_git_commit": None,
        "channel": spec.channel,
        "units": spec.units,
        "sampling_interval": f"{spec.interval_seconds}s",
        "transform": (
            f"source order; {MISSING_POLICY}; {TIME_POLICY}; "
            f"interval={spec.interval_seconds}s; no interpolation"
        ),
        "series": [],
        "total_points": 0,
        "missing_rows": missing_rows,
        "split_count": split_count,
        "seed": None,
        "notes": notes,
    }


def locate_raw(path: Path, dataset_id: str) -> Path:
    """Accept a file or a directory that already holds the expected raw file."""
    spec = _spec(dataset_id)
    if path.is_file():
        return path
    if not path.is_dir():
        raise ValueError(f"raw path does not exist: {path}")
    if dataset_id == GAP_DATASET:
        candidates = (GAP_ZIP_NAME, GAP_MEMBER)
    else:
        candidates = (APPLIANCES_ZIP_NAME, APPLIANCES_MEMBER)
    found = [path / name for name in candidates if (path / name).is_file()]
    if len(found) != 1:
        raise ValueError(f"expected one raw file for {spec.dataset_id} in {path}")
    return found[0]
