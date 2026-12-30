import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from build_board.cli import main

EX = Path(__file__).resolve().parent.parent / "examples" / "networking"
REC = EX / "recorded"


def run(tmp_path, change=None):
    out = tmp_path / "out"
    shutil.copytree(REC, out)
    if change:
        change(out)
    subprocess.run([sys.executable, str(EX / "adapt.py"), str(out), "v0.1.0"], check=True)
    return main(["check", str(out / "networking.json")])


def edit(name, fn):
    def change(out):
        doc = json.loads((out / name).read_text())
        fn(doc)
        (out / name).write_text(json.dumps(doc))
    return change


def test_recorded_run_passes(tmp_path):
    assert run(tmp_path) == 0


def test_adapter_reproduces_the_recorded_manifest(tmp_path):
    run(tmp_path)
    assert json.loads((tmp_path / "out" / "networking.json").read_text()) == json.loads((REC / "networking.json").read_text())


@pytest.mark.parametrize("change, message", [
    (edit("scenarios.json", lambda d: d["scenarios"][0].update(status="fail")), "test(s) failed"),
    (edit("qemu.json", lambda d: d["tests"][0].update(status="fail")), "test(s) failed"),
    (lambda o: (o / "status" / "sanitizers").write_text("failed\n"), "sanitizers"),
    (lambda o: (o / "status" / "arm64").unlink(), "arm64: build failed"),
    (lambda o: (o / "qemu.json").unlink(), "driver"),
    (edit("bench.json", lambda d: d["results"]["tcp_echo_us"].update(p50=900.0)), "over baseline"),
    (lambda o: (o / "src" / "netio" / "net.cpp").write_text("int x;\n"), "SPDX"),
])
def test_each_kind_of_breakage_fails_the_board(tmp_path, capsys, change, message):
    assert run(tmp_path, change) == 1
    out = capsys.readouterr()
    assert message in out.out + out.err
