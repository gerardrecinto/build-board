import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from build_board import bench, licenses, manifest, size, static, tests_xml
from build_board.cli import main

EX = Path(__file__).resolve().parent.parent / "examples"


def test_static_reads_all_four_formats():
    f = EX / "static-formats"
    assert static.read(str(f / "klocwork.xml")) == {"error": 2, "warning": 0, "note": 1}  # the Ignore state is skipped
    assert static.read(str(f / "parasoft.xml")) == {"error": 1, "warning": 1, "note": 1}  # the suppressed one is skipped
    assert static.read(str(f / "report.sarif"))["error"] == 0
    assert sum(static.read(str(f / "cppcheck.xml")).values()) == 1


def test_static_rejects_unknown_xml(tmp_path):
    p = tmp_path / "x.xml"
    p.write_text("<other/>")
    with pytest.raises(static.StaticError):
        static.read(str(p))


def test_tests_xml_counts_cmocka_and_gtest_reports():
    fw = EX / "firmware"
    assert tests_xml.read(str(fw / "tests" / "comm_fw.xml")) == (10, 0, 0)
    assert tests_xml.read(str(fw / "tests" / "host_os_layer.xml"))[0] == 9
    assert tests_xml.read(str(fw / "tests_regressed" / "driver_if.xml")) == (5, 4, 0)


def test_tests_xml_counts_errors_and_skips(tmp_path):
    p = tmp_path / "j.xml"
    p.write_text('<testsuite><testcase name="a"/><testcase name="b"><error/></testcase><testcase name="c"><skipped/></testcase></testsuite>')
    assert tests_xml.read(str(p)) == (3, 1, 1)


def test_size_sums_objects_and_ignores_totals(tmp_path):
    p = tmp_path / "s.txt"
    p.write_text("   text\t   data\t    bss\t    dec\t    hex\tfilename\n 100\t 8\t 4\t 112\t 70\ta.o\n 50\t 0\t 16\t 66\t 42\tb.o\n 150\t 8\t 20\t 178\t b2\t(TOTALS)\n")
    sz = size.read(str(p))
    assert sz == {"text": 150, "data": 8, "bss": 20, "flash": 158, "ram": 28}
    assert size.check(sz, {"max_flash": 100}) == ["flash 158 B is over the 100 B budget"]
    assert size.check(sz, {"max_growth_pct": 10}, {"flash": 100, "ram": 28}) == ["flash grew 58.0% from 100 B to 158 B, limit 10%"]
    assert size.check(sz, {"max_flash": 200, "max_ram": 28}) == []


def test_size_rejects_a_file_with_no_size_output(tmp_path):
    p = tmp_path / "s.txt"
    p.write_text("nothing here\n")
    with pytest.raises(size.SizeError):
        size.read(str(p))


def test_license_scan_finds_ids_and_untagged(tmp_path):
    (tmp_path / "a.c").write_text("// SPDX-License-Identifier: Apache-2.0\nint a;\n")
    (tmp_path / "b.h").write_text("/* SPDX-License-Identifier: MIT */\n")
    (tmp_path / "c.py").write_text("print(1)\n")
    (tmp_path / "notes.txt").write_text("not source\n")
    assert licenses.scan(str(tmp_path)) == ({"Apache-2.0": 1, "MIT": 1}, 1)


def test_firmware_example_passes_and_regressed_example_fails(capsys):
    assert main(["check", str(EX / "firmware" / "firmware.json")]) == 0
    assert main(["check", str(EX / "firmware" / "firmware_regressed.json")]) == 1
    out = capsys.readouterr().out
    assert "driver_if: 4 of 5 test(s) failed" in out and "flash 778 B is over the 700 B budget" in out


def test_disallowed_spdx_and_missing_tags_are_problems(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.c").write_text("// SPDX-License-Identifier: GPL-3.0-only\n")
    (src / "b.c").write_text("int b;\n")
    data = {"allowed_licenses": ["Apache-2.0"], "require_spdx": True,
            "modules": {"m": {"license_scan": "src", "build": {"status": "passed"}}}}
    probs = manifest.build(data, str(tmp_path)).problems
    assert any("GPL-3.0-only" in p for p in probs) and any("no SPDX" in p for p in probs)


def test_bench_measures_and_merges_results(tmp_path, capsys):
    out = tmp_path / "perf.json"
    py = sys.executable
    assert main(["bench", "--model", "m1", "--framework", "f", "--runs", "5", "--warmup", "1", "--out", str(out), "--", py, "-c", "pass"]) == 0
    assert main(["bench", "--model", "m2", "--framework", "f", "--runs", "3", "--batch", "4", "--out", str(out), "--", py, "-c", "pass"]) == 0
    rows = json.loads(out.read_text())["results"]
    assert [r["model"] for r in rows] == ["m1", "m2"]
    assert all(r["p95_ms"] >= r["p50_ms"] > 0 and r["throughput"] > 0 for r in rows)
    assert "m1 on f" in capsys.readouterr().out


def test_bench_fails_on_a_failing_command_and_without_one(tmp_path, capsys):
    out = str(tmp_path / "p.json")
    with pytest.raises(bench.BenchError):
        bench.measure([sys.executable, "-c", "raise SystemExit(3)"], 2, 0, 1)
    assert main(["bench", "--model", "m", "--framework", "f", "--out", out]) == 2


def test_percentile_nearest_rank():
    xs = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]
    assert bench.percentile(xs, 50) == 5.0 and bench.percentile(xs, 95) == 10.0 and bench.percentile(xs, 0) == 1.0


def git(cwd, *a):
    subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e"})


def test_plan_since_maps_changed_files_to_modules(tmp_path, capsys):
    repo = tmp_path
    git(repo, "init", "-q", "-b", "main")
    for d in ("comm", "ctrl", "drv"):
        (repo / "components" / d).mkdir(parents=True)
        (repo / "components" / d / "f.c").write_text("1")
    m = {"modules": {"comm": {"deps": [], "path": "components/comm"}, "ctrl": {"deps": ["comm"], "path": "components/ctrl"},
                     "drv": {"deps": ["ctrl"], "path": "components/drv"}}}
    (repo / "m.json").write_text(json.dumps(m))
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    git(repo, "branch", "base")
    (repo / "components" / "ctrl" / "f.c").write_text("2")
    (repo / "README").write_text("outside any module")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "change")
    assert main(["plan", str(repo / "m.json"), "--since", "base"]) == 0
    cap = capsys.readouterr()
    assert cap.out.split() == ["ctrl", "drv"]
    assert "1 changed file(s) belong to no module path" in cap.err


def test_plan_since_needs_paths_and_a_repo(tmp_path, capsys):
    (tmp_path / "m.json").write_text(json.dumps({"modules": {"a": {"deps": []}}}))
    assert main(["plan", str(tmp_path / "m.json"), "--since", "HEAD"]) == 2
    assert "path" in capsys.readouterr().err


def _files_manifest(tmp_path):
    m = {"modules": {"driver": {"path": "components/driver", "deps": []},
                     "hal": {"path": "components/hal", "deps": ["driver"]},
                     "tools": {"path": "tools", "deps": []}}}
    (tmp_path / "m.json").write_text(json.dumps(m))
    return str(tmp_path / "m.json")


def test_plan_files_reads_a_changed_path_list(tmp_path, capsys):
    mf = _files_manifest(tmp_path)
    (tmp_path / "change.txt").write_text("components/driver/src/a.c\nREADME.md\n")
    assert main(["plan", mf, "--files", str(tmp_path / "change.txt")]) == 0
    cap = capsys.readouterr()
    assert cap.out.split() == ["driver", "hal"]  # hal depends on driver
    assert "1 changed file(s) belong to no module path" in cap.err


def test_plan_files_strips_a_perforce_depot_prefix(tmp_path, capsys):
    mf = _files_manifest(tmp_path)
    (tmp_path / "cl.txt").write_text("//depot/sdk/main/tools/run.py\n")
    assert main(["plan", mf, "--files", str(tmp_path / "cl.txt"), "--strip-prefix", "//depot/sdk/main/"]) == 0
    assert capsys.readouterr().out.split() == ["tools"]


def test_plan_files_reads_stdin(tmp_path, capsys, monkeypatch):
    import io
    mf = _files_manifest(tmp_path)
    monkeypatch.setattr(sys, "stdin", io.StringIO("components/hal/x.c\n"))
    assert main(["plan", mf, "--files", "-"]) == 0
    assert capsys.readouterr().out.split() == ["hal"]


def test_plan_files_needs_module_paths(tmp_path, capsys):
    (tmp_path / "m.json").write_text(json.dumps({"modules": {"a": {"deps": []}}}))
    (tmp_path / "c.txt").write_text("a.c\n")
    assert main(["plan", str(tmp_path / "m.json"), "--files", str(tmp_path / "c.txt")]) == 2
