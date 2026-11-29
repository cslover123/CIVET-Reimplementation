"""Load every published dataset manifest and verify its series hashes.

The AR(1) catalog is an index of manifests, not a series store, so it is skipped.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from civet.data import load_store


def main() -> int:
    failed = 0
    checked = 0
    for path in sorted((ROOT / "data" / "manifests").glob("*.json")):
        if path.name == "syn_ar1_catalog.json":
            continue
        try:
            store = load_store(path)
        except Exception as exc:
            failed += 1
            print(f"status=failed manifest={path.name} error={exc}", file=sys.stderr)
            continue
        checked += 1
        print(f"status=ok manifest={path.name} series={len(store)}")
    print(f"checked={checked} failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
