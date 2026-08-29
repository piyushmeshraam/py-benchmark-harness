"""Report generation: Markdown, JSON, and the standalone HTML dashboard.

The Markdown report is written for code review and CI job summaries (GitHub
renders it verbatim in ``$GITHUB_STEP_SUMMARY``). The HTML dashboard is written
for humans looking at the numbers; it lives in :mod:`harness.dashboard`.
"""

from __future__ import annotations

import json
from pathlib import Path

from .dashboard import render_html
from .formatting import bytes_human, count_human, frame_label, seconds_human, short_path
from .models import SEVERITIES, BenchmarkReport

SEVERITY_MARK = {
    "critical": "CRIT",
    "high": "HIGH",
    "medium": "MED ",
    "low": "LOW ",
    "info": "INFO",
}


def _table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return "_No rows._\n"
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        out.append("| " + " | ".join(str(c) for c in row) + " |")
    return "\n".join(out) + "\n"


def render_markdown(report: BenchmarkReport) -> str:
    """Render the full run as a Markdown document."""
    s, p, c = report.static, report.profile, report.complexity
    out: list[str] = []
    w = out.append

    w("# Benchmark report - `%s`\n" % report.target_name)
    w("**Grade `%s`** (%d/100) &nbsp;|&nbsp; **Complexity `%s`** (%s confidence) "
      "&nbsp;|&nbsp; **Status `%s`**\n" % (
          report.grade, report.score, c.verdict, c.confidence, p.status.upper()))
    w(_table(
        ["Field", "Value"],
        [
            ["Target", "`%s`" % report.target],
            ["Generated", report.generated_at],
            ["Harness", "py-benchmark-harness %s" % report.tool_version],
            ["Interpreter", report.python_version],
            ["Platform", report.platform],
            ["Command", "`%s`" % report.command],
            ["Harness wall time", seconds_human(report.duration)],
        ],
    ))

    # ------------------------------------------------------------ runtime
    w("\n## Runtime profile\n")
    if p.ok:
        w(_table(
            ["Metric", "Value"],
            [
                ["Wall time", seconds_human(p.wall_time)],
                ["CPU time", seconds_human(p.cpu_time)],
                ["Time in profiled frames", seconds_human(p.profiled_time)],
                ["Peak memory (tracemalloc)", bytes_human(p.peak_memory)],
                ["Memory retained at exit", bytes_human(p.current_memory)],
                ["Function calls", count_human(p.total_calls)],
                ["Primitive (non-recursive) calls", count_human(p.primitive_calls)],
            ],
        ))
    else:
        w("> **Execution failed (%s).** `%s`\n" % (p.status, p.error or "no detail"))
        if p.traceback:
            w("\n```\n%s\n```\n" % p.traceback.strip())

    # --------------------------------------------------------- complexity
    w("\n## Complexity estimate\n")
    w(_table(
        ["Signal", "Result"],
        [
            ["Static (AST loop depth %d)" % s.max_loop_depth, "`%s`" % c.static_estimate],
            ["Empirical (curve fit)", "`%s`" % (c.empirical_estimate or "not measured")],
            ["Log-log exponent",
             "%.2f" % c.empirical_exponent if c.empirical_exponent is not None else "-"],
            ["Agreement", c.agreement],
            ["**Verdict**", "**`%s`** (%s confidence)" % (c.verdict, c.confidence)],
        ],
    ))
    if c.rationale:
        w("\nHow it was decided:\n")
        for line in c.rationale:
            w("- %s" % line)
        w("")

    if c.fits:
        w("\n### Candidate model fits\n")
        w(_table(
            ["Model", "R^2", "Coefficient", "Intercept"],
            [["`%s`" % f.label, "%.4f" % f.r_squared, "%.6g" % f.coefficient,
              "%.6g" % f.intercept] for f in c.fits],
        ))

    if report.scaling:
        w("\n### Scaling sweep\n")
        rows = []
        prev = None
        for point in report.scaling:
            growth = "-"
            if prev and prev.wall_time > 0 and point.status == "ok":
                growth = "x%.2f" % (point.wall_time / prev.wall_time)
            rows.append([
                count_human(point.n),
                seconds_human(point.wall_time),
                bytes_human(point.peak_memory),
                growth,
                point.status,
            ])
            if point.status == "ok":
                prev = point
        w(_table(["n (HARNESS_N)", "Wall time", "Peak memory", "Growth", "Status"], rows))

    # -------------------------------------------------------------- hot path
    if p.hot_functions:
        w("\n## Hot path (top 15 by cumulative time)\n")
        w(_table(
            ["Function", "Calls", "tottime", "cumtime", "Share"],
            [[
                "`%s`" % frame_label(f.filename, f.lineno, f.name),
                count_human(f.ncalls),
                seconds_human(f.tottime),
                seconds_human(f.cumtime),
                "%.1f%%" % (f.share * 100),
            ] for f in p.hot_functions[:15]],
        ))

    if p.alloc_sites:
        w("\n## Top allocation sites (tracemalloc)\n")
        w(_table(
            ["Location", "Size", "Blocks"],
            [[
                "`%s:%d`" % (short_path(a.filename), a.lineno),
                bytes_human(a.size),
                count_human(a.count),
            ] for a in p.alloc_sites],
        ))

    # -------------------------------------------------------- static analysis
    w("\n## Static analysis\n")
    if s.syntax_error:
        w("> **Could not parse the file:** %s\n" % s.syntax_error)
    else:
        w(_table(
            ["Metric", "Value"],
            [
                ["Lines / source lines", "%d / %d" % (s.lines, s.sloc)],
                ["Functions / classes", "%d / %d" % (s.functions, s.classes)],
                ["Imports", str(s.imports)],
                ["Comprehensions", str(s.comprehensions)],
                ["Max loop nest depth", str(s.max_loop_depth)],
                ["Recursive functions",
                 ", ".join("`%s`" % n for n in s.recursive_functions) or "none"],
            ],
        ))

    counts = s.counts_by_severity()
    w("\nFindings: " + " &nbsp; ".join(
        "**%s** %s" % (counts[sev], sev) for sev in reversed(SEVERITIES)
    ) + "\n")

    if s.findings:
        w("\n### Findings\n")
        w(_table(
            ["Sev", "Code", "Line", "Scope", "Message"],
            [[
                SEVERITY_MARK.get(f.severity, f.severity).strip(),
                "`%s`" % f.code,
                str(f.lineno),
                "`%s`" % f.scope,
                f.message,
            ] for f in s.findings],
        ))
        w("\n<details><summary>Remediation hints</summary>\n")
        for f in s.findings:
            if f.hint:
                w("\n- **%s** (line %d): %s" % (f.code, f.lineno, f.hint))
        w("\n</details>\n")
    else:
        w("\nNo anti-patterns detected.\n")

    # ------------------------------------------------------------- captured IO
    if p.stdout.strip():
        w("\n## Captured stdout\n\n```\n%s\n```\n" % p.stdout.strip()[:4000])
    if p.stderr.strip():
        w("\n## Captured stderr\n\n```\n%s\n```\n" % p.stderr.strip()[:4000])

    w("\n---\n")
    w("_Generated by py-benchmark-harness %s. Static findings are heuristics; the "
      "complexity verdict combines AST loop depth with a least-squares fit over "
      "measured runtimes._\n" % report.tool_version)
    return "\n".join(out)


def write_reports(report: BenchmarkReport, outdir, formats=("md", "html", "json"),
                  html_fragment: bool = False) -> dict[str, Path]:
    """Write the requested report formats into ``outdir``; return the paths."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}

    if "md" in formats:
        path = outdir / "report.md"
        path.write_text(render_markdown(report), encoding="utf-8")
        written["md"] = path

    if "html" in formats:
        path = outdir / "report.html"
        path.write_text(
            render_html(report, standalone=not html_fragment), encoding="utf-8"
        )
        written["html"] = path

    if "json" in formats:
        path = outdir / "report.json"
        path.write_text(
            json.dumps(report.to_json_dict(), indent=2, default=str), encoding="utf-8"
        )
        written["json"] = path

    return written
