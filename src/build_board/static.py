"""Read static analysis results: SARIF, cppcheck XML, Klocwork XML, Parasoft XML.

Counts are per level: error, warning, note. The format is detected from the file.
Klocwork and Parasoft can export SARIF, which is the safest input. The XML readers
are written from the documented report shapes and tested on sample files only.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET

LEVELS = ("error", "warning", "note")


class StaticError(ValueError):
    pass


def read(path: str) -> dict[str, int]:
    with open(path, encoding="utf-8", errors="replace") as f:
        head = f.read(4096).lstrip()
    if head.startswith("<"):
        return xml(path)
    return sarif(path)


def sarif(path: str) -> dict[str, int]:
    """Count findings per SARIF level. A result with no level counts as a warning, as the spec says."""
    with open(path, encoding="utf-8", errors="replace") as f:
        try:
            doc = json.load(f)
        except json.JSONDecodeError as e:
            raise StaticError(f"{path}: not JSON ({e.msg})") from e
    if not isinstance(doc, dict) or not isinstance(doc.get("runs"), list):
        raise StaticError(f"{path}: not a SARIF file (no runs list)")
    counts = {k: 0 for k in LEVELS}
    for run in doc["runs"]:
        for res in run.get("results", []):
            if res.get("suppressions"):
                continue
            level = res.get("level", "warning")
            counts[level if level in counts else "warning"] += 1
    return counts


def xml(path: str) -> dict[str, int]:
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as e:
        raise StaticError(f"{path}: invalid XML ({e})") from e
    counts = {k: 0 for k in LEVELS}
    tag = root.tag.split("}")[-1]
    if tag == "results":  # cppcheck --xml
        for err in root.iter("error"):
            sev = err.get("severity", "warning")
            counts["error" if sev == "error" else "note" if sev in ("information", "debug") else "warning"] += 1
    elif tag in ("errorList", "problems") or root.find(".//problem") is not None:  # Klocwork kwxmlreport
        for p in root.iter("problem"):
            if (p.findtext("state") or "").strip().lower() in ("ignore", "not a problem", "fix", "fixed"):
                continue
            code = (p.findtext("severityCode") or "").strip()
            counts["error" if code in ("1", "2") else "warning" if code == "3" else "note"] += 1
    elif tag == "ResultsSession" or root.find(".//StdViol") is not None:  # Parasoft C/C++test
        for v in root.iter():
            name = v.tag.split("}")[-1]
            if name in ("StdViol", "FlowViol", "DupViol"):
                if (v.get("supp") or "").lower() == "true":
                    continue
                sev = v.get("sev", "3")
                counts["error" if sev in ("1", "2") else "warning" if sev == "3" else "note"] += 1
    else:
        raise StaticError(f"{path}: XML root <{tag}> is not cppcheck, Klocwork or Parasoft")
    return counts
