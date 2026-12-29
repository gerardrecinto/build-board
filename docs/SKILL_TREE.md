# Skill tree

This maps each skill in the CI and integration stack to what is in this repo and in the [ai-accelerator-firmware-library](https://github.com/gerardrecinto/ai-accelerator-firmware-library) it sits beside (vendored under `vendor/`). Each row has a command you can run. The last column says what is not covered.

| Skill | Where | Run it | Not covered |
|---|---|---|---|
| Jenkins pipelines for module builds, bundling meta builds and SDK | `Jenkinsfile`, `vars/buildBoard.groovy` here. `vendor/.../Jenkinsfile` (patch validation) and `Jenkinsfile.daily` (pin SHAs, gate, build, publish, last known-good) | `docker run --rm -v "$PWD":/w -w /w groovy:4 groovy -e 'new GroovyShell().parse(new File("Jenkinsfile"))'` | Parsed, not run on a Jenkins server |
| Test on hardware | the same tests run on the host and bare-metal on QEMU (Cortex-M3) | `cd vendor/ai-accelerator-firmware-library && docker build -t aiafl:dev . && docker run --rm -v "$PWD":/work aiafl:dev tools/lanes.sh qemu` | QEMU is a model. No physical device |
| Resolve cross dependencies across modules | `build-board plan`, `plan --changed`, `plan --since`, `plan --files` | `build-board plan examples/modules.json --changed hal` | |
| Patch validation across many repos, regression isolation, known-good and rollback | `build-board train`, `examples/train`, see [PATCH_TRAIN.md](PATCH_TRAIN.md) | `python examples/train/make_demo.py demo && build-board train run demo/train.json --state demo/state` | Toy C repos on one machine. The Jenkins job ran in a local container, not on a shared server |
| Tests on a pool of cards: health checks, exclusive use, bad card or bad patch | `devices` in a train file, `src/build_board/fleet.py` | `build-board train run demo/cards.json --state demo/state` after the row above | The cards are simulated |
| Internal page for builds and code coverage | `build-board report` (static page), `build-board serve` (JSON API). The library has a Django page | `build-board report examples/firmware/firmware.json --out out` | The page has no login |
| Branching strategy, module and SDK tags | `check` flags a stale tag pin. `vendor/.../tools/release.py` cuts tags and `release/x.y` branches, `docs/BRANCHING.md` | `build-board check examples/modules.json` | Tagging runs against local git only |
| Repo creation, branching for release, dependencies | `vendor/.../docs/MONOREPO_TO_MULTIREPO.md`: one script splits the monorepo into component repos | see the doc | |
| Klocwork and Parasoft in CI | `build-board check` reads Klocwork XML, Parasoft XML, cppcheck XML and SARIF | `build-board check examples/static-formats/formats.json` | Read from sample exports. I have not run Klocwork or Parasoft itself |
| Performance of ML models across frameworks | `build-board bench` times any command. The library's `perf` lane times relu and matvec through the driver | `tools/lanes.sh perf` in the library | Times a model on the host CPU. Not accelerator speed |
| Automation framework so teams run test cases | the library's `tools/lanes.sh` (one entry point per lane), `modules/check.sh`, a concurrent result aggregator | `tools/lanes.sh all` | |
| Build servers, target machines, storage | Dockerfile for the toolchain, Jenkins agent image in `Jenkinsfile` | | The infrastructure I ran is at work, not in this repo |
| Git, Gerrit, Perforce | Git throughout. `plan --files` takes a changed-path list from a Gerrit change or a Perforce changelist, `--strip-prefix //depot/sdk/main/` | `git diff --name-only HEAD~1 \| build-board plan m.json --files -` | Tested with sample path lists. No Gerrit or Perforce server |
| REST interfaces with Django | `vendor/.../dashboard`: models, SQL schema, read-only API, 5 tests | `cd dashboard && python3 manage.py test` in the library | Django lives in the library. build-board stays standard library only |
| Python, shell, Windows batch | Python throughout, `tools/lanes.sh`, `scripts/ci.bat` and `vendor/.../tools/ci.bat`, both run on windows-latest in CI | `scripts\ci.bat examples\modules_ok.json out` | |
| Database schema and SQL | `store.py` (SQLite snapshots), the Django schema | `build-board record examples/accel/accel.json --db b.db` | |
| Open source and commercial licenses | `allowed_licenses`, SPDX scan, `require_spdx`. The library has `tools/license_check.py` | `build-board check examples/accel/accel.json` | An SPDX allowlist is not legal review |
| Train the team | 11 hands-on modules in the library, each with a broken exercise and a checker | `modules/check.sh 01` | |
