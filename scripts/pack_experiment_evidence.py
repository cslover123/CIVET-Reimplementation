"""Pack results/formal into a redacted evidence zip.

The files under results/formal are not modified. Text files in the zip replace
the absolute checkout path with REDACTED_LOCAL_CHECKOUT. Numbers are copied
unchanged. The zip is a delivery copy, not a second experimental run.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "results" / "formal"
TARGET = ROOT / "CIVET_experiment_evidence.zip"
TEXT = {".json", ".jsonl", ".csv", ".md", ".txt", ".py", ".log"}
PLACEHOLDER = "REDACTED_LOCAL_CHECKOUT"


def _redact(payload: str, root: Path) -> str:
    native = str(root)
    escaped = json.dumps(native, ensure_ascii=True)[1:-1]
    updated = payload.replace(native, PLACEHOLDER).replace(escaped, PLACEHOLDER)
    updated = re.sub(
        r"C:(?:\\)+Users(?:\\)+HP(?:\\)+Desktop(?:\\)+.*?CIVET",
        PLACEHOLDER,
        updated,
    )
    return updated


def main() -> int:
    if not SOURCE.is_dir():
        print("status=failed error=results/formal is missing", file=sys.stderr)
        return 1
    notes = (
        "This zip is a redacted delivery copy of results/formal.\n"
        "The original directory on the experiment machine was not modified.\n"
        "Absolute local checkout paths were replaced with REDACTED_LOCAL_CHECKOUT.\n"
        "Query times, distances, match keys, hashes, and prune counts were copied unchanged.\n"
        "No formal benchmark was rerun to create this archive.\n"
    )
    count = 0
    replaced = 0
    with zipfile.ZipFile(TARGET, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("REDACTION.txt", notes)
        for path in sorted(SOURCE.rglob("*")):
            if not path.is_file():
                continue
            relative = Path("results/formal") / path.relative_to(SOURCE)
            payload = path.read_bytes()
            if path.suffix.lower() in TEXT:
                text = payload.decode("utf-8")
                updated = _redact(text, ROOT)
                if updated != text:
                    replaced += 1
                if "Users\\HP" in updated or "Users/HP" in updated:
                    print(f"status=failed error=local path remains in {relative}", file=sys.stderr)
                    return 1
                payload = updated.encode("utf-8")
            archive.writestr(relative.as_posix(), payload)
            count += 1
    digest = hashlib.sha256(TARGET.read_bytes()).hexdigest()
    print(f"path={TARGET.name}")
    print(f"files={count}")
    print(f"redacted_files={replaced}")
    print(f"bytes={TARGET.stat().st_size}")
    print(f"sha256={digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
