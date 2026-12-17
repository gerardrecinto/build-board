"""One self-contained HTML page: build status, coverage and SDK tag consistency per module."""

from __future__ import annotations

import json
from html import escape

from . import graph
from ._theme import CSS, JS, graph_svg
from .manifest import Board


def board_data(board: Board) -> dict:
    """What the page script needs: the rebuild set for each module, and each module's build time."""
    deps = {r.name: list(r.deps) for r in board.rows}
    return {
        "rebuild": {r.name: graph.affected(deps, [r.name]) for r in board.rows},
        "dur": {r.name: r.duration_s or 0 for r in board.rows},
    }


def script_json(obj: object) -> str:
    return json.dumps(obj).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _problem_li(p: str, names: set[str]) -> str:
    head, sep, rest = p.partition(": ")
    if sep and head in names:
        return f'<li><span class="m">{escape(head)}</span><span>{escape(rest)}</span></li>'
    return f"<li><span>{escape(p)}</span></li>"


def render(board: Board, title: str = "Build board") -> str:
    ok = sum(r.status == "passed" for r in board.rows)
    names = {r.name for r in board.rows}
    with_problem = {p.partition(": ")[0] for p in board.problems} & names
    total_cov = board.total_cov
    has_tests = any(r.tests_total is not None for r in board.rows)
    has_size = any(r.flash is not None for r in board.rows)
    rows = []
    for r in board.rows:
        low = r.cov is not None and r.cov < board.min_coverage
        if r.cov is None:
            cov = '<span style="color:var(--mut)">none</span>'
        else:
            cov = (f'<span class="cov{" low" if low else ""}"><span class="track"><i style="--p:{min(r.cov, 100)}%"></i></span>'
                   f"{r.cov}%</span>")
        flags = (f' data-bad="{int(r.name in with_problem)}" data-fail="{int(r.status == "failed")}" '
                 f'data-low="{int(low)}"')
        rows.append(
            f'<tr data-m="{escape(r.name, quote=True)}"{flags}>'
            f"<td>{escape(r.name)}</td><td>{r.level}</td>"
            f'<td><span class="st {escape(r.status)}">{escape(r.status.replace("_", " "))}</span></td>'
            f"<td>{cov}</td>"
            f"<td>{'-' if r.static_errors is None else f'{r.static_errors} err, {r.static_warnings} warn'}</td>"
            f"<td>{'-' if r.perf_regressions is None else ('ok' if r.perf_regressions == 0 else f'{r.perf_regressions} regressed')}</td>"
            + (f"<td>{'-' if r.tests_total is None else (f'{r.tests_total - r.tests_failed} of {r.tests_total} pass')}</td>" if has_tests else "")
            + (f"<td>{'-' if r.flash is None else f'{r.flash} B flash, {r.ram} B ram'}</td>" if has_size else "") +
            f"<td>{escape(r.license or '-')}</td><td>{escape(r.tag or '-')}</td>"
            f"<td>{escape(', '.join(r.deps) or '-')}</td>"
            f"<td>{'-' if r.duration_s is None else str(r.duration_s) + 's'}</td><td>{escape(r.commit or '-')}</td></tr>"
        )
    nodes = [
        {"name": r.name, "level": r.level, "deps": r.deps, "status": r.status,
         "sub": f"{r.tag or 'no tag'}" + (f" · {r.duration_s}s" if r.duration_s is not None else "")}
        for r in board.rows
    ]
    problems = (
        '<div class="okbox">No problems found.</div>'
        if not board.problems
        else '<ul class="probs">' + "".join(_problem_li(p, names) for p in board.problems) + "</ul>"
    )
    cov_txt = "n/a" if total_cov is None else f"{total_cov}"
    cov_attr = "" if total_cov is None else f' data-count="{total_cov}" data-suffix="%"'
    probs_cls = "bad" if board.problems else "good"
    data = board_data(board)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title><meta name="color-scheme" content="light dark"><link rel="icon" href="data:,">
<style>{CSS}</style></head><body>
<a class="skip" href="#main">Skip to content</a><div class="progress" aria-hidden="true"></div><div class="bgfx" aria-hidden="true"></div>
<nav class="top"><div class="wrap"><a class="logo" href="../"><i></i>build-board</a><span class="sp"></span>
<a class="l" href="https://github.com/gerardrecinto/build-board">GitHub</a>
<button class="ib" id="theme" aria-label="Toggle light and dark">&#9680;</button></div></nav>
<main id="main" class="wrap" style="padding-top:34px;padding-bottom:48px">
<h1 style="font-size:clamp(1.8rem,4vw,2.6rem);max-width:none;margin:0 0 6px">{escape(title)}</h1>
<p class="lead" style="margin-bottom:6px">SDK bundle <b class="mono">{escape(board.sdk_tag or 'not set')}</b>. A level is a build stage: modules in the same level can build in parallel.</p>
<div class="kpis">
<div class="card kpi {'good' if ok == len(board.rows) else 'bad'} rv"><b>{ok} of {len(board.rows)}</b><span>modules passed</span></div>
<div class="card kpi rv"><b{cov_attr}>{cov_txt}{'' if total_cov is None else '%'}</b><span>line coverage, all modules</span></div>
<div class="card kpi {probs_cls} rv"><b data-count="{len(board.problems)}">{len(board.problems)}</b><span>problems</span></div></div>
<section style="padding:18px 0 10px"><h2 style="font-size:1.3rem">Dependency graph</h2>
<p class="sub" style="margin-bottom:12px">Select a module, or a table row, to see what a change to it forces you to rebuild.</p>
<div class="card"><div class="gw">{graph_svg(nodes)}</div>
<div class="read" id="readout">Select a module. Everything that depends on it, directly or not, lights up in build order.</div>
<div class="cmp" id="cmp"><div class="a"><span class="lab">Rebuild everything</span><span class="track"><i style="--w:1"></i></span><span class="n"></span></div>
<div class="b"><span class="lab">Pick a module</span><span class="track alt"><i style="--w:1"></i></span><span class="n"></span></div></div></div></section>
<section style="padding:18px 0 10px"><h2 style="font-size:1.3rem">Modules</h2>
<div class="chips" role="group" aria-label="Filter modules">
<button class="chip" data-f="all" aria-pressed="true">All</button><button class="chip" data-f="bad" aria-pressed="false">With problems</button>
<button class="chip" data-f="fail" aria-pressed="false">Failed builds</button><button class="chip" data-f="low" aria-pressed="false">Low coverage</button></div>
<div class="card tw"><table><thead><tr><th>Module</th><th>Level</th><th>Build</th><th>Coverage</th><th>Static</th><th>Perf</th>{'<th>Tests</th>' if has_tests else ''}{'<th>Size</th>' if has_size else ''}<th>License</th><th>Tag</th><th>Depends on</th><th>Time</th><th>Commit</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div></section>
<section style="padding:18px 0 10px"><h2 style="font-size:1.3rem">Problems</h2>{problems}</section>
</main>
<script>window.BB={script_json(data)};</script><script>{JS}</script>
</body></html>
"""
