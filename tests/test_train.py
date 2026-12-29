import itertools
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from build_board import store, train, train_page
from build_board.cli import main

DEMO = Path(__file__).resolve().parent.parent / "examples" / "train" / "make_demo.py"

# A repo "builds" when no word in its words.txt is on the ban list of any repo it can see.
BUILD = """
import json, os, sys, shutil
from pathlib import Path
deps = json.loads(os.environ["BB_DEPS"])
out = Path(os.environ["BB_OUT"])
words = set(Path("words.txt").read_text().split())
for d in deps.values():
    words |= set((Path(d) / "words.txt").read_text().split())
for bad in Path("bans.txt").read_text().splitlines():
    if bad and set(bad.split()) <= words:
        sys.exit("FAIL " + bad)
if "count" in os.environ.get("BB_TEST", ""):
    # one file per job, parallel appends to a shared file lose lines on Windows
    Path(os.environ["BB_COUNT"], f"{os.environ['BB_REPO']}.{os.getpid()}").touch()
once = os.environ.get("BB_FLAKY")
if once and not os.path.exists(once):
    open(once, "w").close()
    sys.exit("FAIL flaky")
shutil.copy("words.txt", out)
"""


def git(repo, *args):
    env = {**os.environ}
    for w in ("AUTHOR", "COMMITTER"):
        env.update({f"GIT_{w}_NAME": "T", f"GIT_{w}_EMAIL": "t@example.com", f"GIT_{w}_DATE": "2026-01-01T00:00:00Z"})
    return subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args], cwd=repo, env=env, check=True, capture_output=True, text=True).stdout


def make(tmp_path, repos, patches):
    """repos: name -> (deps, bans). patches: (id, repo, word), each adds one file line."""
    for name, (_deps, bans) in repos.items():
        d = tmp_path / name
        d.mkdir()
        (d / "build.py").write_text(BUILD)
        (d / "words.txt").write_text("")
        (d / "bans.txt").write_text("\n".join(bans))
        git(d, "init", "-q", "-b", "main")
        git(d, "add", ".")
        git(d, "commit", "-q", "-m", "first")
    for pid, repo, word in patches:
        d = tmp_path / repo
        git(d, "checkout", "-q", "-b", pid, "main")
        # one word per file section keeps independent patches from touching the same line
        (d / f"{pid}.txt").write_text(word)
        (d / "build.py").write_text(BUILD)
        git(d, "add", ".")
        git(d, "commit", "-q", "-m", f"add {word}")
        git(d, "checkout", "-q", "main")
    cfg = {
        "sdk": "t",
        "build": ["{python}", "build.py"],
        "repos": {n: {"path": n, "deps": d} for n, (d, _b) in repos.items()},
        "patches": [{"id": p, "repo": r, "ref": p} for p, r, _w in patches],
    }
    (tmp_path / "train.json").write_text(json.dumps(cfg))
    return str(tmp_path / "train.json"), str(tmp_path / "state")


@pytest.fixture(autouse=True)
def words_from_patch_files(monkeypatch):
    monkeypatch.setitem(globals(), "BUILD", BUILD.replace('words = set(Path("words.txt").read_text().split())', 'words = {w for p in Path(".").glob("*.txt") if p.name != "bans.txt" for w in p.read_text().split()}\nPath("words.txt").write_text(" ".join(sorted(words)))'))


def status(r):
    return {o.patch.id: o.status for o in r.outcomes}


@pytest.mark.parametrize("size", [2, 3, 7, 16])
def test_isolation_finds_every_pair(size):
    items = list(range(size))
    for pair in itertools.combinations(items, 2):
        got = train.smallest_failing(items, lambda sets: [set(pair) <= set(s) for s in sets])
        assert got == list(pair)


def test_isolation_finds_a_triple_and_a_single():
    items = list(range(20))
    assert train.smallest_failing(items, lambda sets: [{1, 9, 18} <= set(s) for s in sets]) == [1, 9, 18]
    assert train.smallest_failing(items, lambda sets: [7 in s for s in sets]) == [7]


def test_good_patches_ship_and_bad_ones_are_named(tmp_path):
    m, state = make(tmp_path, {"lib": ([], ["bad"]), "app": (["lib"], ["old", "x y"])},
                    [("A", "lib", "x"), ("B", "lib", "bad"), ("C", "lib", "old"), ("D", "app", "y"), ("E", "app", "fine")])
    r = train.run(train.load(m), state)
    assert status(r) == {"A": "shipped", "B": "rejected", "C": "rejected", "D": "held", "E": "shipped"}
    by = {o.patch.id: o for o in r.outcomes}
    assert by["C"].detail == "breaks app: FAIL old"
    assert by["D"].conflicts_with == ["A"]
    assert train.known_good(state)["patches"] == ["A", "E"]


def test_two_unrelated_bad_pairs(tmp_path):
    m, state = make(tmp_path, {"lib": ([], ["a b", "c d"])}, [(w.upper(), "lib", w) for w in "acbde"])
    r = train.run(train.load(m), state)
    assert status(r) == {"A": "shipped", "C": "shipped", "B": "held", "D": "held", "E": "shipped"}


def test_only_affected_repos_build(tmp_path, monkeypatch):
    m, state = make(tmp_path, {"lib": ([], []), "app": (["lib"], []), "other": ([], [])}, [("A", "app", "x")])
    count = tmp_path / "count"
    count.mkdir()
    monkeypatch.setenv("BB_TEST", "count")
    monkeypatch.setenv("BB_COUNT", str(count))
    train.run(train.load(m), state)
    assert sorted(p.name.split(".")[0] for p in count.iterdir()) == ["app", "app", "lib", "other"]


def test_the_same_patches_give_the_same_pins(tmp_path):
    m, state = make(tmp_path, {"lib": ([], [])}, [("A", "lib", "x"), ("B", "lib", "y")])
    first = train.run(train.load(m), state)
    second = train.run(train.load(m), str(tmp_path / "state2"))
    assert first.version == second.version
    assert train.read_lock(state, first.version)["pins"] == train.read_lock(str(tmp_path / "state2"), second.version)["pins"]


def test_a_second_run_publishes_nothing_new(tmp_path):
    m, state = make(tmp_path, {"lib": ([], [])}, [("A", "lib", "x")])
    first = train.run(train.load(m), state)
    again = train.run(train.load(m), state)
    assert again.version == "" and again.baseline == first.version
    assert again.outcomes[0].detail == f"already in {first.version}"
    assert len(train.versions(state)) == 2


def test_flaky_job_is_reported_not_hidden(tmp_path, monkeypatch):
    m, state = make(tmp_path, {"lib": ([], [])}, [])
    monkeypatch.setenv("BB_FLAKY", str(tmp_path / "once"))
    assert train.run(train.load(m), state, retries=1).flaky == ["lib"]


def test_no_retries_means_a_flaky_job_fails(tmp_path, monkeypatch):
    m, state = make(tmp_path, {"lib": ([], [])}, [])
    monkeypatch.setenv("BB_FLAKY", str(tmp_path / "once"))
    with pytest.raises(train.TrainError, match="starting point does not build: lib build: FAIL flaky"):
        train.run(train.load(m), state, retries=0)


def test_rollback_checks_the_target_first(tmp_path):
    m, state = make(tmp_path, {"lib": ([], [])}, [("A", "lib", "x")])
    r = train.run(train.load(m), state)
    archive = next((Path(state) / "releases" / r.baseline).glob("*.tar.gz"))
    keep = archive.read_bytes()
    archive.write_bytes(keep + b"x")
    with pytest.raises(train.TrainError, match="does not match its checksum"):
        train.rollback(state, None, None)
    assert train.known_good(state)["version"] == r.version
    archive.write_bytes(keep)
    assert train.rollback(state, None, None) == (r.version, r.baseline)
    assert train.known_good(state)["version"] == r.baseline
    with pytest.raises(train.TrainError, match="nothing to go back to"):
        train.rollback(state, None, None)


@pytest.mark.skipif(not shutil.which("ssh-keygen"), reason="needs ssh-keygen")
def test_signed_release(tmp_path):
    m, state = make(tmp_path, {"lib": ([], [])}, [("A", "lib", "x")])
    signers = {}
    for who in ("release", "stranger"):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(tmp_path / who)], check=True)
        signers[who] = str(tmp_path / f"{who}.allowed")
        Path(signers[who]).write_text(f"{who}@example.com " + (tmp_path / f"{who}.pub").read_text())
    r = train.run(train.load(m), state, sign_key=str(tmp_path / "release"))
    assert train.verify(state, r.version, signers["release"]) == []
    assert train.verify(state, r.version, signers["stranger"]) == ["the signature is not from an allowed signer"]
    # someone edits the pins and fixes the checksum: only the signature catches it
    d = Path(state) / "releases" / r.version
    lock = d / "sdk.lock.json"
    old = train._sha256(str(lock))
    lock.write_text(lock.read_text() + " ")
    sums = d / "SHA256SUMS"
    sums.write_text(sums.read_text().replace(old, train._sha256(str(lock))))
    assert train.verify(state, r.version, None) == []
    assert train.verify(state, r.version, signers["release"]) == ["the signature does not match SHA256SUMS"]


def test_unsigned_release_fails_when_signers_are_required(tmp_path):
    m, state = make(tmp_path, {"lib": ([], [])}, [])
    r = train.run(train.load(m), state)
    assert train.verify(state, r.baseline, str(tmp_path / "any")) == ["the release is not signed"]


def test_gates_read_reports(tmp_path):
    m, state = make(tmp_path, {"lib": ([], [])}, [])
    cfg = train.load(m)
    cfg.min_coverage = 80
    b = train.Builder(cfg, state, 1, 0)
    rep = tmp_path / "out" / "reports"
    rep.mkdir(parents=True)
    (rep / "coverage.info").write_text("SF:a.c\nDA:1,1\nDA:2,0\nend_of_record\n")
    assert b._gates(str(tmp_path / "out")).detail == "coverage 50.0% is below 80%"
    (rep / "coverage.info").write_text("SF:a.c\nDA:1,1\nend_of_record\n")
    assert b._gates(str(tmp_path / "out")) is None
    (rep / "static.sarif").write_text(json.dumps({"version": "2.1.0", "runs": [{"results": [{"level": "error"}]}]}))
    assert b._gates(str(tmp_path / "out")).stage == "static"


def test_a_running_train_blocks_a_second_one(tmp_path):
    m, state = make(tmp_path, {"lib": ([], [])}, [])
    with train.locked(state), pytest.raises(train.TrainError, match="another train is running"):
        train.run(train.load(m), state)


def test_bad_input_has_a_clear_message(tmp_path, capsys):
    m, state = make(tmp_path, {"lib": ([], [])}, [("A", "lib", "x")])
    data = json.loads(Path(m).read_text())
    data["patches"][0]["ref"] = "nope"
    Path(m).write_text(json.dumps(data))
    assert main(["train", "run", m, "--state", state]) == 2
    assert "lib: no commit or branch named nope" in capsys.readouterr().err
    assert main(["train", "status", "--state", str(tmp_path / "empty")]) == 2
    assert "Start with: build-board train run" in capsys.readouterr().err


def test_history_api_and_page(tmp_path, capsys):
    m, state = make(tmp_path, {"lib": ([], ["bad", "x y"])}, [("A", "lib", "x"), ("B", "lib", "bad"), ("C", "lib", "y")])
    db, out = str(tmp_path / "b.db"), tmp_path / "page"
    assert main(["train", "run", m, "--state", state, "--db", db, "--out", str(out)]) == 1
    assert "1 of 3 patches shipped" in capsys.readouterr().out
    html = (out / "index.html").read_text()
    assert "With A: " in html and "FAIL bad" in html
    srv = ThreadingHTTPServer(("127.0.0.1", 0), store.make_handler(db))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/api/trains/latest") as r:
            got = json.load(r)
    finally:
        srv.shutdown()
        srv.server_close()
    assert (got["shipped"], got["held"], got["rejected"]) == (1, 1, 1)
    assert got["patches"][2]["conflicts_with"] == ["A"]


def test_page_escapes_text():
    o = train.Outcome(train.Patch("<b>", "r", "x"), "rejected", "build", "<script>")
    html = train_page.render(train.Report("v1", "", [o], 1, 1, 0.1, []))
    assert "<script>" not in html and "&lt;script&gt;" in html


@pytest.mark.skipif(sys.platform == "darwin" or not (train.find_cc() and shutil.which("ar")), reason="needs a Linux or Windows C toolchain")
def test_ten_repo_demo(tmp_path):
    subprocess.run([sys.executable, str(DEMO), str(tmp_path / "demo")], check=True)
    state = str(tmp_path / "demo" / "state")
    r = train.run(train.load(str(tmp_path / "demo" / "train.json")), state)
    by = {o.patch.id: o for o in r.outcomes}
    bad = {k: (o.status, o.stage, o.conflicts_with) for k, o in by.items() if o.status != "shipped"}
    want = {
        "P04": ("rejected", "build", []),
        "P07": ("rejected", "build", []),
        "P11": ("rejected", "build", []),
        "P13": ("rejected", "coverage", []),
        "P15": ("held", "build", ["P09"]),
        "P18": ("held", "conflict", ["P06"]),
    }
    if not shutil.which("gcov"):
        del want["P13"]
    assert bad == want
    assert by["P11"].detail.startswith("breaks hal:")
    with tarfile.open(next((Path(state) / "releases" / r.version).glob("*.tar.gz"))) as t:
        names = t.getnames()
    assert "runtime/lib/libruntime.a" in names and not any("reports" in n for n in names)


# A card passes when the SDK has none of the words it can't stand. A card named in dead.txt fails its health check.
CARD = """
import json, os, sys, time
from pathlib import Path
card, here = os.environ["BB_DEVICE"], Path(__file__).parent
dead = here / "dead.txt"
if sys.argv[1] == "health":
    sys.exit("FAIL link is down" if dead.exists() and card in dead.read_text().split() else 0)
words = " ".join(Path(d, "words.txt").read_text() for d in json.loads(os.environ["BB_SDK"]).values()).split()
with open(here / "ran.txt", "a") as f:
    f.write(card + "\\n")
if "hang" in words:
    time.sleep(60)
if "killer" in words:
    with open(dead, "a") as f:
        f.write(card + "\\n")
    sys.exit("FAIL card went away")
if f"not-{card}" in words:
    sys.exit("FAIL wrong output")
"""


def with_cards(tmp_path, m, least, timeout_s=20):
    (tmp_path / "card.py").write_text(CARD)
    cfg = json.loads(Path(m).read_text())
    cfg["devices"] = {"names": ["c0", "c1", "c2"], "min_healthy": least, "timeout_s": timeout_s, "health": ["{python}", "card.py", "health"], "test": ["{python}", "card.py", "test"]}
    Path(m).write_text(json.dumps(cfg))


def statuses(r):
    return {o.patch.id: o.status for o in r.outcomes}


def test_each_release_becomes_the_base_of_the_next_train(tmp_path):
    m, state = make(tmp_path, {"lib": ([], []), "app": (["lib"], ["x y"])}, [("A", "lib", "x"), ("B", "app", "y"), ("C", "app", "z")])
    cfg = json.loads(Path(m).read_text())
    patches = {p["id"]: p for p in cfg["patches"]}
    got = []
    for ids in (["A"], ["B"], ["C"]):
        Path(m).write_text(json.dumps({**cfg, "patches": [patches[i] for i in ids]}))
        got.append(train.run(train.load(m), state))
    assert [statuses(r) for r in got] == [{"A": "shipped"}, {"B": "rejected"}, {"C": "shipped"}]
    assert got[1].version == "" and got[2].baseline == got[0].version  # B passes on the first base, not on the new one
    assert train.known_good(state)["baseline"] == got[0].version


def test_a_killed_train_does_not_block_the_next_one(tmp_path):
    m, state = make(tmp_path, {"lib": ([], [])}, [("A", "lib", "x")])
    code = f"from build_board import train; import time\nwith train.locked({state!r}):\n    print('in', flush=True)\n    time.sleep(60)"
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
    assert p.stdout.readline().strip() == b"in"
    with pytest.raises(train.TrainError, match="another train is running"):
        train.run(train.load(m), state)
    left = Path(state, "releases", "tmp-half")
    left.mkdir(parents=True)
    p.kill()
    p.wait()
    assert statuses(train.run(train.load(m), state)) == {"A": "shipped"}
    assert not left.exists()


def test_a_patch_that_fails_on_one_card_only_does_not_ship(tmp_path):
    m, state = make(tmp_path, {"lib": ([], [])}, [("A", "lib", "not-c2"), ("B", "lib", "fine")])
    with_cards(tmp_path, m, 3)
    r = train.run(train.load(m), state)
    assert statuses(r) == {"A": "rejected", "B": "shipped"}
    assert r.outcomes[0].stage == "device" and "c2: FAIL wrong output" in r.outcomes[0].detail
    assert train.known_good(state)["devices"] == ["c0", "c1", "c2"]


def test_a_dead_card_is_taken_out_and_no_patch_is_blamed(tmp_path):
    m, state = make(tmp_path, {"lib": ([], [])}, [("A", "lib", "fine")])
    with_cards(tmp_path, m, 2)
    (tmp_path / "dead.txt").write_text("c1")
    r = train.run(train.load(m), state)
    assert statuses(r) == {"A": "shipped"} and "link is down" in r.cards["c1"]
    assert "c1" not in (tmp_path / "ran.txt").read_text().split()
    assert train.known_good(state)["devices"] == ["c0", "c2"]


def test_too_few_cards_stops_the_train_and_keeps_known_good(tmp_path):
    m, state = make(tmp_path, {"lib": ([], [])}, [("A", "lib", "fine")])
    with_cards(tmp_path, m, 3)
    cfg = Path(m).read_text()
    Path(m).write_text(json.dumps({**json.loads(cfg), "patches": []}))
    train.run(train.load(m), state)
    before = train.known_good(state)["version"]
    Path(m).write_text(cfg)
    (tmp_path / "dead.txt").write_text("c0")
    assert main(["train", "run", m, "--state", state]) == 2
    assert train.known_good(state)["version"] == before


def test_a_patch_that_takes_down_cards_is_blamed_before_the_pool_is_gone(tmp_path):
    m, state = make(tmp_path, {"lib": ([], [])}, [("K", "lib", "killer"), ("B", "lib", "fine")])
    with_cards(tmp_path, m, 1)
    r = train.run(train.load(m), state)
    assert statuses(r) == {"K": "rejected", "B": "shipped"}
    assert r.outcomes[0].detail.startswith("took down ")
    assert sum(1 for why in r.cards.values() if why) == 2


def test_a_job_that_hangs_on_a_card_is_stopped(tmp_path):
    m, state = make(tmp_path, {"lib": ([], [])}, [("H", "lib", "hang")])
    with_cards(tmp_path, m, 3, timeout_s=3)
    r = train.run(train.load(m), state, retries=0)
    assert statuses(r) == {"H": "rejected"} and "no result after 3s" in r.outcomes[0].detail


def test_in_order_tests_each_patch_on_top_of_the_accepted_ones(tmp_path):
    # x and y can't be together. Whichever comes second is rejected, and what comes after is not affected.
    m, state = make(tmp_path, {"lib": ([], []), "app": (["lib"], ["x y"])}, [("A", "lib", "x"), ("B", "app", "y"), ("C", "app", "z")])
    said = []
    r = train.run(train.load(m), state, say=said.append, in_order=True)
    assert statuses(r) == {"A": "shipped", "B": "rejected", "C": "shipped"}
    assert [s for s in said if s.startswith("G")] == ["G + A: test passed, moved to staging", "G + 1 + B: test failed, check-in rejected", "G + 1 + C: test passed, moved to staging"]
    assert any(s.startswith("staging merged all together: test passed, 0002-") for s in said)
    assert train.known_good(state)["patches"] == ["A", "C"]


def test_in_order_still_needs_every_card_before_a_release(tmp_path):
    m, state = make(tmp_path, {"lib": ([], [])}, [("A", "lib", "not-c2"), ("B", "lib", "fine")])
    with_cards(tmp_path, m, 3)
    assert statuses(train.run(train.load(m), state, in_order=True)) == {"A": "rejected", "B": "shipped"}


def test_release_branch_follows_known_good_and_never_takes_over_a_branch(tmp_path):
    m, state = make(tmp_path, {"lib": ([], []), "app": (["lib"], ["bad"])}, [("A", "lib", "x"), ("B", "app", "bad")])
    r = train.run(train.load(m), state, release_branch="release")

    def at(repo):
        return git(tmp_path / repo, "rev-parse", "release").strip()

    good = train.known_good(state)
    assert statuses(r) == {"A": "shipped", "B": "rejected"}
    assert {n: at(n) for n in ("lib", "app")} == good["pins"]
    assert main(["train", "rollback", "--state", state]) == 0
    assert at("lib") == train.known_good(state)["pins"]["lib"] != good["pins"]["lib"]

    git(tmp_path / "lib", "branch", "-f", "release", "A")  # somebody's own commit
    with pytest.raises(train.TrainError, match="did not release"):
        train.run(train.load(m), state, release_branch="release")
    with pytest.raises(train.TrainError, match="checked out"):
        train.run(train.load(m), state, release_branch="main")


def test_one_run_per_patch_moves_golden_only_on_a_pass(tmp_path, capsys):
    m, state = make(tmp_path, {"lib": ([], []), "app": (["lib"], ["bad"])}, [("PR1", "lib", "x"), ("PR2", "app", "bad"), ("PR3", "app", "z")])

    def run(pid):
        code = main(["train", "run", m, "--state", state, "--only", pid])
        return code, train.known_good(state)

    ok1, g1 = run("PR1")
    bad, still = run("PR2")
    ok3, g2 = run("PR3")
    assert (ok1, bad, ok3) == (0, 1, 0)
    assert still == g1 and g2["baseline"] == g1["version"]
    assert g2["pins"]["lib"] == g1["pins"]["lib"]  # PR3 was built on the lib that has PR1 in it
    assert run("PR9")[0] == 2 and "no patch PR9" in capsys.readouterr().err


def test_ctrl_c_ends_without_a_traceback(tmp_path, monkeypatch, capsys):
    m, state = make(tmp_path, {"lib": ([], [])}, [("A", "lib", "x")])

    def stop(*a):
        raise KeyboardInterrupt

    monkeypatch.setattr(train.Builder, "evaluate", stop)
    assert main(["train", "run", m, "--state", state]) == 130
    assert "safe to run the same command again" in capsys.readouterr().err
    monkeypatch.undo()
    assert statuses(train.run(train.load(m), state)) == {"A": "shipped"}


def test_new_pull_requests_are_tested_once_and_again_after_a_push(tmp_path, capsys):
    m, state = make(tmp_path, {"lib": ([], []), "app": (["lib"], ["bad"])}, [("P1", "lib", "x"), ("P2", "app", "bad")])
    git(tmp_path / "lib", "branch", "pr/1", "P1")
    git(tmp_path / "app", "branch", "pr/2", "P2")
    args = ["train", "run", m, "--state", state, "--new", "pr/*", "--in-order", "--release-branch", "release"]
    assert main(args) == 1
    out = capsys.readouterr().out
    assert "lib#1" in out and "app#2" in out and "rejected" in out
    good = train.known_good(state)
    assert good["patches"] == ["lib#1"]
    assert git(tmp_path / "lib", "rev-parse", "release").strip() == good["pins"]["lib"]

    assert main(args) == 0
    assert "new: nothing" in capsys.readouterr().out and train.known_good(state) == good

    app = tmp_path / "app"
    git(app, "checkout", "-q", "pr/2")
    (app / "P2.txt").write_text("fine")
    git(app, "commit", "-qam", "fixed")
    git(app, "checkout", "-q", "main")
    git(app, "branch", "pr/3", "main")
    assert main(args) == 0
    assert train.known_good(state)["baseline"] == good["version"]
    assert git(app, "show", "release:P2.txt") == "fine"


def test_new_pull_requests_come_from_origin(tmp_path, capsys):
    m, state = make(tmp_path, {"lib": ([], [])}, [("tmp", "lib", "x")])
    origin = tmp_path / "origin.git"
    git(tmp_path, "clone", "-q", "--bare", str(tmp_path / "lib"), str(origin))
    git(tmp_path / "lib", "branch", "-D", "tmp")
    git(origin, "update-ref", "refs/pull/7/head", "tmp")
    git(tmp_path / "lib", "remote", "add", "origin", str(origin))
    assert main(["train", "run", m, "--state", state, "--new", "refs/pull/*/head"]) == 0
    assert "lib#7" in capsys.readouterr().out
    assert main(["train", "run", m, "--state", state, "--new", "refs/pull/7/head"]) == 2


def test_a_train_that_breaks_tests_the_same_pull_requests_again(tmp_path, monkeypatch):
    m, state = make(tmp_path, {"lib": ([], [])}, [("P1", "lib", "x")])
    git(tmp_path / "lib", "branch", "pr/1", "P1")

    def broken(*a, **k):
        raise train.TrainError("disk full")

    monkeypatch.setattr(train, "publish", broken)
    assert main(["train", "run", m, "--state", state, "--new", "pr/*"]) == 2
    monkeypatch.undo()
    assert main(["train", "run", m, "--state", state, "--new", "pr/*"]) == 0
    assert train.known_good(state)["patches"] == ["lib#1"]
