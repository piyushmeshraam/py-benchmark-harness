"""End-to-end checks: subprocess profiling, scaling sweep, report rendering, CLI."""

import json
import textwrap

import pytest
from typer.testing import CliRunner

from harness.analyzer import analyze
from harness.complexity import estimate
from harness.main import app
from harness.models import BenchmarkReport, ComplexityEstimate, ProfileResult
from harness.profiler import profile_script, scaling_sweep
from harness.reporter import render_markdown, write_reports
from harness.scoring import gate, score_report

WORKLOAD = """
import os

N = int(os.environ.get("HARNESS_N", "400"))


def build(count):
    rows = []
    for i in range(count):
        rows.append(i * i)
    return rows


def scan(rows):
    seen = []
    hits = 0
    for row in rows:
        if row in seen:
            hits += 1
        else:
            seen.append(row)
    return hits


if __name__ == "__main__":
    data = build(N)
    print("hits=%d n=%d" % (scan(data), N))
"""


@pytest.fixture
def workload(tmp_path):
    path = tmp_path / "workload.py"
    path.write_text(textwrap.dedent(WORKLOAD), encoding="utf-8")
    return path


# --------------------------------------------------------------------- profiler
def test_profile_captures_time_memory_and_calls(workload):
    result = profile_script(workload, timeout=90)
    assert result.ok, result.error
    assert result.wall_time > 0
    assert result.peak_memory > 0
    assert result.total_calls > 0
    assert "hits=" in result.stdout
    assert any(f.is_target for f in result.hot_functions), "target frames must be tagged"


def test_profile_reports_a_failing_script_without_raising(tmp_path):
    path = tmp_path / "boom.py"
    path.write_text("raise ValueError('nope')\n", encoding="utf-8")
    result = profile_script(path, timeout=30)
    assert not result.ok
    assert result.status == "error"
    assert "ValueError" in result.error
    assert "nope" in result.traceback


def test_profile_survives_a_script_that_calls_sys_exit(tmp_path):
    path = tmp_path / "bye.py"
    path.write_text("import sys\nprint('done')\nsys.exit(0)\n", encoding="utf-8")
    result = profile_script(path, timeout=30)
    assert result.ok
    assert "done" in result.stdout


def test_profile_honours_the_timeout(tmp_path):
    path = tmp_path / "slow.py"
    path.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    result = profile_script(path, timeout=2)
    assert result.status == "timeout"


def test_scaling_sweep_varies_the_workload(workload):
    points = scaling_sweep(workload, sizes=(200, 400, 800), repeats=1, timeout=90)
    assert [p.n for p in points] == [200, 400, 800]
    assert all(p.status == "ok" for p in points)
    assert all(p.wall_time > 0 for p in points)
    # Quadratic work must grow faster than the size ratio is flat.
    assert points[-1].wall_time > points[0].wall_time


# ---------------------------------------------------------------------- reports
def _report(workload) -> BenchmarkReport:
    static = analyze(workload)
    profile = profile_script(workload, timeout=90)
    points = scaling_sweep(workload, sizes=(200, 400, 800), repeats=1, timeout=90)
    report = BenchmarkReport(
        target=str(workload), target_name=workload.name,
        generated_at="2026-08-30 00:00:00 UTC", tool_version="1.0.0",
        python_version="3.12.0", platform="test", command="pytest",
        duration=1.0, static=static, profile=profile, scaling=points,
        complexity=estimate(static.max_loop_depth, points),
    )
    report.score, report.grade, _ = score_report(report)
    return report


def test_markdown_report_contains_every_section(workload):
    md = render_markdown(_report(workload))
    for heading in ("# Benchmark report", "## Runtime profile", "## Complexity estimate",
                    "## Hot path", "## Static analysis", "### Scaling sweep"):
        assert heading in md


def test_html_report_is_standalone_and_self_contained(workload, tmp_path):
    written = write_reports(_report(workload), tmp_path / "out")
    html = written["html"].read_text(encoding="utf-8")

    assert html.startswith("<!doctype html>")
    assert "<title>" in html and "</html>" in html
    # The whole point: no network dependencies at all.
    for forbidden in ("http://", "https://", "<link ", "src=\"http"):
        assert forbidden not in html, "found external dependency: %s" % forbidden
    assert "window.__PBH__" in html
    assert "svg" in html


def test_html_fragment_omits_the_document_skeleton(workload, tmp_path):
    written = write_reports(_report(workload), tmp_path / "frag", html_fragment=True)
    html = written["html"].read_text(encoding="utf-8")
    assert not html.startswith("<!doctype")
    assert "<html" not in html and "<body" not in html
    assert html.lstrip().startswith("<title>")


def test_json_report_round_trips(workload, tmp_path):
    written = write_reports(_report(workload), tmp_path / "out")
    data = json.loads(written["json"].read_text(encoding="utf-8"))
    assert data["complexity"]["verdict"]
    assert data["profile"]["wall_time"] > 0
    assert isinstance(data["static"]["findings"], list)


# ---------------------------------------------------------------------- scoring
def _bare_report(**kw) -> BenchmarkReport:
    report = BenchmarkReport(
        target="x.py", target_name="x.py", generated_at="", tool_version="1.0.0",
        python_version="", platform="", command="", duration=0.0,
        static=analyze("x.py", source="x = 1\n"),
        profile=ProfileResult(status="ok", wall_time=0.5, peak_memory=1024),
        complexity=ComplexityEstimate(verdict="O(n)"),
    )
    for key, value in kw.items():
        setattr(report, key, value)
    return report


def test_clean_run_scores_full_marks():
    score, grade, log = score_report(_bare_report())
    assert (score, grade) == (100, "A")
    assert log == []


def test_quadratic_verdict_costs_points():
    score, _grade, log = score_report(
        _bare_report(complexity=ComplexityEstimate(verdict="O(n^2)"))
    )
    assert score == 88
    assert any("O(n^2)" in line for line in log)


def test_gate_passes_a_clean_run():
    failed, reason = gate(_bare_report(), "high", "O(n log n)")
    assert failed is False
    assert reason == "all gates passed"


def test_gate_rejects_an_over_budget_run():
    report = _bare_report(budgets={"time": 0.1})
    failed, reason = gate(report, "never", None)
    assert failed is True
    assert "budget" in reason


def test_gate_rejects_an_expensive_complexity_class():
    report = _bare_report(complexity=ComplexityEstimate(verdict="O(n^3)"))
    failed, reason = gate(report, "never", "O(n log n)")
    assert failed is True
    assert "O(n^3)" in reason


# -------------------------------------------------------------------------- CLI
runner = CliRunner()


def test_cli_version():
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert "py-benchmark-harness" in result.stdout


def test_cli_analyze_is_execution_free(workload):
    result = runner.invoke(app, ["analyze", str(workload)])
    assert result.exit_code == 0
    assert "static analysis" in result.stdout.lower()


def test_cli_analyze_gate_fails_on_high_findings(workload):
    result = runner.invoke(app, ["analyze", str(workload), "--fail-on", "high"])
    assert result.exit_code == 1  # the quadratic membership scan is 'high'


def test_cli_run_writes_all_three_reports(workload, tmp_path):
    out = tmp_path / "reports"
    result = runner.invoke(
        app,
        ["run", str(workload), "--out", str(out), "--sizes", "200,400,800",
         "--repeats", "1", "--timeout", "90"],
    )
    assert result.exit_code == 0, result.stdout
    for name in ("report.md", "report.html", "report.json"):
        assert (out / name).exists()
    assert "grade" in result.stdout.lower()


def test_cli_run_rejects_an_unknown_format(workload, tmp_path):
    result = runner.invoke(
        app, ["run", str(workload), "--out", str(tmp_path), "--format", "pdf"]
    )
    assert result.exit_code == 2


def test_cli_run_rejects_an_unknown_complexity_class(workload, tmp_path):
    result = runner.invoke(
        app, ["run", str(workload), "--out", str(tmp_path), "--max-complexity", "O(banana)"]
    )
    assert result.exit_code == 2
