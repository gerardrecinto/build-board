# Patch train

Ten repos, twenty patches, one SDK, and some of the patches are bad. `build-board train` finds the bad ones, ships the rest, and keeps a last golden release to go back to.

## Try it

You need Git 2.38 or newer, Python 3.10 or newer, and gcc or clang.

```
python examples/train/make_demo.py demo
build-board train run demo/train.json --state demo/state --db demo/trains.db --out demo/page
```

The first line makes ten small C repos and twenty patch branches. Six patches are bad on purpose:

```
published 0001-883d7ea7 as the first golden
golden is 0001-883d7ea7
alone: 16 of 20 patches pass
together: P06, P18 cannot ship together, holding P18
together: P09, P15 cannot ship together, holding P15

P01  common     shipped
P02  regs       shipped
P03  hal        shipped
P04  hal        rejected  src/hal.c:7:12: error: ‘reset_reason’ undeclared (first use in this function)
P05  fw_ctrl    shipped
P06  driver     shipped
P07  ring       rejected  FAIL tests/test_ring.c:10 ring_put(&r, 99) == -1
P08  runtime    shipped
P09  ring       shipped
P10  tools      shipped
P11  regs       rejected  breaks hal: src/hal.c:5:5: error: too few arguments to function ‘reg_write’
P12  common     shipped
P13  runtime    rejected  coverage 53.3% is below 80%
P14  fw_ctrl    shipped
P15  dma        held      with P09: dma: FAIL tests/test_dma.c:10 dma_push(&r, d, DMA_BURST) == (int)DMA_BURST
P16  fw_comm    shipped
P17  driver     shipped
P18  driver     held      with P06: does not merge
P19  ring       shipped
P20  hal        shipped

14 of 20 patches shipped in 0002-a218b4a1
232 builds in 11.8s. Building every candidate in full would take 1150
the release is not signed, pass --sign-key to sign it
recorded train 1 in demo/trains.db
wrote demo/page/index.html
```

The run exits 1, because not every patch shipped. `demo/page/index.html` has the same result as a page.

No compiler, or the starting point does not build? Run it in Docker:

```
docker run --rm -v "$PWD":/w -w /w python:3.12-bookworm sh -c "pip install -q . && python examples/train/make_demo.py /tmp/demo && build-board train run /tmp/demo/train.json --state /tmp/demo/state"
```

## How it works

```mermaid
flowchart TD
  k[golden pins] --> a[each patch alone, plus every repo that depends on it]
  a -- fails --> r[rejected]
  a -- passes --> t[all passing patches together]
  t -- fails --> d[delta debugging: smallest set that fails] --> h[hold the newest patch in it] --> t
  t -- passes --> p[pins, archive, checksums, signature] --> n[golden moves]
```

The demo repos and what depends on what:

```mermaid
flowchart LR
  common --> regs --> hal --> dma
  common --> ring --> dma --> fw_comm --> driver
  common --> fw_comm
  hal --> fw_ctrl --> driver --> runtime --> tools
```

| Patch | What is wrong | How it is caught |
|---|---|---|
| P04 | does not compile | its own build |
| P07 | off by one in the ring buffer | its own test |
| P11 | changes a function other repos call | `hal` stops building, `regs` is fine |
| P13 | new code without tests | the coverage gate |
| P15 | 14 byte bursts, while P09 shrinks the ring to 12 | only when both are in |
| P18 | edits the same line as P06 | the merge |

## Why it is built this way

| Choice | Instead of | Why | What it costs | When I would switch |
|---|---|---|---|---|
| Test each patch alone first | only testing the full set | the author gets an answer about their own patch | one extra round of builds | builds take hours and most patches are good |
| Delta debugging | bisect | bisect assumes one bad patch. Here two good ones can break together | more candidates to build | patches land one at a time in a line |
| Hold the newest patch of a failing set | asking a person | the train keeps moving | the older patch may be the one at fault, so read the reason | the set touches something safety critical |
| Job key from its inputs | time stamps or "changed since" | a cached result can't be stale, and unaffected repos never rebuild | anything a build reads outside its inputs is missed | builds download things at build time |
| A failed job gets one more try, and is listed as flaky | hiding retries, or none | one flaky test should not hold a good patch | a rare real failure can pass. Use `--retries 0` to forbid it | |

## Releases

`STATE/releases/<version>/` holds `sdk.lock.json` (one commit per repo, the patches, the compiler), one archive with headers and libraries, `SHA256SUMS`, and `SHA256SUMS.sig` if you sign.

```
ssh-keygen -t ed25519 -N "" -f release_key
echo "release@example.com $(cat release_key.pub)" > allowed_signers
build-board train run demo/train.json --state demo/state2 --sign-key release_key
build-board train verify --state demo/state2 --allowed-signers allowed_signers
build-board train rollback --state demo/state2 --allowed-signers allowed_signers
build-board train status --state demo/state2
```

Rollback checks the old release before it moves golden, and refuses if a file changed. `release_key` has no passphrase because this is a demo. Keep a real one in your CI's secret store.

The commits for the merged patches are stored in your repos under `refs/build-board/`. No branch is changed, unless you ask for `--release-branch`.

## The golden SDK, one check-in at a time

See the whole flow in one command, under a minute:

```
python examples/train/flow.py
```

It starts at G0, takes a PR from two repos into G1, rejects one that breaks another repo, sends an old one again (0 builds, no second release), then runs two at the same moment. One waits and is tested on the new golden. Each step is checked, and a wrong result stops it.

G is the golden SDK: one commit per repo, known to work together. A check-in is tested on top of it before it goes anywhere:

```mermaid
flowchart LR
  G[golden G] --> G1[G + PR1] --> T1{test} -- pass --> S[staging: G + 1]
  T1 -- fail --> R[reject the check-in,<br>staging stays as it was]
  S --> G2[G + 1 + PR2] --> T2{test} -- pass --> S2[staging: G + 2]
  S2 --> A[all repos together,<br>on every card] -- pass --> N[new golden] --> B[release branch]
  A -- fail --> K[bad patch is named,<br>golden stays G]
  N -. next run starts here .-> G
```

```
build-board train run demo/train.json --state demo/state3 --in-order --release-branch release
```

```
G + 2 + P03: test passed, moved to staging
G + 3 + P04: test failed, check-in rejected
G + 3 + P05: test passed, moved to staging
```

Or give every PR its own run, so golden itself moves with each one. `--only` picks the patch:

```
build-board train run demo/train.json --state demo/state4 --only P01
build-board train run demo/train.json --state demo/state4 --only P04
build-board train run demo/train.json --state demo/state4 --only P03
build-board train status --state demo/state4
```

| Run | Result | Golden after it |
|---|---|---|
| G0 + P01 | passes | G1 |
| G1 + P04 | does not compile, rejected | still G1 |
| G1 + P03 | passes | G2 |

PR2 is not tested on the old G, it is tested on the G that already has PR1 in it. PRs may come from any of the repos.

`--release-branch` keeps that branch of every repo at golden. It moves only after everything passed, goes back with a rollback, and the train refuses to touch a branch that has commits it did not release. Ten branches can't move at the same moment, so the file `known-good.json` decides, and the branches follow it.

Without `--in-order` every patch is tested on the same G first, in parallel, and then all together:

| | Default | `--in-order` |
|---|---|---|
| Each patch is tested on | G | G plus every patch accepted before it |
| Two patches that clash | found when all are combined, then narrowed down to the smallest set | the one that came second is rejected |
| In the demo | 232 builds, patches in parallel | 90 builds, one patch after the other |
| Pick it when | patches come in batches and every author should hear about their own patch | patches come in one at a time, or builds are expensive |

Both ship the same 14 demo patches as the same commits, and CI checks that. With gcc and clang on Linux and macOS the packages are the same bytes too. On Windows they are not.

## Cards

One board on a desk works or it doesn't. A rack has many cards, some are a different revision, and on any day one is broken. So a failed test has two possible causes, and the train has to say which. `cards.json` is a second train on four simulated cards. It starts from the release the first train made:

```
build-board train run demo/cards.json --state demo/state
```

```
card3 is out: health check: FAIL link is down
golden is 0002-a218b4a1
alone: 2 of 4 patches pass
together: P21 fails on another card, rejecting it

P21  dma        rejected  card2: FAIL a full frame is 11 bytes, the queue holds 10
P22  runtime    rejected  card1: FAIL output 6 is 100, the reference is 126
P23  runtime    rejected  card2: no result after 10s
P24  tools      shipped
```

All four patches build and pass their own tests. `build-board train status --state demo/state` now shows three releases, each built on the one before.

```mermaid
flowchart TD
  h[health check every card] -- unhealthy --> out[card is taken out]
  h -- healthy --> g[run golden on it] -- fails --> out
  g -- passes --> a[each patch on one card] --> t[all patches together on every healthy card]
  t -- passes --> n[golden moves]
  a & t -- fails --> c[health check that card]
  c -- unhealthy --> out
  c -- healthy --> b[the patch is to blame]
```

| Rule | Why |
|---|---|
| Cards run golden first | a card that fails what already works is the problem, not the patch |
| One test at a time per card, locked per machine | two tests on one card spoil each other's result |
| One card for a patch alone, every card before a release | card time is scarce, a release goes everywhere |
| A patch that takes down two cards is blamed | otherwise one bad patch uses up the pool |
| Fewer than `min_healthy` cards stops the train, exit 2 | a release tested on too few cards is a guess |

To use real cards, replace the two commands. They run next to your train file and get `BB_DEVICE` (the card) and `BB_SDK` (JSON, repo to output directory, in link order). Exit 0 is a pass:

```json
"devices": {
  "names": ["card0", "card1", "card2", "card3"],
  "min_healthy": 3,
  "timeout_s": 10,
  "health": ["{python}", "card.py", "health"],
  "test": ["{python}", "card.py", "test"]
}
```

## If it stops halfway

Run it again. Golden only moves after a release is complete, the system drops the lock when the process ends, and half-written files are removed at the next start.

## Your own repos

```json
{
  "sdk": "my-sdk",
  "min_coverage": 80,
  "max_static_errors": 0,
  "build": ["{python}", "build.py"],
  "repos": {
    "hal": {"path": "repos/hal", "deps": []},
    "runtime": {"path": "repos/runtime", "deps": ["hal"], "build": ["make", "sdk"]}
  },
  "patches": [{"id": "1234", "repo": "hal", "ref": "review/1234"}]
}
```

The build command runs in a clean export of the repo. It gets `BB_REPO`, `BB_OUT` (put results here), `BB_DEPS` (JSON, dependency name to its output directory, in link order) and `CC`. A non-zero exit fails the job. If it writes `BB_OUT/reports/coverage.info` (or Cobertura `coverage.xml`) or `BB_OUT/reports/static.sarif`, the gates read them.

## Jenkins

```
docker build -t bb-jenkins -f examples/train/jenkins/Dockerfile .
docker run --rm -p 127.0.0.1:8080:8080 bb-jenkins
```

Open <http://localhost:8080/job/patch-train/>. The job starts by itself and ends unstable (yellow), since six patches do not ship. Then pick **Build with Parameters** and `cards.json`, or type one patch ID to run just that one: golden was kept, so it starts from the first build's release. This container has no login, so keep it on localhost.

### New pull requests start by themselves

The second job, `patch-train-prs`, looks for new `pr/*` branches in all ten repos every minute. Open two at once, one good and one that does not compile:

```
docker exec CONTAINER git -C /var/jenkins_home/pr-train/demo/repos/common branch pr/1 patch/P01
docker exec CONTAINER git -C /var/jenkins_home/pr-train/demo/repos/hal branch pr/2 patch/P04
```

`CONTAINER` is the name `docker ps` shows. Within a minute `common#1` is in the new golden and on the `release` branch, and `hal#2` is rejected.

It is one flag, so any CI can do it. On your own clones:

```
build-board train run train.json --state state --new 'refs/pull/*/head' --in-order --release-branch release
```

`--new` fetches from `origin` and runs each commit once. A rejected pull request is tested again after its next push. Nothing is merged or pushed to `origin`, and no status is posted on the pull request.

## History

`--db` saves each train to SQLite. `build-board serve --db demo/trains.db` then answers `/api/trains` and `/api/trains/latest`.

## Limits

- The C code is a toy model written for the demo. The cards are simulated too: a script with a queue size per card. Nothing here ran on a real device.
- Everything runs on one machine. The locks on the state directory and on cards are local files, so don't share them over a network.
- Patches run their own build scripts with your user's rights. Use a container for patches you don't trust.
- A smallest failing set is one where every patch is needed for the failure. There can be more than one, and the train finds them one after another.
- Static analysis is read from a report. The demo does not produce one.

## On a real SDK

[`examples/cloud-ai-100`](../examples/cloud-ai-100) runs open pull requests of Qualcomm's public [Cloud AI 100 SDK](https://github.com/qualcomm/software-kit-for-qualcomm-cloud-ai-100) and [cloud-ai-sdk](https://github.com/qualcomm/cloud-ai-sdk) through the same flow, one run each, with real commits. The first is compiled in full. The second is Python tools, so its tests run instead. It is my own demo, not a Qualcomm pipeline, and it changes nothing upstream. The compile needs Linux with cmake 3.24+, g++, libudev-dev and libpci-dev, and about an hour. The tools need only git and Python:

```
pip install . pytest pandas
python examples/cloud-ai-100/replay.py run --sdk cloud-ai-sdk --os 24.04 --work w2 --out results-cloud-ai-sdk.json
python examples/cloud-ai-100/replay.py run --os 24.04 --work work --out results-24.04.json
python examples/cloud-ai-100/replay.py page results-cloud-ai-sdk.json results-24.04.json --out page
```

The build, the tool start check and the Python tests are real. No accelerator card is involved, and the C++ sample in cloud-ai-sdk is merged but not compiled, since it needs Qualcomm's SDK headers. GitHub Actions runs it in `cloud-ai-100.yml`. The Jenkinsfile beside it runs the same script and has not been run on a server yet.
