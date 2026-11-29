"""Generate a fixed query workload from one published dataset manifest.

Example:

    python scripts/generate_queries.py --manifest data/manifests/gap_uci-9f84b46ade8a-ee70a0a047a0.json --lo 32 --hi 64 --query-length 48 --count 20 --seed 20261125 --noise 0.05 --out data/queries/gap_core
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from civet.data import _sha256_file, load_store
from civet.real_data import locate_raw, prepare_gap
from civet.synthetic import publish_random_walk
from civet.types import LengthRange
from civet.workload import WorkloadConflict, make_queries, make_tiny_smoke

SYN_1K = "data/manifests/syn_rw-v1-dbbca89f9e3e69d0.json"
SYN_5K = "data/manifests/syn_rw-v1-6505ce4863da4670.json"
SYN_20K = "data/manifests/syn_rw-v1-0d2f9b8222177560.json"
SYN_50K = "data/manifests/syn_rw-v1-9b101f63dc040db1.json"
GAP_1K = "data/manifests/gap_uci-9f84b46ade8a-a729d5208e3a.json"
GAP_5K = "data/manifests/gap_uci-9f84b46ade8a-ee70a0a047a0.json"
GAP_20K = "data/manifests/gap_uci-9f84b46ade8a-8d6bc99b8ba5.json"
GAP_50K = "data/manifests/gap_uci-9f84b46ade8a-c4ff66779994.json"
TINY = "data/manifests/tiny_correctness-v1-6317dc63da721bdc.json"
EXPECTED_PROCESSED = {
    SYN_1K: "48812e92286b434dbcc8e8532dc95b990169a902c480f318cff645ba290d484f",
    SYN_5K: "77b69439a4e0f8425c54a918bc2be6610200b1afce174f7b3c96d5c2d80793c7",
    SYN_20K: "50c43f84ff4186af79e43b5670f93ada9cacd698ab36326b99dc30c8bfe268a0",
    SYN_50K: "f3a521bd6472b6e46044bf64ca10844e5c900593f117b1c45a07a04e7f0201d7",
    GAP_1K: "c89126cc9a8b683c79bf7c6e84a6bc1d42b158398eace00d4ccb41be66e8a9d4",
    GAP_5K: "02074dd8395eae7bd936b8e1b9f228f06dbac919c559f609480a0009a746a4e2",
    GAP_20K: "5438f0c94ebe0889141097ab712a0b45317f29abfa67eb6e46601066c59feb48",
    GAP_50K: "cbc9b1771590af5c83e678ffdfc497a76cb2b8c6aa273091f289c59e4d169efa",
    TINY: "0feb72d45a7af57bf52e7c31d7d4b42ffe1d587ee40ced5c84297f67cb33f903",
}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate a fixed CIVET query workload.")
    parser.add_argument("--manifest", help="dataset manifest relative to the project root")
    parser.add_argument("--lo", type=int, help="lowest source window length")
    parser.add_argument("--hi", type=int, help="highest source window length")
    parser.add_argument("--query-length", type=int, help="remolded query length")
    parser.add_argument("--count", type=int, help="number of queries")
    parser.add_argument("--seed", type=int, help="PCG64 master seed")
    parser.add_argument("--noise", type=float, help="noise ratio multiplied by the source population std")
    parser.add_argument("--out", help="workload directory relative to the project root")
    parser.add_argument("--purpose", choices=("core", "pilot", "smoke"), default="core")
    parser.add_argument("--workload-id", help="stable workload name; defaults to the output directory name")
    parser.add_argument("--compatible", action="append", default=[], help="additional dataset manifest for scale checks")
    parser.add_argument("--preset", choices=("syn-core", "gap-core", "syn-pilot", "gap-pilot", "tiny-smoke", "all"))
    parser.add_argument("--root", type=Path, default=ROOT, help="project root; tests may use a temporary root")
    return parser


def _print_result(result: dict[str, object]) -> None:
    for key in (
        "workload_id",
        "workload_version",
        "manifest_path",
        "query_count",
        "source_processed_sha256",
        "workload_sha256",
        "manifest_sha256",
        "status",
    ):
        print(f"{key}={result[key]}")


def _checked_manifest(root: Path, relative: str) -> tuple[Path, dict[str, object], str]:
    path = root.joinpath(*relative.replace("\\", "/").split("/"))
    document = json.loads(path.read_text(encoding="utf-8"))
    expected = EXPECTED_PROCESSED.get(relative)
    if expected is not None and document["processed_sha256"] != expected:
        raise ValueError(f"{relative} processed_sha256 does not match the published identity")
    load_store(path)
    return path, document, _sha256_file(path)


def _publish_one(
    root: Path,
    source_relative: str,
    out_relative: str,
    workload_id: str,
    purpose: str,
    count: int,
    seed: int,
    query_length: int,
    noise: float,
    lo: int,
    hi: int,
    compatible: list[str],
) -> dict[str, object]:
    _path, document, digest = _checked_manifest(root, source_relative)
    store = load_store(root.joinpath(*source_relative.split("/")))
    extras = []
    for relative in compatible:
        extra_path, _extra_document, _digest = _checked_manifest(root, relative)
        extras.append(extra_path)
    return make_queries(
        store,
        LengthRange(lo, hi),
        count,
        seed,
        "remolded",
        query_length=query_length,
        noise_ratio=noise,
        dataset_id=str(document["dataset_id"]),
        source_dataset_version=str(document["version"]),
        source_manifest_path=source_relative,
        source_manifest_sha256=digest,
        source_processed_sha256=str(document["processed_sha256"]),
        out_relative=out_relative,
        root=root,
        workload_id=workload_id,
        purpose=purpose,
        compatible_manifests=tuple(extras),
        notes=(
            f"purpose={purpose}. Sampled uniformly without replacement in series_id, length, start order. "
            "The source window is provenance, not a guaranteed Top-1. "
            "Pilot and core use different master seeds. "
            "A 1k target keeps its own dataset version; a missing source window there does not make the query illegal."
        ),
    )


def _ensure_prefixes(root: Path) -> tuple[str, str]:
    synthetic = publish_random_walk(root, 1000, 20261125)
    gap_manifest = root.joinpath(*GAP_1K.split("/"))
    if gap_manifest.is_file():
        _checked_manifest(root, GAP_1K)
        return str(synthetic["manifest_path"]), GAP_1K
    raw = locate_raw(root / "data" / "raw" / "gap_uci", "gap_uci")
    real = prepare_gap(raw, root, 1000)
    return str(synthetic["manifest_path"]), str(real["manifest_path"])


def _preset(root: Path, name: str) -> list[dict[str, object]]:
    if name == "tiny-smoke":
        _checked_manifest(root, TINY)
        return [make_tiny_smoke(root, root.joinpath(*TINY.split("/")))]
    syn_1k, gap_1k = _ensure_prefixes(root)
    if name == "syn-core":
        return [
            _publish_one(
                root, SYN_5K, "data/queries/syn_core", "syn_core", "core", 20, 20261125, 48, 0.05, 32, 64,
                [syn_1k, SYN_20K, SYN_50K],
            )
        ]
    if name == "gap-core":
        return [
            _publish_one(
                root, GAP_5K, "data/queries/gap_core", "gap_core", "core", 20, 20261125, 48, 0.05, 32, 64,
                [gap_1k, GAP_20K, GAP_50K],
            )
        ]
    if name == "syn-pilot":
        return [
            _publish_one(
                root, syn_1k, "data/queries/syn_pilot", "syn_pilot", "pilot", 5, 20261124, 48, 0.05, 32, 64,
                [SYN_5K, SYN_20K, SYN_50K],
            )
        ]
    if name == "gap-pilot":
        return [
            _publish_one(
                root, gap_1k, "data/queries/gap_pilot", "gap_pilot", "pilot", 5, 20261124, 48, 0.05, 32, 64,
                [GAP_5K, GAP_20K, GAP_50K],
            )
        ]
    results = []
    for item in ("syn-core", "gap-core", "syn-pilot", "gap-pilot", "tiny-smoke"):
        results.extend(_preset(root, item))
    return results


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = args.root.resolve()
    try:
        if args.preset is not None:
            if args.manifest is not None or args.out is not None:
                raise ValueError("--preset does not take --manifest or --out")
            results = _preset(root, args.preset)
        else:
            if None in (args.manifest, args.lo, args.hi, args.query_length, args.count, args.seed, args.noise, args.out):
                raise ValueError("remolded generation requires --manifest, --lo, --hi, --query-length, --count, --seed, --noise, and --out")
            relative = args.manifest.replace("\\", "/")
            out_relative = args.out.replace("\\", "/")
            workload_id = args.workload_id or PureName(out_relative)
            results = [
                _publish_one(
                    root,
                    relative,
                    out_relative,
                    workload_id,
                    args.purpose,
                    args.count,
                    args.seed,
                    args.query_length,
                    args.noise,
                    args.lo,
                    args.hi,
                    [item.replace("\\", "/") for item in args.compatible],
                )
            ]
    except (WorkloadConflict, ValueError, OSError, RuntimeError) as exc:
        print(f"status=failed\nerror={exc}", file=sys.stderr)
        return 1
    for result in results:
        _print_result(result)
    return 0


def PureName(relative: str) -> str:
    name = relative.rstrip("/").split("/")[-1]
    if name == "" or name in {".", ".."}:
        raise ValueError("output directory name is invalid")
    return name


if __name__ == "__main__":
    raise SystemExit(main())
