#!/usr/bin/env python3
"""Run open pull requests of Qualcomm's two public Cloud AI repositories through the golden flow, and draw the result.

    replay.py run --os 24.04 --work w --out results-24.04.json    # real clone, real builds, Linux, about an hour
    replay.py run --sdk cloud-ai-sdk --os 24.04 --work w2 --out results-cloud-ai-sdk.json    # needs pandas, a few minutes
    replay.py page results-*.json --out site_dir                  # one static page

This is my own demo on public repositories. It is not a Qualcomm pipeline and it changes nothing upstream.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request
from html import escape
from pathlib import Path

from build_board import train
from build_board._theme import CSS

# not_run: pull requests the check merges but cannot exercise, with the reason shown on the page
SDKS = {
    "cloud-ai-100": {"repo": "qualcomm/software-kit-for-qualcomm-cloud-ai-100", "name": "Cloud AI 100 SDK", "short": "Cloud AI 100 SDK", "queue": [19, 11, 13, 15, 17],
                     "build": "build.sh", "check": "a full compile, then the tools start", "not_run": {}},
    "cloud-ai-sdk": {"repo": "qualcomm/cloud-ai-sdk", "name": "Cloud AI SDK, tools and samples", "short": "cloud-ai-sdk", "queue": [28, 30, 32],
                     "build": "check-cloud-ai-sdk.sh", "check": "the Python tools compile and every test in utils passes",
                     "not_run": {30: "C++ sample, needs Qualcomm's SDK headers, so it was merged and not compiled"}},
}
BUILD_FIX = 19
HERE = Path(__file__).resolve().parent


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def pull(repo: str, number: int) -> dict:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "build-board"}
    if os.environ.get("GH_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GH_TOKEN']}"
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/pulls/{number}", headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.load(r)
    state = "merged" if d.get("merged_at") else "open, not merged" if d["state"] == "open" else "closed, not merged"
    return {"number": number, "title": d["title"], "state": state, "head": d["head"]["sha"], "url": d["html_url"]}


def dependencies(sdk: Path) -> list[list[str]]:
    """What the golden branch pulls in at build time: name, repository, tag."""
    out = []
    for f in git(sdk, "ls-tree", "-r", "--name-only", "golden").splitlines():
        if f.endswith("CMakeLists.txt"):
            text = git(sdk, "show", f"golden:{f}")
            out += re.findall(r"FetchContent_Declare\(\s*(\S+)\s+GIT_REPOSITORY\s+(\S+)\s+GIT_TAG\s+([^\s)]+)", text)
    return sorted([name, url.removesuffix(".git"), tag] for name, url, tag in out)


def releases(state: Path) -> list[dict]:
    out = []
    for v in train.versions(str(state)):
        lock = train.read_lock(str(state), v)
        out.append({"version": v, "commit": lock["pins"]["sdk"], "added": lock["patches"], "baseline": lock["baseline"]})
    return out


def replay(work: Path, pulls: list[dict], os_name: str, build: list[str], base: str, sdk: str = "cloud-ai-100") -> dict:
    """base is a commit of work/sdk. If it does not build, golden starts from the build fix instead, and that is recorded."""
    cfg = {"sdk": sdk, "build": build, "timeout_s": 3600,
           "repos": {"sdk": {"path": "sdk", "base": "start", "deps": []}},
           "patches": [{"id": f"PR{p['number']}", "repo": "sdk", "ref": p["head"]} for p in pulls]}
    manifest = work / "train.json"
    manifest.write_text(json.dumps(cfg, indent=2))
    state = work / "state"
    result = {"sdk": sdk, "os": os_name, "base": base, "base_error": "", "pulls": pulls, "outcomes": []}

    def go(ids: list[str]) -> train.Report:
        c = train.only(train.load(str(manifest)), ids)
        return train.run(c, str(state), jobs=1, release_branch="golden", say=lambda s: print(s, flush=True))

    todo = [f"PR{p['number']}" for p in pulls]
    git(work / "sdk", "branch", "-f", "start", base)
    try:
        go([])  # G0
    except train.TrainError as e:
        fix = next((p for p in pulls if p["number"] == BUILD_FIX), None)
        if "starting point does not build" not in str(e) or fix is None:
            raise
        result["base_error"] = str(e).split("starting point does not build: ", 1)[1]
        print(f"main does not build here, golden starts from PR{BUILD_FIX}", flush=True)
        git(work / "sdk", "branch", "-f", "start", fix["head"])
        todo.remove(f"PR{BUILD_FIX}")
        go([])
    # One run per pull request, so golden and the release branch move after every pass.
    for pid in todo:
        report = go([pid])
        o = report.outcomes[0]
        result["outcomes"].append({"id": pid, "status": o.status, "detail": o.detail, "tested_on": report.baseline, "golden": report.version or report.baseline})
    result["dependencies"] = dependencies(work / "sdk")
    result["releases"] = releases(state)
    return result


def run(a: argparse.Namespace) -> int:
    conf = SDKS[a.sdk]
    work = Path(a.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    sdk = work / "sdk"
    if not sdk.exists():
        subprocess.run(["git", "clone", "-q", f"https://github.com/{conf['repo']}", str(sdk)], check=True)
    pulls = [pull(conf["repo"], n) for n in conf["queue"]]
    git(sdk, "fetch", "-q", "origin", "main", *(f"pull/{p['number']}/head" for p in pulls))
    base = git(sdk, "rev-parse", "origin/main")
    git(sdk, "checkout", "-q", "--detach", base)
    result = replay(work, pulls, a.os, ["bash", str(HERE / conf["build"])], base, a.sdk)
    result["run_url"] = a.run_url
    result["date"] = a.date
    Path(a.out).write_text(json.dumps(result, indent=2) + "\n")
    return 0


def link(sha: str) -> str:
    # golden commits are merges made by the train, they exist only in the run's clone
    return f"<code>{escape(sha[:10])}</code>"


def player(results: list[dict]) -> tuple[str, str]:
    """The animation and its script: recorded steps as data for flow.js. Hidden without JavaScript, the tables say the same."""
    runs = []
    for r in results:
        conf, at = SDKS[r.get("sdk", "cloud-ai-100")], {g["version"]: i for i, g in enumerate(r["releases"])}
        titles = {f"PR{p['number']}": p["title"] for p in r["pulls"]}
        fix = f"#{BUILD_FIX}" if r["base_error"] else ""
        runs.append({"os": r["os"], "broken": bool(r["base_error"]), "fix": fix, "queue": [f"#{p['number']}" for p in r["pulls"]],
                     "golden": [", ".join(a.replace("PR", "+ #") for a in g["added"]) or fix or "main" for g in r["releases"]],
                     "steps": [{"id": "#" + o["id"][2:], "title": titles[o["id"]], "on": at[o["tested_on"]], "to": at[o["golden"]],
                                "kind": "no" if o["status"] != "shipped" else "un" if int(o["id"][2:]) in conf["not_run"] else "ok"} for o in r["outcomes"]]})
    chips = "".join(f'<button class="chip" aria-pressed="false">{escape(conf["short"])}, {escape(r["os"])}</button>' for r in results for conf in [SDKS[r.get("sdk", "cloud-ai-100")]])
    data = json.dumps(runs).replace("<", "\\u003c")
    return f"""<section class="wrap" style="padding-top:0"><div class="card fx" id="fx" hidden>
<div class="fxh"><div class="chips" role="group" aria-label="Recorded run">{chips}</div><span class="sp"></span><button class="ib" id="pause" aria-label="Pause">&#10074;&#10074;</button><button class="ib" id="again" aria-label="Replay">&#8635;</button></div>
<div class="fxs"><svg class="beams" aria-hidden="true"><defs><linearGradient id="beam" gradientUnits="userSpaceOnUse" x1="0" x2="900"><stop stop-color="#8b5cf6"/><stop offset=".5" stop-color="#06b6d4"/><stop offset="1" stop-color="#10b981"/></linearGradient></defs></svg>
<div aria-hidden="true"><span class="cap">Open pull requests</span><div class="q"></div><ul class="log"></ul></div>
<div class="fxb" aria-hidden="true"><div class="scan"></div><span class="cap">Staging</span><div class="slots"><b class="tok off" id="left"></b><i>+</i><b class="tok off" id="right"></b></div><div class="meter"><i></i></div><p class="say"></p></div>
<div class="fxg"><span class="cap">Golden, on the release branch</span><ol class="gl"></ol></div></div>
<p class="fxn">A replay of the recorded CI runs, sped up. Click a golden to replay the step that made it. The tables below have the commits.</p></div></section>""", f"""<script type="application/json" id="runs">{data}</script><script>{(HERE / "flow.js").read_text(encoding="utf-8")}</script>"""


def render(results: list[dict]) -> str:
    results = sorted(results, key=lambda r: (r.get("sdk", "cloud-ai-100"), r["os"]))
    repos = " and ".join(f'<a href="https://github.com/{c["repo"]}">{c["repo"].split("/")[1]}</a>' for c in SDKS.values())
    blocks = []
    for r in results:
        conf = SDKS[r.get("sdk", "cloud-ai-100")]
        url = f"https://github.com/{conf['repo']}"

        def verdict(o: dict) -> str:
            why = conf["not_run"].get(int(o["id"][2:]))
            if o["status"] != "shipped":
                return f"<b>check-in rejected</b> {escape(o['detail'])}"
            return f"<b>in golden, not tested here</b> {escape(why)}" if why else f"<b>test passed, in golden</b> {escape(o['detail'])}"

        pulls = {f"PR{p['number']}": p for p in r["pulls"]}
        rows = "".join(
            f'<tr><td><a href="{escape(p["url"])}">#{p["number"]}</a></td><td>{escape(p["title"])}</td><td>{escape(p["state"])}</td>'
            f'<td><a href="{url}/pull/{p["number"]}/commits/{p["head"]}">{escape(p["head"][:10])}</a></td><td>{verdict(o)}</td></tr>'
            for o in r["outcomes"] for p in [pulls[o["id"]]])
        names = {g["version"]: f"G{i}" for i, g in enumerate(r["releases"])}
        moves = "".join(f"<li>{names[o['tested_on']]} + #{o['id'][2:]}: {('merged, not tested here' if int(o['id'][2:]) in conf['not_run'] else 'test passed') + ', the new golden is ' if o['status'] == 'shipped' else 'test failed, check-in rejected, golden stays '}{names[o['golden']]}</li>" for o in r["outcomes"])
        deps = ", ".join(f'<a href="{escape(src)}">{escape(name)}</a> {escape(tag)}' for name, src, tag in r["dependencies"])
        built = f"<p>Built from source with it: {deps}.</p>" if deps else ""
        golden = "".join(f"<tr><td>G{i}</td><td>{link(g['commit'])}</td><td>{escape(', '.join(g['added']) or 'start')}</td></tr>" for i, g in enumerate(r["releases"]))
        broken = f'<p><b>main does not build on this OS:</b> <code>{escape(r["base_error"])}</code><br>Golden starts from #{BUILD_FIX}, the build fix.</p>' if r["base_error"] else ""
        ran = f'<a href="{escape(r["run_url"])}">CI run and release files</a> (GitHub keeps the files 90 days). ' if r.get("run_url") else ""
        blocks.append(f'<section class="wrap run"><h2>{escape(conf["name"])}, Ubuntu {escape(r["os"])}</h2><p>From <a href="{url}">{conf["repo"]}</a>. The test: {escape(conf["check"])}. {ran}Run on {escape(r.get("date", ""))}. main was <a href="{url}/tree/{r["base"]}">{r["base"][:10]}</a>.</p>{broken}'
                      f'<div class="card t"><table><tr><th>PR</th><th>Change</th><th>Upstream</th><th>Head</th><th>In this demo</th></tr>{rows}</table></div>'
                      f'<h3>Golden history</h3><ul>{moves}</ul><div class="card t"><table><tr><th>Golden</th><th>Commit</th><th>Added</th></tr>{golden}</table></div>{built}</section>')
    stage, script = player(results)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Golden flow on Qualcomm's Cloud AI repositories</title><style>{CSS}{(HERE / "flow.css").read_text(encoding="utf-8")}
.t{{overflow-x:auto;padding:6px 14px}}table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;padding:.5rem .6rem;border-bottom:1px solid var(--line);vertical-align:top}}</style></head><body>
<div class="bgfx" aria-hidden="true"></div><div class="progress" aria-hidden="true"></div>
<nav class="top"><div class="wrap"><a class="logo" href="../"><i></i>build-board</a></div></nav>
<section class="wrap"><h1>Golden flow on <em>Qualcomm's Cloud AI</em> repositories</h1>
<p class="lead">Open pull requests on Qualcomm's public {repos}, each tested on top of the last golden commit. G + PR1 is the candidate. If it passes, it becomes the new golden and goes into the release branch of this demo. If it fails, the check-in is rejected and golden stays. <a href="https://github.com/gerardrecinto/build-board/tree/main/examples/cloud-ai-100">Source</a></p>
<p><b>Real:</b> the commits and the test named in each section. <b>Not here:</b> no accelerator card, no inference. The <a href="cards/">card tests are a simulation</a> on a toy SDK, starting from <a href="train/">this release</a>.
My own demo, not a Qualcomm pipeline. Nothing upstream is changed.</p></section>{stage}{''.join(blocks)}{script}</body></html>
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--sdk", choices=SDKS, default="cloud-ai-100")
    r.add_argument("--os", required=True)
    r.add_argument("--work", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--run-url", default="")
    r.add_argument("--date", default="")
    p = sub.add_parser("page")
    p.add_argument("results", nargs="+")
    p.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "run":
        return run(a)
    os.makedirs(a.out, exist_ok=True)
    Path(a.out, "index.html").write_text(render([json.loads(Path(f).read_text()) for f in a.results]), encoding="utf-8")
    print(f"wrote {a.out}/index.html")
    return 0


if __name__ == "__main__":
    sys.exit(main())
