"""Out-of-process instrumentation shim.

This module is executed **as a script** in a fresh interpreter (never imported
by the harness) so that the target script gets a clean process: its own
``sys.modules``, its own allocator state and its own exit code. It writes a JSON
payload to the path given as the second argument; the parent process reads that
file rather than parsing stdout, which keeps the target's own output pristine.

Usage (internal)::

    python _runner.py <target.py> <out.json> <mode> [argv...]

``mode`` is one of:

``full``    cProfile + tracemalloc - the headline run.
``timing``  wall clock only - the scaling sweep, where instrumentation overhead
            would distort the very curve being fitted.
``memory``  tracemalloc only - one extra pass per size, so the memory curve is
            real without its overhead leaking into the timing numbers.
"""

from __future__ import annotations

import gc
import json
import os
import runpy
import sys
import time
import traceback

MAX_HOT_FUNCTIONS = 25
MAX_ALLOC_SITES = 12


def _collect_profile(profiler, target):
    """Turn raw cProfile stats into plain rows sorted by cumulative time."""
    import pstats

    stats = pstats.Stats(profiler)
    rows = []
    total_tt = 0.0
    total_calls = 0
    primitive_calls = 0

    for (filename, lineno, funcname), entry in stats.stats.items():
        cc, nc, tt, ct, _callers = entry
        total_tt += tt
        total_calls += nc
        primitive_calls += cc
        rows.append(
            {
                "name": funcname,
                "filename": filename,
                "lineno": lineno,
                "ncalls": nc,
                "primitive_calls": cc,
                "tottime": tt,
                "cumtime": ct,
                "percall": (tt / nc) if nc else 0.0,
                "is_target": os.path.abspath(filename) == os.path.abspath(target),
            }
        )

    rows.sort(key=lambda r: r["cumtime"], reverse=True)
    for row in rows:
        row["share"] = (row["tottime"] / total_tt) if total_tt else 0.0
    return rows[:MAX_HOT_FUNCTIONS], total_tt, total_calls, primitive_calls


def _collect_allocations(snapshot):
    import tracemalloc  # noqa: F401  (imported for the type contract only)

    sites = []
    for stat in snapshot.statistics("lineno")[:MAX_ALLOC_SITES]:
        frame = stat.traceback[0]
        sites.append(
            {
                "filename": frame.filename,
                "lineno": frame.lineno,
                "size": stat.size,
                "count": stat.count,
            }
        )
    return sites


def main(argv):
    if len(argv) < 3:
        print("usage: _runner.py <target> <out.json> [mode] [argv...]", file=sys.stderr)
        return 2

    target = os.path.abspath(argv[0])
    out_path = argv[1]
    mode = argv[2] if len(argv) > 2 else "full"
    child_argv = list(argv[3:])

    payload = {
        "status": "ok",
        "mode": mode,
        "wall_time": 0.0,
        "cpu_time": 0.0,
        "profiled_time": 0.0,
        "peak_memory": 0,
        "current_memory": 0,
        "total_calls": 0,
        "primitive_calls": 0,
        "hot_functions": [],
        "alloc_sites": [],
        "error": "",
        "traceback": "",
    }

    # The target must see itself as __main__, with its own directory importable.
    sys.argv = [target] + child_argv
    script_dir = os.path.dirname(target)
    if script_dir and script_dir not in sys.path:
        sys.path.insert(0, script_dir)

    profiler = None
    tracer = None

    # Ordering matters. Everything the harness itself allocates must be built
    # BEFORE tracemalloc starts, or the profiler's own tables land in the peak
    # and swamp the workload we are trying to measure.
    if mode == "full":
        import cProfile

        profiler = cProfile.Profile()

    # Depth 1 is deliberate: allocations are grouped by "lineno", which only
    # ever reads traceback[0]. A deeper trace would cost memory and time to
    # record frames nothing downstream looks at.
    if mode in ("full", "memory"):
        import tracemalloc

        tracer = tracemalloc
        tracer.start(1)

    gc.collect()
    wall0 = time.perf_counter()
    cpu0 = time.process_time()
    try:
        if profiler is not None:
            profiler.enable()
        try:
            runpy.run_path(target, run_name="__main__")
        finally:
            if profiler is not None:
                profiler.disable()
    except SystemExit as exc:  # a script calling sys.exit() is not a failure
        code = exc.code
        if code not in (None, 0):
            payload["status"] = "error"
            payload["error"] = "target called sys.exit(%r)" % (code,)
    except BaseException as exc:  # noqa: BLE001 - we must report anything the target raises
        payload["status"] = "error"
        payload["error"] = "%s: %s" % (type(exc).__name__, exc)
        payload["traceback"] = traceback.format_exc(limit=20)

    payload["wall_time"] = time.perf_counter() - wall0
    payload["cpu_time"] = time.process_time() - cpu0

    if tracer is not None:
        current, peak = tracer.get_traced_memory()
        payload["current_memory"] = current
        payload["peak_memory"] = peak
        try:
            payload["alloc_sites"] = _collect_allocations(tracer.take_snapshot())
        except Exception:  # allocation attribution is best-effort
            payload["alloc_sites"] = []
        tracer.stop()

    if profiler is not None:
        try:
            rows, total_tt, calls, primitive = _collect_profile(profiler, target)
            payload["hot_functions"] = rows
            payload["profiled_time"] = total_tt
            payload["total_calls"] = calls
            payload["primitive_calls"] = primitive
        except Exception as exc:  # noqa: BLE001
            payload["error"] = payload["error"] or ("profile collection failed: %s" % exc)

    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)

    return 0 if payload["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
