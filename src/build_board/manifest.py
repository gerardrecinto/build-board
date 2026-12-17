"""Load the manifest and compute the findings a build page should show."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

from . import coverage, graph, licenses, perf, size, static, tests_xml

TAG = re.compile(r"^v?\d+\.\d+\.\d+([-+][0-9A-Za-z.-]+)?$")
STATUSES = {"passed", "failed", "running", "unstable", "not_built"}


@dataclass
class Row:
    name: str
    level: int
    deps: list[str]
    status: str
    tag: str
    commit: str
    duration_s: int | None
    cov: float | None
    covered: int
    total: int
    notes: list[str] = field(default_factory=list)
    static_errors: int | None = None
    static_warnings: int | None = None
    license: str = ""
    perf_regressions: int | None = None
    tests_total: int | None = None
    tests_failed: int | None = None
    flash: int | None = None
    ram: int | None = None
    path: str = ""


@dataclass
class Board:
    sdk_tag: str
    rows: list[Row]
    problems: list[str]
    min_coverage: float

    @property
    def total_cov(self) -> float | None:
        return coverage.pct(sum(r.covered for r in self.rows), sum(r.total for r in self.rows))


def load(path: str) -> dict:
    with open(path) as f:
        return json.load(f)


def build(data: dict, base_dir: str = ".", min_coverage: float | None = None) -> Board:
    mods = data["modules"]
    deps = {m: list(v.get("deps", [])) for m, v in mods.items()}
    lv = graph.levels(deps)
    level_of = {m: i for i, group in enumerate(lv) for m in group}
    floor = data.get("min_coverage", 80.0) if min_coverage is None else min_coverage
    max_err = int(data.get("max_static_errors", 0))
    max_pct = float(data.get("max_perf_regression_pct", 10))
    allowed = data.get("allowed_licenses")
    base_perf = None
    if data.get("perf_baseline"):
        try:
            base_perf = perf.read(os.path.join(base_dir, data["perf_baseline"]))
        except (OSError, perf.PerfError) as e:
            problems_early = [f"perf baseline: {e}"]
        else:
            problems_early = []
    else:
        problems_early = []
    sdk = data.get("sdk", {})
    pins = sdk.get("modules", {})
    problems: list[str] = list(problems_early)
    rows: list[Row] = []
    for m in graph.order(deps):
        v = mods[m]
        b = v.get("build", {})
        status = b.get("status", "not_built")
        notes: list[str] = []
        if status not in STATUSES:
            problems.append(f"{m}: unknown build status {status!r}")
            status = "not_built"
        tag = v.get("tag", "")
        if tag and not TAG.match(tag):
            notes.append(f"tag {tag!r} is not semver")
            problems.append(f"{m}: tag {tag!r} is not semver")
        cov_path = v.get("coverage")
        covered = total = 0
        pc = None
        if cov_path:
            try:
                covered, total = coverage.read(os.path.join(base_dir, cov_path))
                pc = coverage.pct(covered, total)
            except (OSError, coverage.CoverageError) as e:
                problems.append(f"{m}: {e}")
        if pc is not None and pc < floor:
            problems.append(f"{m}: coverage {pc}% is below {floor}%")
        if pc is None and not cov_path:
            notes.append("no coverage report")
        s_err = s_warn = None
        if v.get("static"):
            try:
                c = static.read(os.path.join(base_dir, v["static"]))
                s_err, s_warn = c["error"], c["warning"]
                if s_err > max_err:
                    problems.append(f"{m}: {s_err} static analysis error(s), limit is {max_err}")
            except (OSError, static.StaticError) as e:
                problems.append(f"{m}: {e}")
        lic = v.get("license", "")
        if v.get("license_scan"):
            try:
                ids, untagged = licenses.scan(os.path.join(base_dir, v["license_scan"]))
            except OSError as e:
                problems.append(f"{m}: {e}")
                ids, untagged = {}, 0
            if not lic:
                lic = " AND ".join(sorted(ids))
            if allowed is not None:
                bad = sorted(i for i in ids if i not in allowed)
                if bad:
                    problems.append(f"{m}: source files carry {', '.join(bad)}, not in allowed_licenses")
            if data.get("require_spdx") and untagged:
                problems.append(f"{m}: {untagged} source file(s) have no SPDX-License-Identifier")
            if not ids and untagged == 0:
                problems.append(f"{m}: license_scan found no source files in {v['license_scan']}")
        if allowed is not None and lic and not v.get("license_scan") and lic not in allowed:
            problems.append(f"{m}: license {lic} is not in allowed_licenses")
        elif allowed is not None and not lic:
            problems.append(f"{m}: no license declared")
        t_total = t_failed = None
        if v.get("tests"):
            try:
                t_total, t_failed, _skipped = tests_xml.read(os.path.join(base_dir, v["tests"]))
                if t_failed:
                    problems.append(f"{m}: {t_failed} of {t_total} test(s) failed")
                elif t_total == 0:
                    problems.append(f"{m}: the test report has no tests")
            except (OSError, tests_xml.TestsError) as e:
                problems.append(f"{m}: {e}")
        flash = ram = None
        if v.get("size"):
            cfg = v["size"]
            try:
                sz = size.read(os.path.join(base_dir, cfg["report"]))
                flash, ram = sz["flash"], sz["ram"]
                base_sz = size.read(os.path.join(base_dir, cfg["baseline"])) if cfg.get("baseline") else None
                problems.extend(f"{m}: {x}" for x in size.check(sz, cfg, base_sz))
            except (OSError, KeyError, size.SizeError) as e:
                problems.append(f"{m}: size: {e}")
        n_reg = None
        if v.get("perf") and base_perf is not None:
            try:
                regs = perf.compare(perf.read(os.path.join(base_dir, v["perf"])), base_perf, max_pct)
                n_reg = len(regs)
                problems.extend(f"{m}: {x}" for x in regs)
            except (OSError, perf.PerfError) as e:
                problems.append(f"{m}: {e}")
        if m in pins and pins[m] != tag:
            problems.append(f"{m}: SDK bundle pins {pins[m]} but the module is tagged {tag or 'nothing'}")
        if status == "passed":
            for d in deps[m]:
                ds = mods[d].get("build", {}).get("status", "not_built")
                if ds != "passed":
                    problems.append(f"{m}: passed, but its dependency {d} is {ds}")
        elif status == "failed":
            problems.append(f"{m}: build failed")
        rows.append(Row(m, level_of[m], deps[m], status, tag, b.get("commit", "")[:10], b.get("duration_s"), pc, covered, total, notes, s_err, s_warn, lic, n_reg, t_total, t_failed, flash, ram, v.get("path", "")))
    for m in pins:
        if m not in mods:
            problems.append(f"SDK bundle pins {m}, which is not a module")
    return Board(sdk.get("tag", ""), rows, problems, float(floor))
