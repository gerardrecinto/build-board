import importlib.util
import json
import re
import subprocess
from pathlib import Path

spec = importlib.util.spec_from_file_location("replay", Path(__file__).parent.parent / "examples" / "cloud-ai-100" / "replay.py")
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)

# stands in for the compile: the build works when there is no file called "broken", and needs "fixed" when NEEDS_FIX exists
BUILD = """
import pathlib, sys
p = pathlib.Path
if p("broken").exists() or (p("needs-fix").exists() and not p("fixed").exists()):
    sys.exit("error: does not compile")
"""


def git(repo, *args):
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    return subprocess.run(["git", *who, *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def make(tmp_path, base_files, changes):
    sdk = tmp_path / "sdk"
    sdk.mkdir()
    git(sdk, "init", "-q", "-b", "main")
    for name in ["readme", *base_files]:
        (sdk / name).write_text("x")
    git(sdk, "add", ".")
    git(sdk, "commit", "-qm", "base")
    base = git(sdk, "rev-parse", "HEAD")
    pulls = []
    for number, name in changes:
        git(sdk, "checkout", "-qb", f"p{number}", "main")
        (sdk / name).write_text("x")
        git(sdk, "add", ".")
        git(sdk, "commit", "-qm", name)
        pulls.append({"number": number, "title": name, "state": "open, not merged", "head": git(sdk, "rev-parse", "HEAD"), "url": "u"})
    git(sdk, "checkout", "-q", "--detach", base)
    (tmp_path / "build.py").write_text(BUILD)
    return base, pulls, ["{python}", str(tmp_path / "build.py")]


def test_a_bad_pull_request_is_rejected_and_golden_moves_past_it(tmp_path):
    base, pulls, build = make(tmp_path, [], [(19, "a"), (11, "broken"), (13, "b")])
    r = replay.replay(tmp_path, pulls, "22.04", build, base)
    assert [o["status"] for o in r["outcomes"]] == ["shipped", "rejected", "shipped"]
    assert r["base_error"] == "" and [g["added"] for g in r["releases"]] == [[], ["PR19"], ["PR13"]]
    ok, bad, last = r["outcomes"]
    assert bad["tested_on"] == ok["golden"] == bad["golden"] == last["tested_on"]
    assert git(tmp_path / "sdk", "rev-parse", "golden") == r["releases"][-1]["commit"]


def test_when_main_does_not_build_golden_starts_from_the_build_fix(tmp_path):
    base, pulls, build = make(tmp_path, ["needs-fix"], [(19, "fixed"), (11, "a")])
    r = replay.replay(tmp_path, pulls, "24.04", build, base)
    assert "does not compile" in r["base_error"]
    assert [(o["id"], o["status"]) for o in r["outcomes"]] == [("PR11", "shipped")]


def test_the_page_shows_review_status_and_says_what_is_simulated(tmp_path):
    base, pulls, build = make(tmp_path, [], [(19, "a")])
    r = replay.replay(tmp_path, pulls, "22.04", build, base)
    page = replay.render([r])
    assert "open, not merged" in page and "no accelerator card" in page and "not a Qualcomm pipeline" in page


def test_a_pull_request_that_cannot_be_tested_is_not_called_passed(tmp_path):
    base, pulls, build = make(tmp_path, [], [(28, "a"), (30, "b")])
    r = replay.replay(tmp_path, pulls, "24.04", build, base)
    r["sdk"] = "cloud-ai-sdk"
    page = replay.render([r])
    assert page.count("test passed, in golden") == 1 and page.count("in golden, not tested here") == 1
    assert "github.com/qualcomm/cloud-ai-sdk/pull/30/commits" in page


def test_the_animation_shows_the_recorded_steps_and_nothing_else(tmp_path):
    base, pulls, build = make(tmp_path, [], [(19, "a"), (11, "broken"), (13, "b")])
    r = replay.replay(tmp_path, pulls, "22.04", build, base)
    r["pulls"][0]["title"] = "</script><b>x"
    data = re.search(r'id="runs">(.*?)</script>', replay.render([r]), re.S).group(1)
    run = json.loads(data)[0]
    assert [(s["id"], s["on"], s["to"], s["kind"]) for s in run["steps"]] == [("#19", 0, 1, "ok"), ("#11", 1, 1, "no"), ("#13", 1, 2, "ok")]
    assert run["golden"] == ["main", "+ #19", "+ #13"] and run["steps"][0]["title"] == "</script><b>x"
