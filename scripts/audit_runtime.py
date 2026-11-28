"""Collect runtime evidence for TEST-001. This does not certify pruning."""

from __future__ import annotations

import hashlib
import json
import math
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import numpy as np
from llvmlite import binding as llvm_binding
from numba import get_num_threads, njit

from civet.bounds import _down_ratio_product, _down_sum_gap_squares, proven_absolute_error
from civet.distance import _finalize_distance, _normalize_into, _sum_of_squares, _upper_d2_kernel

OUT = ROOT / "results" / "audit" / "runtime.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def _probe_host() -> dict[str, object]:
    tiny = np.nextafter(np.float64(0.0), np.float64(1.0))
    half = np.float64(tiny / np.float64(2.0))
    one = np.float64(1.0)
    successor = np.nextafter(one, np.float64(2.0))
    return {
        "subnormal_times_one_stays_subnormal": bool(0.0 < float(tiny * one) < float(np.finfo(np.float64).tiny)),
        "minimum_subnormal_div_two_underflows_to_zero": bool(half == 0.0),
        "nextafter_one": float(successor),
        "nextafter_zero": float(tiny),
        "signed_zero_equal": bool(np.float64(-0.0) == np.float64(0.0)),
        "signed_zero_signbit": bool(math.copysign(1.0, float(np.float64(-0.0))) < 0.0),
        "sqrt_two_ulp": abs(math.sqrt(2.0) - float(np.sqrt(np.float64(2.0)))) == 0.0,
        "half_ulp_add": float(one + np.float64(2.0**-53)) == 1.0,
        "large_finite": math.isfinite(float(np.float64(1e308) / np.float64(2.0))),
    }


@njit(fastmath=False, cache=False)
def _compiled_arith(left: np.ndarray, right: np.ndarray) -> np.ndarray:
    out = np.empty(6, dtype=np.float64)
    out[0] = left[0] + right[0]
    out[1] = left[0] - right[0]
    out[2] = left[0] * right[0]
    out[3] = left[0] / right[0]
    out[4] = math.sqrt(right[0])
    out[5] = math.nextafter(left[0], right[0])
    return out


def _probe_compiled() -> dict[str, object]:
    left = np.array([1.0], dtype=np.float64)
    right = np.array([2.0], dtype=np.float64)
    got = _compiled_arith(left, right)
    tiny = np.array([np.nextafter(0.0, 1.0)], dtype=np.float64)
    kept = _compiled_arith(tiny, np.array([1.0], dtype=np.float64))
    return {
        "add": float(got[0]) == 3.0,
        "sub": float(got[1]) == -1.0,
        "mul": float(got[2]) == 2.0,
        "div": float(got[3]) == 0.5,
        "sqrt": float(got[4]) == math.sqrt(2.0),
        "nextafter": float(got[5]) == float(np.nextafter(1.0, 2.0)),
        "subnormal_not_flushed": bool(0.0 < float(kept[2]) < float(np.finfo(np.float64).tiny)),
    }


def _compile_production() -> dict[str, object]:
    z = np.array([0.0, 1.0], dtype=np.float64)
    out = np.empty(2, dtype=np.float64)
    _normalize_into(z, out)
    _sum_of_squares(out, out)
    _finalize_distance(1.0, 2)
    _upper_d2_kernel(out, out)
    lower = np.array([0.0, 0.0], dtype=np.float64)
    upper = np.array([1.0, 1.0], dtype=np.float64)
    _down_sum_gap_squares(lower, upper, upper, upper + 1.0)
    _down_ratio_product(1, 4, 1.0)
    kernels = {
        "_normalize_into": _normalize_into,
        "_sum_of_squares": _sum_of_squares,
        "_finalize_distance": _finalize_distance,
        "_upper_d2_kernel": _upper_d2_kernel,
        "_down_sum_gap_squares": _down_sum_gap_squares,
        "_down_ratio_product": _down_ratio_product,
        "_compiled_arith": _compiled_arith,
    }
    flags = (
        "unsafe-fp-math",
        "no-nans-fp-math",
        "no-infs-fp-math",
        "no-signed-zeros-fp-math",
        'attributes #0 = { "unsafe-fp-math"',
    )
    found = {}
    signatures = {}
    for name, kernel in kernels.items():
        if not hasattr(kernel, "inspect_llvm"):
            found[name] = {"dispatcher": False}
            signatures[name] = [type(kernel).__name__]
            continue
        llvm = "\n".join(kernel.inspect_llvm().values())
        found[name] = {flag: (flag in llvm) for flag in flags}
        signatures[name] = sorted(str(item) for item in kernel.nopython_signatures)
    return {"unsafe_tokens_present": found, "signatures": signatures}


def collect() -> dict[str, object]:
    sources = [
        "src/civet/distance.py",
        "src/civet/upaa.py",
        "src/civet/bounds.py",
        "src/civet/blocks.py",
        "src/civet/envelopes.py",
        "src/civet/index.py",
        "src/civet/usi.py",
        "src/civet/search.py",
        "src/civet/data.py",
        "requirements-lock.txt",
    ]
    error = proven_absolute_error()
    report = {
        "python": sys.version,
        "executable": sys.executable,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "numpy": np.__version__,
        "numba_threads": int(get_num_threads()),
        "llvm": ".".join(str(part) for part in llvm_binding.llvm_version_info),
        "proven_E": error,
        "two_E_below_guard": bool(2.0 * error < 1e-8),
        "host_probes": _probe_host(),
        "compiled_probes": _probe_compiled(),
        "kernels": _compile_production(),
        "mxcsr": "UNKNOWN",
        "ftz": "UNKNOWN",
        "daz": "UNKNOWN",
        "source_sha256": {name: _sha256(ROOT / name) for name in sources},
        "decision": "PARTIAL_EVIDENCE",
    }
    import importlib.metadata as metadata

    for package in ("numpy", "numba", "llvmlite", "scipy"):
        report[package] = metadata.version(package)
    return report


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    report = collect()
    OUT.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()
