"""Big-O heuristic estimation.

Two independent signals are combined:

**Static** - the deepest loop nest found by the AST pass. Cheap, always
available, and blind to recursion, library calls and early exits.

**Empirical** - the target is run at several workload sizes and each candidate
complexity class is fitted as ``t = a * f(n) + b`` by ordinary least squares.
The class with the highest R-squared wins, with a parsimony margin so a more
expensive class must beat the simpler one by a real margin, not by noise. A
log-log slope is also reported: for a polynomial cost it approximates the
exponent directly.

Neither signal is authoritative on its own; :func:`estimate` reconciles them and
reports the confidence that reconciliation earned.
"""

from __future__ import annotations

import math

from .models import ComplexityEstimate, ModelFit, ScalingPoint

#: Ordered cheapest -> most expensive. The index doubles as a cost rank.
CLASS_ORDER: tuple[str, ...] = (
    "O(1)",
    "O(log n)",
    "O(n)",
    "O(n log n)",
    "O(n^2)",
    "O(n^3)",
    "O(2^n)",
)

#: Candidate basis functions for the least-squares fit.
BASIS = {
    "O(1)": lambda n: 1.0,
    "O(log n)": lambda n: math.log2(n) if n > 1 else 0.0,
    "O(n)": lambda n: float(n),
    "O(n log n)": lambda n: n * math.log2(n) if n > 1 else 0.0,
    "O(n^2)": lambda n: float(n) ** 2,
    "O(n^3)": lambda n: float(n) ** 3,
    "O(2^n)": lambda n: 2.0 ** min(n, 60),
}

#: Parsimony rule. Models are compared on *unexplained* variance (1 - R^2), not
#: on R^2 itself: near R^2 = 1 an absolute gap of a few hundredths is an order of
#: magnitude difference in residual error, so an absolute margin would keep
#: waving through the cheaper model. A simpler class wins only if its residual
#: is within this factor of the best model's.
PARSIMONY_FACTOR = 1.6

#: Residuals below this are indistinguishable from a perfect fit, so a tie here
#: is broken by parsimony rather than by floating-point noise.
RESIDUAL_FLOOR = 5e-3

#: Runs below this are dominated by scheduler noise, not by the algorithm.
NOISE_FLOOR_SECONDS = 0.002


def rank(label: str) -> int:
    try:
        return CLASS_ORDER.index(label)
    except ValueError:
        return -1


def static_estimate(max_loop_depth: int, recursive: bool = False,
                    exponential_recursion: bool = False) -> str:
    """Complexity implied by the deepest loop nest in the source."""
    if exponential_recursion:
        return "O(2^n)"
    if max_loop_depth <= 0:
        return "O(n)" if recursive else "O(1)"
    if max_loop_depth == 1:
        return "O(n)"
    if max_loop_depth == 2:
        return "O(n^2)"
    if max_loop_depth == 3:
        return "O(n^3)"
    return "O(n^%d)" % max_loop_depth


def _least_squares(xs: list[float], ys: list[float]) -> tuple[float, float, float]:
    """Fit ``y = a*x + b``; return (a, b, r_squared)."""
    n = len(xs)
    if n < 2:
        return 0.0, ys[0] if ys else 0.0, 0.0
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    sxx = sum((x - mean_x) ** 2 for x in xs)
    sxy = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    if sxx == 0:
        return 0.0, mean_y, 0.0
    a = sxy / sxx
    b = mean_y - a * mean_x
    ss_tot = sum((y - mean_y) ** 2 for y in ys)
    ss_res = sum((y - (a * x + b)) ** 2 for x, y in zip(xs, ys))
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 0.0
    return a, b, max(0.0, min(1.0, r2))


def fit_models(points: list[ScalingPoint]) -> list[ModelFit]:
    """Fit every candidate class against the measured points."""
    usable = [p for p in points if p.status == "ok" and p.n > 0]
    if len(usable) < 3:
        return []
    ys = [p.wall_time for p in usable]
    fits: list[ModelFit] = []
    for label, basis in BASIS.items():
        try:
            xs = [basis(p.n) for p in usable]
        except OverflowError:
            continue
        if not all(math.isfinite(x) for x in xs):
            continue
        a, b, r2 = _least_squares(xs, ys)
        if a < 0 and label != "O(1)":
            r2 *= 0.5  # a negative coefficient means the shape is wrong
        fits.append(ModelFit(label=label, r_squared=r2, coefficient=a, intercept=b))
    fits.sort(key=lambda f: (-f.r_squared, rank(f.label)))
    return fits


def log_log_exponent(points: list[ScalingPoint]) -> float | None:
    """Slope of log(t) against log(n): the empirical polynomial exponent."""
    usable = [
        p for p in points
        if p.status == "ok" and p.n > 1 and p.wall_time > NOISE_FLOOR_SECONDS
    ]
    if len(usable) < 3:
        return None
    xs = [math.log(p.n) for p in usable]
    ys = [math.log(p.wall_time) for p in usable]
    slope, _b, _r2 = _least_squares(xs, ys)
    return slope


def _pick_parsimonious(fits: list[ModelFit]) -> ModelFit | None:
    """Prefer the cheapest class whose residual rivals the best model's.

    Ranking by R^2 alone always favours the most expensive curve, because a
    higher-order basis can absorb noise. Ranking by parsimony alone underfits.
    The compromise: take the best residual as the reference and accept the
    cheapest class that stays within :data:`PARSIMONY_FACTOR` of it.
    """
    if not fits:
        return None
    best = fits[0]
    reference = max(1.0 - best.r_squared, RESIDUAL_FLOOR)
    limit = reference * PARSIMONY_FACTOR
    candidates = [f for f in fits if (1.0 - f.r_squared) <= limit]
    candidates.sort(key=lambda f: rank(f.label))
    return candidates[0] if candidates else best


def estimate(
    max_loop_depth: int,
    points: list[ScalingPoint],
    recursive: bool = False,
    exponential_recursion: bool = False,
) -> ComplexityEstimate:
    """Reconcile the static and empirical signals into one verdict."""
    static = static_estimate(max_loop_depth, recursive, exponential_recursion)
    est = ComplexityEstimate(static_estimate=static, verdict=static)
    est.rationale.append(
        "AST loop nesting reaches depth %d -> %s." % (max_loop_depth, static)
    )
    if exponential_recursion:
        est.rationale.append("Unmemoised branching recursion dominates the loop nesting.")

    ok_points = [p for p in points if p.status == "ok"]
    if len(ok_points) < 3:
        est.confidence = "low"
        est.agreement = "static-only"
        est.rationale.append(
            "Fewer than 3 successful scaling runs; the empirical curve was skipped."
        )
        return est

    est.fits = fit_models(ok_points)
    est.empirical_exponent = log_log_exponent(ok_points)

    times = [p.wall_time for p in ok_points]
    spread = max(times) / min(times) if min(times) > 0 else 0.0
    if max(times) < NOISE_FLOOR_SECONDS:
        est.confidence = "low"
        est.agreement = "static-only"
        est.rationale.append(
            "Every run finished under %.0f ms; timing noise swamps the signal."
            % (NOISE_FLOOR_SECONDS * 1000)
        )
        return est
    if spread < 1.15:
        est.empirical_estimate = "O(1)"
        est.confidence = "low"
        est.agreement = "disagree" if rank(static) > rank("O(1)") else "agree"
        est.rationale.append(
            "Wall time barely moved across sizes (x%.2f); the script probably "
            "ignores HARNESS_N." % spread
        )
        return est

    chosen = _pick_parsimonious(est.fits)
    if chosen is None:
        est.confidence = "low"
        est.agreement = "static-only"
        return est

    est.empirical_estimate = chosen.label
    est.rationale.append(
        "Best empirical fit %s (R^2=%.4f) over %d sizes, %.0fx time spread."
        % (chosen.label, chosen.r_squared, len(ok_points), spread)
    )
    if est.empirical_exponent is not None:
        est.rationale.append(
            "Log-log slope %.2f (the empirical polynomial exponent)."
            % est.empirical_exponent
        )

    static_rank, emp_rank = rank(static), rank(chosen.label)
    if static_rank == emp_rank:
        est.agreement = "agree"
        est.verdict = chosen.label
        est.confidence = "high" if chosen.r_squared >= 0.95 else "medium"
        est.rationale.append("Static and empirical signals agree.")
    else:
        est.agreement = "disagree"
        # Measurement beats speculation, but only when the fit is convincing.
        if chosen.r_squared >= 0.97:
            est.verdict = chosen.label
            est.confidence = "medium"
            est.rationale.append(
                "Measured behaviour (%s) overrides the static guess (%s): the fit is "
                "strong and the AST cannot see library or recursive work."
                % (chosen.label, static)
            )
        else:
            est.verdict = CLASS_ORDER[max(static_rank, emp_rank)] if max(
                static_rank, emp_rank
            ) >= 0 else static
            est.confidence = "low"
            est.rationale.append(
                "Signals disagree and the fit is weak (R^2=%.3f); reporting the more "
                "pessimistic class." % chosen.r_squared
            )
    return est
