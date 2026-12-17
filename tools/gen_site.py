#!/usr/bin/env python3
"""Write site/index.html from site/index.template.html.

Every command output and graph on the page comes from running build-board on the
examples in this repo, so the page cannot drift from the tool. A test checks that
the committed page equals what this script writes.
"""
import contextlib
import io
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from build_board import _theme, graph, manifest, report  # noqa: E402
from build_board.cli import main as cli  # noqa: E402

RUNS = [
    ("plan", "plan", "build-board plan examples/modules.json", ["plan", "examples/modules.json"]),
    ("rebuild", "plan --changed hal", "build-board plan examples/modules.json --changed hal", ["plan", "examples/modules.json", "--changed", "hal"]),
    ("check", "check", "build-board check examples/modules.json", ["check", "examples/modules.json"]),
    ("accel", "check accel", "build-board check examples/accel/accel.json", ["check", "examples/accel/accel.json"]),
    ("firmware", "check firmware", "build-board check examples/firmware/firmware_regressed.json", ["check", "examples/firmware/firmware_regressed.json"]),
    ("formats", "check formats", "build-board check examples/static-formats/formats.json", ["check", "examples/static-formats/formats.json"]),
]


def run(argv):
    buf = io.StringIO()
    cwd = os.getcwd()
    os.chdir(ROOT)
    try:
        with contextlib.redirect_stdout(buf):
            rc = cli(argv)
    finally:
        os.chdir(cwd)
    return rc, buf.getvalue().rstrip("\n")


def classify(key, line):
    if not line:
        return ""
    if key in ("check", "accel", "firmware", "formats"):
        return "dim" if "problem(s)" in line else "bad"
    return "good" if line.startswith("level") else ""


def build():
    runs = []
    for key, label, shown, argv in RUNS:
        rc, out = run(argv)
        lines = [[ln, classify(key, ln)] for ln in out.splitlines()]
        runs.append({"key": key, "label": label, "cmd": shown, "rc": rc, "lines": lines})
    data = manifest.load(os.path.join(ROOT, "examples", "modules.json"))
    board = manifest.build(data, os.path.join(ROOT, "examples"))
    nodes = [{"name": r.name, "level": r.level, "deps": r.deps, "status": r.status,
              "sub": f"{r.tag} · {r.duration_s}s"} for r in board.rows]
    bb = report.board_data(board)
    bb["start"] = "hal"
    accel_out = next(r for r in runs if r["key"] == "accel")["lines"]
    check_out = next(r for r in runs if r["key"] == "check")["lines"]
    fw_out = next(r for r in runs if r["key"] == "firmware")["lines"]
    fmt_out = next(r for r in runs if r["key"] == "formats")["lines"]

    def find(lines, needle):
        for ln, _ in lines:
            if needle in ln:
                return ln
        raise SystemExit("expected output line not found: " + needle)

    gates = {
        "cov": find(check_out, "coverage 60.0%"),
        "tag": find(check_out, "SDK bundle pins"),
        "fail": find(check_out, "passed, but its dependency"),
        "static": find(accel_out, "static analysis"),
        "license": find(accel_out, "license GPL"),
        "perf": find(accel_out, "p50_ms"),
        "tests": find(fw_out, "test(s) failed"),
        "size": find(fw_out, "budget"),
        "klocwork": find(fmt_out, "from_klocwork"),
        "parasoft": find(fmt_out, "from_parasoft"),
    }
    tpl = open(os.path.join(ROOT, "site", "index.template.html"), encoding="utf-8").read()
    page = (tpl.replace("{{CSS}}", _theme.CSS).replace("{{JS}}", _theme.JS)
            .replace("{{GRAPH}}", _theme.graph_svg(nodes))
            .replace("{{BB}}", report.script_json(bb)).replace("{{RUNS}}", report.script_json(runs))
            .replace("{{GATES}}", report.script_json(gates)))
    for key, val in gates.items():
        page = page.replace("{{G_%s}}" % key.upper(), val.replace("&", "&amp;").replace("<", "&lt;"))
    for n in ("order", "rebuild", "cov", "static", "perf", "lic", "db", "tag", "tests", "size", "bench"):
        page = page.replace("{{I_%s}}" % n.upper(), _theme.icon(n))
    if "{{" in page:
        raise SystemExit("unreplaced placeholder in template")
    return page


if __name__ == "__main__":
    out = os.path.join(ROOT, "site", "index.html")
    page = build()
    if "--check" in sys.argv:
        same = os.path.exists(out) and open(out, encoding="utf-8").read() == page
        print("site/index.html is up to date" if same else "site/index.html is stale: run python tools/gen_site.py")
        sys.exit(0 if same else 1)
    open(out, "w", encoding="utf-8").write(page)
    print("wrote", out, len(page), "bytes")
