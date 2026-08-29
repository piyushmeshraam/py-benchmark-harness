"""Shared value formatters used by both report renderers."""

from __future__ import annotations

import os

_UNITS = ("B", "KB", "MB", "GB", "TB")


def bytes_human(value: int | float) -> str:
    """Format a byte count with a unit that keeps 3-4 significant digits."""
    value = float(value or 0)
    for unit in _UNITS:
        if abs(value) < 1024.0 or unit == _UNITS[-1]:
            if unit == "B":
                return "%d B" % int(value)
            return "%.2f %s" % (value, unit)
        value /= 1024.0
    return "%.2f TB" % value


def seconds_human(value: float) -> str:
    """Format a duration, scaling the unit to the magnitude."""
    value = float(value or 0.0)
    if value >= 1.0:
        return "%.3f s" % value
    if value >= 1e-3:
        return "%.2f ms" % (value * 1e3)
    if value >= 1e-6:
        return "%.1f us" % (value * 1e6)
    return "%.0f ns" % (value * 1e9)


def count_human(value: int) -> str:
    """Thousands-separated integer."""
    return "{:,}".format(int(value or 0))


def short_path(path: str, keep: int = 2) -> str:
    """Collapse a long absolute path to its last ``keep`` components."""
    if not path:
        return "-"
    if path.startswith("<"):
        return path  # <built-in>, <frozen importlib...>
    parts = os.path.normpath(path).replace("\\", "/").split("/")
    return "/".join(parts[-keep:]) if len(parts) > keep else "/".join(parts)


def frame_label(filename: str, lineno: int, name: str = "") -> str:
    """`module.py:41 in solve()` - the label used in hot-path tables."""
    base = "%s:%d" % (short_path(filename), lineno)
    return "%s in %s()" % (base, name) if name else base
