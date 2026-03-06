"""Canonical solved/resolved detection shared across rebench modules."""

from __future__ import annotations

from typing import Any

# Canonical sets for truthy/falsy string resolution.
_TRUTHY = frozenset({"true", "1", "yes", "y", "on", "pass", "passed", "success", "solved"})
_FALSY = frozenset({"false", "0", "no", "n", "off", "fail", "failed", "error", "unsolved"})


def normalize_resolved(value: Any) -> bool | None:
    """Return True/False/None from a raw resolved/solved/success value.

    Handles bool, int, float, and common string representations.
    Returns None when the value cannot be interpreted.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in _TRUTHY:
            return True
        if lowered in _FALSY:
            return False
    return None


def row_solved(row: dict[str, Any]) -> bool | None:
    """Check whether a result row is solved using canonical detection.

    Inspects 'resolved', 'solved', and 'success' keys in order.
    """
    for key in ("resolved", "solved", "success"):
        if key not in row:
            continue
        result = normalize_resolved(row[key])
        if result is not None:
            return result
    return None
