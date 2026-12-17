"""Firmware size from `size` output (GNU Berkeley format), checked against budgets."""

from __future__ import annotations


class SizeError(ValueError):
    pass


def read(path: str) -> dict[str, int]:
    """Sums every object in the file. flash = text + data, ram = data + bss."""
    text = data = bss = 0
    seen = False
    with open(path, encoding="utf-8", errors="replace") as f:
        for raw in f:
            parts = raw.split()
            if len(parts) < 6 or parts[0] == "text" or not parts[0].isdigit():
                continue
            if parts[-1] == "(TOTALS)":
                continue
            text += int(parts[0])
            data += int(parts[1])
            bss += int(parts[2])
            seen = True
    if not seen:
        raise SizeError(f"{path}: no `size` output lines (expected: text data bss dec hex filename)")
    return {"text": text, "data": data, "bss": bss, "flash": text + data, "ram": data + bss}


def check(sz: dict[str, int], cfg: dict, base: dict[str, int] | None = None) -> list[str]:
    msgs = []
    for key, label in (("max_flash", "flash"), ("max_ram", "ram")):
        if key in cfg and sz[label] > int(cfg[key]):
            msgs.append(f"{label} {sz[label]} B is over the {int(cfg[key])} B budget")
    pct = cfg.get("max_growth_pct")
    if base is not None and pct is not None:
        for label in ("flash", "ram"):
            if base[label] > 0 and (sz[label] - base[label]) * 100.0 / base[label] > float(pct):
                msgs.append(f"{label} grew {(sz[label] - base[label]) * 100.0 / base[label]:.1f}% from {base[label]} B to {sz[label]} B, limit {pct}%")
    return msgs
