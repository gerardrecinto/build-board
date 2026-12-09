"""Compare ML model performance runs against a baseline."""

from __future__ import annotations

import json


class PerfError(ValueError):
    pass


def read(path: str) -> dict[tuple[str, str], dict[str, float]]:
    """File shape: {"results": [{"model", "framework", "p50_ms", "p95_ms", "throughput"}]}."""
    with open(path) as f:
        try:
            doc = json.load(f)
        except json.JSONDecodeError as e:
            raise PerfError(f"{path}: not JSON ({e.msg})") from e
    rows = doc.get("results") if isinstance(doc, dict) else None
    if not isinstance(rows, list):
        raise PerfError(f"{path}: expected a results list")
    out = {}
    for r in rows:
        try:
            key = (r["model"], r["framework"])
            out[key] = {k: float(r[k]) for k in ("p50_ms", "p95_ms", "throughput")}
        except (KeyError, TypeError, ValueError) as e:
            raise PerfError(f"{path}: bad result {r!r}") from e
    return out


def compare(run: dict, base: dict, max_pct: float) -> list[str]:
    """Latency up or throughput down by more than max_pct percent is a regression."""
    msgs = []
    for key in sorted(base):
        name = f"{key[0]} on {key[1]}"
        if key not in run:
            msgs.append(f"{name} has a baseline but was not measured")
            continue
        b, r = base[key], run[key]
        for m in ("p50_ms", "p95_ms"):
            if b[m] > 0 and (r[m] - b[m]) / b[m] * 100 > max_pct:
                msgs.append(f"{name} {m} {r[m]:g} is {(r[m] - b[m]) / b[m] * 100:.1f}% over baseline {b[m]:g}")
        if b["throughput"] > 0 and (b["throughput"] - r["throughput"]) / b["throughput"] * 100 > max_pct:
            msgs.append(f"{name} throughput {r['throughput']:g} is {(b['throughput'] - r['throughput']) / b['throughput'] * 100:.1f}% under baseline {b['throughput']:g}")
    return msgs
