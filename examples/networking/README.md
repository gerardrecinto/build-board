# Networking SDK gates

This board gates a release of [embedded-networking-lab](https://github.com/gerardrecinto/embedded-networking-lab) ([site](https://gerardrecinto.github.io/embedded-networking-lab/)): a C/C++ network library and a small Linux network driver. `gates.sh` runs the lab's own builds and tests, `adapt.py` turns the reports into a manifest, and `build-board check` gives the verdict.

| Gate | Where it shows on the board |
|---|---|
| GCC and Clang build, GoogleTest, coverage floor 80%, cppcheck, SPDX licenses | `parser`, `netio` |
| ASan, UBSan, TSan | `sanitizers` |
| ARM64 cross compile, tests under qemu-user | `arm64` |
| 12 network fault scenarios on real network namespaces | `scenarios` |
| Kernel driver in a QEMU arm64 guest, plus load on the runner kernel | `driver` |
| TCP echo p50, p95 and request rate against `BASE_REF` on the same runner | `netio` |

[`recorded/`](recorded) holds the reports from one CI run, unedited. Check them again with:

```bash
build-board check examples/networking/recorded/networking.json
```

Run it live: Actions, "Networking SDK gates", Run workflow. To gate another release, change `lab.env`.

Limits: QEMU is emulation and the benchmark is loopback on a shared runner, so neither says anything about real hardware. The perf limit is 50% because that runner is noisy. When `BASE_REF` equals `LAB_REF` the perf gate only measures that noise.
