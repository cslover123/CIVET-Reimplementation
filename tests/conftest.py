"""Reproducibility guards that apply to every test in this repository."""

from __future__ import annotations

import os
import sys

import pytest

THREAD_ENV = (
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "NUMBA_NUM_THREADS",
)


def pytest_configure() -> None:
    """Refuse a run whose math libraries are allowed to use several threads.

    PROJECT_SPEC §9 and §16.3 require these variables to be 1 before import.
    The guard does not rewrite the environment, because a silent fix would hide
    an unreproducible launch.
    """
    bad = [key for key in THREAD_ENV if os.environ.get(key) != "1"]
    if bad:
        raise pytest.UsageError(
            "Refusing to run without single-thread settings. "
            "Set OMP_NUM_THREADS, MKL_NUM_THREADS, OPENBLAS_NUM_THREADS, "
            "and NUMBA_NUM_THREADS to 1 before starting Python. "
            f"Currently missing or not 1: {', '.join(bad)}."
        )


def pytest_terminal_summary(terminalreporter, exitstatus, config) -> None:
    """Show cross-check counters captured by the oracle and baseline tests."""
    support = sys.modules.get("civet_support_sort")
    if support is not None:
        terminalreporter.write_line(f"ORACLE_DIAG {support.DIAG}")
    baseline = sys.modules.get("test_baseline")
    if baseline is not None and hasattr(baseline, "WORK"):
        terminalreporter.write_line(f"BASELINE_WORK {baseline.WORK}")
    oracle = sys.modules.get("test_oracle")
    if oracle is not None and hasattr(oracle, "RANDOM_EXAMPLES"):
        terminalreporter.write_line(f"ORACLE_RANDOM_EXAMPLES {oracle.RANDOM_EXAMPLES}")
    upaa = sys.modules.get("test_upaa")
    if upaa is not None and hasattr(upaa, "DIAG"):
        terminalreporter.write_line(f"UPAA_DIAG {upaa.DIAG}")
    bounds = sys.modules.get("test_bounds")
    if bounds is not None and hasattr(bounds, "DIAG"):
        terminalreporter.write_line(f"BOUNDS_DIAG {bounds.DIAG}")
    blocks = sys.modules.get("test_blocks")
    if blocks is not None and hasattr(blocks, "DIAG"):
        terminalreporter.write_line(f"BLOCKS_DIAG {blocks.DIAG}")
    sax = sys.modules.get("test_sax")
    if sax is not None and hasattr(sax, "DIAG"):
        terminalreporter.write_line(f"SAX_DIAG {sax.DIAG}")
    envelopes = sys.modules.get("test_envelopes")
    if envelopes is not None and hasattr(envelopes, "DIAG"):
        terminalreporter.write_line(f"ENVELOPE_DIAG {envelopes.DIAG}")
    search = sys.modules.get("test_search")
    if search is not None and hasattr(search, "DIAG"):
        terminalreporter.write_line(f"SEARCH_DIAG {search.DIAG}")
    usi = sys.modules.get("test_usi")
    if usi is not None and hasattr(usi, "DIAG"):
        terminalreporter.write_line(f"USI_DIAG {usi.DIAG}")
    usi_search = sys.modules.get("test_usi_search")
    if usi_search is not None and hasattr(usi_search, "DIAG"):
        terminalreporter.write_line(f"USI_SEARCH_DIAG {usi_search.DIAG}")
    end_to_end = sys.modules.get("test_end_to_end")
    if end_to_end is not None and hasattr(end_to_end, "DIAG"):
        terminalreporter.write_line(f"END_TO_END_DIAG {end_to_end.DIAG}")
    runtime = sys.modules.get("test_runtime_certification")
    if runtime is not None and hasattr(runtime, "DIAG"):
        terminalreporter.write_line(f"RUNTIME_DIAG {runtime.DIAG}")
