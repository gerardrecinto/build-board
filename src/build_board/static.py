"""Read static analysis results. Klocwork and Parasoft can both export SARIF."""

from __future__ import annotations

import json

LEVELS = ("error", "warning", "note")


class StaticError(ValueError):
    pass


def read(path: str) -> dict[str, int]:
    """Count findings per SARIF level. A result with no level counts as a warning, as the spec says."""
    with open(path) as f:
        try:
            doc = json.load(f)
        except json.JSONDecodeError as e:
            raise StaticError(f"{path}: not JSON ({e.msg})") from e
    if not isinstance(doc, dict) or not isinstance(doc.get("runs"), list):
        raise StaticError(f"{path}: not a SARIF file (no runs list)")
    counts = {k: 0 for k in LEVELS}
    for run in doc["runs"]:
        for res in run.get("results", []):
            if res.get("suppressions"):
                continue
            level = res.get("level", "warning")
            counts[level if level in counts else "warning"] += 1
    return counts
