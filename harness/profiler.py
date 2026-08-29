"""Dynamic profiling: run the target in a clean subprocess and collect metrics.

Design notes
------------
* **Isolation.** The target runs in a fresh interpreter via ``subprocess`` so a
  crash, an ``os._exit`` or a leaked global cannot corrupt the harness.
* **Instrumentation.** Inside that subprocess, :mod:`harness._runner` drives
  ``runpy`` under ``cProfile`` (time) and ``tracemalloc`` (peak allocation).
* **Two modes.** The headline run is fully instrumented. The scaling sweep uses
  wall-clock only, because profiler overhead is not linear in the workload and
  would bend the very curve we are trying to fit.
* **Repeats.** Timing runs are repeated and the *minimum* is kept: the minimum
  is the least noisy estimator of true cost, since noise can only add time.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from .models import AllocSite, HotFunction, ProfileResult, ScalingPoint

RUNNER = Path(__file__).with_name("_runner.py")

#: Environment variable the target script reads to size its workload.
SIZE_ENV = "HARNESS_N"

DEFAULT_SIZES: tuple[int, ...] = (500, 1000, 2000, 4000, 8000)


class ProfilerError(RuntimeError):
    """Raised when the harness itself (not the target) fails to run."""


def _decode(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace") if raw else ""


def _invoke(target, out_path, mode, timeout, script_args, env_extra):
    """Run one instrumented subprocess; return (payload, completed_process)."""
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(env_extra or {})

    cmd = [sys.executable, str(RUNNER), str(target), str(out_path), mode, *script_args]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout,
            env=env,
            cwd=str(Path(target).resolve().parent),
        )
    except subprocess.TimeoutExpired as exc:
        return None, exc

    payload = None
    if Path(out_path).exists():
        try:
            payload = json.loads(Path(out_path).read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            payload = None
    return payload, proc


def profile_script(
    target,
    timeout: float = 120.0,
    script_args=(),
    env_extra=None,
) -> ProfileResult:
    """Execute ``target`` once under cProfile + tracemalloc."""
    target = Path(target).resolve()
    if not target.exists():
        raise ProfilerError("target script not found: %s" % target)
    if not RUNNER.exists():  # pragma: no cover - packaging guard
        raise ProfilerError("instrumentation shim missing: %s" % RUNNER)

    with tempfile.TemporaryDirectory(prefix="pbh-") as tmp:
        out_path = Path(tmp) / "profile.json"
        payload, proc = _invoke(
            target, out_path, "full", timeout, list(script_args), env_extra
        )

        if payload is None and not hasattr(proc, "returncode"):
            return ProfileResult(
                status="timeout",
                returncode=-1,
                error="target exceeded the %.0fs timeout" % timeout,
                stdout=_decode(getattr(proc, "stdout", b"")),
                stderr=_decode(getattr(proc, "stderr", b"")),
            )

        stdout = _decode(proc.stdout)
        stderr = _decode(proc.stderr)

        if payload is None:
            return ProfileResult(
                status="error",
                returncode=proc.returncode,
                error="instrumentation produced no result (exit %d)" % proc.returncode,
                stdout=stdout,
                stderr=stderr,
            )

        return _payload_to_result(payload, proc.returncode, stdout, stderr)


def _payload_to_result(payload, returncode, stdout, stderr) -> ProfileResult:
    hot = [
        HotFunction(
            name=row["name"],
            filename=row["filename"],
            lineno=row["lineno"],
            ncalls=row["ncalls"],
            primitive_calls=row["primitive_calls"],
            tottime=row["tottime"],
            cumtime=row["cumtime"],
            percall=row["percall"],
            share=row.get("share", 0.0),
            is_target=row.get("is_target", False),
        )
        for row in payload.get("hot_functions", [])
    ]
    sites = [
        AllocSite(
            filename=row["filename"],
            lineno=row["lineno"],
            size=row["size"],
            count=row["count"],
        )
        for row in payload.get("alloc_sites", [])
    ]
    return ProfileResult(
        status=payload.get("status", "ok"),
        returncode=returncode,
        wall_time=payload.get("wall_time", 0.0),
        cpu_time=payload.get("cpu_time", 0.0),
        profiled_time=payload.get("profiled_time", 0.0),
        peak_memory=payload.get("peak_memory", 0),
        current_memory=payload.get("current_memory", 0),
        total_calls=payload.get("total_calls", 0),
        primitive_calls=payload.get("primitive_calls", 0),
        hot_functions=hot,
        alloc_sites=sites,
        stdout=stdout,
        stderr=stderr,
        error=payload.get("error", ""),
        traceback=payload.get("traceback", ""),
    )


def scaling_sweep(
    target,
    sizes=DEFAULT_SIZES,
    repeats: int = 3,
    timeout: float = 60.0,
    script_args=(),
    measure_memory: bool = True,
) -> list[ScalingPoint]:
    """Time the target at several workload sizes to fit an empirical curve.

    The size is handed to the script through the ``HARNESS_N`` environment
    variable. Scripts that ignore it produce a flat curve, which the estimator
    correctly reports as ``O(1)`` with a note that the workload never varied.

    Each size gets ``repeats`` untraced timing runs (the minimum is kept) plus,
    when ``measure_memory`` is set, one extra tracemalloc-only run. Keeping the
    two apart means the memory curve is real without tracemalloc's overhead
    landing in the timings the complexity fit depends on.
    """
    target = Path(target).resolve()
    points: list[ScalingPoint] = []

    with tempfile.TemporaryDirectory(prefix="pbh-scale-") as tmp:
        for n in sizes:
            best: float | None = None
            peak = 0
            status, error = "ok", ""
            for attempt in range(max(1, repeats)):
                out_path = Path(tmp) / ("n%d-%d.json" % (n, attempt))
                payload, proc = _invoke(
                    target,
                    out_path,
                    "timing",
                    timeout,
                    list(script_args),
                    {SIZE_ENV: str(n)},
                )
                if payload is None:
                    status = "timeout" if not hasattr(proc, "returncode") else "error"
                    error = (
                        "no result at n=%d" % n
                        if status == "error"
                        else "timed out at n=%d" % n
                    )
                    break
                if payload.get("status") != "ok":
                    status = "error"
                    error = payload.get("error", "target failed at n=%d" % n)
                    break
                wall = payload.get("wall_time", 0.0)
                best = wall if best is None else min(best, wall)

            if status == "ok" and measure_memory:
                payload, _proc = _invoke(
                    target,
                    Path(tmp) / ("n%d-mem.json" % n),
                    "memory",
                    timeout,
                    list(script_args),
                    {SIZE_ENV: str(n)},
                )
                if payload and payload.get("status") == "ok":
                    peak = payload.get("peak_memory", 0)

            points.append(
                ScalingPoint(
                    n=n,
                    wall_time=best or 0.0,
                    peak_memory=peak,
                    status=status,
                    error=error,
                )
            )
            if status != "ok":
                break  # the curve is meaningless past a failure

    return points
