"""Download the UCI household-power zip used as the GAP-source subset.

Example:

    python scripts/fetch_gap.py --out data/raw/gap_uci
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from civet.real_data import (
    APPLIANCES_DATASET,
    GAP_DATASET,
    GAP_ZIP_NAME,
    PROVENANCE_NAME,
    FetchError,
    RealDataConflict,
    fetch_appliances,
    fetch_gap,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Download the UCI household-power zip.")
    parser.add_argument("--out", default="data/raw/gap_uci", help="raw directory relative to the project root")
    parser.add_argument("--root", type=Path, default=ROOT, help="project root")
    parser.add_argument(
        "--fallback-appliances",
        action="store_true",
        help="if the household zip cannot be obtained, download appliances_uci instead",
    )
    return parser


def _print_provenance(directory: Path, status: str) -> None:
    import json

    document = json.loads((directory / PROVENANCE_NAME).read_text(encoding="utf-8"))
    archives = sorted(directory.glob("*.zip"))
    print(f"status={status}")
    print(f"dataset_id={document['dataset_id']}")
    print(f"raw_path={archives[0] if archives else directory}")
    print(f"acquisition={document['acquisition']}")
    print(f"final_url={document['final_url']}")
    print(f"download_utc={document['download_utc']}")
    print(f"zip_sha256={document['zip_sha256']}")
    print(f"zip_bytes={document['zip_bytes']}")
    print(f"member_name={document['member_name']}")
    print(f"member_sha256={document['member_sha256']}")
    print(f"member_bytes={document['member_bytes']}")
    print(f"publisher_checksum={document['publisher_checksum']}")
    print("locally_computed=true")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = args.root.resolve()
    relative = args.out.replace("\\", "/").rstrip("/")
    dest = root.joinpath(*relative.split("/"))
    existed = (dest / GAP_ZIP_NAME).is_file()
    try:
        fetch_gap(dest, root=root)
        _print_provenance(dest, "reused" if existed else "created")
        return 0
    except (FetchError, RealDataConflict, ValueError, OSError) as exc:
        if not args.fallback_appliances:
            print(f"status=failed\nerror={exc}", file=sys.stderr)
            return 1
        print(f"gap_status=failed\nerror={exc}", file=sys.stderr)
    fallback = root / "data" / "raw" / APPLIANCES_DATASET
    try:
        fetch_appliances(fallback, root=root)
        _print_provenance(fallback, "created")
        print(f"fallback_dataset={APPLIANCES_DATASET}")
        print("fallback_is_gap=false")
        return 0
    except (FetchError, RealDataConflict, ValueError, OSError) as exc:
        print(f"status=failed\nerror={exc}", file=sys.stderr)
        print(f"dataset_id={GAP_DATASET}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
