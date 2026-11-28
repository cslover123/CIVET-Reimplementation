"""Write local synthetic series and DATA-001 manifests.

The random-walk command is:

    python scripts/generate_synthetic.py --kind random_walk --n 20000 --seed 20261125 --out data/processed/syn_rw

Tiny fixtures, including the empty store, use ``--fixtures``.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from civet.synthetic import SyntheticConflict, publish_random_walk, publish_tiny


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate deterministic CIVET synthetic series.")
    parser.add_argument("--kind", choices=("random_walk",), help="series distribution")
    parser.add_argument("--n", type=int, help="series length")
    parser.add_argument("--seed", type=int, help="PCG64 seed")
    parser.add_argument("--out", help="dataset directory relative to the project root")
    parser.add_argument("--fixtures", action="store_true", help="write tiny_correctness and the empty store")
    parser.add_argument("--root", type=Path, default=ROOT, help="project root; tests may use a temporary root")
    return parser


def _print_result(result: dict[str, object]) -> None:
    for key in (
        "dataset_id",
        "version",
        "manifest_path",
        "series_count",
        "total_points",
        "processed_sha256",
        "candidate_count",
        "status",
    ):
        print(f"{key}={result[key]}")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.fixtures:
            if args.kind is not None or args.n is not None or args.seed is not None or args.out is not None:
                raise ValueError("--fixtures does not take kind, n, seed, or out")
            for result in publish_tiny(args.root):
                _print_result(result)
            return 0
        if args.kind != "random_walk" or args.n is None or args.seed is None or args.out is None:
            raise ValueError("random_walk requires --kind, --n, --seed, and --out")
        result = publish_random_walk(args.root, args.n, args.seed, args.out.replace("\\", "/"))
        _print_result(result)
        return 0
    except (ValueError, SyntheticConflict, OSError) as exc:
        print(f"status=failed\nerror={exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
