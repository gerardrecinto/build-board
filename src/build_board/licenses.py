"""Find SPDX license tags in source files, so a module's license comes from its code."""

from __future__ import annotations

import os
import re

TAG = re.compile(r"SPDX-License-Identifier:\s*([A-Za-z0-9.\-+ ()]+?)\s*(?:\*/|-->|$)", re.M)
EXT = {".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".py", ".sh", ".s", ".S", ".ld", ".java", ".go", ".rs", ".js", ".ts"}


def scan(root: str) -> tuple[dict[str, int], int]:
    """Returns ({spdx id: file count}, files with no tag). Looks at the first 8 lines of each source file."""
    ids: dict[str, int] = {}
    untagged = 0
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if not x.startswith(".") and x not in ("build", "node_modules"))
        for name in sorted(files):
            if os.path.splitext(name)[1] not in EXT:
                continue
            try:
                with open(os.path.join(d, name), encoding="utf-8", errors="replace") as f:
                    head = "".join(f.readline() for _ in range(8))
            except OSError:
                continue
            m = TAG.search(head)
            if m:
                ids[m.group(1).strip()] = ids.get(m.group(1).strip(), 0) + 1
            else:
                untagged += 1
    return ids, untagged
