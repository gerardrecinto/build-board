# build-board

[![CI](https://github.com/gerardrecinto/build-board/actions/workflows/ci.yml/badge.svg)](https://github.com/gerardrecinto/build-board/actions/workflows/ci.yml)

> **Featured: [ai-accelerator-firmware-library](https://github.com/gerardrecinto/ai-accelerator-firmware-library)** ([site](https://gerardrecinto.github.io/ai-accelerator-firmware-library/))
> A simulated AI accelerator SDK: C firmware on QEMU (25 of 25 hardware tests), a C++ host layer, four versioned components, Jenkins and GitHub Actions pipelines, and 11 hands-on modules with a broken exercise in each. Its CI output feeds the [`examples/firmware`](examples/firmware) boards here, so the numbers on those pages come from a real C/C++ firmware build.

CI gates for an SDK or firmware bundle built from many modules that depend on each other. One manifest answers: what builds first, what to rebuild after a change, did a build fail, did coverage or static analysis get worse, did an ML model get slower, is a license off the allowlist, and does the SDK bundle point at the right tags. It writes a build page, keeps snapshots in SQLite, and serves them over a small JSON API. Python standard library only. Page and live example: https://gerardrecinto.github.io/build-board/

New here? You describe your modules in one JSON file. `build-board` answers the daily questions: what builds first, what do I rebuild after touching this, and is the SDK bundle pointing at the right tags.

## Try it in 60 seconds

You need Git and Python 3.10 or newer, available as `python3`.

```
git clone https://github.com/gerardrecinto/build-board && cd build-board
python3 -m venv .venv && . .venv/bin/activate
pip install .
build-board plan examples/modules.json
build-board plan examples/modules.json --changed hal
build-board check examples/modules_ok.json
build-board report examples/modules.json --out site-out
```

Second example, an AI accelerator SDK with static analysis, ML model performance and license gates:

```
build-board check examples/accel/accel.json
```

```
compiler: 2 static analysis error(s), limit is 0
compiler: license GPL-3.0-only is not in allowed_licenses
runtime: bert-base on onnx p50_ms 13.5 is 20.5% over baseline 11.2
runtime: bert-base on onnx p95_ms 17 is 22.3% over baseline 13.9
runtime: bert-base on onnx throughput 70 is 20.5% under baseline 88
5 problem(s) in 4 modules
```

The first example prints the build order and changed modules. Run `build-board check examples/modules.json` to see the four failures below.

```
level 0: driver
level 1: hal
level 2: runtime
level 3: profiler
level 4: sdk_tools

hal
runtime
profiler
sdk_tools

profiler: coverage 60.0% is below 80%
profiler: SDK bundle pins v0.9.0 but the module is tagged v0.9.1
profiler: build failed
sdk_tools: passed, but its dependency profiler is failed
4 problem(s) in 5 modules
```

The failing example exits 1 by design. The quick start checks `modules_ok.json` and exits 0. Open `site-out/index.html` for the page. The modules in `examples/` are made-up sample data.

## Many repos, many patches

`build-board train` takes patches across many git repos, tests each one alone and all of them together, finds the ones that break (also the pairs that only break together), and publishes the rest as a pinned, signed release you can roll back.

```
python examples/train/make_demo.py demo
build-board train run demo/train.json --state demo/state --out demo/page
build-board train run demo/cards.json --state demo/state   # next release, tested on four simulated cards
```

To watch golden move from G0 to G3, with a rejected PR on the way: `python examples/train/flow.py`.

The demo is ten small C repos and twenty patches, six of them bad on purpose. It needs gcc or clang. See [docs/PATCH_TRAIN.md](docs/PATCH_TRAIN.md) for the output, the design choices and a Jenkins you can start with one command.

## The manifest

```json
{
  "min_coverage": 80,
  "sdk": {"tag": "sdk-2.4.0", "modules": {"hal": "v1.3.2"}},
  "modules": {
    "hal": {"deps": ["driver"], "tag": "v1.3.2", "coverage": "coverage/hal.xml",
            "build": {"status": "passed", "duration_s": 148, "commit": "5be0c3a911"}}
  }
}
```

Build `status` is one of `passed`, `failed`, `running`, `unstable`, `not_built`. Coverage files are Cobertura XML or lcov, and paths are relative to the manifest. Fill the `build` block from your CI (a Jenkins post step can write it).

## Static analysis, performance and license gates

Each module can point at more files. All paths are relative to the manifest.

```json
"runtime": {"static": "static/runtime.sarif", "perf": "perf/runtime.json", "license": "Apache-2.0"}
```

Top-level settings: `max_static_errors` (default 0), `perf_baseline` (a results file), `max_perf_regression_pct` (default 10), `allowed_licenses` (a list; leave it out to skip the license check).

- Static analysis is read as SARIF. Klocwork and Parasoft can export SARIF, and so can most analyzers. Suppressed results are not counted. I have tested it on sample SARIF only, not on a real Klocwork or Parasoft export.
- Performance files hold `{"results": [{"model", "framework", "p50_ms", "p95_ms", "throughput"}]}`. A model that got more than the allowed percent slower, or lost that much throughput, is a problem. A baseline model that was not measured is a problem too. Your benchmark job writes this file, `build-board` only compares.

## C and C++ firmware support

A firmware SDK (C, C++, an ELF for a small core) gets the same gates. `examples/firmware/` is a four-component SDK with real output from the [ai-accelerator-firmware-library](https://github.com/gerardrecinto/ai-accelerator-firmware-library) lanes: gcovr Cobertura XML, cppcheck XML, cmocka and GoogleTest XML, and `arm-none-eabi-size` output.

```
build-board check examples/firmware/firmware.json              # exits 0
build-board check examples/firmware/firmware_regressed.json    # a one-line mask change, seen as failing tests
build-board report examples/firmware/firmware_regressed.json --out out
```

```
comm_fw: flash 778 B is over the 700 B budget
control_fw: 2 of 9 test(s) failed
control_fw: build failed
driver_if: 4 of 5 test(s) failed
driver_if: build failed
host_os_layer: 7 of 9 test(s) failed
host_os_layer: build failed
6 problem(s) in 4 modules
```

New module keys (all paths relative to the manifest):

```json
"comm_fw": {
  "deps": [], "tag": "v1.0.0", "path": "components/comm-fw",
  "coverage": "coverage/comm_fw.xml",
  "tests": "tests/comm_fw.xml",
  "static": "static/comm_fw.xml",
  "size": {"report": "size/comm_fw.txt", "max_flash": 896, "max_ram": 64, "baseline": "size/comm_fw.txt", "max_growth_pct": 10},
  "license_scan": "src/comm_fw"
}
```

- `tests`: JUnit-style XML (ctest `--output-junit`, GoogleTest `--gtest_output=xml:`, cmocka `CMOCKA_MESSAGE_OUTPUT=xml`, pytest). Any failure or error is a problem.
- `size`: `size` output for the module's objects. Flash is text plus data, RAM is data plus bss. Budgets and a growth limit against a baseline file.
- `license_scan`: finds `SPDX-License-Identifier` tags in the source. The module's license comes from them, each must be on `allowed_licenses`, and `"require_spdx": true` at the top level flags source files with no tag.
- `path` and `plan --since REF`: runs `git diff REF...HEAD`, maps changed files to modules (longest path wins) and prints the rebuild set. Files outside every module are counted on stderr.
- Static analysis reads SARIF, cppcheck XML, Klocwork XML and Parasoft XML, detected from the file. `examples/static-formats/` has one of each.
- `build-board bench --model NAME --framework NAME --out perf.json -- COMMAND` times any command (`--runs`, `--warmup`, `--batch`) and writes p50, p95 and throughput in the perf file format, so the same gate works for any framework.

## History and a JSON API

```
build-board record examples/accel/accel.json --db builds.db
build-board serve --db builds.db --port 8080
curl localhost:8080/api/latest
curl 'localhost:8080/api/history?module=runtime'
```

`record` stores one snapshot (build status, coverage, static errors, problems) in SQLite. `serve` is read only: `/api/latest`, `/api/history?module=NAME`, `/api/health`. It uses the standard library server, so put it behind your own proxy and auth before sharing it.

## What `check` flags

- A build that failed, or one that passed while a dependency did not.
- Line coverage below `min_coverage` (or `--min-coverage`), per module. The page total adds covered and total lines, it does not average percentages.
- A tag that is not semver, such as `latest`.
- An SDK bundle pin that differs from the module's current tag, or pins a module that does not exist.
- More static analysis errors than `max_static_errors`, a perf regression past the limit, a license not on the allowlist (or none declared when an allowlist exists).
- A dependency on an unknown module, a module that depends on itself, or a cycle, which is printed as `a -> b -> a`.

## C/C++ networking SDK support

`examples/networking/` gates a release of [embedded-networking-lab](https://github.com/gerardrecinto/embedded-networking-lab): GCC and Clang builds, unit tests, coverage, cppcheck, sanitizers, ARM64 cross build, 12 network fault scenarios, a Linux driver in QEMU and a benchmark comparison. [How it works](examples/networking) and [the board](https://gerardrecinto.github.io/build-board/networking/) from a recorded run.

## Jenkins, Windows and the firmware library

- `Jenkinsfile` runs the tests, plans three SDKs in parallel, then gates the firmware SDK. `vars/buildBoard.groovy` is the step a module's Jenkinsfile calls: it writes the page first, then runs `check` so a failed gate fails the build with the page still archived. Both parse as Groovy; I have not run them on a Jenkins server.
- `scripts/ci.bat MANIFEST [OUT]` is the same plan, report and check for Windows. CI runs it on windows-latest and expects a non-zero exit on the broken sample.
- `vendor/ai-accelerator-firmware-library` is a git submodule of [ai-accelerator-firmware-library](https://github.com/gerardrecinto/ai-accelerator-firmware-library): the C and C++ firmware, QEMU runs, coverage lanes, the regression isolation tool and the Django build page that produce the data the firmware examples here read. Get it with `git submodule update --init`.
- [docs/SKILL_TREE.md](docs/SKILL_TREE.md) maps each skill in the CI and integration stack to a command you can run and says what is not covered.

## What it does not do

- Apart from `train`, it does not run builds. It does not fetch artifacts or talk to Jenkins, Gerrit or Perforce. It reads a manifest you write.
- It reads line coverage only. It does not run Klocwork or Parasoft: it reads their exports. The Klocwork and Parasoft XML readers follow the documented report shapes and were tested on small sample files only, so check the severity mapping on a real export (Klocwork severity codes 1 and 2 count as errors, Parasoft severities 1 and 2). SARIF is the safest input.
- `bench` times a whole process, including start-up. It is a harness for a regression gate, not a profiler, and it measures nothing about accelerators or models by itself.
- `plan --since` needs the manifest inside a git repository. For Gerrit or Perforce, `plan --files` reads a list of changed paths (one per line, `-` for stdin, `--strip-prefix //depot/sdk/main/` for depot paths). It does not talk to a Gerrit or Perforce server, and I have tested it on sample path lists only.
- The page is a static snapshot. Regenerate it after each build. The API has no auth and no writes.
- The dependencies are the ones you list. It does not discover them from source.

## Development

```
pip install -e '.[dev]' && python -m pytest -q
```
