"""Create the demo: ten small git repos that form one SDK, and twenty patches for them, each on its own branch.

    python examples/train/make_demo.py demo

The C code is a toy model written for this demo. No real device or product is behind it.
"""

import json
import os
import subprocess
import sys

BUILD = r'''"""Build one repo: a static library from src/, then tests/ with coverage. Works with gcc and clang."""
import json, os, shutil, subprocess, sys
from pathlib import Path

CC, OUT = os.environ.get("CC", "cc"), Path(os.environ["BB_OUT"])
NAME, DEPS = os.environ["BB_REPO"], json.loads(os.environ["BB_DEPS"])
FLAGS = ["-std=c11", "-Wall", "-Wextra", "-Werror", "-Iinclude", *(f"-I{d}/include" for d in DEPS.values())]


def run(*cmd, **kw):
    r = subprocess.run([str(c) for c in cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **kw)
    if r.returncode:
        sys.exit(r.stdout or f"FAIL: {cmd[0]} exited {r.returncode}")
    return r.stdout


if not shutil.which(CC):
    sys.exit(f"error: no C compiler ({CC}). Install gcc or clang")
src = sorted(Path("src").glob("*.c"))
(OUT / "lib").mkdir()
shutil.copytree("include", OUT / "include")
objs = []
for s in src:
    run(CC, *FLAGS, "-O2", "-c", s, "-o", f"{s.stem}.o")
    objs.append(f"{s.stem}.o")
run("ar", "rcs", OUT / "lib" / f"lib{NAME}.a", *objs, env={**os.environ, "ZERO_AR_DATE": "1"})

libs = [f"{d}/lib/lib{n}.a" for n, d in DEPS.items()]
for s in [*src, *sorted(Path("tests").glob("*.c"))]:
    run(CC, *FLAGS, "--coverage", "-O0", "-c", s, "-o", f"cov_{s.stem}.o")
exe = Path("cov_test.exe").resolve()
run(CC, "--coverage", *sorted(Path(".").glob("cov_*.o")), *libs, "-o", exe)
print(run(exe), end="")

# clang writes coverage files that only LLVM's gcov can read
clang = "clang" in run(CC, "--version")
llvm = sorted((p.name for d in os.environ["PATH"].split(os.pathsep) if Path(d).is_dir() for p in Path(d).glob("llvm-cov*")), key=len)
gcov = [llvm[0], "gcov"] if clang and llvm else ["gcov"]
if shutil.which(gcov[0]) and (not clang or llvm or sys.platform == "darwin"):
    (OUT / "reports").mkdir()
    with open(OUT / "reports" / "coverage.info", "w") as f:
        for s in src:
            run(*gcov, "-o", f"cov_{s.stem}.o", s)
            f.write(f"SF:{NAME}/{s.as_posix()}\n")
            for line in Path(f"{s.name}.gcov").read_text(errors="replace").splitlines():
                count, number, _ = line.split(":", 2)
                count, number = count.strip().rstrip("*"), number.strip()
                if number != "0" and count != "-":
                    f.write(f"DA:{number},{0 if count[0] in '#=' else int(count)}\n")
            f.write("end_of_record\n")
'''

CARD = r'''"""A simulated accelerator card. `card.py health` and `card.py test` are what a real rig would replace.

card0 and card1 are revision A. card2 is revision B, whose queue holds 10 bytes. card3 is broken.
"""
import json, os, subprocess, sys, tempfile
from pathlib import Path

CARDS = {"card0": 16, "card1": 16, "card2": 10, "card3": None}
card = os.environ["BB_DEVICE"]
if sys.argv[1] == "health":
    sys.exit("FAIL link is down" if CARDS[card] is None else 0)
sdk = json.loads(os.environ["BB_SDK"])  # repo to output directory, in link order
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp, "device_test.exe")
    cmd = [os.environ.get("CC", "cc"), "-std=c11", *(f"-I{d}/include" for d in sdk.values()),
           str(Path(__file__).with_name("device_test.c")), *(f"{d}/lib/lib{n}.a" for n, d in sdk.items()), "-o", str(exe)]
    subprocess.run(cmd, check=True)
    sys.exit(subprocess.run([str(exe), str(CARDS[card])]).returncode)
'''

DEVICE_TEST = r'''/* One small job on a card: a full frame must fit its queue, and the numbers must match the reference. */
#include <stdio.h>
#include <stdlib.h>
#include "dma.h"
#include "driver.h"
#include "runtime.h"

#define N 8
#define TOLERANCE 1

int main(int argc, char **argv) {
    static const int8_t in[N] = {-128, -1, 0, 1, 50, 100, 126, 127};
    static const int8_t want[N] = {0, 0, 0, 1, 50, 100, 126, 127};
    int8_t v[N];
    int queue = argc > 1 ? atoi(argv[1]) : 0;

    if ((int)DMA_BURST + 1 > queue) {
        printf("FAIL a full frame is %d bytes, the queue holds %d\n", (int)DMA_BURST + 1, queue);
        return 1;
    }
    for (int i = 0; i < N; i++)
        v[i] = in[i];
    if (drv_open() != 0 || rt_run(v, N) != 0) {
        puts("FAIL the job did not run");
        return 1;
    }
    for (int i = 0; i < N; i++)
        if (abs(v[i] - want[i]) > TOLERANCE) {
            printf("FAIL output %d is %d, the reference is %d\n", i, v[i], want[i]);
            return 1;
        }
    return 0;
}
'''

CHECK = """#ifndef CHECK_H
#define CHECK_H
#include <stdio.h>
#include <stdlib.h>
#define CHECK(x) do { if (!(x)) { printf("FAIL %s:%d %s\\n", __FILE__, __LINE__, #x); exit(1); } } while (0)
#endif
"""


def hdr(name, body):
    g = name.upper() + "_H"
    return f"#ifndef {g}\n#define {g}\n#include <stdint.h>\n{body}#endif\n"


# name: (dependencies, header, source, test body)
REPOS = {
    "common": ([], "uint8_t crc8(const uint8_t *p, unsigned n);\n",
        "uint8_t crc8(const uint8_t *p, unsigned n) {\n    uint8_t c = 0;\n    while (n--) {\n        c ^= *p++;\n        for (int i = 0; i < 8; i++)\n            c = (uint8_t)((c & 0x80) ? (c << 1) ^ 0x07 : c << 1);\n    }\n    return c;\n}\n",
        '    const uint8_t v[] = "123456789";\n    CHECK(crc8(v, 9) == 0xF4);\n'),
    "regs": (["common"], "#define REG_CTRL 0u\n#define REG_STATUS 1u\n#define REG_COUNT 8u\nuint32_t reg_read(unsigned r);\nvoid reg_write(unsigned r, uint32_t v);\n",
        "static volatile uint32_t bank[REG_COUNT];\n\nuint32_t reg_read(unsigned r) {\n    return bank[r % REG_COUNT];\n}\n\nvoid reg_write(unsigned r, uint32_t v) {\n    bank[r % REG_COUNT] = v;\n}\n",
        "    reg_write(REG_CTRL, 5);\n    CHECK(reg_read(REG_CTRL) == 5);\n    CHECK(reg_read(REG_STATUS) == 0);\n"),
    "ring": (["common"], "#define RING_CAP 16u\ntypedef struct { uint8_t b[RING_CAP]; unsigned head, len; } ring_t;\nint ring_put(ring_t *r, uint8_t v);\nint ring_get(ring_t *r, uint8_t *v);\n",
        "int ring_put(ring_t *r, uint8_t v) {\n    if (r->len == RING_CAP)\n        return -1;\n    r->b[(r->head + r->len++) % RING_CAP] = v;\n    return 0;\n}\n\nint ring_get(ring_t *r, uint8_t *v) {\n    if (r->len == 0)\n        return -1;\n    *v = r->b[r->head];\n    r->head = (r->head + 1) % RING_CAP;\n    r->len--;\n    return 0;\n}\n",
        "    ring_t r = {0};\n    uint8_t v = 0;\n    CHECK(ring_get(&r, &v) == -1);\n    for (unsigned i = 0; i < RING_CAP; i++)\n        CHECK(ring_put(&r, (uint8_t)i) == 0);\n    CHECK(ring_put(&r, 99) == -1);\n    for (unsigned i = 0; i < RING_CAP; i++) {\n        CHECK(ring_get(&r, &v) == 0);\n        CHECK(v == i);\n    }\n"),
    "hal": (["regs"], "int hal_reset(void);\nint hal_ready(void);\n",
        '#include "regs.h"\n\nint hal_reset(void) {\n    reg_write(REG_CTRL, 1);\n    reg_write(REG_STATUS, 1);\n    return 0;\n}\n\nint hal_ready(void) {\n    return (reg_read(REG_STATUS) & 1u) != 0;\n}\n',
        "    CHECK(!hal_ready());\n    CHECK(hal_reset() == 0);\n    CHECK(hal_ready());\n"),
    "dma": (["hal", "ring"], '#include "ring.h"\n#define DMA_BURST 8u\nint dma_push(ring_t *r, const uint8_t *src, unsigned n);\n',
        '#include "hal.h"\n\nint dma_push(ring_t *r, const uint8_t *src, unsigned n) {\n    if (!hal_ready() || n > DMA_BURST)\n        return -1;\n    for (unsigned i = 0; i < n; i++)\n        if (ring_put(r, src[i]))\n            return -1;\n    return (int)n;\n}\n',
        '    ring_t r = {0};\n    uint8_t d[DMA_BURST + 1] = {0};\n    CHECK(dma_push(&r, d, 1) == -1);\n    hal_reset();\n    CHECK(dma_push(&r, d, DMA_BURST) == (int)DMA_BURST);\n    CHECK(dma_push(&r, d, DMA_BURST + 1) == -1);\n'),
    "fw_ctrl": (["hal"], "int fw_boot(void);\nuint32_t fw_version(void);\n",
        '#include "hal.h"\n\nint fw_boot(void) {\n    hal_reset();\n    return hal_ready() ? 0 : -1;\n}\n\nuint32_t fw_version(void) {\n    return 0x010000u;\n}\n',
        "    CHECK(fw_boot() == 0);\n    CHECK(fw_version() >> 16 == 1);\n"),
    "fw_comm": (["dma", "common"], '#include "ring.h"\nint comm_send(ring_t *r, const uint8_t *p, unsigned n);\n',
        '#include "common.h"\n#include "dma.h"\n\n/* A frame is the payload followed by one CRC byte. */\nint comm_send(ring_t *r, const uint8_t *p, unsigned n) {\n    if (dma_push(r, p, n) < 0)\n        return -1;\n    return ring_put(r, crc8(p, n));\n}\n',
        '    ring_t r = {0};\n    uint8_t d[DMA_BURST] = {1, 2, 3};\n    CHECK(comm_send(&r, d, 3) == -1);\n    hal_reset();\n    /* a full burst and its CRC must fit in an empty ring */\n    CHECK(comm_send(&r, d, DMA_BURST) == 0);\n    CHECK(r.len == DMA_BURST + 1);\n'),
    "driver": (["fw_ctrl", "fw_comm"], "int drv_open(void);\nint drv_submit(const uint8_t *p, unsigned n);\n",
        '#include "fw_comm.h"\n#include "fw_ctrl.h"\n\nstatic ring_t queue;\n\nint drv_open(void) {\n    queue = (ring_t){0};\n    return fw_boot();\n}\n\nint drv_submit(const uint8_t *p, unsigned n) {\n    return comm_send(&queue, p, n);\n}\n',
        "    uint8_t d[4] = {1, 2, 3, 4};\n    CHECK(drv_submit(d, 4) == -1);\n    CHECK(drv_open() == 0);\n    CHECK(drv_submit(d, 4) == 0);\n"),
    "runtime": (["driver"], "int rt_relu(int8_t *v, unsigned n);\nint rt_run(int8_t *v, unsigned n);\n",
        '#include "driver.h"\n\nint rt_relu(int8_t *v, unsigned n) {\n    for (unsigned i = 0; i < n; i++)\n        if (v[i] < 0)\n            v[i] = 0;\n    return 0;\n}\n\nint rt_run(int8_t *v, unsigned n) {\n    rt_relu(v, n);\n    return drv_submit((const uint8_t *)v, n);\n}\n',
        "    int8_t v[4] = {-1, 2, -3, 4};\n    CHECK(drv_open() == 0);\n    CHECK(rt_run(v, 4) == 0);\n    CHECK(v[0] == 0 && v[1] == 2 && v[2] == 0 && v[3] == 4);\n"),
    "tools": (["runtime"], "int tool_selftest(void);\n",
        '#include "driver.h"\n#include "runtime.h"\n\nint tool_selftest(void) {\n    int8_t v[2] = {-5, 5};\n    return drv_open() == 0 && rt_run(v, 2) == 0 && v[0] == 0 ? 0 : 1;\n}\n',
        "    CHECK(tool_selftest() == 0);\n"),
}

TEST_INCLUDES = {"dma": ["hal"], "fw_comm": ["dma", "hal"], "runtime": ["driver"]}

# (id, repo, what it says, [(file, old text, new text)])
S, H, T = "src/{r}.c", "include/{r}.h", "tests/test_{r}.c"
PATCHES = [
    ("P01", "common", "crc8: name the polynomial", [(S, "0x07", "CRC_POLY"), (S, "uint8_t crc8(", "#define CRC_POLY 0x07\n\nuint8_t crc8(")]),
    ("P02", "regs", "add REG_IRQ", [(H, "#define REG_COUNT", "#define REG_IRQ 2u\n#define REG_COUNT")]),
    ("P03", "hal", "clear status before reset", [(S, "    reg_write(REG_CTRL, 1);\n", "    reg_write(REG_STATUS, 0);\n    reg_write(REG_CTRL, 1);\n")]),
    ("P04", "hal", "log the reset reason", [(S, "    return 0;\n", "    return reset_reason;\n")]),
    ("P05", "fw_ctrl", "firmware version 1.1", [(S, "0x010000u", "0x010100u")]),
    ("P06", "driver", "reject empty submits", [(S, "    return comm_send(&queue, p, n);\n", "    if (n == 0)\n        return -1;\n    return comm_send(&queue, p, n);\n"), (T, "    CHECK(drv_submit(d, 4) == 0);\n", "    CHECK(drv_submit(d, 4) == 0);\n    CHECK(drv_submit(d, 0) == -1);\n")]),
    ("P07", "ring", "simplify the full check", [(S, "r->len == RING_CAP)", "r->len > RING_CAP)")]),
    ("P08", "runtime", "relu: unsigned index comment", [(S, "int rt_relu(", "/* max(0, x), in place */\nint rt_relu(")]),
    ("P09", "ring", "ring: 12 entries to save RAM", [(H, "RING_CAP 16u", "RING_CAP 12u")]),
    ("P10", "tools", "selftest checks both values", [(S, "v[0] == 0 ?", "v[0] == 0 && v[1] == 5 ?")]),
    ("P11", "regs", "reg_write returns the old value through a pointer", [(H, "void reg_write(unsigned r, uint32_t v);", "void reg_write(unsigned r, uint32_t v, uint32_t *old);"), (S, "void reg_write(unsigned r, uint32_t v) {\n", "void reg_write(unsigned r, uint32_t v, uint32_t *old) {\n    if (old)\n        *old = bank[r % REG_COUNT];\n"), (T, "reg_write(REG_CTRL, 5);", "uint32_t old = 9;\n    reg_write(REG_CTRL, 5, &old);\n    CHECK(old == 0);\n    reg_write(REG_CTRL, 5, 0);")]),
    ("P12", "common", "crc8: test the empty buffer", [(T, "== 0xF4);\n", "== 0xF4);\n    CHECK(crc8(v, 0) == 0);\n")]),
    ("P13", "runtime", "add saturating add", [(H, "int rt_relu(", "int8_t rt_sat_add(int8_t a, int8_t b);\nint rt_relu("), (S, "int rt_relu(", "int8_t rt_sat_add(int8_t a, int8_t b) {\n    int s = a + b;\n    if (s > 127)\n        return 127;\n    if (s < -128)\n        return -128;\n    return (int8_t)s;\n}\n\nint rt_relu(")]),
    ("P14", "fw_ctrl", "boot: test a second boot", [(T, "    CHECK(fw_boot() == 0);\n", "    CHECK(fw_boot() == 0);\n    CHECK(fw_boot() == 0);\n")]),
    ("P15", "dma", "dma: 14 byte bursts", [(H, "DMA_BURST 8u", "DMA_BURST 14u")]),
    ("P16", "fw_comm", "frame format comment", [(S, "one CRC byte.", "one CRC-8 byte, polynomial 0x07.")]),
    ("P17", "driver", "test a second open", [(T, "    CHECK(drv_open() == 0);\n", "    CHECK(drv_open() == 0);\n    CHECK(drv_open() == 0);\n")]),
    ("P18", "driver", "reject oversized submits", [(S, "    return comm_send(&queue, p, n);\n", "    if (n > 255)\n        return -2;\n    return comm_send(&queue, p, n);\n"), (T, "    CHECK(drv_submit(d, 4) == 0);\n", "    CHECK(drv_submit(d, 4) == 0);\n    CHECK(drv_submit(d, 300) == -2);\n")]),
    ("P19", "ring", "ring: comment the wrap", [(S, "int ring_put(", "/* head is the oldest byte, writes wrap at RING_CAP */\nint ring_put(")]),
    ("P20", "hal", "hal: test ready after two resets", [(T, "    CHECK(hal_ready());\n", "    CHECK(hal_ready());\n    CHECK(hal_reset() == 0);\n    CHECK(hal_ready());\n")]),
]

# The second train starts from what the first one released. All four pass their own tests.
CARD_PATCHES = [
    ("P21", "dma", "dma: 10 byte bursts", [(H, "DMA_BURST 8u", "DMA_BURST 10u")]),
    ("P22", "runtime", "relu: keep some headroom", [(S, "            v[i] = 0;\n", "            v[i] = 0;\n        else\n            v[i] = (int8_t)(v[i] > 100 ? 100 : v[i]);\n")]),
    ("P23", "runtime", "send one byte per frame, retry while the queue is full", [(S, "    return drv_submit((const uint8_t *)v, n);\n", "    unsigned sent = 0;\n    while (n - sent > 1)\n        if (drv_submit((const uint8_t *)v + sent, 1) == 0)\n            sent++;\n    return drv_submit((const uint8_t *)v + sent, n - sent);\n")]),
    ("P24", "tools", "run the selftest twice", [(T, "    CHECK(tool_selftest() == 0);\n", "    CHECK(tool_selftest() == 0);\n    CHECK(tool_selftest() == 0);\n")]),
]


def git(repo, *args):
    who = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "Demo"), ("EMAIL", "demo@example.com"), ("DATE", "2026-01-01T00:00:00Z"))}
    r = subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false", *args], cwd=repo, env={**os.environ, **who}, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"git {args[0]} failed in {repo}: {r.stderr}")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="\n") as f:
        f.write(text)


def main(out):
    if os.path.exists(out):
        sys.exit(f"{out} already exists. Delete it or pick another name")
    for name, (_deps, header, source, test) in REPOS.items():
        repo = os.path.join(out, "repos", name)
        write(os.path.join(repo, "build.py"), BUILD)
        write(os.path.join(repo, "include", f"{name}.h"), hdr(name, header))
        write(os.path.join(repo, "src", f"{name}.c"), f'#include "{name}.h"\n{source}')
        inc = "".join(f'#include "{x}.h"\n' for x in ["check", name, *TEST_INCLUDES.get(name, [])])
        write(os.path.join(repo, "tests", "check.h"), CHECK)
        write(os.path.join(repo, "tests", f"test_{name}.c"), f'{inc}\nint main(void) {{\n{test}    puts("{name}: ok");\n    return 0;\n}}\n')
        git(repo, "init", "-q", "-b", "main")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", f"{name}: first version")
    for pid, name, title, edits in PATCHES + CARD_PATCHES:
        repo = os.path.join(out, "repos", name)
        git(repo, "checkout", "-q", "-b", f"patch/{pid}", "main")
        for file, old, new in edits:
            path = os.path.join(repo, file.format(r=name))
            text = open(path, newline="").read()
            assert old in text, (pid, old)
            i = text.rindex(old) if file == T and pid != "P17" and pid != "P14" else text.index(old)
            write(path, text[:i] + new + text[i + len(old):])
        git(repo, "commit", "-q", "-a", "-m", title)
        git(repo, "checkout", "-q", "main")
    train = {
        "sdk": "demo-sdk",
        "min_coverage": 80,
        "build": ["{python}", "build.py"],
        "repos": {n: {"path": f"repos/{n}", "deps": d} for n, (d, *_rest) in REPOS.items()},
        "patches": [{"id": p, "repo": r, "ref": f"patch/{p}"} for p, r, *_rest in PATCHES],
    }
    write(os.path.join(out, "train.json"), json.dumps(train, indent=2) + "\n")
    write(os.path.join(out, "card.py"), CARD)
    write(os.path.join(out, "device_test.c"), DEVICE_TEST)
    train["patches"] = [{"id": p, "repo": r, "ref": f"patch/{p}"} for p, r, *_rest in CARD_PATCHES]
    train["devices"] = {
        "names": ["card0", "card1", "card2", "card3"],
        "min_healthy": 3,
        "timeout_s": 10,
        "health": ["{python}", "card.py", "health"],
        "test": ["{python}", "card.py", "test"],
    }
    write(os.path.join(out, "cards.json"), json.dumps(train, indent=2) + "\n")
    print(f"wrote {len(REPOS)} repos, {len(PATCHES)} patches in train.json and {len(CARD_PATCHES)} in cards.json to {out}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "demo")
