"""EXT-001 paired AR(1) series, independent queries, and offline diagnostics.

The generator is not the DATA-002 length-17 helper. Each seed draws one data
innovation stream and one separate query innovation stream. Both streams are
reused for every rho of that seed. Diagnostics call the existing builders and
lower-bound functions outside the timed search workers. They do not certify
the runtime and do not enable production pruning.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from civet.baseline import exhaustive_search
from civet.blocks import build_blocks
from civet.bounds import box_lb2, decoded_box_lb2, environment_certified
from civet.data import candidate_count, load_store
from civet.distance import distance_ed
from civet.envelopes import build_envelopes, envelope_box
from civet.synthetic import _npy_bytes, _sha256_file, _store_dataset, _version, population_std
from civet.types import BoundBox, IndexConfig, LengthRange
from civet.upaa import prepare_query
from civet.workload import (
    SAMPLING_EXPLICIT,
    _base_document,
    _publish_document,
    _window_sha,
    candidate_at_rank,
    load_workload,
)

RHO_VALUES = (0.0, 0.95)
SEEDS = (101, 102, 103)
SERIES_N = 5000
BURN_IN = 256
QUERY_LENGTH = 48
QUERY_COUNT = 10
QUERY_BURN_IN = 0
QUERY_STREAM_OFFSET = 1_000_003
SAMPLE_STREAM_OFFSET = 2_000_003
SAMPLE_SIZE = 100
LENGTH_LO = 32
LENGTH_HI = 64
DATASET_ID = "syn_ar1"
DISTANCE_EXCLUDE = 1e-12
LB_TOLERANCE = 1e-8
FORMULA = "x[0]=epsilon[0]; x[t]=rho*x[t-1]+sqrt(1-rho*rho)*epsilon[t]"
CONSTRUCTION = (
    "EXT-001 paired AR(1). Data epsilon is PCG64(seed) of length burn_in+N, "
    "shared by every rho of that seed; the first burn_in points are discarded. "
    "Query epsilon is PCG64(seed+1000003), independent of the data stream, "
    "shared by the same query index across rho, with query_burn_in=0. "
    "No global z-normalization is applied."
)


def rho_tag(rho: float) -> str:
    """Return a filesystem token for one allowed rho."""
    if rho == 0.0:
        return "0p00"
    if rho == 0.95:
        return "0p95"
    raise ValueError("rho must be 0.0 or 0.95")


def data_innovations(seed: int, n: int = SERIES_N, burn_in: int = BURN_IN) -> np.ndarray:
    """Draw the paired data innovations, including the discarded prefix."""
    generator = np.random.Generator(np.random.PCG64(int(seed)))
    return np.ascontiguousarray(generator.standard_normal(int(burn_in) + int(n)), dtype=np.float64)


def query_innovations(
    seed: int,
    count: int = QUERY_COUNT,
    length: int = QUERY_LENGTH,
) -> np.ndarray:
    """Draw query innovations from a stream that is not the data stream."""
    generator = np.random.Generator(np.random.PCG64(int(seed) + QUERY_STREAM_OFFSET))
    values = generator.standard_normal((int(count), int(length)))
    return np.ascontiguousarray(values, dtype=np.float64)


def apply_ar1(epsilon: np.ndarray, rho: float) -> np.ndarray:
    """Apply the documented recurrence without replacing the innovation values."""
    if rho < 0.0 or rho > 1.0:
        raise ValueError("rho must be in [0, 1]")
    noise = np.ascontiguousarray(epsilon, dtype=np.float64)
    scale = math.sqrt(1.0 - rho * rho)
    out = np.empty(noise.shape[0], dtype=np.float64)
    out[0] = noise[0]
    for index in range(1, noise.shape[0]):
        out[index] = rho * out[index - 1] + scale * noise[index]
    return out


def kept_series(epsilon: np.ndarray, rho: float, burn_in: int = BURN_IN) -> np.ndarray:
    """Drop the burn-in prefix after the recurrence."""
    return np.ascontiguousarray(apply_ar1(epsilon, rho)[int(burn_in) :], dtype=np.float64)


def lag1_autocorrelation(values: np.ndarray) -> float:
    """Pearson correlation of consecutive stored samples."""
    left = values[:-1]
    right = values[1:]
    left_centered = left - float(np.mean(left))
    right_centered = right - float(np.mean(right))
    denom = math.sqrt(float(np.dot(left_centered, left_centered) * np.dot(right_centered, right_centered)))
    if denom == 0.0:
        raise ValueError("lag-1 autocorrelation is undefined")
    return float(np.dot(left_centered, right_centered) / denom)


def mean_width(lower: np.ndarray, upper: np.ndarray) -> float:
    """Mean of U-L over the finite axes of one box."""
    return float(np.mean(np.ascontiguousarray(upper, dtype=np.float64) - np.ascontiguousarray(lower, dtype=np.float64)))


def sample_ranks(seed: int, query_id: int, total: int, size: int = SAMPLE_SIZE) -> np.ndarray:
    """Draw fixed candidate ranks. The draw does not depend on rho."""
    generator = np.random.Generator(np.random.PCG64(int(seed) + SAMPLE_STREAM_OFFSET + int(query_id)))
    chosen = generator.choice(int(total), size=int(size), replace=False)
    return np.sort(np.ascontiguousarray(chosen, dtype=np.int64))


def _summary(values: np.ndarray) -> dict[str, float | int]:
    finite = np.asarray(values, dtype=np.float64)
    if finite.size == 0:
        raise ValueError("width summary requires at least one box")
    if not np.isfinite(finite).all():
        raise ValueError("a finite width summary received a non-finite value")
    ordered = np.sort(finite)
    return {
        "count": int(ordered.size),
        "mean": float(np.mean(ordered)),
        "median": float(np.median(ordered)),
        "minimum": float(ordered[0]),
        "maximum": float(ordered[-1]),
        "negative_count": int(np.sum(ordered < 0.0)),
    }


def _index_config() -> IndexConfig:
    return IndexConfig(LengthRange(LENGTH_LO, LENGTH_HI), m=8, W=8, H=8, ws=4, sax_bits=8, leaf_capacity=64)


def _record_for(store, series_id: int):
    for record in store:
        if record.id == series_id:
            return record
    raise ValueError(f"series {series_id} is not in the store")


def envelope_real_widths(blocks, table) -> tuple[np.ndarray, int]:
    """Recompute grouped real boxes before SAX encoding.

    Infinite decoded endpoints are counted separately and are not inserted
    into these widths.
    """
    lookup: dict[tuple[int, int, int], int] = {}
    for index in range(int(blocks.refs.shape[0])):
        key = (int(blocks.refs[index, 0]), int(blocks.refs[index, 1]), int(blocks.refs[index, 2]))
        lookup[key] = index
    widths = np.empty(table.n_envelopes, dtype=np.float64)
    infinite_endpoints = 0
    for envelope_id in range(table.n_envelopes):
        begin = int(table.env_offsets[envelope_id])
        end = int(table.env_offsets[envelope_id + 1])
        members = []
        for position in range(begin, end):
            key = (int(table.refs[position, 0]), int(table.refs[position, 1]), int(table.refs[position, 2]))
            members.append(lookup[key])
        lower = np.min(blocks.lower[members], axis=0)
        upper = np.max(blocks.upper[members], axis=0)
        widths[envelope_id] = mean_width(lower, upper)
        decoded = envelope_box(table, envelope_id)
        infinite_endpoints += int(np.isinf(decoded.lower).sum() + np.isinf(decoded.upper).sum())
    return widths, infinite_endpoints


def _block_position(blocks) -> dict[tuple[int, int, int], int]:
    return {
        (int(blocks.refs[index, 0]), int(blocks.refs[index, 1]), int(blocks.refs[index, 2])): index
        for index in range(int(blocks.refs.shape[0]))
    }


def diagnose_store(store, seed: int, rho: float, queries: list[np.ndarray]) -> dict[str, object]:
    """Measure widths, nearest-neighbor distances, and offline tightness.

    ``environment_certified`` is read and recorded. This function never calls
    the production pruning predicate.
    """
    if environment_certified():
        raise RuntimeError("offline diagnostics refuse a certified runtime")
    cfg = _index_config()
    lengths = LengthRange(LENGTH_LO, LENGTH_HI)
    blocks = build_blocks(store, cfg)
    table = build_envelopes(blocks, cfg)
    block_widths = np.mean(blocks.upper - blocks.lower, axis=1)
    envelope_widths, infinite_endpoints = envelope_real_widths(blocks, table)
    positions = _block_position(blocks)
    envelopes = {}
    for envelope_id in range(table.n_envelopes):
        begin = int(table.env_offsets[envelope_id])
        end = int(table.env_offsets[envelope_id + 1])
        for position in range(begin, end):
            key = (int(table.refs[position, 0]), int(table.refs[position, 1]), int(table.refs[position, 2]))
            envelopes[key] = envelope_id
    total = candidate_count(store, lengths)
    rows: list[dict[str, object]] = []
    nearest: list[float] = []
    for query_id, query in enumerate(queries, start=1):
        prepared = prepare_query(np.ascontiguousarray(query, dtype=np.float64), cfg)
        found = exhaustive_search(store, np.ascontiguousarray(query, dtype=np.float64), lengths, 1)
        nearest.append(float(found.matches[0].distance))
        for rank in sample_ranks(seed, query_id, total):
            candidate = candidate_at_rank(store, lengths, int(rank))
            origin = (
                candidate.series_id,
                (candidate.start // cfg.W) * cfg.W,
                LENGTH_LO + ((candidate.length - LENGTH_LO) // cfg.H) * cfg.H,
            )
            block_index = positions[origin]
            envelope_id = envelopes[origin]
            record = _record_for(store, candidate.series_id)
            window = np.ascontiguousarray(record.values[candidate.start : candidate.start + candidate.length], dtype=np.float64)
            exact = distance_ed(np.ascontiguousarray(query, dtype=np.float64), window)
            block_lb2 = box_lb2(
                prepared,
                BoundBox(blocks.lower[block_index], blocks.upper[block_index]),
                int(blocks.refs[block_index, 2]),
                cfg.m,
            )
            envelope_lb2 = decoded_box_lb2(prepared, envelope_box(table, envelope_id), int(table.min_lengths[envelope_id]), cfg.m)
            rows.append(
                {
                    "seed": seed,
                    "rho": rho,
                    "query_id": query_id,
                    "candidate_rank": int(rank),
                    "series_id": candidate.series_id,
                    "start": candidate.start,
                    "length": candidate.length,
                    "distance": exact,
                    "block_lb2": block_lb2,
                    "envelope_lb2": envelope_lb2,
                    "runtime_certified": False,
                    "diagnostic": "offline_uncertified",
                }
            )
    return {
        "seed": seed,
        "rho": rho,
        "candidate_count": total,
        "block_count": int(blocks.refs.shape[0]),
        "envelope_count": table.n_envelopes,
        "block_logical_bytes": int(blocks.refs.nbytes + blocks.counts.nbytes + blocks.lower.nbytes + blocks.upper.nbytes),
        "envelope_logical_bytes": int(table.numeric_nbytes()),
        "block_widths": block_widths,
        "envelope_widths": envelope_widths,
        "decoded_infinite_endpoints": infinite_endpoints,
        "nearest_distances": nearest,
        "samples": rows,
        "runtime_certified": False,
    }


def _ratio(lb2: float, distance: float) -> tuple[float | None, str]:
    if not math.isfinite(lb2) or lb2 < 0.0:
        return None, "illegal_lb2"
    bound = math.sqrt(lb2)
    if distance <= DISTANCE_EXCLUDE:
        return None, "distance_excluded"
    if bound > distance + LB_TOLERANCE:
        return bound / distance, "lb_exceeds_distance"
    return bound / distance, "ok"


def publish_minimum_matrix(root: Path) -> list[dict[str, object]]:
    """Publish the six N=5000 datasets, workloads, and E9 configs."""
    catalog: list[dict[str, object]] = []
    root = root.resolve()
    for seed in SEEDS:
        epsilon = data_innovations(seed)
        queries_epsilon = query_innovations(seed)
        data_sha = _window_sha(epsilon)
        query_sha = _window_sha(queries_epsilon.reshape(-1))
        for rho in RHO_VALUES:
            values = kept_series(epsilon, rho)
            identity = (
                f"dataset={DATASET_ID}|formula={FORMULA}|rng=PCG64|epsilon=N(0,1)|"
                f"numpy={np.__version__}|n={SERIES_N}|burn_in={BURN_IN}|rho={rho}|seed={seed}"
            )
            version = _version(identity)
            notes = (
                f"{CONSTRUCTION} rho={rho}, seed={seed}, n={SERIES_N}, burn_in={BURN_IN}, "
                f"numpy={np.__version__}. This is not the DATA-002 tiny AR(1) fixture and "
                "not a Core remolded workload."
            )
            stored = _store_dataset(
                root,
                DATASET_ID,
                version,
                [(1, values)],
                seed,
                f"paired AR(1), {FORMULA}, rho={rho}, burn_in={BURN_IN}",
                notes,
            )
            workload_id = f"ar1_s{seed}_r{rho_tag(rho)}"
            drafted = []
            for query_id in range(1, QUERY_COUNT + 1):
                innovation = np.ascontiguousarray(queries_epsilon[query_id - 1], dtype=np.float64)
                query = apply_ar1(innovation, rho)
                payload = _npy_bytes(query)
                relative = f"data/queries/{workload_id}/query_{query_id:06d}.npy"
                drafted.append(
                    (
                        {
                            "query_id": query_id,
                            "role": "paired_ar1",
                            "e0": False,
                            "source_series_id": 0,
                            "source_start": 0,
                            "source_length": QUERY_LENGTH,
                            "source_window_sha256": _window_sha(innovation),
                            "query_length": QUERY_LENGTH,
                            "noise_ratio": 0.0,
                            "noise_std": 0.0,
                            "noise_seed": None,
                            "query_path": relative,
                            "query_sha256": hashlib.sha256(payload).hexdigest(),
                            "self_match_possible": False,
                            "generation": "paired_ar1",
                        },
                        payload,
                    )
                )
            manifest_path = root / str(stored["manifest_path"])
            compatible = {
                "dataset_id": DATASET_ID,
                "version": stored["version"],
                "manifest_path": stored["manifest_path"],
                "manifest_sha256": _sha256_file(manifest_path),
                "processed_sha256": stored["processed_sha256"],
                "point_count": int(values.shape[0]),
                "role": "paired_search_store",
                "queries": [
                    {"query_id": query_id, "self_match_possible": False}
                    for query_id in range(1, QUERY_COUNT + 1)
                ],
            }
            document = _base_document(
                workload_id=workload_id,
                purpose="extension",
                mode="paired_ar1",
                dataset_id=DATASET_ID,
                source_dataset_version=str(stored["version"]),
                source_manifest_path=str(stored["manifest_path"]),
                source_manifest_sha256=_sha256_file(manifest_path),
                source_processed_sha256=str(stored["processed_sha256"]),
                source_length_range=None,
                search_length_range=[LENGTH_LO, LENGTH_HI],
                master_seed=seed,
                query_length=QUERY_LENGTH,
                noise_ratio=0.0,
                sampling=SAMPLING_EXPLICIT,
                queries=[item for item, _payload in drafted],
                compatible=[compatible],
                search_series_ids=None,
                search_point_count=None,
                notes=notes,
                root=root,
                construction=CONSTRUCTION,
                extension={
                    "formula": FORMULA,
                    "rho": rho,
                    "seed": seed,
                    "burn_in": BURN_IN,
                    "n": SERIES_N,
                    "query_length": QUERY_LENGTH,
                    "query_burn_in": QUERY_BURN_IN,
                    "data_rng": "PCG64(seed)",
                    "query_rng": "PCG64(seed+1000003)",
                    "paired_innovations": True,
                    "data_innovation_sha256": data_sha,
                    "query_innovation_sha256": query_sha,
                    "candidate_sample_rng": "PCG64(seed+2000003+query_id)",
                    "global_z_normalization": False,
                },
            )
            relative_dir = f"data/queries/{workload_id}"
            published = _publish_document(root, relative_dir, document, drafted)
            loaded = load_workload(root / relative_dir / "workload.json")
            series = kept_series(epsilon, rho)
            catalog.append(
                {
                    "seed": seed,
                    "rho": rho,
                    "dataset_manifest": stored["manifest_path"],
                    "dataset_manifest_sha256": _sha256_file(root / str(stored["manifest_path"])),
                    "processed_sha256": stored["processed_sha256"],
                    "dataset_version": stored["version"],
                    "candidate_count": stored["candidate_count"],
                    "workload_manifest": published["manifest_path"],
                    "workload_manifest_sha256": _sha256_file(root / str(published["manifest_path"])),
                    "workload_sha256": loaded["workload_sha256"],
                    "lag1_autocorrelation": lag1_autocorrelation(series),
                    "mean": float(np.mean(series)),
                    "std": population_std(series),
                    "series_sha256": _window_sha(series),
                    "data_innovation_sha256": data_sha,
                    "query_innovation_sha256": query_sha,
                }
            )
    catalog_path = root / "data" / "manifests" / "syn_ar1_catalog.json"
    catalog_path.parent.mkdir(parents=True, exist_ok=True)
    catalog_path.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")
    _write_e9_configs(root, catalog)
    return catalog


def _write_e9_configs(root: Path, catalog: list[dict[str, object]]) -> None:
    config_dir = root / "configs"
    config_dir.mkdir(parents=True, exist_ok=True)
    for item in catalog:
        name = f"e9_s{item['seed']}_r{rho_tag(float(item['rho']))}.json"
        document = _formal_config("e9", item, ["exhaustive", "block", "envelope"], int(item["seed"]))
        (config_dir / name).write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def _formal_config(experiment: str, item: dict[str, object], methods: list[str], seed: int) -> dict[str, object]:
    return {
        "schema_version": 1,
        "repeats": 2,
        "threads": 1,
        "query_timeout_s": 60,
        "build_timeout_s": 300,
        "worker_timeout_s": 1200,
        "rss_soft_bytes": 4294967296,
        "rss_hard_bytes": 6442450944,
        "available_ram_min_bytes": 8589934592,
        "available_ram_soft_bytes": 4294967296,
        "available_ram_hard_bytes": 3221225472,
        "candidate_cap": 2000000,
        "disk_free_min_bytes": 10737418240,
        "n_limit": None,
        "extra_query_ids": [],
        "search_series_ids": None,
        "lengths": {"lo": LENGTH_LO, "hi": LENGTH_HI},
        "index": {"m": 8, "W": 8, "H": 8, "ws": 4, "sax_bits": 8, "leaf_capacity": 64},
        "oracle_check": False,
        "experiment": experiment,
        "dataset_manifest": item["dataset_manifest"],
        "dataset_manifest_sha256": item["dataset_manifest_sha256"],
        "processed_sha256": item["processed_sha256"],
        "workload_manifest": item["workload_manifest"],
        "workload_manifest_sha256": item["workload_manifest_sha256"],
        "workload_sha256": item["workload_sha256"],
        "query_ids": list(range(1, QUERY_COUNT + 1)),
        "search": {"k": [1], "max_visit": 5, "certified_pruning": True, "enhanced_filter": False},
        "methods": methods,
        "seed": seed,
    }


def write_diagnostics(root: Path, out_dir: Path) -> dict[str, object]:
    """Write width, tightness, and nearest-neighbor files for the published matrix."""
    catalog = json.loads((root / "data" / "manifests" / "syn_ar1_catalog.json").read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    width_rows = []
    sample_rows = []
    for item in catalog:
        store = load_store(root / str(item["dataset_manifest"]))
        workload = load_workload(root / str(item["workload_manifest"]))
        queries = [np.load(root / str(query["query_path"]), allow_pickle=False) for query in workload["queries"]]
        measured = diagnose_store(store, int(item["seed"]), float(item["rho"]), queries)
        block_summary = _summary(measured["block_widths"])
        envelope_summary = _summary(measured["envelope_widths"])
        nearest = np.asarray(measured["nearest_distances"], dtype=np.float64)
        width_rows.append(
            {
                "seed": item["seed"],
                "rho": item["rho"],
                "lag1_autocorrelation": item["lag1_autocorrelation"],
                "mean": item["mean"],
                "std": item["std"],
                "candidate_count": measured["candidate_count"],
                "block_count": measured["block_count"],
                "envelope_count": measured["envelope_count"],
                "block_logical_bytes": measured["block_logical_bytes"],
                "envelope_logical_bytes": measured["envelope_logical_bytes"],
                "block_width_mean": block_summary["mean"],
                "block_width_median": block_summary["median"],
                "block_width_negative": block_summary["negative_count"],
                "envelope_width_mean": envelope_summary["mean"],
                "envelope_width_median": envelope_summary["median"],
                "envelope_width_negative": envelope_summary["negative_count"],
                "decoded_infinite_endpoints": measured["decoded_infinite_endpoints"],
                "nearest_distance_median": float(np.median(nearest)),
                "nearest_distance_min": float(np.min(nearest)),
                "nearest_distance_max": float(np.max(nearest)),
                "series_sha256": item["series_sha256"],
                "runtime_certified": False,
                "diagnostic": "offline_uncertified",
            }
        )
        for sample in measured["samples"]:
            block_ratio, block_status = _ratio(float(sample["block_lb2"]), float(sample["distance"]))
            envelope_ratio, envelope_status = _ratio(float(sample["envelope_lb2"]), float(sample["distance"]))
            sample_rows.append(
                {
                    **sample,
                    "block_tightness": "" if block_ratio is None else block_ratio,
                    "envelope_tightness": "" if envelope_ratio is None else envelope_ratio,
                    "block_status": block_status,
                    "envelope_status": envelope_status,
                }
            )
        np.savez_compressed(
            out_dir / f"widths_s{item['seed']}_r{rho_tag(float(item['rho']))}.npz",
            block_widths=measured["block_widths"],
            envelope_widths=measured["envelope_widths"],
        )
    _write_csv(out_dir / "widths.csv", width_rows)
    _write_csv(out_dir / "tightness.csv", sample_rows)
    return {"datasets": len(width_rows), "samples": len(sample_rows)}


def _write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    if not rows:
        raise ValueError("CSV requires at least one row")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def median_of_repeats(rows: list[dict[str, str]], value_name: str) -> dict[tuple[str, str], float]:
    """Median of repeats for one method and query, before the query-level median."""
    grouped: dict[tuple[str, str], list[float]] = {}
    for row in rows:
        if row.get("status") != "ok":
            continue
        grouped.setdefault((row["method"], row["query_id"]), []).append(float(row[value_name]))
    return {key: float(np.median(np.asarray(values, dtype=np.float64))) for key, values in grouped.items()}
