# py-benchmark-harness

A CLI that analyzes, profiles and benchmarks a Python script, then publishes what
it found as a Markdown report and a standalone HTML dashboard.

It answers three questions about a script in one command:

1. **What is wrong with it?** An AST pass flags ten anti-patterns without ever
   executing the file.
2. **What does it actually cost?** The script runs in an isolated subprocess
   under `cProfile` and `tracemalloc`.
3. **How does that cost grow?** The script is re-run across a sweep of input
   sizes and every candidate complexity class is fitted to the measured curve.

No Docker. No external services. The HTML report has zero network dependencies -
it opens from a `file://` path with byte-identical results.

```
benchmark run test_script.py --out reports/before --sizes 800,1600,3200,6400,12800
```

```
------------------------------- static analysis -------------------------------
  99 lines, 5 functions, 0 classes, max loop depth 2
HIGH      PBH003       50  O(n) membership test against list 'seen' inside a
                           loop -> O(n^2) overall.
----------------------------- profiled execution ------------------------------
  wall 221.51 ms | cpu 218.75 ms | peak 1.19 MB | 43,686 calls
-------------------------------- scaling sweep --------------------------------
    n=800      12.00 ms
    n=12800    522.10 ms
----------------------------------- summary -----------------------------------
  grade        F  (38/100)
  complexity   O(n^2)  (high confidence, agree)
  gate         PASS all gates passed
```

---

## Install

```bash
git clone https://github.com/OWNER/py-benchmark-harness.git
cd py-benchmark-harness
python -m pip install -e ".[dev]"     # or: pip install -r requirements.txt
benchmark version
```

Requires Python 3.10+. The only third-party dependencies are `typer` and `rich`;
everything that does the actual work (`ast`, `cProfile`, `tracemalloc`, `runpy`,
`subprocess`) is standard library.

## Commands

| Command | What it does |
|---|---|
| `benchmark run SCRIPT` | Full pipeline: analyze, profile, sweep, score, write reports. |
| `benchmark analyze SCRIPT` | Static analysis only. No execution, instant, safe on untrusted code. |
| `benchmark profile SCRIPT` | Profiled execution only, with the hot path printed to the terminal. |
| `benchmark report SCRIPT` | Print the Markdown report to stdout, for CI job summaries. |
| `benchmark version` | Version and interpreter. |

### `benchmark run` options

| Flag | Default | Purpose |
|---|---|---|
| `--out, -o DIR` | `benchmark-report` | Where `report.md` / `report.html` / `report.json` land. |
| `--scale / --no-scale` | on | Run the size sweep that feeds the empirical Big-O fit. |
| `--sizes "a,b,c"` | `250,500,1000,2000,4000` | `HARNESS_N` values to sweep. |
| `--repeats, -r N` | `3` | Timing runs per size; the **minimum** is kept. |
| `--timeout, -t SECS` | `120` | Per-run timeout. |
| `--format, -f` | `md html json` | Repeatable. |
| `--fail-on SEVERITY` | `never` | Exit non-zero at this finding severity or worse. |
| `--max-complexity "O(n log n)"` | none | Exit non-zero above this class. |
| `--time-budget SECS` | none | Exit non-zero if wall time exceeds it. |
| `--memory-budget MB` | none | Exit non-zero if peak memory exceeds it. |
| `--arg VALUE` | none | Repeatable; forwarded to the target's `sys.argv`. |
| `--open` | off | Open `report.html` when finished. |
| `--html-fragment` | off | Emit head-less HTML for embedding in another page. |

Exit codes: `0` all gates passed, `1` a gate failed, `2` the harness could not run.

## Making a script sweepable

The harness sizes the workload through one environment variable. Read it and the
growth curve becomes measurable; ignore it and the harness says so rather than
inventing a verdict.

```python
import os
N = int(os.environ.get("HARNESS_N", "1200"))
```

## The ten static rules

| Code | Rule | Default severity |
|---|---|---|
| `PBH001` | Nested loops (depth 2 / 3 / 4+) | medium / high / critical |
| `PBH002` | Unused import | low |
| `PBH003` | O(n) membership test against a list inside a loop | high |
| `PBH004` | String rebuilt by concatenation inside a loop | medium |
| `PBH005` | Comprehension with effective loop depth 2+ | medium / high |
| `PBH006` | `for i in range(len(x))` | low |
| `PBH007` | Mutable default argument | high |
| `PBH008` | Bare `except:` | medium |
| `PBH009` | Global mutated from inside a function | low |
| `PBH010` | Recursion; unmemoised branching recursion | info / high |

Suppress any single line with a trailing `# noqa`.

Only the *innermost* loop of a nest is reported, so one 3-deep nest produces one
finding rather than three. Unused-import detection checks the AST, then string
constants (for `TYPE_CHECKING` forward references and `__all__`), then the raw
source text - three passes, because a false positive on an import is worse than
a miss.

## How the Big-O estimate works

Two independent signals, deliberately kept separate and then reconciled.

**Static.** The deepest loop nest in the AST. Cheap and always available, but
blind to recursion, to library calls and to loops that exit early.

**Empirical.** The script is timed at each size, and every candidate class is
fitted as `t = a * f(n) + b` by ordinary least squares. Models are then compared
on *unexplained* variance (`1 - R^2`), not on `R^2` itself: near `R^2 = 1` an
absolute gap of a few hundredths is an order of magnitude of residual error, so
an absolute margin would keep waving through the cheaper model. The cheapest
class whose residual stays within 1.6x of the best model's wins. A log-log slope
is reported alongside as a direct read of the polynomial exponent.

**Reconciliation.** Agreement gives high confidence. Disagreement with a strong
fit (`R^2 >= 0.97`) lets measurement override the static guess - the AST cannot
see recursion or C-level work. Disagreement with a weak fit reports the more
pessimistic class at low confidence. Fewer than three successful runs, a flat
curve, or every run under 2 ms all short-circuit to the static signal with the
reason stated in the report.

`examples/exponential.py` is the case that proves the static signal alone is not
enough: naive Fibonacci has no loops at all, so loop depth says `O(n)`, while the
fit and the recursion rule both correctly land on `O(2^n)`.

## Timing methodology

- The target runs in a **fresh subprocess** every time, so a crash, an
  `os._exit()` or a leaked global cannot reach the harness.
- Timing is taken around `runpy` **inside** that subprocess, so interpreter
  startup is excluded.
- Timing runs carry **no instrumentation**. `cProfile` and `tracemalloc`
  overhead is not linear in the workload and would bend the curve being fitted.
- Peak memory during the sweep comes from **one extra tracemalloc-only run** per
  size, so the memory curve is real without its cost landing in the timings.
- Repeats keep the **minimum**, which is the least noisy estimator of true cost:
  noise can only add time.

## Reports

`benchmark run` writes three files:

- **`report.md`** - for code review and CI job summaries. GitHub renders it
  verbatim in `$GITHUB_STEP_SUMMARY`.
- **`report.html`** - a standalone dashboard: headline gauges, an interactive
  SVG growth curve with the fitted model overlaid, candidate-fit table, hot path,
  allocation sites, and a filterable findings ledger. One file, no assets, no
  network.
- **`report.json`** - the whole run as structured data, for trend tracking.

## Continuous profiling

[`.github/workflows/profiler.yml`](.github/workflows/profiler.yml) runs on every
push. It installs the harness, profiles both fixtures, proves the gate rejects
regressions, writes the Markdown report into the job summary, uploads the reports
as artifacts, and deploys the dashboard to GitHub Pages.

To get the public URL: **Settings -> Pages -> Source: GitHub Actions**, then push
to your default branch. The workflow passes `enablement: true` to
`actions/configure-pages`, so on a repo with the right permissions the first run
turns Pages on by itself. The deploy job prints the URL into the run summary.

The gate step is the one worth reading. It asserts the harness *fails* when it
should, which is the only way to know a CI gate is load-bearing:

```yaml
- name: Verify the CI gate rejects regressions
  run: |
    if benchmark run test_script.py --no-scale --quiet \
         --out reports/gate-check --format json --fail-on high; then
      echo "::error::the gate passed but test_script.py has high-severity findings"
      exit 1
    fi
    echo "Gate correctly returned non-zero for high-severity findings."
```

## The fixtures

| File | Grade | Verdict | Why it exists |
|---|---|---|---|
| `test_script.py` | F (38/100) | `O(n^2)` | A realistic first draft with nine anti-patterns and a quadratic membership scan. |
| `examples/optimized.py` | A (100/100) | `O(n)` | Same output, same input, set-based lookup. The before/after the harness exists to produce. |
| `examples/exponential.py` | F (58/100) | `O(2^n)` | No loops at all - the case that breaks a pure loop-depth heuristic. |

The only structural difference between the first two is `seen = []` becoming
`seen = set()`, plus removing an inner window loop. That is the entire point.

## Project layout

```
py-benchmark-harness/
├── harness/
│   ├── main.py          # Typer CLI: run / analyze / profile / report / version
│   ├── analyzer.py      # AST pass: ten rules, loop-nest depth
│   ├── profiler.py      # subprocess orchestration, scaling sweep
│   ├── _runner.py       # in-subprocess shim: runpy + cProfile + tracemalloc
│   ├── complexity.py    # least-squares curve fitting, reconciliation
│   ├── scoring.py       # health score and CI gates
│   ├── reporter.py      # Markdown + JSON, dispatches to the dashboard
│   ├── dashboard.py     # standalone HTML, no external assets
│   ├── formatting.py    # shared value formatters
│   └── models.py        # typed, JSON-serialisable result containers
├── scripts/build_site.py
├── tests/
├── examples/
├── test_script.py
└── .github/workflows/profiler.yml
```

## Tests

```bash
python -m pytest -q
```

56 tests covering every static rule (including the cases that must *not* fire),
the curve fitter against synthetic data of known complexity, subprocess failure
modes (exception, `sys.exit`, timeout), report rendering, the scoring gates, and
the CLI end to end. The HTML test asserts the output contains no `http://`,
`https://`, `<link `, or external `src` - the standalone guarantee is enforced,
not just intended.

## License

MIT.
