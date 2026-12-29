"""One static HTML page for a patch train."""

from __future__ import annotations

from html import escape

from .train import Report

CSS = """
:root{color-scheme:light dark;--ok:#1a7f37;--bad:#cf222e;--held:#9a6700;--line:#8884}
body{font:16px/1.5 system-ui,sans-serif;max-width:64rem;margin:2rem auto;padding:0 1rem}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:.45rem .6rem;border-bottom:1px solid var(--line);vertical-align:top}
.wrap{overflow-x:auto}td:last-child{overflow-wrap:anywhere}
.shipped{color:var(--ok)}.rejected{color:var(--bad)}.held{color:var(--held)}b{font-weight:600}
@media(prefers-color-scheme:dark){:root{--ok:#3fb950;--bad:#ff7b72;--held:#d29922}}
"""


def render(r: Report) -> str:
    count = {s: sum(o.status == s for o in r.outcomes) for s in ("shipped", "held", "rejected")}
    rows = []
    for o in r.outcomes:
        why = f"With {', '.join(o.conflicts_with)}: {o.detail}" if o.conflicts_with else o.detail
        rows.append(f'<tr><td>{escape(o.patch.id)}</td><td>{escape(o.patch.repo)}</td><td class="{o.status}"><b>{o.status}</b></td><td>{escape(why)}</td></tr>')
    head = f"Released {escape(r.version)}" if r.version else f"Nothing released, known-good stays {escape(r.baseline)}"
    flaky = f"<p>Flaky, passed on a retry: {escape(', '.join(r.flaky))}</p>" if r.flaky else ""
    cards = "".join(f"<li>{escape(c)}: {'taken out, ' + escape(why) if why else 'used'}</li>" for c, why in r.cards.items())
    cards = f"<h2>Cards</h2><p>{r.card_tests} card tests.</p><ul>{cards}</ul>" if cards else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Patch train</title><style>{CSS}</style></head><body>
<h1>{head}</h1>
<p>Built on {escape(r.baseline)}. {count['shipped']} shipped, {count['held']} held because they break with another patch, {count['rejected']} rejected on their own.
{r.jobs_run} builds in {r.seconds:.1f}s, where building every candidate in full would take {r.jobs_asked}.</p>{flaky}
<div class="wrap"><table><thead><tr><th>Patch</th><th>Repo</th><th>Result</th><th>Why</th></tr></thead><tbody>
{chr(10).join(rows)}
</tbody></table></div>{cards}</body></html>
"""
