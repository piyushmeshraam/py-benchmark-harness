"""Command-line interface for py-benchmark-harness.

    benchmark run script.py --scale --open
    benchmark analyze script.py
    benchmark profile script.py --timeout 30

Exit codes
----------
``0`` all gates passed  ``1`` a gate failed  ``2`` the harness could not run

Note: this module deliberately does not use ``from __future__ import
annotations``. Typer resolves parameter types at decoration time, and postponed
annotations make some Typer versions fall back to treating options as strings.
"""

import platform
import sys
import time
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import typer

from . import __version__
from .analyzer import analyze
from .complexity import CLASS_ORDER, estimate
from .formatting import bytes_human, seconds_human
from .models import SEVERITIES, BenchmarkReport, ComplexityEstimate, ProfileResult
from .profiler import DEFAULT_SIZES, ProfilerError, profile_script, scaling_sweep
from .reporter import render_markdown, write_reports
from .scoring import gate, score_report

app = typer.Typer(
    name="benchmark",
    help="Analyze, profile and benchmark Python scripts, then publish a report.",
    add_completion=False,
    no_args_is_help=True,
)

# --------------------------------------------------------------------- output
try:  # rich is a hard dependency, but the CLI must never die because of its UI
    from rich.console import Console
    from rich.table import Table

    _console = Console(stderr=False, highlight=False)

    def out(msg=""):
        _console.print(msg)

    def rule(title):
        _console.rule("[dim]%s[/dim]" % title, style="grey37")

except Exception:  # pragma: no cover - minimal fallback
    Console = Table = None
    _console = None

    def out(msg=""):
        text = str(msg)
        for tag in ("[bold]", "[/bold]", "[dim]", "[/dim]", "[green]", "[/green]",
                    "[red]", "[/red]", "[yellow]", "[/yellow]", "[cyan]", "[/cyan]"):
            text = text.replace(tag, "")
        print(text)

    def rule(title):
        print("-- %s " % title + "-" * max(0, 60 - len(title)))


TONE = {"A": "green", "B": "green", "C": "yellow", "D": "red", "F": "red"}


def _fail(message, code=2):
    out("[red]error:[/red] %s" % message)
    raise typer.Exit(code)


def _parse_sizes(raw: Optional[str]) -> List[int]:
    if not raw:
        return list(DEFAULT_SIZES)
    try:
        sizes = sorted({int(part.strip()) for part in raw.split(",") if part.strip()})
    except ValueError:
        _fail("--sizes must be a comma-separated list of integers, got %r" % raw)
    if len(sizes) < 2:
        _fail("--sizes needs at least two distinct values to fit a curve")
    return sizes


def _new_report(target: Path, command: str) -> BenchmarkReport:
    return BenchmarkReport(
        target=str(target),
        target_name=target.name,
        generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        tool_version=__version__,
        python_version="%s (%s)" % (platform.python_version(), platform.python_implementation()),
        platform="%s %s" % (platform.system(), platform.machine()),
        command=command,
        duration=0.0,
        static=None,  # filled in below
        profile=ProfileResult(),
        complexity=ComplexityEstimate(),
    )


def _print_findings(static, limit=12):
    if not static.findings:
        out("  [green]clean[/green] - no anti-patterns detected")
        return
    if Table is not None:
        table = Table(box=None, pad_edge=False, show_edge=False, header_style="dim")
        table.add_column("SEV", style="bold", width=8)
        table.add_column("CODE", width=8)
        table.add_column("LINE", justify="right", width=5)
        table.add_column("MESSAGE", overflow="fold")
        colors = {"critical": "red", "high": "red", "medium": "yellow",
                  "low": "cyan", "info": "dim"}
        for f in static.findings[:limit]:
            table.add_row(
                "[%s]%s[/%s]" % (colors.get(f.severity, "white"), f.severity.upper(),
                                 colors.get(f.severity, "white")),
                f.code, str(f.lineno), f.message,
            )
        _console.print(table)
    else:
        for f in static.findings[:limit]:
            out("  %-8s %s line %-4d %s" % (f.severity.upper(), f.code, f.lineno, f.message))
    if len(static.findings) > limit:
        out("  [dim]... and %d more (see the report)[/dim]" % (len(static.findings) - limit))


def _print_summary(report: BenchmarkReport, reason: str, failed: bool):
    c, p = report.complexity, report.profile
    tone = TONE.get(report.grade, "white")
    rule("summary")
    out("  grade        [bold %s]%s[/bold %s]  (%d/100)" % (tone, report.grade, tone, report.score))
    out("  complexity   %s  (%s confidence, %s)" % (c.verdict, c.confidence, c.agreement))
    out("  wall time    %s" % seconds_human(p.wall_time))
    out("  peak memory  %s" % bytes_human(p.peak_memory))
    out("  findings     %d" % len(report.static.findings))
    out("  gate         %s %s" % (
        "[red]FAIL[/red]" if failed else "[green]PASS[/green]", reason))


# ------------------------------------------------------------------- commands
@app.command()
def run(
    script: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True,
                                  help="Python file to analyze and profile."),
    out_dir: Path = typer.Option(Path("benchmark-report"), "--out", "-o",
                                 help="Directory for report.md / report.html / report.json."),
    scale: bool = typer.Option(True, "--scale/--no-scale",
                               help="Run the scaling sweep for the empirical Big-O fit."),
    sizes: Optional[str] = typer.Option(None, "--sizes",
                                        help="Comma-separated HARNESS_N values, e.g. 500,1000,2000,4000."),
    repeats: int = typer.Option(3, "--repeats", "-r", min=1, max=25,
                                help="Timing repeats per size; the minimum is kept."),
    timeout: float = typer.Option(120.0, "--timeout", "-t", min=1.0,
                                  help="Per-run timeout in seconds."),
    formats: List[str] = typer.Option(["md", "html", "json"], "--format", "-f",
                                      help="Report formats to emit (repeatable)."),
    fail_on: str = typer.Option("never", "--fail-on",
                                help="Exit non-zero at this finding severity or worse: "
                                     "critical|high|medium|low|info|never."),
    max_complexity: Optional[str] = typer.Option(None, "--max-complexity",
                                                 help="Exit non-zero above this class, e.g. 'O(n log n)'."),
    time_budget: Optional[float] = typer.Option(None, "--time-budget",
                                                help="Fail if wall time exceeds this many seconds."),
    memory_budget: Optional[float] = typer.Option(None, "--memory-budget",
                                                  help="Fail if peak memory exceeds this many MB."),
    script_args: List[str] = typer.Option([], "--arg",
                                          help="Argument forwarded to the target's sys.argv (repeatable)."),
    open_report: bool = typer.Option(False, "--open", help="Open report.html when finished."),
    fragment: bool = typer.Option(False, "--html-fragment",
                                  help="Emit head-less HTML for embedding in another page."),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Only print the summary."),
):
    """Full pipeline: static analysis, profiled execution, Big-O estimate, reports."""
    started = time.perf_counter()
    script = script.resolve()

    if fail_on not in SEVERITIES and fail_on != "never":
        _fail("--fail-on must be one of %s or 'never'" % ", ".join(SEVERITIES))
    if max_complexity and max_complexity not in CLASS_ORDER:
        _fail("--max-complexity must be one of: %s" % ", ".join(CLASS_ORDER))
    bad = [f for f in formats if f not in ("md", "html", "json")]
    if bad:
        _fail("unknown --format %s (choose md, html or json)" % ", ".join(bad))

    command = "benchmark run %s" % script.name
    report = _new_report(script, command)
    report.budgets = {}
    if time_budget:
        report.budgets["time"] = float(time_budget)
    if memory_budget:
        report.budgets["memory"] = float(memory_budget) * 1024 * 1024

    # ------------------------------------------------------------ 1. static
    if not quiet:
        rule("static analysis")
    report.static = analyze(script)
    if report.static.syntax_error:
        _fail("could not parse %s: %s" % (script.name, report.static.syntax_error))
    if not quiet:
        out("  %d lines, %d functions, %d classes, max loop depth %d" % (
            report.static.lines, report.static.functions, report.static.classes,
            report.static.max_loop_depth))
        _print_findings(report.static)

    # ----------------------------------------------------------- 2. profile
    if not quiet:
        rule("profiled execution")
    try:
        report.profile = profile_script(
            script, timeout=timeout, script_args=list(script_args)
        )
    except ProfilerError as exc:
        _fail(str(exc))
    if not quiet:
        if report.profile.ok:
            out("  wall %s | cpu %s | peak %s | %s calls" % (
                seconds_human(report.profile.wall_time),
                seconds_human(report.profile.cpu_time),
                bytes_human(report.profile.peak_memory),
                "{:,}".format(report.profile.total_calls)))
        else:
            out("  [red]%s[/red]: %s" % (report.profile.status,
                                         report.profile.error or "no detail"))

    # ----------------------------------------------------------- 3. scaling
    if scale and report.profile.ok:
        sweep = _parse_sizes(sizes)
        if not quiet:
            rule("scaling sweep")
            out("  sizes %s, %d repeats each (HARNESS_N)" % (
                ", ".join(str(s) for s in sweep), repeats))
        report.scaling = scaling_sweep(
            script, sizes=sweep, repeats=repeats,
            timeout=timeout, script_args=list(script_args),
        )
        if not quiet:
            for point in report.scaling:
                marker = "" if point.status == "ok" else "  [red](%s)[/red]" % point.status
                out("    n=%-8d %s%s" % (point.n, seconds_human(point.wall_time), marker))

    # -------------------------------------------------------- 4. complexity
    report.complexity = estimate(
        max_loop_depth=report.static.max_loop_depth,
        points=report.scaling,
        recursive=bool(report.static.recursive_functions),
        exponential_recursion=any(
            f.rule == "exponential-recursion" for f in report.static.findings
        ),
    )

    # ------------------------------------------------------------ 5. score
    report.duration = time.perf_counter() - started
    report.score, report.grade, deductions = score_report(report)
    failed, reason = gate(report, fail_on, max_complexity)
    report.exit_reason = reason

    # ----------------------------------------------------------- 6. reports
    written = write_reports(report, out_dir, formats=tuple(formats), html_fragment=fragment)
    if not quiet:
        rule("reports")
        for kind, path in written.items():
            out("  %-5s %s" % (kind, path.resolve()))
        if deductions:
            rule("score breakdown")
            for line in deductions:
                out("  %s" % line)

    _print_summary(report, reason, failed)

    if open_report and "html" in written:
        webbrowser.open(written["html"].resolve().as_uri())

    raise typer.Exit(1 if failed else 0)


@app.command()
def analyze_cmd(
    script: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True,
                                  help="Python file to analyze."),
    fail_on: str = typer.Option("never", "--fail-on",
                                help="Exit non-zero at this severity or worse."),
    show_hints: bool = typer.Option(False, "--hints", help="Print remediation hints."),
):
    """Static AST analysis only - no execution, no subprocess, instant."""
    static = analyze(script.resolve())
    if static.syntax_error:
        _fail("could not parse %s: %s" % (script.name, static.syntax_error))

    rule("static analysis - %s" % script.name)
    out("  %d lines (%d SLOC) | %d functions | %d classes | %d imports" % (
        static.lines, static.sloc, static.functions, static.classes, static.imports))
    out("  max loop nest depth %d%s" % (
        static.max_loop_depth,
        " at line %d in %s" % (static.deepest_nest.lineno, static.deepest_nest.scope)
        if static.deepest_nest else ""))
    out("")
    _print_findings(static, limit=100)

    if show_hints:
        rule("hints")
        for f in static.findings:
            if f.hint:
                out("  [cyan]%s[/cyan] line %d: %s" % (f.code, f.lineno, f.hint))

    counts = static.counts_by_severity()
    out("")
    out("  " + "  ".join("%s=%d" % (s, counts[s]) for s in reversed(SEVERITIES)))

    if fail_on != "never":
        from .models import SEVERITY_ORDER
        threshold = SEVERITY_ORDER.get(fail_on, 99)
        if any(f.weight >= threshold for f in static.findings):
            raise typer.Exit(1)
    raise typer.Exit(0)


@app.command()
def profile(
    script: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True,
                                  help="Python file to execute under the profiler."),
    timeout: float = typer.Option(120.0, "--timeout", "-t", min=1.0),
    top: int = typer.Option(10, "--top", min=1, max=25, help="Hot frames to print."),
    script_args: List[str] = typer.Option([], "--arg", help="Argument for the target's sys.argv."),
):
    """Profiled execution only - cProfile time and tracemalloc peak memory."""
    try:
        result = profile_script(script.resolve(), timeout=timeout,
                                script_args=list(script_args))
    except ProfilerError as exc:
        _fail(str(exc))

    rule("profile - %s" % script.name)
    if not result.ok:
        out("  [red]%s[/red]: %s" % (result.status, result.error or "no detail"))
        if result.traceback:
            out(result.traceback)
        raise typer.Exit(1)

    out("  wall time    %s" % seconds_human(result.wall_time))
    out("  cpu time     %s" % seconds_human(result.cpu_time))
    out("  peak memory  %s" % bytes_human(result.peak_memory))
    out("  calls        {:,} ({:,} primitive)".format(result.total_calls,
                                                      result.primitive_calls))
    out("")
    rule("hot path")
    for f in result.hot_functions[:top]:
        marker = "*" if f.is_target else " "
        out("  %s %-46s %8s %6.1f%%" % (
            marker,
            ("%s:%d(%s)" % (Path(f.filename).name, f.lineno, f.name))[:46],
            seconds_human(f.cumtime), f.share * 100))
    raise typer.Exit(0)


@app.command()
def report(
    script: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    out_dir: Path = typer.Option(Path("benchmark-report"), "--out", "-o"),
):
    """Print the Markdown report to stdout (for CI job summaries)."""
    static = analyze(script.resolve())
    result = profile_script(script.resolve())
    rep = _new_report(script.resolve(), "benchmark report %s" % script.name)
    rep.static = static
    rep.profile = result
    rep.complexity = estimate(static.max_loop_depth, [],
                              bool(static.recursive_functions))
    rep.score, rep.grade, _ = score_report(rep)
    write_reports(rep, out_dir, formats=("md",))
    print(render_markdown(rep))


@app.command()
def version():
    """Print the harness version."""
    out("py-benchmark-harness %s (Python %s on %s)" % (
        __version__, platform.python_version(), platform.system()))


# Typer derives the command name from the function name; ``analyze_cmd`` would
# become ``analyze-cmd``, so register the intended name explicitly.
app.registered_commands[1].name = "analyze"


def cli():
    """Console-script entry point."""
    try:
        app()
    except KeyboardInterrupt:  # pragma: no cover
        print("\ninterrupted", file=sys.stderr)
        sys.exit(130)


if __name__ == "__main__":
    cli()
