#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Run the gates inside a checkout of embedded-networking-lab and leave reports in $OUT.
# A failed gate is recorded and the run goes on, so the board shows everything that broke.
#   usage: gates.sh host|arm OUT [BASE_CHECKOUT]
# host: x86_64 throwaway VM with docker, cmake, gtest, gcovr, cppcheck, cross toolchain, kernel headers.
# arm:  arm64 runner with docker (QEMU guest test).
set -uo pipefail
lane=$1
mkdir -p "$2/status" "$2/logs"
OUT=$(cd "$2" && pwd)
BASE=${3:-}

gate() {
    local name=$1; shift
    if "$@" >"$OUT/logs/$name.log" 2>&1; then echo passed >"$OUT/status/$name"; else echo failed >"$OUT/status/$name"; tail -n 30 "$OUT/logs/$name.log"; fi
    echo "$name: $(cat "$OUT/status/$name")"
}

build() { # build dir, then cmake arguments
    local dir=$1; shift
    cmake -S . -B "$dir" "$@" && cmake --build "$dir" -j4
}

unit() {
    build build-gate || return 1
    local rc=0
    ./build-gate/test_parser --gtest_output=xml:"$OUT/parser.xml" || rc=1
    ./build-gate/test_core --gtest_output=xml:"$OUT/netio.xml" || rc=1
    return $rc
}

coverage() {
    build build-cov -DCMAKE_BUILD_TYPE=Debug -DCMAKE_C_FLAGS=--coverage -DCMAKE_CXX_FLAGS=--coverage \
        -DCMAKE_EXE_LINKER_FLAGS=--coverage && ctest --test-dir build-cov || return 1
    gcovr -r . build-cov --filter 'src/(parser|pcap)\.c' --cobertura "$OUT/parser.cov.xml" &&
        gcovr -r . build-cov --filter 'src/(net|netlink)\.cpp' --cobertura "$OUT/netio.cov.xml"
}

static_scan() { # module name, then files
    local name=$1; shift
    cppcheck --xml --enable=warning,performance,portability --inline-suppr --suppress=missingIncludeSystem \
        --suppress=normalCheckLevelMaxBranches -Iinclude "$@" 2>"$OUT/$name.static.xml"
}

sanitizers() {
    make docker-image && make docker-asan && make docker-tsan
}

case $lane in
host)
    # benchmarks first: the container lanes below leave a root-owned build/ with other paths
    gate bench make bench
    if [ -n "$BASE" ]; then gate bench-base make -C "$BASE" bench; cp "$BASE/results/bench.json" "$OUT/bench-base.json"; fi
    rm -rf build
    gate gcc build build-gcc -DCMAKE_C_COMPILER=gcc -DCMAKE_CXX_COMPILER=g++
    gate clang build build-clang -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++
    gate unit unit
    gate coverage coverage
    gate static-parser static_scan parser src/parser.c src/pcap.c
    gate static-netio static_scan netio src/net.cpp src/netlink.cpp
    gate sanitizers sanitizers
    gate arm64 scripts/cross_arm64.sh
    gate scenarios make docker-scenarios
    gate kmod sudo ENL_DISPOSABLE_VM=1 scripts/kmod_host_test.sh
    cp results/scenarios.json results/kmod-host.json results/bench.json "$OUT/"
    # the module sources, so build-board reads their SPDX tags
    mkdir -p "$OUT/src/parser" "$OUT/src/netio" "$OUT/src/driver"
    cp src/parser.c src/pcap.c "$OUT/src/parser/"
    cp src/net.cpp src/netlink.cpp "$OUT/src/netio/"
    cp kernel/enlnet/*.c "$OUT/src/driver/"
    git rev-parse --short=10 HEAD >"$OUT/commit"
    ;;
arm)
    gate qemu make docker-image docker-qemu
    cp results/qemu.json "$OUT/"
    ;;
*)
    echo "usage: gates.sh host|arm OUT [BASE_CHECKOUT]" >&2
    exit 2
    ;;
esac
exit 0 # the verdict is build-board's, from the recorded statuses
