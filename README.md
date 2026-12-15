# build-board

[![CI](https://github.com/gerardrecinto/build-board/actions/workflows/ci.yml/badge.svg)](https://github.com/gerardrecinto/build-board/actions/workflows/ci.yml)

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

## What it does not do

- It does not run builds, fetch artifacts or talk to Jenkins, Gerrit or Perforce. It reads a manifest you write.
- It reads line coverage only, and static analysis only as SARIF. It does not run Klocwork or Parasoft, and it does not run model benchmarks.
- The page is a static snapshot. Regenerate it after each build. The API has no auth and no writes.
- The dependencies are the ones you list. It does not discover them from source.

## Development

```
pip install -e '.[dev]' && python -m pytest -q
```
