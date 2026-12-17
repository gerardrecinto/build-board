from __future__ import annotations

import argparse
import os
import sys

import subprocess

from . import __version__, bench, graph, manifest, report, store


def _deps(data: dict) -> dict[str, list[str]]:
    return {m: list(v.get("deps", [])) for m, v in data["modules"].items()}


def _changed_since(data: dict, base: str, ref: str) -> list[str]:
    """Modules whose \"path\" contains a file changed since ref. Longest matching path wins."""
    paths = {m: v["path"].strip("/") for m, v in data["modules"].items() if v.get("path")}
    if not paths:
        raise ValueError('--since needs a "path" on each module in the manifest')
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=base, capture_output=True, text=True)
    if top.returncode != 0:
        raise ValueError("--since needs the manifest to be inside a git repository")
    root = top.stdout.strip()
    diff = subprocess.run(["git", "diff", "--name-only", f"{ref}...HEAD"], cwd=root, capture_output=True, text=True)
    if diff.returncode != 0:
        raise ValueError(f"git diff {ref}...HEAD failed: {diff.stderr.strip()}")
    return _owners(data, os.path.relpath(base, root), diff.stdout.splitlines())


def _owners(data: dict, rel: str, files: list[str]) -> list[str]:
    """Map changed files (relative to the repo root; rel is the manifest dir inside it) to modules."""
    paths = {m: v["path"].strip("/") for m, v in data["modules"].items() if v.get("path")}
    hit: set[str] = set()
    outside = 0
    for f in files:
        f = f.strip()
        if not f:
            continue
        owner = None
        for m, p in paths.items():
            full = os.path.normpath(os.path.join(rel, p)).replace(os.sep, "/") if rel != "." else p
            if f == full or f.startswith(full + "/"):
                if owner is None or len(full) > len(paths[owner]):
                    owner = m
        if owner:
            hit.add(owner)
        else:
            outside += 1
    if outside:
        print(f"note: {outside} changed file(s) belong to no module path", file=sys.stderr)
    return sorted(hit)


def _changed_files(data: dict, path: str, strip: str) -> list[str]:
    """Modules for a list of changed paths from a file or stdin (Gerrit change, Perforce changelist, anything)."""
    paths = {m: v["path"] for m, v in data["modules"].items() if v.get("path")}
    if not paths:
        raise ValueError('--files needs a "path" on each module in the manifest')
    text = sys.stdin.read() if path == "-" else open(path, encoding="utf-8").read()
    files = []
    for line in text.splitlines():
        line = line.strip()
        if strip and line.startswith(strip):
            line = line[len(strip):]
        files.append(line.lstrip("/"))
    return _owners(data, ".", files)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="build-board", description="Build order, coverage gates and a build page for multi-module SDK builds.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    pl = sub.add_parser("plan", help="print the build order, one parallel level per line")
    pl.add_argument("manifest")
    pl.add_argument("--changed", nargs="+", metavar="MODULE", help="only the modules that must rebuild for this change")
    pl.add_argument("--files", metavar="FILE", help="a list of changed paths, one per line (- for stdin): a Gerrit change, a Perforce changelist, anything")
    pl.add_argument("--strip-prefix", default="", help="remove this prefix from each path in --files, for example //depot/sdk/main/")
    pl.add_argument("--since", metavar="GIT_REF", help="use git diff against this ref and each module's \"path\" to find the changed modules")

    ck = sub.add_parser("check", help="exit 1 if a build failed, coverage is low, or a tag or SDK pin is wrong")
    ck.add_argument("manifest")
    ck.add_argument("--min-coverage", type=float, help="override the manifest's min_coverage")

    rp = sub.add_parser("report", help="write the HTML page")
    rp.add_argument("manifest")
    rp.add_argument("--out", required=True, help="output directory (index.html is written inside)")
    rp.add_argument("--title", default="Build board")

    rc = sub.add_parser("record", help="save this board as a snapshot in a SQLite file")
    rc.add_argument("manifest")
    rc.add_argument("--db", required=True)

    sv = sub.add_parser("serve", help="read-only JSON API over the recorded snapshots")
    sv.add_argument("--db", required=True)
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8080)

    bn = sub.add_parser("bench", help="time a command and write p50, p95 and throughput in the perf file format")
    bn.add_argument("--model", required=True)
    bn.add_argument("--framework", required=True)
    bn.add_argument("--out", required=True, help="perf results file to create or update")
    bn.add_argument("--runs", type=int, default=20)
    bn.add_argument("--warmup", type=int, default=2)
    bn.add_argument("--batch", type=int, default=1, help="items processed per run, for throughput")
    bn.add_argument("command", nargs=argparse.REMAINDER, help="-- the command to time")

    args = p.parse_args(argv)
    try:
        if args.cmd == "bench":
            command = [c for c in args.command if c != "--"]
            if not command:
                print("error: give the command to time after --", file=sys.stderr)
                return 2
            m = bench.measure(command, args.runs, args.warmup, args.batch)
            bench.write(args.out, args.model, args.framework, m)
            print(f"{args.model} on {args.framework}: p50 {m['p50_ms']} ms, p95 {m['p95_ms']} ms, throughput {m['throughput']}/s -> {args.out}")
            return 0
        if args.cmd == "serve":
            store.serve(args.db, args.host, args.port)
            return 0
        data = manifest.load(args.manifest)
        base = os.path.dirname(os.path.abspath(args.manifest))
        if args.cmd == "plan":
            deps = _deps(data)
            if args.files:
                changed = _changed_files(data, args.files, args.strip_prefix)
                for m in graph.affected(deps, changed) if changed else []:
                    print(m)
                return 0
            if args.since:
                changed = _changed_since(data, os.path.dirname(os.path.abspath(args.manifest)), args.since)
                for m in graph.affected(deps, changed) if changed else []:
                    print(m)
                return 0
            if args.changed:
                for m in graph.affected(deps, args.changed):
                    print(m)
            else:
                for i, level in enumerate(graph.levels(deps)):
                    print(f"level {i}: {' '.join(level)}")
            return 0
        board = manifest.build(data, base, getattr(args, "min_coverage", None))
        if args.cmd == "check":
            for prob in board.problems:
                print(prob)
            print(f"{len(board.problems)} problem(s) in {len(board.rows)} modules")
            return 1 if board.problems else 0
        if args.cmd == "record":
            db = store.connect(args.db)
            print(f"recorded snapshot {store.record(db, board)} in {args.db}")
            return 0
        os.makedirs(args.out, exist_ok=True)
        path = os.path.join(args.out, "index.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(report.render(board, args.title))
        print(f"wrote {path}")
        return 0
    except (graph.GraphError, KeyError, OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
