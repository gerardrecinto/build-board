"""Unit test results from JUnit-style XML (ctest --output-junit, GoogleTest, cmocka, pytest, Jenkins)."""

from __future__ import annotations

import xml.etree.ElementTree as ET


class TestsError(ValueError):
    __test__ = False


def read(path: str) -> tuple[int, int, int]:
    """Returns (total, failed, skipped). Failures and errors both count as failed."""
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as e:
        raise TestsError(f"{path}: invalid XML ({e})") from e
    total = failed = skipped = 0
    cases = list(root.iter("testcase"))
    if cases:
        for c in cases:
            total += 1
            if c.find("failure") is not None or c.find("error") is not None:
                failed += 1
            elif c.find("skipped") is not None or c.get("status") in ("notrun", "disabled"):
                skipped += 1
        return total, failed, skipped
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    if not suites:
        raise TestsError(f"{path}: no testsuite or testcase elements")
    for s in suites:
        total += int(s.get("tests", "0"))
        failed += int(s.get("failures", "0")) + int(s.get("errors", "0"))
        skipped += int(s.get("skipped", "0"))
    return total, failed, skipped
