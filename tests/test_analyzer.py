"""Static analysis rules."""

import textwrap

import pytest

from harness.analyzer import analyze


def run(source, tmp_path, name="sample.py"):
    path = tmp_path / name
    path.write_text(textwrap.dedent(source), encoding="utf-8")
    return analyze(path)


def codes(report):
    return {f.code for f in report.findings}


def test_flags_nested_loops_at_the_innermost_level(tmp_path):
    report = run(
        """
        def pairwise(rows):
            out = []
            for a in rows:
                for b in rows:
                    out.append((a, b))
            return out
        """,
        tmp_path,
    )
    assert report.max_loop_depth == 2
    nested = [f for f in report.findings if f.code == "PBH001"]
    assert len(nested) == 1, "only the innermost loop of a nest should be reported"
    assert nested[0].severity == "medium"
    assert "depth 2" in nested[0].message


def test_triple_nesting_escalates_severity(tmp_path):
    report = run(
        """
        def cube(n):
            for i in range(n):
                for j in range(n):
                    for k in range(n):
                        pass
        """,
        tmp_path,
    )
    assert report.max_loop_depth == 3
    assert [f.severity for f in report.findings if f.code == "PBH001"] == ["high"]


def test_single_loop_is_not_flagged(tmp_path):
    report = run(
        """
        def total(rows):
            acc = 0
            for row in rows:
                acc += row
            return acc
        """,
        tmp_path,
    )
    assert "PBH001" not in codes(report)
    assert report.max_loop_depth == 1


def test_detects_unused_imports_only(tmp_path):
    report = run(
        """
        import json
        import os
        from pathlib import Path

        def where():
            return Path(os.getcwd())
        """,
        tmp_path,
    )
    unused = [f for f in report.findings if f.code == "PBH002"]
    assert len(unused) == 1
    assert "json" in unused[0].message


def test_import_used_in_a_docstring_annotation_is_not_flagged(tmp_path):
    report = run(
        """
        from typing import TYPE_CHECKING

        if TYPE_CHECKING:
            from decimal import Decimal

        def price(value: "Decimal") -> "Decimal":
            return value
        """,
        tmp_path,
    )
    assert "PBH002" not in codes(report)


def test_noqa_suppresses_a_finding(tmp_path):
    report = run(
        """
        import json  # noqa
        """,
        tmp_path,
    )
    assert "PBH002" not in codes(report)


def test_detects_quadratic_membership(tmp_path):
    report = run(
        """
        def dupes(rows):
            seen = []
            for row in rows:
                if row in seen:
                    continue
                seen.append(row)
            return seen
        """,
        tmp_path,
    )
    assert "PBH003" in codes(report)


def test_set_membership_is_not_flagged(tmp_path):
    report = run(
        """
        def dupes(rows):
            seen = set()
            for row in rows:
                if row in seen:
                    continue
                seen.add(row)
            return seen
        """,
        tmp_path,
    )
    assert "PBH003" not in codes(report)


def test_detects_string_concat_in_loop(tmp_path):
    report = run(
        """
        def render(rows):
            text = ""
            for row in rows:
                text += str(row)
            return text
        """,
        tmp_path,
    )
    assert "PBH004" in codes(report)


def test_detects_nested_comprehension(tmp_path):
    report = run(
        """
        pairs = [(a, b) for a in range(10) for b in range(10)]
        """,
        tmp_path,
    )
    assert "PBH005" in codes(report)
    assert analyze.__module__  # sanity


def test_detects_range_len_mutable_default_and_bare_except(tmp_path):
    report = run(
        """
        def collect(rows, sink=[]):
            for i in range(len(rows)):
                try:
                    sink.append(rows[i])
                except:
                    pass
            return sink
        """,
        tmp_path,
    )
    assert {"PBH006", "PBH007", "PBH008"} <= codes(report)


def test_detects_exponential_recursion_and_spares_memoised(tmp_path):
    report = run(
        """
        import functools

        def fib(n):
            if n < 2:
                return n
            return fib(n - 1) + fib(n - 2)

        @functools.cache
        def fib_fast(n):
            if n < 2:
                return n
            return fib_fast(n - 1) + fib_fast(n - 2)
        """,
        tmp_path,
    )
    rules = {(f.rule, f.severity) for f in report.findings if f.code == "PBH010"}
    assert ("exponential-recursion", "high") in rules
    assert ("recursion", "info") in rules
    assert set(report.recursive_functions) == {"fib", "fib_fast"}


def test_syntax_error_is_reported_not_raised(tmp_path):
    report = run("def broken(:\n    pass\n", tmp_path)
    assert report.syntax_error
    assert report.findings == []


def test_clean_file_produces_no_findings(tmp_path):
    report = run(
        """
        import os


        def cwd_name() -> str:
            return os.path.basename(os.getcwd())
        """,
        tmp_path,
    )
    assert report.findings == []
    assert report.worst_severity == "info"


@pytest.mark.parametrize("severity", ["critical", "high", "medium", "low", "info"])
def test_counts_by_severity_covers_every_bucket(tmp_path, severity):
    report = run("x = 1\n", tmp_path)
    assert severity in report.counts_by_severity()
