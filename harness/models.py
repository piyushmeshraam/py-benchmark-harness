"""Typed result containers shared by the analyzer, profiler and reporters.

Every dataclass here is JSON-serialisable via :func:`to_dict` so that the whole
run can be dumped to ``report.json`` and re-rendered without re-executing the
target script.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any

SEVERITY_ORDER: dict[str, int] = {
    "info": 0,
    "low": 1,
    "medium": 2,
    "high": 3,
    "critical": 4,
}

SEVERITIES: tuple[str, ...] = tuple(SEVERITY_ORDER)


def to_dict(obj: Any) -> Any:
    """Recursively convert dataclasses/tuples into plain JSON-friendly types."""
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {k: to_dict(v) for k, v in dataclasses.asdict(obj).items()}
    if isinstance(obj, dict):
        return {k: to_dict(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_dict(v) for v in obj]
    return obj


@dataclass(slots=True)
class Finding:
    """A single static-analysis observation."""

    code: str
    rule: str
    severity: str
    lineno: int
    col: int
    message: str
    hint: str = ""
    scope: str = "<module>"
    snippet: str = ""

    @property
    def weight(self) -> int:
        return SEVERITY_ORDER.get(self.severity, 0)


@dataclass(slots=True)
class LoopNest:
    """A detected loop nest, used both for reporting and Big-O estimation."""

    depth: int
    lineno: int
    end_lineno: int
    col: int
    scope: str
    kinds: list[str] = field(default_factory=list)


@dataclass(slots=True)
class StaticReport:
    """Everything the AST pass learned about the target file."""

    path: str
    lines: int = 0
    sloc: int = 0
    functions: int = 0
    classes: int = 0
    imports: int = 0
    comprehensions: int = 0
    max_loop_depth: int = 0
    deepest_nest: LoopNest | None = None
    nests: list[LoopNest] = field(default_factory=list)
    recursive_functions: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    syntax_error: str | None = None

    def counts_by_severity(self) -> dict[str, int]:
        counts = {s: 0 for s in SEVERITIES}
        for f in self.findings:
            counts[f.severity] = counts.get(f.severity, 0) + 1
        return counts

    @property
    def worst_severity(self) -> str:
        if not self.findings:
            return "info"
        return max(self.findings, key=lambda f: f.weight).severity


@dataclass(slots=True)
class HotFunction:
    """One row of the cProfile hot-path table."""

    name: str
    filename: str
    lineno: int
    ncalls: int
    primitive_calls: int
    tottime: float
    cumtime: float
    percall: float
    share: float = 0.0
    is_target: bool = False


@dataclass(slots=True)
class AllocSite:
    """One row of the tracemalloc top-allocations table."""

    filename: str
    lineno: int
    size: int
    count: int


@dataclass(slots=True)
class ProfileResult:
    """Outcome of one instrumented execution of the target script."""

    status: str = "ok"  # ok | error | timeout
    returncode: int = 0
    wall_time: float = 0.0
    cpu_time: float = 0.0
    profiled_time: float = 0.0
    peak_memory: int = 0
    current_memory: int = 0
    total_calls: int = 0
    primitive_calls: int = 0
    hot_functions: list[HotFunction] = field(default_factory=list)
    alloc_sites: list[AllocSite] = field(default_factory=list)
    stdout: str = ""
    stderr: str = ""
    error: str = ""
    traceback: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"


@dataclass(slots=True)
class ScalingPoint:
    """One (input size -> wall time) observation used for curve fitting."""

    n: int
    wall_time: float
    peak_memory: int = 0
    status: str = "ok"
    error: str = ""


@dataclass(slots=True)
class ModelFit:
    """Least-squares fit of one candidate complexity class."""

    label: str
    r_squared: float
    coefficient: float
    intercept: float


@dataclass(slots=True)
class ComplexityEstimate:
    """Reconciled Big-O verdict from static depth + empirical scaling."""

    verdict: str = "O(?)"
    confidence: str = "low"  # low | medium | high
    static_estimate: str = "O(?)"
    empirical_estimate: str | None = None
    empirical_exponent: float | None = None
    fits: list[ModelFit] = field(default_factory=list)
    rationale: list[str] = field(default_factory=list)
    agreement: str = "unknown"  # agree | disagree | static-only | unknown


@dataclass(slots=True)
class BenchmarkReport:
    """Top-level document handed to the Markdown and HTML renderers."""

    target: str
    target_name: str
    generated_at: str
    tool_version: str
    python_version: str
    platform: str
    command: str
    duration: float
    static: StaticReport
    profile: ProfileResult
    scaling: list[ScalingPoint] = field(default_factory=list)
    complexity: ComplexityEstimate = field(default_factory=ComplexityEstimate)
    budgets: dict[str, float] = field(default_factory=dict)
    grade: str = "A"
    score: int = 100
    exit_reason: str = ""

    def to_json_dict(self) -> dict[str, Any]:
        return to_dict(self)
