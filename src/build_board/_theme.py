"""Shared look for the build page and the project site: one set of tokens, one graph, one script."""

from __future__ import annotations

from html import escape

CSS = r"""
:root{color-scheme:light dark;--bg:#f7f8fb;--fg:#0b1220;--mut:#5a6579;--card:#fff;--card2:#f1f4f9;--line:rgba(15,23,42,.11);
--a:#10b981;--b:#06b6d4;--c:#8b5cf6;--ok:#0b8f55;--bad:#d4281c;--warn:#a85f00;--glow:rgba(6,182,212,.20);--code:#0b1220;--codefg:#d7e2f3;
--r:14px;--sh:0 1px 2px rgba(15,23,42,.06),0 8px 28px rgba(15,23,42,.06)}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#060a12;--fg:#e8edf6;--mut:#92a0b8;--card:#0d1524;--card2:#111c30;--line:rgba(148,163,184,.17);
--ok:#3ddc97;--bad:#ff6b5e;--warn:#f5b84a;--glow:rgba(6,182,212,.26);--code:#050810;--sh:0 1px 2px rgba(0,0,0,.5),0 10px 34px rgba(0,0,0,.35)}}
:root[data-theme=dark]{--bg:#060a12;--fg:#e8edf6;--mut:#92a0b8;--card:#0d1524;--card2:#111c30;--line:rgba(148,163,184,.17);--ok:#3ddc97;--bad:#ff6b5e;--warn:#f5b84a;--glow:rgba(6,182,212,.26);--code:#050810;--sh:0 1px 2px rgba(0,0,0,.5),0 10px 34px rgba(0,0,0,.35)}
*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:4.5rem}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.6 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;-webkit-font-smoothing:antialiased}
a{color:inherit}code,pre,.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
.wrap{max-width:66rem;margin:0 auto;padding:0 20px}
.skip{position:absolute;left:-999px}.skip:focus{left:12px;top:8px;z-index:200;background:var(--card);padding:8px 12px;border-radius:8px}
:focus-visible{outline:2px solid var(--b);outline-offset:2px;border-radius:6px}
.progress{position:fixed;inset:0 0 auto 0;height:3px;background:linear-gradient(90deg,var(--a),var(--b),var(--c));transform:scaleX(0);transform-origin:0 50%;z-index:120}
@supports (animation-timeline:scroll()){.progress{animation:grow linear both;animation-timeline:scroll(root)}}
@keyframes grow{to{transform:scaleX(1)}}
.bgfx{position:fixed;inset:0;z-index:-1;pointer-events:none;overflow:hidden}
.bgfx:before{content:"";position:absolute;inset:-20% -10% auto -10%;height:70vh;background:radial-gradient(40% 50% at 25% 30%,color-mix(in oklab,var(--a) 22%,transparent),transparent 70%),radial-gradient(35% 45% at 75% 20%,color-mix(in oklab,var(--c) 20%,transparent),transparent 70%),radial-gradient(40% 50% at 55% 60%,color-mix(in oklab,var(--b) 18%,transparent),transparent 70%);filter:blur(30px);animation:drift 28s ease-in-out infinite alternate}
.bgfx:after{content:"";position:absolute;inset:0;background-image:linear-gradient(var(--line) 1px,transparent 1px),linear-gradient(90deg,var(--line) 1px,transparent 1px);background-size:56px 56px;mask-image:radial-gradient(70% 60% at 50% 0,#000,transparent 75%);-webkit-mask-image:radial-gradient(70% 60% at 50% 0,#000,transparent 75%);opacity:.55}
@keyframes drift{to{transform:translate3d(3%,6%,0) scale(1.08)}}
nav.top{position:sticky;top:0;z-index:100;backdrop-filter:saturate(1.4) blur(14px);-webkit-backdrop-filter:saturate(1.4) blur(14px);background:color-mix(in oklab,var(--bg) 72%,transparent);border-bottom:1px solid var(--line)}
nav.top .wrap{display:flex;align-items:center;gap:18px;height:56px}
.logo{font-weight:700;letter-spacing:-.01em;text-decoration:none;display:flex;gap:9px;align-items:center}
.logo i{width:20px;height:20px;border-radius:6px;background:conic-gradient(from 210deg,var(--a),var(--b),var(--c),var(--a));display:block}
nav.top a.l{color:var(--mut);text-decoration:none;font-size:14px}nav.top a.l:hover{color:var(--fg)}.sp{flex:1}
.ib{border:1px solid var(--line);background:var(--card);color:var(--fg);width:36px;height:36px;border-radius:10px;cursor:pointer;display:grid;place-items:center;font:inherit}
.ib:hover{border-color:var(--b)}
.btn{display:inline-flex;align-items:center;gap:8px;padding:.62rem 1.05rem;border-radius:11px;border:1px solid var(--line);background:var(--card);color:var(--fg);text-decoration:none;font-weight:600;font-size:15px;transition:transform .2s,box-shadow .2s,border-color .2s}
.btn:hover{transform:translateY(-2px);box-shadow:0 10px 26px var(--glow);border-color:var(--b)}
.btn.p{background:linear-gradient(120deg,var(--a),var(--b));color:#04110c;border-color:transparent}
.hero{padding:64px 0 36px}.hg{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.08fr);gap:44px;align-items:center}@media(max-width:940px){.hg{grid-template-columns:1fr;gap:28px}}.eyebrow{display:inline-flex;gap:8px;align-items:center;font-size:13px;padding:5px 12px;border:1px solid var(--line);border-radius:99px;background:color-mix(in oklab,var(--card) 80%,transparent);color:var(--mut)}
.eyebrow b{width:7px;height:7px;border-radius:50%;background:var(--a);box-shadow:0 0 0 0 var(--a);animation:ping 2.4s infinite}
@keyframes ping{70%{box-shadow:0 0 0 8px transparent}100%{box-shadow:0 0 0 0 transparent}}
h1{font-size:clamp(2.1rem,5.4vw,3.7rem);line-height:1.05;letter-spacing:-.035em;margin:18px 0 14px;max-width:16ch}
h1 em{font-style:normal;background:linear-gradient(100deg,var(--a),var(--b) 50%,var(--c));-webkit-background-clip:text;background-clip:text;color:transparent;background-size:200% 100%;animation:sheen 8s ease-in-out infinite alternate}
@keyframes sheen{to{background-position:100% 0}}
.lead{font-size:clamp(1.05rem,2vw,1.2rem);color:var(--mut);max-width:40rem;margin:0 0 22px}
.row{display:flex;flex-wrap:wrap;gap:12px;align-items:center}
.pill{display:inline-flex;align-items:center;gap:10px;background:var(--code);color:var(--codefg);border:1px solid var(--line);border-radius:12px;padding:9px 10px 9px 14px;font:14px ui-monospace,Menlo,monospace;max-width:100%}
.pill span{overflow:auto;white-space:nowrap;min-width:0}.row>.pill{min-width:0;flex:1 1 20rem}.hg>*{min-width:0}.term .bar{flex-wrap:wrap}.pill button{flex:none;border:0;background:rgba(255,255,255,.1);color:inherit;border-radius:8px;padding:5px 10px;font:12px system-ui;cursor:pointer}
.pill button:hover{background:rgba(255,255,255,.2)}
section{padding:54px 0}h2{font-size:clamp(1.5rem,3.2vw,2.1rem);letter-spacing:-.025em;margin:0 0 8px}.sub{color:var(--mut);margin:0 0 24px;max-width:42rem}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--r);box-shadow:var(--sh)}
.term{background:var(--code);color:var(--codefg);border-radius:var(--r);border:1px solid var(--line);box-shadow:var(--sh);overflow:hidden}
.term .bar{display:flex;gap:8px;align-items:center;padding:10px 14px;border-bottom:1px solid rgba(255,255,255,.08)}
.term .bar i{width:11px;height:11px;border-radius:50%;background:#3a4558}.term .bar i:nth-child(1){background:#ff5f57}.term .bar i:nth-child(2){background:#febc2e}.term .bar i:nth-child(3){background:#28c840}
.tabs{display:flex;gap:6px;margin-left:12px;flex-wrap:wrap}.tabs button{border:1px solid transparent;background:transparent;color:#8da0bd;border-radius:8px;padding:3px 10px;font:12px ui-monospace,monospace;cursor:pointer}
.tabs button[aria-selected=true]{background:rgba(255,255,255,.1);color:#fff;border-color:rgba(255,255,255,.14)}
.term pre{margin:0;padding:16px 18px;min-height:15.5rem;font-size:13.5px;line-height:1.65;overflow:auto;white-space:pre}
.term .ps{color:#6ee7b7}.term .bad{color:#ff8a80}.term .good{color:#6ee7b7}.term .dim{color:#7d8ba3}.term .caret{display:inline-block;width:.55em;height:1.05em;background:#d7e2f3;vertical-align:-.2em;animation:blink 1s steps(1) infinite}
@keyframes blink{50%{opacity:0}}
.bento{display:grid;grid-template-columns:repeat(6,1fr);gap:14px}.tile{grid-column:span 2;position:relative;padding:20px;overflow:hidden;isolation:isolate}
.tile.w{grid-column:span 3}.tile h3{margin:0 0 6px;font-size:1.02rem;letter-spacing:-.01em}.tile p{margin:0 0 12px;color:var(--mut);font-size:14.5px}
.tile code{display:block;background:var(--card2);border:1px solid var(--line);border-radius:9px;padding:8px 10px;font-size:12.5px;color:var(--fg);overflow:auto;white-space:pre-wrap;word-break:break-word}
.tile:before{content:"";position:absolute;inset:0;z-index:-1;opacity:0;transition:opacity .3s;background:radial-gradient(260px circle at var(--mx,50%) var(--my,0%),var(--glow),transparent 65%)}
.tile:hover:before{opacity:1}.tile:hover{border-color:color-mix(in oklab,var(--b) 55%,var(--line))}
.ico{width:34px;height:34px;border-radius:10px;display:grid;place-items:center;margin-bottom:12px;background:linear-gradient(135deg,color-mix(in oklab,var(--a) 28%,transparent),color-mix(in oklab,var(--c) 26%,transparent));border:1px solid var(--line)}
.ico svg{width:18px;height:18px;stroke:var(--fg);fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
@media(max-width:820px){.bento{grid-template-columns:1fr 1fr}.tile,.tile.w{grid-column:span 2}}
@media(max-width:560px){.bento{grid-template-columns:1fr}.tile,.tile.w{grid-column:auto}nav.top a.l.h{display:none}}
.gw{padding:14px;overflow:auto}svg.g{display:block;width:100%;min-width:640px;height:auto}
svg.g .node{cursor:pointer;outline:none}svg.g .node rect{fill:var(--card2);stroke:var(--line);stroke-width:1.2;transition:fill .25s,stroke .25s,opacity .25s,transform .25s}
svg.g .node text{fill:var(--fg);font:600 13px ui-sans-serif,system-ui,sans-serif;pointer-events:none}svg.g .node .t2{fill:var(--mut);font:11px ui-monospace,monospace;font-weight:400}
svg.g .node circle{transition:fill .25s}svg.g .s-passed circle{fill:var(--ok)}svg.g .s-failed circle{fill:var(--bad)}svg.g .s-unstable circle,svg.g .s-running circle,svg.g .s-not_built circle{fill:var(--warn)}
svg.g .node:hover rect,svg.g .node:focus-visible rect{stroke:var(--b)}
svg.g .edge{fill:none;stroke:var(--line);stroke-width:1.6;transition:stroke .3s,opacity .3s}svg.g .edge{stroke:color-mix(in oklab,var(--mut) 45%,transparent)}
svg.g.sel .node:not(.hit) {opacity:.32}svg.g.sel .edge:not(.hit){opacity:.12}
svg.g .node.hit rect{fill:color-mix(in oklab,var(--b) 16%,var(--card2));stroke:var(--b)}svg.g .node.src rect{fill:color-mix(in oklab,var(--c) 22%,var(--card2));stroke:var(--c);stroke-width:2}
svg.g .edge.hit{stroke:var(--b);stroke-width:2.2;stroke-dasharray:7 7;animation:flow .9s linear infinite}
@keyframes flow{to{stroke-dashoffset:-14}}
.lv{fill:var(--mut);font:600 11px ui-sans-serif,sans-serif;letter-spacing:.08em;text-transform:uppercase}
.read{display:flex;flex-wrap:wrap;gap:10px 22px;align-items:center;padding:12px 16px;border-top:1px solid var(--line);font-size:14px;color:var(--mut)}
.read b{color:var(--fg)}
.cmp{display:grid;gap:10px;padding:16px;border-top:1px solid var(--line)}.cmp div{display:grid;grid-template-columns:9.5rem 1fr 4.2rem;gap:12px;align-items:center;font-size:13.5px}
.track{height:12px;border-radius:99px;background:var(--card2);overflow:hidden;border:1px solid var(--line)}.track i{display:block;height:100%;width:100%;transform-origin:0 50%;transform:scaleX(var(--w,1));transition:transform .8s cubic-bezier(.2,.8,.2,1);background:linear-gradient(90deg,var(--a),var(--b))}
.track.alt i{background:linear-gradient(90deg,var(--c),var(--b))}.cmp .n{text-align:right;font-variant-numeric:tabular-nums}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(10.5rem,1fr));gap:12px;margin:18px 0}.kpi{padding:16px 18px}.kpi b{display:block;font-size:2rem;letter-spacing:-.03em;line-height:1.1}.kpi span{color:var(--mut);font-size:13.5px}
.kpi.bad b{color:var(--bad)}.kpi.good b{color:var(--ok)}
.chips{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0}.chip{border:1px solid var(--line);background:var(--card);color:var(--mut);border-radius:99px;padding:5px 13px;font:600 13px system-ui;cursor:pointer}
.chip[aria-pressed=true]{color:var(--fg);border-color:var(--b);background:color-mix(in oklab,var(--b) 12%,var(--card))}
.tw{overflow-x:auto}table{border-collapse:separate;border-spacing:0;width:100%;font-size:14px}
th{position:sticky;top:0;text-align:left;color:var(--mut);font-weight:600;font-size:12px;letter-spacing:.05em;text-transform:uppercase;padding:10px 12px;border-bottom:1px solid var(--line);background:var(--card);white-space:nowrap}
td{padding:11px 12px;border-bottom:1px solid var(--line);white-space:nowrap;vertical-align:middle}tbody tr{transition:background .2s}tbody tr:hover,tbody tr.on{background:color-mix(in oklab,var(--b) 8%,transparent)}
td:first-child,th:first-child{position:sticky;left:0;background:var(--card);font-weight:600;z-index:1}
.st{display:inline-flex;align-items:center;gap:7px;font-weight:600;font-size:13px;padding:3px 10px 3px 8px;border-radius:99px;border:1px solid var(--line)}.st:before{content:"";width:8px;height:8px;border-radius:50%;background:currentColor}
.st.passed{color:var(--ok)}.st.failed{color:var(--bad)}.st.unstable,.st.running,.st.not_built{color:var(--warn)}
.cov{display:inline-flex;align-items:center;gap:9px;font-variant-numeric:tabular-nums}.cov .track{width:84px;height:8px}.cov.low .track i{background:var(--bad)}
.cov .track i{transform:scaleX(0);animation:fill .9s cubic-bezier(.2,.8,.2,1) .15s forwards;width:var(--p)}@keyframes fill{to{transform:none}}
.probs{display:grid;gap:10px;padding:0;list-style:none;margin:12px 0 0}.probs li{display:flex;gap:12px;align-items:baseline;padding:12px 14px;border:1px solid var(--line);border-left:3px solid var(--bad);border-radius:10px;background:var(--card)}
.probs .m{font:600 12px ui-monospace,monospace;background:var(--card2);padding:2px 8px;border-radius:7px;border:1px solid var(--line)}
.okbox{padding:14px 16px;border:1px solid var(--line);border-left:3px solid var(--ok);border-radius:10px;background:var(--card);color:var(--ok);font-weight:600}
.two{display:grid;grid-template-columns:1fr 1fr;gap:14px}@media(max-width:720px){.two{grid-template-columns:1fr}}
.live{padding:22px;text-decoration:none;display:block;transition:transform .25s,box-shadow .25s,border-color .25s}.live:hover{transform:translateY(-4px);box-shadow:0 16px 40px var(--glow);border-color:var(--b)}
.live h3{margin:0 0 4px}.live p{margin:0;color:var(--mut);font-size:14.5px}.live .go{display:inline-block;margin-top:12px;font-weight:600;color:var(--b)}
footer{padding:36px 0 56px;color:var(--mut);font-size:14px;border-top:1px solid var(--line)}
.rv{opacity:0;transform:translateY(18px);transition:opacity .7s cubic-bezier(.2,.7,.2,1),transform .7s cubic-bezier(.2,.7,.2,1);transition-delay:var(--d,0s)}.rv.in{opacity:1;transform:none}
@media (prefers-reduced-motion:reduce){*,*:before,*:after{animation:none!important;transition:none!important}.rv{opacity:1;transform:none}html{scroll-behavior:auto}.cov .track i{transform:none}.progress{display:none}}
.noscript .rv{opacity:1;transform:none}
"""

NODE_W, NODE_H, COL_GAP, ROW_GAP = 150, 50, 92, 18

ICONS = {
    "order": '<path d="M4 6h10M4 12h14M4 18h8"/><path d="m17 5 3 3-3 3"/>',
    "rebuild": '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/>',
    "cov": '<path d="M4 20V9m6 11V4m6 16v-8m4 8H2"/>',
    "static": '<path d="M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6z"/><path d="m9 12 2 2 4-4"/>',
    "perf": '<path d="M3 17l5-5 4 4 8-9"/><path d="M14 7h6v6"/>',
    "lic": '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 8h8M8 12h8M8 16h5"/>',
    "db": '<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v6c0 1.7 3.6 3 8 3s8-1.3 8-3V6"/><path d="M4 12v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>',
    "tag": '<path d="M3 12V4h8l10 10-8 8z"/><circle cx="7.5" cy="8.5" r="1.3"/>',
    "tests": '<path d="M9 3h6M10 3v6l-5 9a2 2 0 0 0 1.8 3h10.4a2 2 0 0 0 1.8-3l-5-9V3"/>',
    "size": '<rect x="3" y="7" width="18" height="10" rx="2"/><path d="M7 11v2m3-2v2m3-2v2m3-2v2"/>',
    "bench": '<circle cx="12" cy="13" r="8"/><path d="M12 13l4-4M10 3h4"/>',
}


def icon(name: str) -> str:
    return f'<span class="ico"><svg viewBox="0 0 24 24" aria-hidden="true">{ICONS[name]}</svg></span>'


def graph_svg(nodes: list[dict]) -> str:
    """nodes: [{name, level, deps, status, sub}] -> one SVG. Columns are build levels."""
    by_level: dict[int, list[dict]] = {}
    for n in nodes:
        by_level.setdefault(n["level"], []).append(n)
    pos: dict[str, tuple[int, int]] = {}
    top = 30
    max_rows = max(len(v) for v in by_level.values()) if by_level else 1
    for lv, items in sorted(by_level.items()):
        for i, n in enumerate(sorted(items, key=lambda x: x["name"])):
            pad = (max_rows - len(items)) * (NODE_H + ROW_GAP) // 2
            pos[n["name"]] = (lv * (NODE_W + COL_GAP) + 4, top + pad + i * (NODE_H + ROW_GAP))
    width = (max(by_level) + 1) * (NODE_W + COL_GAP) - COL_GAP + 8 if by_level else 100
    height = top + max_rows * (NODE_H + ROW_GAP) - ROW_GAP + 8
    out = [f'<svg class="g" viewBox="0 0 {width} {height}" role="group" aria-label="Module dependency graph. Select a module to see what it forces you to rebuild.">']
    for lv in sorted(by_level):
        out.append(f'<text class="lv" x="{lv * (NODE_W + COL_GAP) + 4}" y="14">level {lv}</text>')
    for n in nodes:
        for d in n["deps"]:
            x1, y1 = pos[d][0] + NODE_W, pos[d][1] + NODE_H // 2
            x2, y2 = pos[n["name"]][0], pos[n["name"]][1] + NODE_H // 2
            mx = (x1 + x2) / 2
            out.append(f'<path class="edge" data-from="{escape(d, quote=True)}" data-to="{escape(n["name"], quote=True)}" d="M{x1} {y1} C{mx} {y1} {mx} {y2} {x2} {y2}"/>')
    for n in nodes:
        x, y = pos[n["name"]]
        nm = escape(n["name"], quote=True)
        out.append(
            f'<g class="node s-{escape(n["status"], quote=True)}" data-m="{nm}" tabindex="0" role="button" aria-label="{nm}, {escape(n["status"])}">'
            f'<rect x="{x}" y="{y}" width="{NODE_W}" height="{NODE_H}" rx="11"/><circle cx="{x + 16}" cy="{y + 18}" r="4.5"/>'
            f'<text x="{x + 29}" y="{y + 22}">{escape(n["name"])}</text><text class="t2" x="{x + 29}" y="{y + 39}">{escape(n["sub"])}</text></g>'
        )
    out.append("</svg>")
    return "".join(out)


# Shared behaviour. The page defines window.BB = {rebuild:{module:[modules in build order]}, dur:{module:seconds}}.
JS = r"""
(function(){var d=document,h=d.documentElement;
var T=localStorage.getItem("bb-theme");if(T)h.dataset.theme=T;
var tb=d.getElementById("theme");if(tb)tb.addEventListener("click",function(){var cur=h.dataset.theme||(matchMedia("(prefers-color-scheme:dark)").matches?"dark":"light");var n=cur==="dark"?"light":"dark";h.dataset.theme=n;try{localStorage.setItem("bb-theme",n)}catch(e){}});
var pb=d.querySelector(".progress");if(pb&&!CSS.supports("animation-timeline:scroll()")){var t=0;addEventListener("scroll",function(){if(!t){t=1;requestAnimationFrame(function(){var m=h.scrollHeight-innerHeight;pb.style.transform="scaleX("+(m>0?Math.min(1,scrollY/m):0)+")";t=0})}},{passive:true})}
var io="IntersectionObserver" in window?new IntersectionObserver(function(es){es.forEach(function(e){if(e.isIntersecting){e.target.classList.add("in");io.unobserve(e.target)}})},{threshold:.08,rootMargin:"0px 0px -5% 0px"}):null;
d.querySelectorAll(".rv").forEach(function(e,i){e.style.setProperty("--d",(i%4)*.07+"s");io?io.observe(e):e.classList.add("in")});
d.querySelectorAll("[data-copy]").forEach(function(b){b.addEventListener("click",function(){var s=b.dataset.copy;(navigator.clipboard?navigator.clipboard.writeText(s):Promise.reject()).then(function(){b.textContent="Copied"},function(){b.textContent="Select and copy"});setTimeout(function(){b.textContent="Copy"},1600)})});
d.querySelectorAll(".tile").forEach(function(t){t.addEventListener("pointermove",function(e){var r=t.getBoundingClientRect();t.style.setProperty("--mx",e.clientX-r.left+"px");t.style.setProperty("--my",e.clientY-r.top+"px")})});
d.querySelectorAll("[data-count]").forEach(function(el){var to=parseFloat(el.dataset.count),suf=el.dataset.suffix||"",dec=(el.dataset.count.split(".")[1]||"").length;if(matchMedia("(prefers-reduced-motion:reduce)").matches)return;var t0=null;function f(t){if(!t0)t0=t;var p=Math.min(1,(t-t0)/900),e=1-Math.pow(1-p,3);el.textContent=(to*e).toFixed(dec)+suf;if(p<1)requestAnimationFrame(f)}requestAnimationFrame(f)});
var svg=d.querySelector("svg.g"),B=window.BB;
if(svg&&B){var nodes=[].slice.call(svg.querySelectorAll(".node")),edges=[].slice.call(svg.querySelectorAll(".edge")),rd=d.getElementById("readout"),cmp=d.getElementById("cmp");
var total=Object.keys(B.dur).reduce(function(s,k){return s+(B.dur[k]||0)},0);
function sel(m){var set=m?B.rebuild[m]:null;svg.classList.toggle("sel",!!m);
nodes.forEach(function(n){var on=set&&set.indexOf(n.dataset.m)>-1;n.classList.toggle("hit",!!on);n.classList.toggle("src",n.dataset.m===m)});
edges.forEach(function(e){e.classList.toggle("hit",!!(set&&set.indexOf(e.dataset.from)>-1&&set.indexOf(e.dataset.to)>-1))});
d.querySelectorAll("tbody tr[data-m]").forEach(function(r){r.classList.toggle("on",r.dataset.m===m)});
if(rd){if(!m){rd.innerHTML="Select a module. Everything that depends on it, directly or not, lights up in build order."}else{var s=set.reduce(function(a,k){return a+(B.dur[k]||0)},0);rd.innerHTML="Change <b>"+m+"</b> and rebuild <b>"+set.length+" of "+nodes.length+"</b>: <span class=mono>"+set.join(" \u2192 ")+"</span>"}}
if(cmp&&total){var w=m?set.reduce(function(a,k){return a+(B.dur[k]||0)},0):0;cmp.querySelector(".a i").style.setProperty("--w",1);cmp.querySelector(".b i").style.setProperty("--w",(w/total).toFixed(3));cmp.querySelector(".a .n").textContent=total+"s";cmp.querySelector(".b .n").textContent=m?w+"s":"";cmp.querySelector(".b .lab").textContent=m?"After changing "+m:"Pick a module"}}
nodes.forEach(function(n){n.addEventListener("click",function(){sel(svg.classList.contains("sel")&&n.classList.contains("src")?null:n.dataset.m)});n.addEventListener("keydown",function(e){if(e.key==="Enter"||e.key===" "){e.preventDefault();n.dispatchEvent(new Event("click"))}})});
d.querySelectorAll("tbody tr[data-m]").forEach(function(r){r.addEventListener("click",function(){sel(r.dataset.m)})});
if(B.start)sel(B.start)}
d.querySelectorAll(".chips").forEach(function(g){g.querySelectorAll(".chip").forEach(function(c){c.addEventListener("click",function(){g.querySelectorAll(".chip").forEach(function(x){x.setAttribute("aria-pressed",x===c)});var k=c.dataset.f;d.querySelectorAll("tbody tr[data-m]").forEach(function(r){r.hidden=k!=="all"&&r.dataset[k]!=="1"})})})});
})();
"""
