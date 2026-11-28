"""Command line entry for configuration checks and benchmark runs."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from civet.bench import _is_formal, formal_release_status, run_experiment, run_schedule, validate_config


def main(argv: list[str] | None = None) -> int:
    """Run ``validate`` or ``bench``. A failed check returns a nonzero status."""
    parser = argparse.ArgumentParser(prog="python -m civet.cli", description="CIVET benchmark commands.")
    sub = parser.add_subparsers(dest="command", required=True)
    validate = sub.add_parser("validate", help="check a config, its data identity, and tiny oracle parity")
    validate.add_argument("--config", type=Path, required=True)
    bench = sub.add_parser("bench", help="run one config into a new raw result directory")
    bench.add_argument("--config", type=Path, required=True)
    bench.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    root = Path.cwd()
    try:
        if args.command == "validate":
            checked = validate_config(args.config, root)
            print(f"status=ok candidate_count={checked['candidate_count']} queries={checked['queries']}")
            return 0
        if _is_formal(args.out):
            release = formal_release_status(root, config_paths=[args.config])
            if not release["ready"]:
                print("status=failed error=formal release gate rejected: " + ",".join(str(item) for item in release["reasons"]), file=sys.stderr)
                return 2
            code = run_schedule([{"config": args.config, "scale_rank": 0}], args.out, root)
        else:
            code = run_experiment(args.config, args.out, root)
        print(f"status={'ok' if code == 0 else 'failed'} exit={code}")
        return code
    except Exception as exc:
        print(f"status=failed error={exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
