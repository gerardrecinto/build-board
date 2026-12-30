#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Turn what gates.sh left behind into a build-board manifest. Anything missing counts as failed."""

import json
import os
import sys
import xml.etree.ElementTree as ET


def status(out, *gates):
    """passed only when every gate ran and passed."""
    for g in gates:
        path = os.path.join(out, "status", g)
        if not os.path.isfile(path):
            return "failed"
        with open(path) as f:
            if f.read().strip() != "passed":
                return "failed"
    return "passed"


def load(out, name):
    try:
        with open(os.path.join(out, name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def junit(out, name, cases):
    """cases is [(name, passed)]. No file when nothing ran, so build-board reports the gap."""
    path = os.path.join(out, name + ".xml")
    if not cases:
        if os.path.exists(path):  # never let a report from an earlier run pass for this one
            os.remove(path)
        return
    suite = ET.Element("testsuite", name=name, tests=str(len(cases)))
    for case, ok in cases:
        el = ET.SubElement(suite, "testcase", name=case)
        if not ok:
            ET.SubElement(el, "failure", message="failed")
    ET.ElementTree(suite).write(path)


def perf(out, name, bench):
    if not bench:
        return
    e = bench["results"]["tcp_echo_us"]
    row = {"model": "tcp-echo", "framework": "loopback", "p50_ms": e["p50"] / 1000, "p95_ms": e["p95"] / 1000, "throughput": e["rps"]}
    with open(os.path.join(out, name), "w") as f:
        json.dump({"results": [row]}, f)


def main(out, tag):
    commit = ""
    if os.path.isfile(os.path.join(out, "commit")):
        with open(os.path.join(out, "commit")) as f:
            commit = f.read().strip()

    scenarios = load(out, "scenarios.json") or {"scenarios": []}
    junit(out, "scenarios", [(s["name"], s["status"] == "pass") for s in scenarios["scenarios"]])
    driver = [(t["name"], t["status"] == "pass") for t in (load(out, "qemu.json") or {"tests": []})["tests"]]
    if driver:  # the host module load only adds to a QEMU run, it does not stand in for one
        driver.append(("host-kernel-load", (load(out, "kmod-host.json") or {}).get("status") == "pass"))
    junit(out, "driver", driver)
    junit(out, "sanitizers", [("asan-ubsan-tsan", status(out, "sanitizers") == "passed")])
    perf(out, "perf.json", load(out, "bench.json"))
    perf(out, "perf-base.json", load(out, "bench-base.json"))

    def module(deps, gates, license="MIT", **extra):
        m = {"deps": deps, "tag": tag, "build": {"status": status(out, *gates), "commit": commit}}
        m.update(extra)
        if "license_scan" not in m:
            m["license"] = license
        return m

    def library(name, deps, **extra):
        return module(deps, ["gcc", "clang", "unit", "coverage", f"static-{name}"], tests=f"{name}.xml",
                      coverage=f"{name}.cov.xml", static=f"{name}.static.xml", license_scan=f"src/{name}", **extra)

    manifest = {
        "min_coverage": 80,
        "max_static_errors": 0,
        "allowed_licenses": ["MIT", "GPL-2.0"],
        "require_spdx": True,
        # loopback on a shared runner: looser than the lab's own p50 gate because p95 is gated too
        "max_perf_regression_pct": 50,
        "perf_baseline": "perf-base.json",
        "sdk": {"tag": f"netlab-{tag}", "modules": {m: tag for m in ("parser", "netio", "driver")}},
        "modules": {
            "parser": library("parser", []),
            "netio": library("netio", [], perf="perf.json"),
            "driver": module([], ["qemu", "kmod"], tests="driver.xml", license_scan="src/driver"),
            "sanitizers": module(["parser", "netio"], ["sanitizers"], tests="sanitizers.xml"),
            "arm64": module(["parser", "netio"], ["arm64"]),
            "scenarios": module(["netio"], ["scenarios", "bench"], tests="scenarios.xml"),
        },
    }
    with open(os.path.join(out, "networking.json"), "w") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: adapt.py OUT TAG")
    main(sys.argv[1], sys.argv[2])
