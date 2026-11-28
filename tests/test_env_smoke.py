"""ENV-001: Numba smoke for nextafter, ldexp, and fastmath=False.

The compiled functions are probes. They are not the canonical distance kernel.
Numba 0.60.0 on this machine cannot compile the ``np.ldexp`` ufunc. ``math.ldexp``,
``math.frexp``, ``math.nextafter``, and ``np.nextafter`` do compile. The distance
kernel must use the math-module forms until that gap is rechecked.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from numba import njit
from numba import __version__ as numba_version
from numba.core.errors import TypingError

from civet import __version__ as package_version


@njit(fastmath=False, cache=False)
def _probe_math(value: float) -> float:
    scaled = math.ldexp(value, -10)
    return math.nextafter(scaled, math.inf)


@njit(fastmath=False, cache=False)
def _probe_numpy_nextafter(value: float) -> float:
    return np.nextafter(value, np.inf)


@njit(fastmath=False, cache=False)
def _probe_frexp(value: float):
    return math.frexp(value)


@njit(fastmath=False, cache=False)
def _left_to_right_sumsq(values):
    total = 0.0
    for value in values:
        total = total + (value * value)
    return total


def _python_sumsq(values: np.ndarray) -> float:
    total = 0.0
    for value in values:
        total = total + (float(value) * float(value))
    return total


def test_package_import_and_declared_numba_version() -> None:
    assert package_version == "0.0.1"
    assert numba_version == "0.60.0"


def test_numba_nextafter_and_ldexp_match_the_interpreter() -> None:
    for value in (1.0, -2.5):
        expected = math.nextafter(math.ldexp(value, -10), math.inf)
        assert _probe_math(value) == expected
    assert _probe_math(1.0) > math.ldexp(1.0, -10)
    assert _probe_numpy_nextafter(1.0) == np.nextafter(1.0, np.inf)
    assert _probe_numpy_nextafter(1.0) == _probe_numpy_nextafter(1.0)
    assert _probe_frexp(12.0) == math.frexp(12.0)


def test_numpy_ldexp_ufunc_does_not_compile_in_numba_0_60() -> None:
    @njit(fastmath=False, cache=False)
    def probe(value: float) -> float:
        return float(np.ldexp(value, -10))

    with pytest.raises(TypingError):
        probe(1.0)


def test_numba_probes_disable_fastmath_and_match_left_to_right_sum() -> None:
    assert _probe_math.targetoptions["fastmath"] is False
    assert _probe_numpy_nextafter.targetoptions["fastmath"] is False
    assert _left_to_right_sumsq.targetoptions["fastmath"] is False
    values = np.array([1e-16, 1.0, -1.0, 1e16, 1e-16], dtype=np.float64)
    compiled = _left_to_right_sumsq(values)
    assert compiled == _python_sumsq(values)
    assert _left_to_right_sumsq(values) == compiled


def test_numba_thread_count_is_one() -> None:
    import numba

    assert numba.get_num_threads() == 1
