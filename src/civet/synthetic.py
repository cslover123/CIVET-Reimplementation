"""Deterministic local series for fixtures and the SYN random-walk distribution.

This module does not download data, search, or claim that a generated walk
is the paper's original 10M binary. ``generate`` uses one local PCG64 stream
and does not call the global NumPy seed.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
from pathlib import Path, PurePosixPath

import numpy as np

from civet.data import _is_reparse_point, _processed_sha256, _sha256_file, candidate_count, load_store
from civet.types import LengthRange

KINDS = (
    "random_walk",
    "iid_gaussian",
    "constant",
    "near_constant",
    "ramp",
    "sinusoid",
    "repeated_motif",
    "ar1",
)
AR1_RHO = (0.0, 0.7, 0.95)
DEFAULT_LO = 32
DEFAULT_HI = 64
MAX_N = 50000
MASTER_SEED = 20261125
MOTIF_ID = "motif-v1"
MOTIF = np.array([0.0, 1.0, 0.5, -1.0, -0.5, 1.5, 0.25, -0.25], dtype=np.float64)


class SyntheticConflict(FileExistsError):
    """The destination already holds different bytes."""


def _require_int(name: str, value: object, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if value < lo or value > hi:
        raise ValueError(f"{name} must be in [{lo}, {hi}]")
    return value


def _rng(seed: int) -> np.random.Generator:
    return np.random.Generator(np.random.PCG64(seed))


def _as_series(values: np.ndarray, n: int) -> np.ndarray:
    out = np.ascontiguousarray(values, dtype=np.float64)
    if out.ndim != 1 or out.shape[0] != n or not out.flags.c_contiguous:
        raise RuntimeError("generator returned an invalid array")
    if not np.isfinite(out).all():
        raise ValueError("generator produced a non-finite value")
    return out


def population_std(values: np.ndarray) -> float:
    """Population standard deviation of the stored float64 values."""
    centered = values - float(np.mean(values))
    return float(math.sqrt(float(np.mean(centered * centered))))


def definition4(values: np.ndarray, target_length: int) -> np.ndarray:
    """1-based ceiling map ``ceil(i * n / p)``, implemented with integer divmod.

    This is the generator's copy of Definition 4. Tests keep their own integer
    reference and do not treat this function as the production scaler.
    """
    source = _as_series(values, int(values.shape[0]))
    width = _require_int("target_length", target_length, 1, MAX_N)
    scaled = np.empty(width, dtype=np.float64)
    source_length = int(source.shape[0])
    for position in range(1, width + 1):
        quotient, remainder = divmod(position * source_length, width)
        if remainder != 0:
            quotient += 1
        scaled[position - 1] = source[quotient - 1]
    return scaled


def generate(kind: str, n: int, seed: int, rho: float | None = None) -> np.ndarray:
    """Return one finite float64 series of length ``n``.

    ``kind`` is one of :data:`KINDS`. ``n`` is an integer from 1 through
    50000. ``seed`` is an integer from 0 through ``2**64 - 1``. Booleans are
    rejected. ``n = 0`` is rejected here; an empty store is a manifest with
    no series, not an empty record. Ramp, sinusoid, constant, and repeated
    motif ignore ``seed`` after validating it. ``ar1`` requires ``rho``.
    """
    if not isinstance(kind, str) or kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    count = _require_int("n", n, 1, MAX_N)
    stream = _require_int("seed", seed, 0, 2**64 - 1)
    if kind == "random_walk":
        increments = _rng(stream).standard_normal(count)
        values = np.cumsum(increments, dtype=np.float64)
    elif kind == "iid_gaussian":
        values = _rng(stream).standard_normal(count)
    elif kind == "constant":
        values = np.ones(count, dtype=np.float64)
    elif kind == "near_constant":
        values = 1.0 + 1e-6 * _rng(stream).standard_normal(count)
    elif kind == "ramp":
        values = np.linspace(0.0, 1.0, count, dtype=np.float64)
    elif kind == "sinusoid":
        values = np.sin(2.0 * math.pi * np.arange(count, dtype=np.float64) / count)
    elif kind == "repeated_motif":
        tile = np.array([1.0, 2.0, 3.0, 0.0], dtype=np.float64)
        values = np.tile(tile, (count + tile.shape[0] - 1) // tile.shape[0])[:count]
    else:
        if rho not in AR1_RHO:
            raise ValueError("ar1 rho must be 0.0, 0.7, or 0.95")
        values = _ar1(count, stream, float(rho))
    return _as_series(values, count)


def _ar1(n: int, seed: int, rho: float) -> np.ndarray:
    """Stationary AR(1) from one innovation stream.

    ``x[0] = epsilon[0]`` and
    ``x[t] = rho * x[t-1] + sqrt(1 - rho^2) * epsilon[t]``.
    The innovations are ``generate('iid_gaussian', n, seed)``. The same seed
    therefore reuses the same innovations at every rho. There is no burn-in
    in this helper; EXT-001's burn-in of 256 is not applied here.
    """
    epsilon = generate("iid_gaussian", n, seed)
    scale = math.sqrt(1.0 - rho * rho)
    out = np.empty(n, dtype=np.float64)
    out[0] = epsilon[0]
    for time in range(1, n):
        out[time] = rho * out[time - 1] + scale * epsilon[time]
    return out


def independent_candidate_count(n: int, lo: int = DEFAULT_LO, hi: int = DEFAULT_HI) -> int:
    """Sum ``max(0, n - length + 1)`` over the closed length interval."""
    total = 0
    for length in range(lo, hi + 1):
        total += max(0, n - length + 1)
    return total


def _version(identity: str) -> str:
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return "v1-" + digest[:16]


def _walk_identity(n: int, seed: int) -> str:
    return (
        "dataset=syn_rw|kind=random_walk|rng=PCG64|increment=N(0,1)|"
        f"transform=cumsum|dtype=float64|numpy={np.__version__}|n={n}|seed={seed}"
    )


def _project_path(root: Path, relative: str) -> Path:
    pure = PurePosixPath(relative)
    if pure.is_absolute() or ".." in pure.parts or "\\" in relative or ":" in relative:
        raise ValueError(f"path escapes the project: {relative}")
    return root.joinpath(*pure.parts)


def _require_inside(root: Path, path: Path) -> Path:
    if _is_reparse_point(root / "data") or _is_reparse_point(root / "data" / "processed"):
        raise ValueError("data/processed must not be a symlink or junction")
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError(f"path escapes the project: {path}")
    return resolved


def _atomic_bytes(path: Path, payload: bytes) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(payload)
    if path.exists():
        temporary.unlink()
        if path.read_bytes() == payload:
            return "reused"
        raise SyntheticConflict(f"existing file differs: {path}")
    os.replace(temporary, path)
    return "created"


def _npy_bytes(values: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    np.save(buffer, np.ascontiguousarray(values, dtype=np.float64), allow_pickle=False)
    return buffer.getvalue()


def _blank_manifest(dataset_id: str, version: str, seed: int | None, transform: str, notes: str) -> dict[str, object]:
    return {
        "dataset_id": dataset_id,
        "version": version,
        "source_url": None,
        "source_citation": None,
        "license": None,
        "download_utc": None,
        "raw_sha256": None,
        "processed_sha256": "",
        "parser_git_commit": None,
        "channel": None,
        "units": None,
        "sampling_interval": None,
        "transform": transform,
        "series": [],
        "total_points": 0,
        "missing_rows": 0,
        "split_count": 0,
        "seed": seed,
        "notes": notes,
    }


def _store_dataset(
    root: Path,
    dataset_id: str,
    version: str,
    rows: list[tuple[int, np.ndarray]],
    seed: int | None,
    transform: str,
    notes: str,
) -> dict[str, object]:
    """Write series files and one manifest. Identical bytes are reused."""
    root = root.resolve()
    relative_dir = f"data/processed/{dataset_id}/{version}"
    _require_inside(root, _project_path(root, relative_dir))
    document = _blank_manifest(dataset_id, version, seed, transform, notes)
    series: list[dict[str, object]] = []
    entries: list[list[object]] = []
    statuses: list[str] = []
    staged: list[tuple[Path, bytes]] = []
    total = 0
    for series_id, values in rows:
        array = _as_series(values, int(values.shape[0]))
        relative = f"{relative_dir}/series_{series_id:06d}.npy"
        path = _require_inside(root, _project_path(root, relative))
        payload = _npy_bytes(array)
        if path.exists() and path.read_bytes() != payload:
            raise SyntheticConflict(f"existing file differs: {path}")
        staged.append((path, payload))
        total += int(array.shape[0])
    for path, payload in staged:
        statuses.append(_atomic_bytes(path, payload))
    for series_id, values in rows:
        array = _as_series(values, int(values.shape[0]))
        relative = f"{relative_dir}/series_{series_id:06d}.npy"
        path = root.joinpath(*PurePosixPath(relative).parts)
        digest = _sha256_file(path)
        series.append(
            {
                "series_id": series_id,
                "path": relative,
                "n": int(array.shape[0]),
                "start_time": None,
                "end_time": None,
                "sha256": digest,
            }
        )
        entries.append([series_id, int(array.shape[0]), digest])
    document["series"] = series
    document["total_points"] = total
    document["processed_sha256"] = _processed_sha256(entries)
    text = json.dumps(document, indent=2, ensure_ascii=True) + "\n"
    manifest_relative = f"data/manifests/{dataset_id}-{version}.json"
    manifest = _require_inside(root, _project_path(root, manifest_relative))
    statuses.append(_atomic_bytes(manifest, text.encode("utf-8")))
    loaded = load_store(manifest)
    counted = candidate_count(loaded, LengthRange(DEFAULT_LO, DEFAULT_HI))
    independent = sum(independent_candidate_count(len(record.values)) for record in loaded)
    if counted != independent:
        raise RuntimeError("candidate_count does not match the independent sum")
    status = "reused" if statuses and all(item == "reused" for item in statuses) else "created"
    return {
        "dataset_id": dataset_id,
        "version": version,
        "manifest_path": manifest_relative,
        "series_count": len(rows),
        "total_points": total,
        "processed_sha256": document["processed_sha256"],
        "candidate_count": counted,
        "status": status,
        "directory": relative_dir,
    }


def publish_random_walk(root: Path, n: int, seed: int, out_relative: str = "data/processed/syn_rw") -> dict[str, object]:
    """Write one single-series Gaussian random walk and its manifest."""
    if out_relative != "data/processed/syn_rw":
        raise ValueError("random_walk output must be data/processed/syn_rw")
    count = _require_int("n", n, 1, MAX_N)
    stream = _require_int("seed", seed, 0, 2**64 - 1)
    version = _version(_walk_identity(count, stream))
    notes = (
        "Locally generated Gaussian random walk following the synthetic data "
        "distribution described in CIVET. This is not the paper's original SYN "
        f"binary and not a 10M reproduction. RNG=PCG64, increments=N(0,1), "
        f"transform=cumsum, numpy={np.__version__}, n={count}, seed={stream}. "
        "Runs that share this seed are prefixes of one another when the only "
        "change is a larger n; they are not independent repetitions."
    )
    values = generate("random_walk", count, stream)
    return _store_dataset(
        root,
        "syn_rw",
        version,
        [(1, values)],
        stream,
        "cumsum of independent N(0,1) increments",
        notes,
    )


def _planted_window(length: int, amplitude: float, offset: float, noise_ratio: float, noise_seed: int) -> np.ndarray:
    clean = amplitude * definition4(MOTIF, length) + offset
    if noise_ratio == 0.0:
        return clean
    deviation = population_std(clean)
    noise = _rng(noise_seed).standard_normal(length) * (noise_ratio * deviation)
    return clean + noise


def planted_plan() -> list[dict[str, object]]:
    """Known motif placements. Ranks are not claimed here."""
    rows: list[dict[str, object]] = []

    def add(series_id: int, n: int, start: int, length: int, amplitude: float, offset: float, noise_ratio: float, noise_seed: int, role: str) -> None:
        rows.append(
            {
                "series_id": series_id,
                "n": n,
                "start": start,
                "length": length,
                "source_motif_id": MOTIF_ID,
                "scale_length": length,
                "amplitude": amplitude,
                "offset": offset,
                "noise_ratio": noise_ratio,
                "noise_seed": noise_seed,
                "role": role,
            }
        )

    add(20, 32, 0, 8, 2.5, -0.3, 0.0, 11, "first")
    add(21, 32, 24, 8, 2.5, -0.3, 0.0, 11, "last")
    add(22, 32, 12, 8, 2.5, -0.3, 0.0, 11, "middle")
    add(23, 40, 0, 8, 2.5, -0.3, 0.0, 11, "repeat")
    add(23, 40, 16, 8, 2.5, -0.3, 0.0, 11, "repeat")
    add(23, 40, 32, 8, 2.5, -0.3, 0.0, 11, "repeat")
    add(24, 32, 0, 5, 2.5, -0.3, 0.0, 11, "shorter-than-motif")
    add(25, 32, 0, 8, 2.5, -0.3, 0.0, 11, "equal-to-motif")
    add(26, 32, 0, 16, 2.5, -0.3, 0.0, 11, "longer-than-motif")
    add(27, 32, 0, 8, -2.5, 0.4, 0.0, 11, "negative-affine")
    add(28, 32, 0, 8, 2.5, -0.3, 0.0, 31, "noise-0")
    add(29, 32, 0, 8, 2.5, -0.3, 0.05, 31, "noise-0.05")
    add(30, 32, 0, 8, 2.5, -0.3, 0.2, 31, "noise-0.2")
    return rows


def _series_from_plants(plan: list[dict[str, object]]) -> list[tuple[int, np.ndarray]]:
    grouped: dict[int, list[dict[str, object]]] = {}
    for item in plan:
        grouped.setdefault(int(item["series_id"]), []).append(item)
    rows = []
    for series_id in sorted(grouped):
        items = grouped[series_id]
        length = int(items[0]["n"])
        values = np.zeros(length, dtype=np.float64)
        for item in items:
            start = int(item["start"])
            width = int(item["length"])
            if start < 0 or start + width > length:
                raise ValueError("planted window is outside the series")
            values[start : start + width] = _planted_window(
                width,
                float(item["amplitude"]),
                float(item["offset"]),
                float(item["noise_ratio"]),
                int(item["noise_seed"]),
            )
        rows.append((series_id, values))
    return rows


def tiny_rows() -> list[tuple[int, np.ndarray]]:
    """Small tracked series. This is not a Cartesian product of kind and length."""
    seed = MASTER_SEED
    rows = [
        (1, generate("constant", 17, seed)),
        (2, generate("near_constant", 17, seed)),
        (3, generate("ramp", 64, seed)),
        (4, generate("sinusoid", 64, seed)),
        (5, generate("iid_gaussian", 64, seed)),
        (6, generate("random_walk", 128, seed)),
        (7, generate("repeated_motif", 64, seed)),
        (8, 2.5 * generate("sinusoid", 64, seed) - 0.3),
        (9, -2.5 * generate("sinusoid", 64, seed) + 0.4),
        (10, generate("iid_gaussian", 64, seed)),
        (11, generate("constant", 1, seed)),
        (12, generate("ramp", 2, seed)),
        (13, generate("sinusoid", 5, seed)),
        (14, generate("ar1", 17, seed, rho=0.0)),
        (15, generate("ar1", 17, seed, rho=0.7)),
        (16, generate("ar1", 17, seed, rho=0.95)),
    ]
    rows.extend(_series_from_plants(planted_plan()))
    return rows


def _tiny_identity() -> str:
    plan = json.dumps(planted_plan(), sort_keys=True, separators=(",", ":"))
    return f"dataset=tiny_correctness|numpy={np.__version__}|seed={MASTER_SEED}|plants={plan}|motif={MOTIF_ID}"


def publish_tiny(root: Path) -> list[dict[str, object]]:
    """Write the tiny fixture store and a separate empty store."""
    version = _version(_tiny_identity())
    notes = json.dumps(
        {
            "locally_generated": True,
            "paper_binary": False,
            "master_seed": MASTER_SEED,
            "numpy": np.__version__,
            "motif_id": MOTIF_ID,
            "motif": [float(value) for value in MOTIF],
            "noise_std": "population std of the clean scaled affine window, before noise",
            "plants": planted_plan(),
            "same_content_different_id": [5, 10],
            "ar1": "x0=epsilon0; xt=rho*x[t-1]+sqrt(1-rho^2)*epsilon[t]; no burn-in; same innovations",
            "empty_store": "separate manifest with an empty series list",
        },
        sort_keys=True,
        ensure_ascii=True,
    )
    filled = _store_dataset(
        root,
        "tiny_correctness",
        version,
        tiny_rows(),
        MASTER_SEED,
        "local deterministic fixtures; no physical channel",
        notes,
    )
    empty_version = _version(f"dataset=tiny_correctness_empty|numpy={np.__version__}")
    empty = _store_dataset(
        root,
        "tiny_correctness_empty",
        empty_version,
        [],
        MASTER_SEED,
        "empty series list; no length-0 record",
        "Local empty store. No series file is created.",
    )
    return [filled, empty]
