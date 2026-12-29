from __future__ import annotations

import argparse
import os
import sys

import subprocess

from . import __version__, bench, graph, manifest, report, store, train, train_page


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


def _train(args: argparse.Namespace) -> int:
    if args.train_cmd == "run":
        cfg = train.load(args.manifest)
        if args.only:
            cfg = train.only(cfg, args.only)
        if args.new:
            cfg = train.new_patches(cfg, args.state, args.new)
            print(f"new: {', '.join(p.id for p in cfg.patches) or 'nothing'}", flush=True)
            if not cfg.patches and train.known_good(args.state):
                return 0
        r = train.run(cfg, args.state, args.jobs, args.retries, args.sign_key, say=lambda m: print(m, flush=True), in_order=args.in_order, release_branch=args.release_branch)
        if args.new:
            train.mark_seen(cfg, args.state)
        print()
        for o in r.outcomes:
            why = f"with {', '.join(o.conflicts_with)}: " if o.conflicts_with else ""
            print(f"{o.patch.id}  {o.patch.repo:<10} {o.status:<9} {why}{o.detail}".rstrip())
        print()
        shipped = sum(o.status == "shipped" for o in r.outcomes)
        print(f"{shipped} of {len(r.outcomes)} patches shipped in {r.version}" if r.version else f"nothing new to publish, golden stays {r.baseline}")
        print(f"{r.jobs_run} builds in {r.seconds:.1f}s. Building every candidate in full would take {r.jobs_asked}")
        if r.cards:
            used = [c for c, why in r.cards.items() if not why]
            print(f"{r.card_tests} card tests on {', '.join(used)}")
            for c, why in r.cards.items():
                if why:
                    print(f"{c} was taken out: {why}")
        if r.flaky:
            print(f"flaky, passed on a retry: {', '.join(r.flaky)}")
        if r.version and not args.sign_key:
            print("the release is not signed, pass --sign-key to sign it")
        if args.db:
            print(f"recorded train {store.record_train(store.connect(args.db), r)} in {args.db}")
        if args.out:
            os.makedirs(args.out, exist_ok=True)
            path = os.path.join(args.out, "index.html")
            with open(path, "w", encoding="utf-8") as f:
                f.write(train_page.render(r))
            print(f"wrote {path}")
        return 0 if shipped == len(r.outcomes) else 1
    good = train.known_good(args.state)
    if good is None:
        print(f"error: no releases in {args.state}. Start with: build-board train run TRAIN_JSON --state {args.state}", file=sys.stderr)
        return 2
    if args.train_cmd == "status":
        for v in train.versions(args.state):
            lock = train.read_lock(args.state, v)
            print(f"{'*' if v == good['version'] else ' '} {v}  {len(lock['patches'])} patches on {lock['baseline'] or 'the starting point'}")
        return 0
    if args.train_cmd == "verify":
        version = args.version or good["version"]
        problems = train.verify(args.state, version, args.allowed_signers)
        for x in problems:
            print(f"{version}: {x}")
        if not problems:
            print(f"{version}: checksums match" + (", signature is good" if args.allowed_signers else ", signature not checked"))
        return 1 if problems else 0
    old, new = train.rollback(args.state, args.to, args.allowed_signers)
    print(f"golden moved from {old} to {new}")
    return 0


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

    tr = sub.add_parser("train", help="test many patches across many git repos, ship the ones that work together")
    ts = tr.add_subparsers(dest="train_cmd", required=True)
    ru = ts.add_parser("run", help="validate every patch, isolate the bad ones, publish the rest")
    ru.add_argument("manifest", metavar="TRAIN_JSON")
    ru.add_argument("--jobs", type=int, default=os.cpu_count() or 4, help="parallel builds")
    ru.add_argument("--retries", type=int, default=1, help="extra tries for a failed job. One that then passes is reported as flaky")
    pick = ru.add_mutually_exclusive_group()
    pick.add_argument("--only", nargs="+", metavar="ID", help="run just these patches, for example the one that was pushed")
    pick.add_argument("--new", metavar="REF", help="run the refs no train has tested yet, for example 'pr/*' or 'refs/pull/*/head'. Fetches from origin if the repo has one")
    ru.add_argument("--in-order", action="store_true", help="test each patch on top of the ones accepted before it, like a merge queue, instead of each one alone")
    ru.add_argument("--release-branch", metavar="NAME", help="keep this branch of every repo at golden, so it only ever holds what passed")
    ru.add_argument("--sign-key", metavar="FILE", help="SSH private key that signs the release")
    ru.add_argument("--db", metavar="FILE", help="save the result to this SQLite file")
    ru.add_argument("--out", metavar="DIR", help="write an HTML page here")
    st = ts.add_parser("status", help="list releases and show which one is golden")
    ve = ts.add_parser("verify", help="check a release's checksums, and its signature if you pass --allowed-signers")
    ve.add_argument("version", nargs="?", help="default: golden")
    rb = ts.add_parser("rollback", help="move golden back to an earlier release")
    rb.add_argument("--to", metavar="VERSION", help="default: the release before the current one")
    for x in (ru, st, ve, rb):
        x.add_argument("--state", required=True, metavar="DIR", help="where releases, golden and the build cache live")
    for x in (ve, rb):
        x.add_argument("--allowed-signers", metavar="FILE", help="ssh allowed_signers file. The release must be signed by one of them")

    args = p.parse_args(argv)
    try:
        if args.cmd == "train":
            return _train(args)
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
    except KeyboardInterrupt:
        print("stopped. It is safe to run the same command again", file=sys.stderr)
        return 130
    except (graph.GraphError, KeyError, OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
