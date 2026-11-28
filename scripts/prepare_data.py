"""Parse a downloaded UCI file into chronological segment manifests.

Examples:

    python scripts/prepare_data.py --dataset gap_uci --raw data/raw/gap_uci --max-points 5000 --out data/processed/gap_uci
    python scripts/prepare_data.py --dataset gap_uci --raw data/raw/gap_uci --max-points 5000 --max-points 20000 --max-points 50000 --out data/processed/gap_uci
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from civet.real_data import (
    APPLIANCES_DATASET,
    APPLIANCES_SIZES,
    GAP_DATASET,
    GAP_SIZES,
    RealDataConflict,
    locate_raw,
    prepare_scales,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Prepare a real CIVET dataset prefix.")
    parser.add_argument("--dataset", required=True, choices=(GAP_DATASET, APPLIANCES_DATASET))
    parser.add_argument("--raw", help="raw file or directory relative to the project root")
    parser.add_argument("--max-points", type=int, action="append", dest="max_points")
    parser.add_argument("--out", help="processed directory; must match the dataset id")
    parser.add_argument("--root", type=Path, default=ROOT, help="project root")
    parser.add_argument("--smoke", action="store_true", help="run a small exact-search check on one real segment")
    return parser


def _print_result(result: dict[str, object]) -> None:
    for key in (
        "dataset_id",
        "version",
        "manifest_path",
        "series_count",
        "total_points",
        "requested_max_points",
        "complete",
        "processed_sha256",
        "manifest_sha256",
        "candidate_count",
        "status",
        "missing_rows",
        "invalid_rows",
        "timestamp_gap_events",
        "duplicate_rows",
        "out_of_order_rows",
        "split_count",
        "raw_rows_scanned",
        "raw_sha256",
        "download_utc",
    ):
        print(f"{key}={result[key]}")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = args.root.resolve()
    expected = f"data/processed/{args.dataset}"
    if args.out is not None and args.out.replace("\\", "/").rstrip("/") != expected:
        print(f"status=failed\nerror=out must be {expected}", file=sys.stderr)
        return 1
    raw_text = args.raw or f"data/raw/{args.dataset}"
    raw_path = root.joinpath(*raw_text.replace("\\", "/").split("/"))
    sizes = tuple(args.max_points) if args.max_points else (GAP_SIZES if args.dataset == GAP_DATASET else APPLIANCES_SIZES)
    try:
        raw = locate_raw(raw_path, args.dataset)
        results = prepare_scales(raw, root, args.dataset, sizes)
    except (RealDataConflict, ValueError, OSError, RuntimeError) as exc:
        print(f"status=failed\nerror={exc}", file=sys.stderr)
        return 1
    for result in results:
        _print_result(result)
        if result["complete"] is not True:
            print("status=failed\nincomplete_prefix=true", file=sys.stderr)
            return 1
    if args.smoke:
        try:
            _smoke(root, args.dataset)
        except (ValueError, OSError, RuntimeError) as exc:
            print(f"smoke=failed\nerror={exc}", file=sys.stderr)
            return 1
    return 0


def _smoke(root: Path, dataset_id: str) -> None:
    import importlib.util
    import json

    import numpy as np

    from civet.baseline import exhaustive_search
    from civet.bounds import environment_certified
    from civet.data import candidate_count, load_store
    from civet.index import build_index
    from civet.real_data import GAP_SPEC, independent_candidate_count
    from civet.search import exact_search
    from civet.types import IndexConfig, LengthRange, SearchConfig, SeriesRecord, SeriesStore

    manifests = sorted((root / "data" / "manifests").glob(f"{dataset_id}-*.json"))
    if not manifests:
        raise ValueError("no published manifest")
    longest = None
    for manifest in manifests:
        store = load_store(manifest)
        document = json.loads(manifest.read_text(encoding="utf-8"))
        lengths = [len(record.values) for record in store]
        counted = candidate_count(store, LengthRange(32, 64))
        independent = independent_candidate_count(lengths)
        if counted != independent:
            raise RuntimeError("candidate_count mismatch")
        finite = all(bool(np.isfinite(record.values).all()) for record in store)
        audit_path = root / f"data/processed/{dataset_id}/{document['version']}/segment_audit.json"
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        processed_bytes = sum((root / item["path"]).stat().st_size for item in document["series"])
        constant = 0
        value_min = None
        value_max = None
        for record in store:
            if len(record.values) > 0 and float(np.min(record.values)) == float(np.max(record.values)):
                constant += 1
            low = float(np.min(record.values))
            high = float(np.max(record.values))
            value_min = low if value_min is None else min(value_min, low)
            value_max = high if value_max is None else max(value_max, high)
        print(f"smoke_manifest={manifest.name}")
        print(f"series_count={len(store)}")
        print(f"total_points={document['total_points']}")
        print(f"min_segment={min(lengths) if lengths else 0}")
        print(f"max_segment={max(lengths) if lengths else 0}")
        print(f"constant_segments={constant}")
        print(f"value_min={value_min}")
        print(f"value_max={value_max}")
        print(f"start_time={document['series'][0]['start_time'] if document['series'] else None}")
        print(f"end_time={document['series'][-1]['end_time'] if document['series'] else None}")
        print(f"missing_rows={audit['missing_rows']}")
        print(f"timestamp_gap_events={audit['timestamp_gap_events']}")
        print(f"candidate_count={counted}")
        print(f"finite={finite}")
        print(f"processed_bytes={processed_bytes}")
        print(f"manifest_sha256={__import__('hashlib').sha256(manifest.read_bytes()).hexdigest()}")
        print(f"processed_sha256={document['processed_sha256']}")
        for record in store:
            if longest is None or len(record.values) > len(longest.values):
                longest = record
    if longest is None or len(longest.values) < 32:
        raise ValueError("no real segment is long enough for the smoke query")
    width = min(128, len(longest.values))
    piece = np.ascontiguousarray(longest.values[:width], dtype=np.float64)
    query_store = SeriesStore((SeriesRecord(1, piece),))
    lengths = LengthRange(8, 16)
    query = piece[:16]
    support_path = ROOT / "tests" / "support_sort.py"
    spec = importlib.util.spec_from_file_location("civet_support_sort_smoke", support_path)
    support = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(support)
    reference = tuple(item.key for item in support.canonical_full_sort(query_store, query, lengths, 3))
    exhaustive = exhaustive_search(query_store, query, lengths, 3)
    if tuple(item.key for item in exhaustive.matches) != reference:
        raise RuntimeError("exhaustive keys differ from canonical")
    config = IndexConfig(lengths, m=4, W=4, H=4, ws=2, sax_bits=4, leaf_capacity=4)
    for method in ("pair", "block", "envelope", "usi"):
        found = exact_search(
            query_store,
            build_index(query_store, config, method),
            query,
            SearchConfig(k=3, method=method, certified_pruning=False, max_visit=None),
        )
        if tuple(item.key for item in found.matches) != reference:
            raise RuntimeError(f"{method} keys differ from canonical")
    print(f"smoke_points={width}")
    print(f"smoke_channel={GAP_SPEC.channel if dataset_id == GAP_DATASET else 'Appliances'}")
    print("smoke_mismatch=0")
    print(f"environment_certified={environment_certified()}")


if __name__ == "__main__":
    raise SystemExit(main())
