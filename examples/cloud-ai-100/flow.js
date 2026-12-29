// Replays the recorded runs. Every step, label and result comes from results-*.json, only the timing is made up.
(function () {
  var RUNS = JSON.parse(document.getElementById("runs").textContent), fx = document.getElementById("fx"), $ = function (s) { return fx.querySelector(s) };
  var still = matchMedia("(prefers-reduced-motion:reduce)").matches, stage = $(".fxs"), q = $(".q"), box = $(".fxb"), say = $(".say"), line = $(".gl"), beams = $(".beams"), log = $(".log"), bar = $(".meter i"), left = $("#left"), right = $("#right");
  var picks = [].slice.call(fx.querySelectorAll(".chip")), pauseBtn = $("#pause"), live = [], held = false, seen = false, turn = 0, cur = 0, auto = true, ease = "cubic-bezier(.3,.8,.25,1)";

  function anim(el, frames, ms, more) {
    var a = el.animate(frames, Object.assign({ duration: ms, easing: ease }, more)); live.push(a);
    if (held || !seen) a.pause();
    return a.finished.finally(function () { live.splice(live.indexOf(a), 1) });
  }
  function wait(ms) { return anim(say, [{}, {}], ms) }
  function sync() { var stop = held || !seen; live.forEach(function (a) { stop ? a.pause() : a.play() }); fx.classList.toggle("paused", stop) }
  function at(el) { var a = el.getBoundingClientRect(), b = stage.getBoundingClientRect(); return { x: a.left - b.left + a.width / 2, y: a.top - b.top + a.height / 2 } }
  function fly(from, to, cls, text) {
    var a = at(from), b = at(to), g = document.createElement("b"); g.className = "tok ghost " + cls; g.textContent = text; stage.appendChild(g);
    var path = "M" + a.x + "," + a.y + " Q" + (a.x + b.x) / 2 + "," + (Math.min(a.y, b.y) - 46) + " " + b.x + "," + b.y;
    g.style.left = g.style.top = 0; g.style.offsetPath = 'path("' + path + '")'; g.style.offsetRotate = "0deg";
    var beam = document.createElementNS("http://www.w3.org/2000/svg", "path"); beam.setAttribute("d", path); beam.setAttribute("pathLength", 1); beams.append(beam);
    anim(beam, [{ strokeDasharray: "0 1", opacity: 1 }, { strokeDasharray: "1 0", opacity: .9, offset: .55 }, { strokeDasharray: "1 0", opacity: 0 }], 1300).finally(function () { beam.remove() }).catch(function () { });
    return anim(g, [{ offsetDistance: "0%", scale: 1 }, { offsetDistance: "50%", scale: 1.16 }, { offsetDistance: "100%", scale: 1 }], 720).finally(function () { g.remove() });
  }
  function burst(el, colors) {
    var c = at(el);
    for (var i = 0; i < 18; i++) (function (i) {
      var s = document.createElement("i"), r = i / 18 * 6.283, d = 38 + i % 3 * 20; s.className = "spark"; s.style.background = colors[i % colors.length]; s.style.left = c.x - 3 + "px"; s.style.top = c.y - 3 + "px"; stage.appendChild(s);
      anim(s, [{ transform: "none", opacity: 1 }, { transform: "translate(" + Math.cos(r) * d + "px," + Math.sin(r) * d + "px) scale(.2)", opacity: 0 }], 800).finally(function () { s.remove() }).catch(function () { });
    })(i);
  }
  function slot(el, cls, text) { el.className = "tok " + (cls || "off"); el.textContent = text || "·" }
  function tell(kind, head, rest) { say.textContent = ""; var b = document.createElement("b"); b.className = kind; b.textContent = head; say.append(b, rest ? " " + rest : ""); box.classList.remove("ok", "no", "un"); if (kind) box.classList.add(kind) }
  function golden(run, n) { [].forEach.call(line.children, function (li, i) { li.className = (i <= n ? "on" : "") + (i === n ? " now" : "") }); line.style.setProperty("--p", run.golden.length > 1 ? Math.max(n, 0) / (run.golden.length - 1) : 0) }
  function setup(run) {
    q.textContent = line.textContent = log.textContent = ""; beams.querySelectorAll("path").forEach(function (p) { p.remove() }); empty(); line.style.setProperty("--n", run.golden.length);
    run.queue.forEach(function (id) { var b = document.createElement("b"); b.className = "tok pr"; b.textContent = id; q.append(b) });
    run.golden.forEach(function (from, i) { var li = document.createElement("li"), b = document.createElement("button"); b.textContent = "G" + i; b.setAttribute("aria-label", "Replay how G" + i + " was made, " + from); b.onclick = function () { auto = false; hold(false); show(cur, i) }; li.append(b, from); line.append(li) });
    slot(left); slot(right); golden(run, -1); tell("", "");
  }
  function chip(id) { return [].find.call(q.children, function (b) { return b.textContent === id }) }
  function test(ms) { anim($(".scan"), [{ opacity: 1, transform: "translateX(-100%)" }, { opacity: 1, transform: "translateX(270%)" }], ms / 2, { iterations: 2, easing: "linear" }).catch(function () { }); return anim(bar, [{ transform: "scaleX(0)" }, { transform: "scaleX(1)" }], ms, { easing: "ease-in-out", fill: "forwards" }) }
  function empty() { bar.getAnimations().forEach(function (a) { a.cancel() }) }
  function note(kind, text, quiet) {
    var li = document.createElement("li"); li.className = kind; li.textContent = text; log.prepend(li);
    if (!quiet) anim(li, [{ opacity: 0, transform: "translateY(-10px)" }, { opacity: 1, transform: "none" }], 280).catch(function () { });
  }
  function result(s) { return s.kind === "no" ? "G" + s.on + " + " + s.id + " rejected, golden stays G" + s.on : "G" + s.on + " + " + s.id + (s.kind === "un" ? " merged, not tested here, now G" : " passed, now G") + s.to }
  function start(run, quiet) { if (run.broken) note("no", "main does not build on Ubuntu " + run.os, quiet); note("ok", run.broken ? run.fix + " fixes the build, now G0" : "main passed, now G0", quiet) }
  function shake() { return anim(box, [0, -9, 8, -6, 4, 0].map(function (x) { return { transform: "translateX(" + x + "px)" } }), 460) }

  // from: the golden to replay. Everything before it is filled in as already done.
  async function play(run, from) {
    setup(run); var first = run.steps.findIndex(function (s) { return s.to === from && s.kind !== "no" });
    if (from > 0 && first >= 0) {
      if (run.broken) chip(run.fix).classList.add("used");
      start(run, true); run.steps.slice(0, first).forEach(function (s) { note(s.kind, result(s), true); chip(s.id).classList.add("used") }); golden(run, run.steps[first].on);
    } else { first = 0; await opening(run) }
    await steps(run, first); end(run);
  }
  async function opening(run) {
    await wait(500);
    slot(left, "", "main"); left.className = "tok"; tell("", "Testing main", "on Ubuntu " + run.os); await test(1300);
    if (run.broken) {
      tell("no", "main does not build here."); await shake(); await wait(1100);
      await fly(chip(run.fix), right, "pr", run.fix); chip(run.fix).classList.add("used"); slot(right, "pr", run.fix); empty(); tell("", "Testing", run.fix + ", the build fix"); await test(1300);
    }
    tell("ok", "Test passed.", "G0 is golden"); golden(run, 0); burst(line.children[0].firstChild, ["#f5b84a", "#10b981"]); start(run); await wait(900);
  }
  async function steps(run, first) {
    for (var i = first; i < run.steps.length; i++) {
      var s = run.steps[i], c = chip(s.id), g = line.children[s.on].firstChild;
      slot(left); slot(right); empty(); tell("", "Staging", "G" + s.on + " + " + s.id);
      c.classList.add("used");
      await Promise.all([fly(g, left, "go", "G" + s.on).then(function () { slot(left, "go", "G" + s.on) }), fly(c, right, "pr", s.id).then(function () { slot(right, "pr", s.id) })]);
      if (s.kind !== "un") { tell("", "Testing", "G" + s.on + " + " + s.id + ". " + s.title); await test(1500) } else await wait(500);
      if (s.kind === "no") { tell("no", "Check-in rejected.", "Golden stays G" + s.on); note("no", result(s)); await shake(); await wait(1000); continue }
      tell(s.kind, s.kind === "un" ? "Merged, not tested here." : "Test passed.", "The new golden is G" + s.to); note(s.kind, result(s));
      await fly(box, line.children[s.to].firstChild, "go", "G" + s.to); golden(run, s.to); burst(line.children[s.to].firstChild, ["#f5b84a", "#10b981", "#06b6d4", "#8b5cf6"]); await wait(1000);
    }
  }
  function end(run) {
    setup(run); [].forEach.call(q.children, function (b) { b.classList.add("used") });
    start(run, true); run.steps.forEach(function (s) { note(s.kind, result(s), true) });
    var n = run.golden.length - 1; golden(run, n); slot(left, "go", "G" + n); tell("ok", "Done.", "Golden is G" + n + ", and it is on the release branch");
  }
  function show(i, from) {
    var mine = ++turn; cur = i; live.slice().forEach(function (a) { a.cancel() });
    picks.forEach(function (b, k) { b.setAttribute("aria-pressed", String(k === i)) });
    if (still) return end(RUNS[i]);
    play(RUNS[i], from).then(function () { return wait(2600) }).then(function () { if (mine === turn && auto && i + 1 < RUNS.length) show(i + 1) }).catch(function (e) { if (e.name !== "AbortError") { console.error(e); if (mine === turn) end(RUNS[i]) } });
  }
  function hold(v) { held = v; pauseBtn.textContent = v ? "\u25B6" : "\u275A\u275A"; pauseBtn.setAttribute("aria-label", v ? "Play" : "Pause"); sync() }
  picks.forEach(function (b, i) { b.onclick = function () { auto = false; hold(false); show(i) } });
  pauseBtn.onclick = function () { hold(!held) }; $("#again").onclick = function () { hold(false); show(cur) };
  if (still) pauseBtn.hidden = $("#again").hidden = true;
  fx.hidden = false; show(0);
  new IntersectionObserver(function (es) { seen = es[es.length - 1].isIntersecting; sync() }, { threshold: .15 }).observe(fx);

  // sections below the fold slide in, anything already on screen is left alone
  if (!still) {
    var io = new IntersectionObserver(function (es) { es.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target) } }) }, { rootMargin: "0px 0px -8% 0px" });
    document.querySelectorAll(".run h2,.run>p,.run h3,.run .card,.run li").forEach(function (el, i) { if (el.getBoundingClientRect().top > innerHeight) { el.style.setProperty("--d", i % 4 * .06 + "s"); el.classList.add("rv"); io.observe(el) } });
  }
})();
