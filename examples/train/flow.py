#!/usr/bin/env python3
"""The golden SDK flow from start to end, on the ten demo repos. Every step is checked, a wrong result stops it.

    python examples/train/flow.py

Real git repos, real C builds and tests. No accelerator card.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from build_board import train

HERE = Path(__file__).resolve().parent
CLI = [sys.executable, "-c", "import sys; from build_board.cli import main; sys.exit(main())", "train", "run"]


def main(tmp: str) -> None:
    demo, state = Path(tmp, "demo"), str(Path(tmp, "state"))
    subprocess.run([sys.executable, str(HERE / "make_demo.py"), str(demo)], check=True, stdout=subprocess.DEVNULL)

    def start(*args: str) -> subprocess.Popen:
        return subprocess.Popen([*CLI, str(demo / "train.json"), "--state", state, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def run(*args: str) -> tuple[int, str]:
        p = start(*args)
        out = p.communicate()[0]
        return p.returncode, out

    def new() -> tuple[int, str]:
        return run("--new", "pr/*", "--in-order", "--release-branch", "release")

    def open_pr(repo: str, number: int, patch: str) -> None:
        subprocess.run(["git", "branch", f"pr/{number}", f"patch/{patch}"], cwd=demo / "repos" / repo, check=True)

    def files() -> dict[str, str]:
        root = Path(state, "releases")
        return {str(f.relative_to(root)): hashlib.sha256(f.read_bytes()).hexdigest() for f in root.rglob("*") if f.is_file()}

    def check(ok: bool, text: str, out: str = "") -> None:
        if not ok:
            sys.exit(f"WRONG: {text}\n{out}")
        print(f"  {text}", flush=True)

    print("1. Start with golden G0")
    code, out = new()
    g0 = train.known_good(state)
    check(code == 0 and g0 is not None, f"G0 is {g0 and g0['version']}, ten repos pinned by commit", out)

    print("2. PR-A comes in from the common repo, PR-B from the regs repo")
    open_pr("common", 1, "P01")
    open_pr("regs", 2, "P02")
    code, out = new()
    for line in out.splitlines():
        if line.startswith(("G + ", "staging merged")):
            print(f"  {line}")
    g1 = train.known_good(state)
    check(code == 0 and set(g1["patches"]) == {"common#1", "regs#2"} and g1["baseline"] == g0["version"], f"G1 is {g1['version']}, built on G0", out)

    print("3. PR-C builds in its own repo and breaks another one")
    before = files()
    open_pr("regs", 3, "P11")
    code, out = new()
    check(code == 1 and "breaks hal" in out, next((x for x in out.splitlines() if x.startswith("regs#3")), "PR-C was not rejected"), out)
    check(train.known_good(state) == g1 and files() == before, "check-in rejected, golden is still G1 and no release file changed")

    print("4. Send PR-A again")
    code, out = run("--only", "P01")
    check(code == 0 and "0 builds" in out and files() == before, "already in golden: 0 builds, no second release", out)

    print("5. PR-D and PR-E at the same moment")
    both = {p: start("--only", p) for p in ("P05", "P08")}
    waited = 0
    while both:
        for p, proc in list(both.items()):
            out = proc.communicate()[0]
            if proc.returncode == 2 and "another train is running" in out:
                waited += 1
                time.sleep(0.2)
                both[p] = start("--only", p)
            else:
                check(proc.returncode == 0, f"{p} passed on {out.split('golden is ')[1].split()[0]}", out)
                del both[p]
    g3 = train.known_good(state)
    g2 = train.read_lock(state, g3["baseline"])
    check(g2["baseline"] == g1["version"] and {*g2["patches"], *g3["patches"]} == {"P05", "P08"},
          f"one waited its turn and was tested on the other: G1, then G2 {g2['version']}, then G3 {g3['version']}" if waited else "they did not overlap this time, and golden has both")
    check(all(not train.verify(state, v, None) for v in train.versions(state)), f"checksums of all {len(train.versions(state))} releases match")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        main(d)
