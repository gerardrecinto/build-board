"""Measure a command and write results in the perf file format. Works with any framework: it times a process."""

from __future__ import annotations

import json
import math
import os
import statistics
import subprocess
import time


class BenchError(RuntimeError):
    pass


def percentile(sorted_ms: list[float], p: float) -> float:
    """Nearest-rank percentile."""
    k = max(0, min(len(sorted_ms) - 1, math.ceil(p / 100.0 * len(sorted_ms)) - 1))
    return sorted_ms[k]


def measure(cmd: list[str], runs: int, warmup: int, batch: int) -> dict[str, float]:
    if runs < 1 or batch < 1 or warmup < 0:
        raise BenchError("runs and batch must be at least 1, warmup at least 0")
    times: list[float] = []
    for i in range(warmup + runs):
        t0 = time.perf_counter()
        p = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        dt = (time.perf_counter() - t0) * 1000.0
        if p.returncode != 0:
            raise BenchError(f"command exited {p.returncode}: {p.stderr.strip()[:200]}")
        if i >= warmup:
            times.append(dt)
    times.sort()
    total_s = sum(times) / 1000.0
    return {"p50_ms": round(statistics.median(times), 3), "p95_ms": round(percentile(times, 95), 3),
            "throughput": round(runs * batch / total_s, 3) if total_s > 0 else 0.0}


def write(path: str, model: str, framework: str, metrics: dict[str, float]) -> None:
    """Add or replace this (model, framework) entry. Other entries in the file are kept."""
    doc = {"results": []}
    if os.path.exists(path):
        with open(path) as f:
            doc = json.load(f)
    rows = [r for r in doc.get("results", []) if (r.get("model"), r.get("framework")) != (model, framework)]
    rows.append({"model": model, "framework": framework, **metrics})
    rows.sort(key=lambda r: (r["model"], r["framework"]))
    with open(path, "w") as f:
        json.dump({"results": rows}, f, indent=2)
        f.write("\n")
