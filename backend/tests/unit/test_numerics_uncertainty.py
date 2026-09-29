"""Numerical helpers and uncertainty propagation."""

from __future__ import annotations

import math

import numpy as np
import pytest

from apb.core.errors import ConvergenceError
from apb.core.numerics import fsum_weighted, isotonic_increasing, numerical_gradient, solve_monotone
from apb.uncertainty.propagation import linear, monte_carlo, rss


def test_solve_monotone() -> None:
    assert solve_monotone(lambda x: x**3, 8.0, 0.0, 5.0) == pytest.approx(2.0)
    assert solve_monotone(lambda x: x, 0.0, 0.0, 1.0) == 0.0  # target at lower bound
    assert solve_monotone(lambda x: x, 1.0, 0.0, 1.0) == 1.0  # target at upper bound
    with pytest.raises(ConvergenceError):
        solve_monotone(lambda x: x, 5.0, 0.0, 1.0)


def test_isotonic_weighted() -> None:
    out = isotonic_increasing([3.0, 1.0], w=[3.0, 1.0])
    assert out == pytest.approx([2.5, 2.5])
    assert isotonic_increasing([1.0, 2.0, 3.0]) == [1.0, 2.0, 3.0]


def test_gradient_and_fsum() -> None:
    g = numerical_gradient(lambda x: float(x[0] ** 2 + 3 * x[1]), np.array([2.0, 0.0]))
    assert g == pytest.approx([4.0, 3.0], rel=1e-6)
    assert fsum_weighted([1.0, 2.0], [0.5, 0.25]) == pytest.approx(1.0)


def test_linear_propagation_matches_analytic() -> None:
    f = lambda x: float(x[0] * x[1])  # noqa: E731
    r = linear(f, [2.0, 3.0], [0.1, 0.2], method_std=0.05)
    expected = math.sqrt((3 * 0.1) ** 2 + (2 * 0.2) ** 2 + 0.05**2)
    assert r.std == pytest.approx(expected, rel=1e-6)
    assert r.contributions[0] == pytest.approx(0.09, rel=1e-6)


def test_monte_carlo_agrees_with_linear_for_linear_model() -> None:
    f = lambda x: float(2 * x[0] + x[1])  # noqa: E731
    mc = monte_carlo(f, [1.0, 1.0], [0.1, 0.2], n=20000, seed=1)
    assert mc.std == pytest.approx(math.hypot(0.2, 0.2), rel=0.03)
    assert mc.low < mc.mean < mc.high and mc.samples == 20000


def test_monte_carlo_with_bounds_and_method_error() -> None:
    f = lambda x: float(x[0])  # noqa: E731
    mc = monte_carlo(f, [0.0], [1.0], n=4000, seed=2, lower=[0.0], upper=[None], method_std=0.1)
    assert mc.low >= -0.5  # truncated at zero (+ small method error)


def test_monte_carlo_failure_path() -> None:
    def bad(x: np.ndarray) -> float:
        raise ValueError("outside domain")

    mc = monte_carlo(bad, [1.0], [0.1], n=100)
    assert math.isnan(mc.std) and mc.samples == 0


def test_rss() -> None:
    assert rss(3.0, 4.0) == pytest.approx(5.0)
