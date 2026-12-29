#!/usr/bin/env bash
# Builds one candidate of the Cloud AI 100 SDK. The patch train runs this in a clean export of the commit.
set -euo pipefail
# Every candidate is a full build. ccache only skips recompiling files that did not change, mostly protobuf.
if command -v ccache >/dev/null; then
    export CMAKE_C_COMPILER_LAUNCHER=ccache CMAKE_CXX_COMPILER_LAUNCHER=ccache CCACHE_BASEDIR="$PWD" CCACHE_NOHASHDIR=1
fi
bash bootstrap.sh
cmake --build build -j"$(nproc)"
if command -v ccache >/dev/null; then ccache -s; fi
mkdir -p "$BB_OUT/bin"
# Hosted runners have no card, so this only proves the tools start.
for tool in qaic-runner qaic-device-partition; do
    "build/utils/$tool/$tool" -h >/dev/null
    cp "build/utils/$tool/$tool" "$BB_OUT/bin/"
done
