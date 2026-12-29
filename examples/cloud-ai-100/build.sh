#!/usr/bin/env bash
# Builds one candidate of the Cloud AI 100 SDK. The patch train runs this in a clean export of the commit.
set -euo pipefail
bash bootstrap.sh
cmake --build build -j"$(nproc)"
mkdir -p "$BB_OUT/bin"
# Hosted runners have no card, so this only proves the tools start.
for tool in qaic-runner qaic-device-partition; do
    "build/utils/$tool/$tool" -h >/dev/null
    cp "build/utils/$tool/$tool" "$BB_OUT/bin/"
done
