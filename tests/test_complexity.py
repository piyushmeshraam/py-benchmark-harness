"""Big-O estimation: static labels, curve fitting and reconciliation."""

import math

import pytest

from harness.complexity import (
    estimate,
    fit_models,
    log_log_exponent,
    rank,
    static_estimate,
)
from harness.models import ScalingPoint


def points(fn, sizes=(500, 1000, 2000, 4000, 8000)):
    """Synthesise a perfectly-behaved scaling sweep for a known cost function."""
    return [ScalingPoint(n=n, wall_time=fn(n), peak_memory=n * 64) for n in sizes]


@pytest.mark.parametrize(
    "depth,expected",
    [(0, "O(1)"), (1, "O(n)"), (2, "O(n^2)"), (3, "O(n^3)"), (5, "O(n^5)")],
)
def test_static_estimate_maps_loop_depth(depth, expected):
    assert static_estimate(depth) == expected


def test_static_estimate_promotes_exponential_recursion():
    assert static_estimate(1, recursive=True, exponential_recursion=True) == "O(2^n)"


def test_rank_orders_classes_by_cost():
    assert rank("O(1)") < rank("O(n)") < rank("O(n log n)") < rank("O(n^2)") < rank("O(2^n)")
    assert rank("nonsense") == -1


def test_fits_linear_data_to_linear_model():
    fits = fit_models(points(lambda n: 1e-6 * n))
    assert fits[0].label in ("O(1)", "O(n)")
    linear = next(f for f in fits if f.label == "O(n)")
    assert linear.r_squared > 0.999


def test_fits_quadratic_data_to_quadratic_model():
    fits = fit_models(points(lambda n: 1e-9 * n * n))
    quadratic = next(f for f in fits if f.label == "O(n^2)")
    linear = next(f for f in fits if f.label == "O(n)")
    assert quadratic.r_squared > 0.999
    assert quadratic.r_squared > linear.r_squared


def test_log_log_exponent_recovers_the_polynomial_degree():
    exponent = log_log_exponent(points(lambda n: 1e-8 * n * n))
    assert exponent == pytest.approx(2.0, abs=0.05)

    exponent = log_log_exponent(points(lambda n: 1e-5 * n))
    assert exponent == pytest.approx(1.0, abs=0.05)


def test_fit_needs_at_least_three_points():
    assert fit_models(points(lambda n: n * 1e-6, sizes=(100, 200))) == []


def test_estimate_agrees_when_both_signals_say_quadratic():
    est = estimate(max_loop_depth=2, points=points(lambda n: 1e-9 * n * n))
    assert est.verdict == "O(n^2)"
    assert est.agreement == "agree"
    assert est.confidence == "high"


def test_measurement_overrides_a_pessimistic_static_guess():
    # Two nested loops in the source, but the inner one exits immediately, so
    # the measured cost is linear. The strong fit should win.
    est = estimate(max_loop_depth=2, points=points(lambda n: 2e-6 * n))
    assert est.static_estimate == "O(n^2)"
    assert est.empirical_estimate == "O(n)"
    assert est.verdict == "O(n)"
    assert est.agreement == "disagree"


def test_flat_curve_is_reported_as_constant_with_low_confidence():
    est = estimate(max_loop_depth=2, points=points(lambda n: 0.05))
    assert est.empirical_estimate == "O(1)"
    assert est.confidence == "low"
    assert any("HARNESS_N" in line for line in est.rationale)


def test_too_few_points_falls_back_to_the_static_signal():
    est = estimate(max_loop_depth=3, points=[ScalingPoint(n=10, wall_time=1.0)])
    assert est.verdict == "O(n^3)"
    assert est.agreement == "static-only"
    assert est.confidence == "low"


def test_failed_sweep_points_are_ignored():
    good = points(lambda n: 1e-9 * n * n)
    good.append(ScalingPoint(n=16000, wall_time=0.0, status="timeout", error="boom"))
    est = estimate(max_loop_depth=2, points=good)
    assert est.verdict == "O(n^2)"


def test_exponential_workload_is_recognised():
    sizes = (16, 18, 20, 22, 24)
    est = estimate(
        max_loop_depth=0,
        points=[ScalingPoint(n=n, wall_time=1e-7 * math.pow(1.618, n)) for n in sizes],
        recursive=True,
        exponential_recursion=True,
    )
    assert est.static_estimate == "O(2^n)"
    assert rank(est.verdict) >= rank("O(n^2)")
