#!/usr/bin/env bash
# Checks one candidate of qualcomm/cloud-ai-sdk. The patch train runs this in a clean export of the commit.
# The tests in utils need pandas and no card. The C++ sample needs Qualcomm's SDK headers, so it is not compiled.
set -euo pipefail
python3 -m compileall -q utils samples
n=0
while IFS= read -r t; do
    echo "== $t"
    (cd "$(dirname "$t")" && python3 -m pytest -q "$(basename "$t")")
    n=$((n + 1))
done < <(find utils -name 'test_*.py' | sort)
if [ "$n" = 0 ]; then echo "no tests found in utils" >&2; exit 1; fi
mkdir -p "$BB_OUT"
echo "$n test files passed" | tee "$BB_OUT/tests.txt"
