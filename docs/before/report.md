# Benchmark report - `test_script.py`

**Grade `F`** (38/100) &nbsp;|&nbsp; **Complexity `O(n^2)`** (high confidence) &nbsp;|&nbsp; **Status `OK`**

| Field | Value |
|---|---|
| Target | `D:\Work\PM\repo\repo1\py-benchmark-harness\test_script.py` |
| Generated | 2026-08-29 20:49:46 UTC |
| Harness | py-benchmark-harness 1.0.0 |
| Interpreter | 3.14.3 (CPython) |
| Platform | Windows AMD64 |
| Command | `benchmark run test_script.py` |
| Harness wall time | 5.367 s |


## Runtime profile

| Metric | Value |
|---|---|
| Wall time | 59.44 ms |
| CPU time | 62.50 ms |
| Time in profiled frames | 59.34 ms |
| Peak memory (tracemalloc) | 691.93 KB |
| Memory retained at exit | 298.64 KB |
| Function calls | 43,686 |
| Primitive (non-recursive) calls | 43,651 |


## Complexity estimate

| Signal | Result |
|---|---|
| Static (AST loop depth 2) | `O(n^2)` |
| Empirical (curve fit) | `O(n^2)` |
| Log-log exponent | 1.39 |
| Agreement | agree |
| **Verdict** | **`O(n^2)`** (high confidence) |


How it was decided:

- AST loop nesting reaches depth 2 -> O(n^2).
- Best empirical fit O(n^2) (R^2=0.9962) over 5 sizes, 43x time spread.
- Log-log slope 1.39 (the empirical polynomial exponent).
- Static and empirical signals agree.


### Candidate model fits

| Model | R^2 | Coefficient | Intercept |
|---|---|---|---|
| `O(n^2)` | 0.9962 | 3.13179e-09 | 0.0180636 |
| `O(n log n)` | 0.9790 | 3.14526e-06 | -0.0450066 |
| `O(n)` | 0.9691 | 4.37524e-05 | -0.062252 |
| `O(n^3)` | 0.9685 | 2.34295e-13 | 0.0424544 |
| `O(log n)` | 0.7358 | 0.117654 | -1.21519 |
| `O(1)` | 0.0000 | 0 | 0.15476 |
| `O(2^n)` | 0.0000 | 0 | 0.15476 |


### Scaling sweep

| n (HARNESS_N) | Wall time | Peak memory | Growth | Status |
|---|---|---|---|---|
| 800 | 12.15 ms | 477.32 KB | - | ok |
| 1,600 | 20.55 ms | 761.82 KB | x1.69 | ok |
| 3,200 | 45.36 ms | 1.29 MB | x2.21 | ok |
| 6,400 | 170.08 ms | 2.41 MB | x3.75 | ok |
| 12,800 | 525.66 ms | 4.64 MB | x3.09 | ok |


## Hot path (top 15 by cumulative time)

| Function | Calls | tottime | cumtime | Share |
|---|---|---|---|---|
| `<frozen runpy>:262 in run_path()` | 1 | 32.3 us | 59.28 ms | 0.1% |
| `~:0 in <built-in method builtins.exec>()` | 5 | 34.0 us | 56.07 ms | 0.1% |
| `<frozen runpy>:91 in _run_module_code()` | 1 | 158.1 us | 55.64 ms | 0.3% |
| `<frozen runpy>:65 in _run_code()` | 1 | 6.4 us | 55.46 ms | 0.0% |
| `py-benchmark-harness/test_script.py:1 in <module>()` | 1 | 1.76 ms | 55.44 ms | 3.0% |
| `py-benchmark-harness/test_script.py:82 in main()` | 1 | 53.9 us | 41.89 ms | 0.1% |
| `py-benchmark-harness/test_script.py:58 in score_neighbours()` | 1 | 21.71 ms | 25.50 ms | 36.6% |
| `<frozen importlib._bootstrap>:1360 in _find_and_load()` | 9 | 69.2 us | 13.49 ms | 0.1% |
| `<frozen importlib._bootstrap>:1308 in _find_and_load_unlocked()` | 9 | 32.2 us | 13.30 ms | 0.1% |
| `<frozen importlib._bootstrap>:914 in _load_unlocked()` | 9 | 58.5 us | 11.80 ms | 0.1% |
| `<frozen importlib._bootstrap_external>:753 in exec_module()` | 4 | 17.5 us | 11.58 ms | 0.0% |
| `py-benchmark-harness/test_script.py:26 in build_records()` | 1 | 5.81 ms | 10.67 ms | 9.8% |
| `<frozen importlib._bootstrap>:483 in _call_with_frames_removed()` | 19 | 28.8 us | 10.03 ms | 0.0% |
| `Lib/hashlib.py:1 in <module>()` | 1 | 45.7 us | 8.09 ms | 0.1% |
| `<frozen importlib._bootstrap>:809 in module_from_spec()` | 9 | 28.8 us | 6.42 ms | 0.0% |


## Top allocation sites (tracemalloc)

| Location | Size | Blocks |
|---|---|---|
| `<frozen importlib._bootstrap_external>:511` | 113.17 KB | 858 |
| `<frozen importlib._bootstrap>:491` | 40.92 KB | 439 |
| `py-benchmark-harness/test_script.py:33` | 14.37 KB | 160 |
| `<frozen runpy>:259` | 10.33 KB | 105 |
| `<frozen importlib._bootstrap>:950` | 6.36 KB | 1 |
| `py-benchmark-harness/test_script.py:69` | 5.99 KB | 96 |
| `Lib/random.py:103` | 4.15 KB | 22 |
| `Lib/hashlib.py:137` | 3.86 KB | 58 |
| `Lib/random.py:888` | 3.08 KB | 14 |
| `py-benchmark-harness/test_script.py:30` | 2.97 KB | 95 |
| `Lib/random.py:932` | 2.77 KB | 1 |
| `py-benchmark-harness/test_script.py:34` | 2.50 KB | 100 |


## Static analysis

| Metric | Value |
|---|---|
| Lines / source lines | 99 / 77 |
| Functions / classes | 5 / 0 |
| Imports | 5 |
| Comprehensions | 0 |
| Max loop nest depth | 2 |
| Recursive functions | none |


Findings: **0** critical &nbsp; **2** high &nbsp; **3** medium &nbsp; **4** low &nbsp; **0** info


### Findings

| Sev | Code | Line | Scope | Message |
|---|---|---|---|---|
| HIGH | `PBH007` | 26 | `<module>` | Function 'build_records' has a mutable default argument; the same object is shared by every call. |
| HIGH | `PBH003` | 50 | `find_duplicate_keys()` | O(n) membership test against list 'seen' inside a loop -> O(n^2) overall. |
| MED | `PBH001` | 63 | `score_neighbours()` | Loop nest of depth 2 in score_neighbours() -> worst case O(n^2). |
| MED | `PBH004` | 77 | `render_summary()` | String 'text' is rebuilt by concatenation inside a loop -> quadratic copying. |
| MED | `PBH008` | 90 | `main()` | Bare `except:` also swallows KeyboardInterrupt and SystemExit. |
| LOW | `PBH002` | 14 | `<module>` | 'json' is imported as 'json' but never used. |
| LOW | `PBH002` | 17 | `<module>` | 'collections.OrderedDict' is imported as 'OrderedDict' but never used. |
| LOW | `PBH009` | 45 | `find_duplicate_keys()` | Global 'TOTAL_SCANNED' is mutated from inside a function. |
| LOW | `PBH006` | 61 | `score_neighbours()` | `for i in range(len(x))` indexes where it could iterate. |


<details><summary>Remediation hints</summary>


- **PBH007** (line 26): Default to None and build the container in the body.

- **PBH003** (line 50): Hoist a set out of the loop: seen_index = set(seen).

- **PBH001** (line 63): Hoist invariant work out of the inner loop, replace the inner scan with a dict/set index, or vectorise the operation.

- **PBH004** (line 77): Append the pieces to a list and call ''.join(parts) once afterwards.

- **PBH008** (line 90): Catch `Exception`, or the specific error you can actually handle.

- **PBH002** (line 14): Remove it: every import costs module-load time and resident memory.

- **PBH002** (line 17): Remove it: every import costs module-load time and resident memory.

- **PBH009** (line 45): Pass state in and return it out; globals make profiling runs order-dependent and defeat memoisation.

- **PBH006** (line 61): Use `for item in x`, or `for i, item in enumerate(x)`.

</details>


## Captured stdout

```
n=1200 records=1200 duplicates=0 edges=96 dup_ratio=0.0000
scanned=1200 summary_bytes=3312
```


---

_Generated by py-benchmark-harness 1.0.0. Static findings are heuristics; the complexity verdict combines AST loop depth with a least-squares fit over measured runtimes._
