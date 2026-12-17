import json
from pathlib import Path

import pytest

from build_board import coverage, graph, manifest, report
from build_board.cli import main

EX = Path(__file__).resolve().parent.parent / "examples"


def test_levels_group_parallel_work():
    deps = {"a": [], "b": ["a"], "c": ["a"], "d": ["b", "c"]}
    assert graph.levels(deps) == [["a"], ["b", "c"], ["d"]]
    assert graph.order(deps) == ["a", "b", "c", "d"]


def test_cycle_is_named():
    with pytest.raises(graph.GraphError, match="a -> b -> a"):
        graph.levels({"a": ["b"], "b": ["a"]})


def test_unknown_and_self_dependency():
    with pytest.raises(graph.GraphError, match="not a module"):
        graph.levels({"a": ["zzz"]})
    with pytest.raises(graph.GraphError, match="itself"):
        graph.levels({"a": ["a"]})


def test_affected_follows_indirect_users_and_leaves_the_rest():
    deps = {"a": [], "b": ["a"], "c": [], "d": ["b"]}
    assert graph.affected(deps, ["b"]) == ["b", "d"]
    assert graph.affected(deps, ["c"]) == ["c"]
    with pytest.raises(graph.GraphError, match="unknown module"):
        graph.affected(deps, ["nope"])


def test_cobertura_and_lcov_agree_with_known_values():
    assert coverage.read(str(EX / "coverage/hal.xml")) == (18, 20)
    assert coverage.read(str(EX / "coverage/profiler.info")) == (30, 50)
    assert coverage.pct(0, 0) is None


def test_coverage_rejects_garbage_and_bad_xml(tmp_path):
    bad = tmp_path / "x.txt"
    bad.write_text("hello")
    with pytest.raises(coverage.CoverageError):
        coverage.read(str(bad))
    xml = tmp_path / "x.xml"
    xml.write_text("<coverage><unclosed>")
    with pytest.raises(coverage.CoverageError, match="invalid XML"):
        coverage.read(str(xml))


def test_total_coverage_sums_lines_not_percentages():
    b = manifest.build(manifest.load(str(EX / "modules.json")), str(EX))
    assert b.total_cov == round((16 + 18 + 43 + 30 + 9) * 100 / (20 + 20 + 50 + 50 + 10), 1)


def test_bad_example_reports_every_planted_problem():
    b = manifest.build(manifest.load(str(EX / "modules.json")), str(EX))
    text = "\n".join(b.problems)
    for needle in ["profiler: coverage 60.0%", "pins v0.9.0 but the module is tagged v0.9.1", "profiler: build failed", "sdk_tools: passed, but its dependency profiler"]:
        assert needle in text
    assert len(b.problems) == 4


def test_good_example_is_clean():
    assert manifest.build(manifest.load(str(EX / "modules_ok.json")), str(EX)).problems == []


def test_non_semver_tag_and_unknown_status_and_missing_report(tmp_path):
    data = {"modules": {"a": {"tag": "latest", "coverage": "nope.xml", "build": {"status": "great"}}}}
    probs = "\n".join(manifest.build(data, str(tmp_path)).problems)
    assert "not semver" in probs and "unknown build status" in probs and "nope.xml" in probs


def test_sdk_pin_for_a_missing_module():
    data = {"sdk": {"tag": "x", "modules": {"ghost": "v1.0.0"}}, "modules": {"a": {}}}
    assert any("ghost" in p for p in manifest.build(data).problems)


def test_min_coverage_override():
    b = manifest.build(manifest.load(str(EX / "modules.json")), str(EX), min_coverage=50)
    assert not any("coverage" in p and "below" in p for p in b.problems)


def test_html_escapes_module_names():
    data = {"modules": {"<script>alert(1)</script>": {}}}
    html = report.render(manifest.build(data))
    assert "<script>alert" not in html and "&lt;script&gt;" in html


def test_cli_exit_codes_and_output(tmp_path, capsys):
    assert main(["check", str(EX / "modules_ok.json")]) == 0
    assert main(["check", str(EX / "modules.json")]) == 1
    assert main(["check", str(EX / "modules.json"), "--min-coverage", "50"]) == 1  # still failed build
    assert main(["plan", str(EX / "modules.json"), "--changed", "hal"]) == 0
    assert capsys.readouterr().out.count("\n") > 3
    assert main(["report", str(EX / "modules.json"), "--out", str(tmp_path)]) == 0
    assert "profiler" in (tmp_path / "index.html").read_text()


def test_cli_reports_a_cycle_without_a_traceback(tmp_path, capsys):
    f = tmp_path / "m.json"
    f.write_text(json.dumps({"modules": {"a": {"deps": ["b"]}, "b": {"deps": ["a"]}}}))
    assert main(["plan", str(f)]) == 2
    assert "cycle" in capsys.readouterr().err


ACC = EX / "accel"


def test_static_counts_levels_and_skips_suppressed():
    from build_board import static
    assert static.read(str(ACC / "static/firmware_sdk.sarif")) == {"error": 0, "warning": 3, "note": 0}
    assert static.read(str(ACC / "static/compiler.sarif"))["error"] == 2


def test_static_rejects_non_sarif(tmp_path):
    from build_board import static
    f = tmp_path / "x.sarif"
    f.write_text("{}")
    with pytest.raises(static.StaticError, match="not a SARIF"):
        static.read(str(f))


def test_perf_regression_thresholds():
    from build_board import perf
    base = perf.read(str(ACC / "perf/baseline.json"))
    assert perf.compare(perf.read(str(ACC / "perf/runtime.json")), base, 10) == []
    assert len(perf.compare(perf.read(str(ACC / "perf/runtime_slow.json")), base, 10)) == 3
    assert perf.compare(perf.read(str(ACC / "perf/runtime_slow.json")), base, 25) == []


def test_perf_missing_model_is_flagged():
    from build_board import perf
    base = {("m", "onnx"): {"p50_ms": 1.0, "p95_ms": 2.0, "throughput": 10.0}}
    assert "not measured" in perf.compare({}, base, 10)[0]


def test_accel_example_flags_each_planted_problem():
    b = manifest.build(manifest.load(str(ACC / "accel.json")), str(ACC))
    text = "\n".join(b.problems)
    assert "compiler: 2 static analysis error(s)" in text
    assert "GPL-3.0-only is not in allowed_licenses" in text
    assert text.count("bert-base on onnx") == 3
    assert len(b.problems) == 5
    assert manifest.build(manifest.load(str(ACC / "accel_ok.json")), str(ACC)).problems == []


def test_missing_license_is_a_problem_only_when_an_allowlist_exists():
    data = {"allowed_licenses": ["MIT"], "modules": {"a": {}}}
    assert any("no license declared" in p for p in manifest.build(data).problems)
    assert manifest.build({"modules": {"a": {}}}).problems == []


def test_record_and_history_roundtrip(tmp_path):
    from build_board import store
    db = store.connect(str(tmp_path / "b.db"))
    board = manifest.build(manifest.load(str(ACC / "accel.json")), str(ACC))
    store.record(db, board)
    store.record(db, manifest.build(manifest.load(str(ACC / "accel_ok.json")), str(ACC)))
    snap = store.latest(db)
    assert snap["problems"] == 0 and len(snap["modules"]) == 4
    assert [h["id"] for h in store.history(db, "runtime")] == [2, 1]
    assert store.history(db, "nope") == []


def test_rest_api_serves_latest_history_and_errors(tmp_path):
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer
    from build_board import store
    path = str(tmp_path / "b.db")
    db = store.connect(path)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), store.make_handler(path))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def get(p):
        try:
            with urllib.request.urlopen(base + p) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    try:
        assert get("/api/latest")[0] == 404
        store.record(db, manifest.build(manifest.load(str(ACC / "accel.json")), str(ACC)))
        code, body = get("/api/latest")
        assert code == 200 and body["problems"] == 5
        assert get("/api/history?module=runtime")[1][0]["status"] == "passed"
        assert get("/api/history")[0] == 400
        assert get("/api/health") == (200, {"ok": True})
        assert get("/nope")[0] == 404
    finally:
        srv.shutdown()


def test_cli_record(tmp_path, capsys):
    db = tmp_path / "b.db"
    assert main(["record", str(ACC / "accel.json"), "--db", str(db)]) == 0
    assert "recorded snapshot 1" in capsys.readouterr().out


def test_site_page_matches_the_tool():
    """site/index.html is generated from real runs. If this fails: python tools/gen_site.py"""
    import subprocess
    import sys

    root = EX.parent
    r = subprocess.run([sys.executable, str(root / "tools" / "gen_site.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_board_page_has_graph_and_data_for_every_module():
    b = manifest.build(manifest.load(str(EX / "modules.json")), str(EX))
    html = report.render(b)
    assert html.count('class="node ') == len(b.rows)
    assert '"rebuild"' in html and "hal" in html
