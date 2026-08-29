"""Health scoring and CI gating.

The score is a deliberately simple, explainable deduction model: a run starts at
100 and loses points for findings, for an expensive complexity verdict, and for
blowing a declared budget. Reviewers can reproduce every deduction by hand,
which matters far more for a CI gate than a clever weighting scheme.
"""

from __future__ import annotations

from .complexity import rank
from .models import SEVERITY_ORDER, BenchmarkReport

#: Points deducted per finding, by severity.
SEVERITY_PENALTY = {"critical": 25, "high": 12, "medium": 6, "low": 2, "info": 0}

#: Points deducted for the reconciled complexity verdict.
COMPLEXITY_PENALTY = {
    "O(1)": 0,
    "O(log n)": 0,
    "O(n)": 0,
    "O(n log n)": 2,
    "O(n^2)": 12,
    "O(n^3)": 22,
    "O(2^n)": 30,
}

GRADE_BANDS = ((90, "A"), (80, "B"), (70, "C"), (60, "D"), (0, "F"))


def complexity_penalty(verdict: str) -> int:
    if verdict in COMPLEXITY_PENALTY:
        return COMPLEXITY_PENALTY[verdict]
    # O(n^4) and beyond: extrapolate off the cubic penalty.
    if verdict.startswith("O(n^"):
        try:
            exponent = int(verdict[4:-1])
        except ValueError:
            return 22
        return min(35, 22 + 5 * max(0, exponent - 3))
    return 0


def grade_for(score: int) -> str:
    for threshold, letter in GRADE_BANDS:
        if score >= threshold:
            return letter
    return "F"


def score_report(report: BenchmarkReport) -> tuple[int, str, list[str]]:
    """Return ``(score, grade, deduction log)`` for a completed run."""
    score = 100
    log: list[str] = []

    counts = report.static.counts_by_severity()
    for severity, penalty in SEVERITY_PENALTY.items():
        n = counts.get(severity, 0)
        if n and penalty:
            cost = n * penalty
            score -= cost
            log.append("-%d  %d %s finding%s" % (cost, n, severity, "s" if n > 1 else ""))

    cost = complexity_penalty(report.complexity.verdict)
    if cost:
        score -= cost
        log.append("-%d  complexity verdict %s" % (cost, report.complexity.verdict))

    if not report.profile.ok:
        score -= 30
        log.append("-30  target did not execute cleanly (%s)" % report.profile.status)

    time_budget = report.budgets.get("time")
    if time_budget and report.profile.wall_time > time_budget:
        score -= 15
        log.append(
            "-15  wall time %.3fs over the %.3fs budget"
            % (report.profile.wall_time, time_budget)
        )

    mem_budget = report.budgets.get("memory")
    if mem_budget and report.profile.peak_memory > mem_budget:
        score -= 15
        log.append(
            "-15  peak memory %d B over the %d B budget"
            % (report.profile.peak_memory, int(mem_budget))
        )

    score = max(0, min(100, score))
    return score, grade_for(score), log


def gate(report: BenchmarkReport, fail_on: str | None, max_complexity: str | None
         ) -> tuple[bool, str]:
    """Decide the process exit status. Returns ``(should_fail, reason)``."""
    if not report.profile.ok:
        return True, "target script failed to execute (%s)" % (
            report.profile.error or report.profile.status
        )

    if fail_on and fail_on != "never":
        threshold = SEVERITY_ORDER.get(fail_on, 99)
        offenders = [f for f in report.static.findings if f.weight >= threshold]
        if offenders:
            return True, "%d finding(s) at or above severity '%s' (worst: %s at line %d)" % (
                len(offenders), fail_on, offenders[0].code, offenders[0].lineno
            )

    if max_complexity:
        allowed, actual = rank(max_complexity), rank(report.complexity.verdict)
        if allowed >= 0 and actual > allowed:
            return True, "complexity verdict %s exceeds the allowed %s" % (
                report.complexity.verdict, max_complexity
            )

    budget = report.budgets.get("time")
    if budget and report.profile.wall_time > budget:
        return True, "wall time %.3fs exceeds the %.3fs budget" % (
            report.profile.wall_time, budget
        )

    budget = report.budgets.get("memory")
    if budget and report.profile.peak_memory > budget:
        return True, "peak memory %d B exceeds the %d B budget" % (
            report.profile.peak_memory, int(budget)
        )

    return False, "all gates passed"
