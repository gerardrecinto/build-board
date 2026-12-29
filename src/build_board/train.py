"""Patch train: take many patches across many git repos, keep the ones that work together, publish the result.

1. Each patch is built and tested alone on the golden pins, with every repo that depends on it.
2. The patches that pass are built together. If that fails, a delta-debugging search finds a smallest set
   that cannot ship together, the newest patch in that set is held back, and the rest is tried again.
3. What passes is published as a pinned release, and golden moves to it.

A job is identified by its inputs (source tree, build command, compiler, dependency jobs), so nothing is
built twice and a change rebuilds only the repos it can affect.
"""

from __future__ import annotations

import concurrent.futures as cf
import contextlib
import gzip
import hashlib
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from dataclasses import dataclass, field, replace

from . import coverage, fleet, graph, static

NAMESPACE = "build-board-release"


class TrainError(ValueError):
    pass


@dataclass(frozen=True)
class Patch:
    id: str
    repo: str
    ref: str


@dataclass
class Config:
    sdk: str
    base_dir: str
    paths: dict[str, str]
    bases: dict[str, str]
    deps: dict[str, list[str]]
    build: dict[str, list[str]]
    patches: list[Patch]
    min_coverage: float | None
    max_static_errors: int
    timeout_s: float
    devices: fleet.Config | None = None
    refs: dict[str, str] = field(default_factory=dict)  # patch id: the ref new_patches found it on


@dataclass
class JobResult:
    ok: bool
    stage: str = ""  # build, coverage, static, timeout, device
    detail: str = ""
    seconds: float = 0.0
    flaky: bool = False
    out: str = ""


@dataclass
class Verdict:
    """Outcome of one candidate, a set of pins."""

    ok: bool
    repo: str = ""
    stage: str = ""
    detail: str = ""


@dataclass
class Outcome:
    patch: Patch
    status: str  # shipped, rejected, held
    stage: str = ""
    detail: str = ""
    conflicts_with: list[str] = field(default_factory=list)


@dataclass
class Report:
    baseline: str
    version: str  # empty when nothing was published
    outcomes: list[Outcome]
    jobs_run: int
    jobs_asked: int  # what a full build of every candidate would have run
    seconds: float
    flaky: list[str]
    cards: dict[str, str] = field(default_factory=dict)  # card: why it was taken out, empty when it was used
    card_tests: int = 0


def only(cfg: Config, ids: list[str]) -> Config:
    """The same train with just these patches, in the order given."""
    by_id = {p.id: p for p in cfg.patches}
    unknown = [i for i in ids if i not in by_id]
    if unknown:
        raise TrainError(f"no patch {', '.join(unknown)} in the train file")
    return replace(cfg, patches=[by_id[i] for i in dict.fromkeys(ids)])


def _seen(state: str) -> dict[str, str]:
    try:
        with open(_state_path(state, "seen.json"), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def new_patches(cfg: Config, state: str, pattern: str) -> Config:
    """The same train with every ref like pr/* or refs/pull/*/head that has a commit no train has judged yet, oldest commit first."""
    if pattern.count("*") != 1:
        raise TrainError(f"--new needs one * in it, like pr/* or refs/pull/*/head, not {pattern}")
    full = pattern if pattern.startswith("refs/") else f"refs/heads/{pattern}"
    before, after = full.split("*")
    seen, found = _seen(state), []
    for repo, path in cfg.paths.items():
        if not os.path.isdir(path):
            raise TrainError(f"{repo}: {path} does not exist")
        if "origin" in _git(path, "remote").stdout.decode().split():
            _git(path, "fetch", "-q", "origin", f"+{full}:{full}")
        for line in _git(path, "for-each-ref", "--format=%(committerdate:unix) %(objectname) %(refname)").stdout.decode().splitlines():
            when, sha, ref = line.split(" ", 2)
            if ref.startswith(before) and ref.endswith(after) and len(ref) > len(before) + len(after) and seen.get(f"{repo} {ref}") != sha:
                found.append((int(when or 0), f"{repo}#{ref[len(before):len(ref) - len(after)]}", repo, ref, sha))
    # Pinned to the commit, so a push during the train is picked up by the next one.
    return replace(cfg, patches=[Patch(pid, repo, sha) for _, pid, repo, _, sha in sorted(found)], refs={pid: ref for _, pid, _, ref, _ in found})


def mark_seen(cfg: Config, state: str) -> None:
    """Call after the train, so one that was killed tests the same patches again."""
    seen = _seen(state) | {f"{p.repo} {cfg.refs[p.id]}": p.ref for p in cfg.patches}
    path = _state_path(state, "seen.json")
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(seen, f, indent=2, sort_keys=True)
    os.replace(path + ".tmp", path)


def load(path: str) -> Config:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    base = os.path.dirname(os.path.abspath(path))
    repos = data["repos"]
    deps = {r: list(v.get("deps", [])) for r, v in repos.items()}
    graph.levels(deps)  # raises on a cycle or an unknown dependency
    patches = [Patch(p["id"], p["repo"], p["ref"]) for p in data.get("patches", [])]
    seen: set[str] = set()
    for p in patches:
        if p.repo not in repos:
            raise TrainError(f"{p.id}: unknown repo {p.repo}")
        if p.id in seen:
            raise TrainError(f"patch id {p.id} is used twice")
        seen.add(p.id)
    default = data.get("build")
    build = {r: v.get("build", default) for r, v in repos.items()}
    for r, b in build.items():
        if not b:
            raise TrainError(f'{r}: no build command. Set "build" on the repo or at the top level')
    cov = data.get("min_coverage")
    return Config(
        sdk=data["sdk"],
        base_dir=base,
        paths={r: os.path.join(base, v["path"]) for r, v in repos.items()},
        bases={r: v.get("base", "main") for r, v in repos.items()},
        deps=deps,
        build=build,
        patches=patches,
        min_coverage=None if cov is None else float(cov),
        max_static_errors=int(data.get("max_static_errors", 0)),
        timeout_s=float(data.get("timeout_s", 300)),
        devices=fleet.Config.parse(data["devices"]) if data.get("devices") else None,
    )


# git


def _git(repo: str, *args: str, env: dict | None = None, ok: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess:
    r = subprocess.run(["git", "-c", "core.autocrlf=false", *args], cwd=repo, capture_output=True, env=env)
    if r.returncode not in ok:
        raise TrainError(f"git {args[0]} failed in {repo}: {r.stderr.decode(errors='replace').strip()}")
    return r


def _rev(repo: str, spec: str) -> str:
    return _git(repo, "rev-parse", "--verify", "--quiet", "--end-of-options", spec).stdout.decode().strip()


class Tree:
    """Puts patches on top of a pinned commit without touching any checkout."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._memo: dict[tuple, str | None] = {}

    def resolve(self, repo: str, ref: str) -> str:
        path = self.cfg.paths[repo]
        if not os.path.isdir(path):
            raise TrainError(f"{repo}: {path} does not exist")
        try:
            return _rev(path, ref + "^{commit}")
        except TrainError:
            raise TrainError(f"{repo}: no commit or branch named {ref}") from None

    def apply(self, repo: str, base: str, commits: tuple[str, ...]) -> str | None:
        """Commit with every patch merged in order, or None on a merge conflict."""
        if not commits:
            return base
        memo = (repo, base, commits)
        if memo in self._memo:
            return self._memo[memo]
        head = self.apply(repo, base, commits[:-1])
        out = None
        if head is not None:
            path, new = self.cfg.paths[repo], commits[-1]
            r = _git(path, "merge-tree", "--write-tree", head, new, ok=(0, 1))
            if r.returncode == 0:
                tree = r.stdout.decode().split()[0]
                if tree == _rev(path, head + "^{tree}"):
                    self._memo[memo] = head  # already in, nothing to add
                    return head
                # Identity and dates come from the patch, so the same patches give the same pins.
                name, mail, date = _git(path, "log", "-1", "--format=%an%x00%ae%x00%aI", new).stdout.decode().strip().split("\0")
                env = {**os.environ}
                for who in ("AUTHOR", "COMMITTER"):
                    env.update({f"GIT_{who}_NAME": name, f"GIT_{who}_EMAIL": mail, f"GIT_{who}_DATE": date})
                msg = _git(path, "log", "-1", "--format=%B", new).stdout.decode()
                out = _git(path, "commit-tree", "--no-gpg-sign", tree, "-p", head, "-p", new, "-m", msg, env=env).stdout.decode().strip()
        self._memo[memo] = out
        return out


# building


def find_cc() -> str:
    for c in (os.environ.get("CC"), "cc", "gcc", "clang"):
        if c and shutil.which(c):
            return c
    return ""


class Builder:
    def __init__(self, cfg: Config, state: str, jobs: int, retries: int):
        self.cfg, self.jobs, self.retries = cfg, max(1, jobs), max(0, retries)
        self.cache = os.path.join(state, "cache")
        os.makedirs(self.cache, exist_ok=True)
        self.cc = find_cc()
        ver = subprocess.run([self.cc, "--version"], capture_output=True, text=True).stdout.splitlines()[:1] if self.cc else []
        self.toolchain = [platform.system(), platform.machine(), *ver]
        self.results: dict[str, JobResult] = {}
        self._trees: dict[tuple[str, str], str] = {}
        self.run_count = 0
        self.asked = 0
        self.flaky: list[str] = []

    def keys(self, pins: dict[str, str]) -> dict[str, str]:
        out: dict[str, str] = {}
        for r in graph.order(self.cfg.deps):
            at = (r, pins[r])
            if at not in self._trees:
                self._trees[at] = _rev(self.cfg.paths[r], pins[r] + "^{tree}")
            inputs = {
                "repo": r,
                "tree": self._trees[at],
                "build": self.cfg.build[r],
                "gates": [self.cfg.min_coverage, self.cfg.max_static_errors],
                "toolchain": self.toolchain,
                "deps": {d: out[d] for d in self.cfg.deps[r]},
            }
            out[r] = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
        return out

    def evaluate(self, candidates: list[dict[str, str]]) -> list[Verdict]:
        """Build every candidate as one graph. Jobs two candidates share run once."""
        plans = [self.keys(p) for p in candidates]
        todo: dict[str, tuple[str, str, dict[str, str]]] = {}
        self.asked += sum(len(k) for k in plans)
        for pins, keys in zip(candidates, plans):
            for r, k in keys.items():
                todo.setdefault(k, (r, pins[r], {d: keys[d] for d in self.cfg.deps[r]}))
        self._run(todo)
        out = []
        for keys in plans:
            bad = next((r for r in graph.order(self.cfg.deps) if not self.results[keys[r]].ok), None)
            if bad is None:
                out.append(Verdict(True))
            else:
                j = self.results[keys[bad]]
                out.append(Verdict(False, bad, j.stage, j.detail))
        return out

    def sdk(self, pins: dict[str, str]) -> tuple[str, dict[str, str]]:
        """Key and output directories of a candidate that built, in link order."""
        keys = self.keys(pins)
        return _digest(keys), {r: os.path.join(self.results[keys[r]].out, "out") for r in reversed(graph.order(self.cfg.deps))}

    def _run(self, todo: dict[str, tuple[str, str, dict[str, str]]]) -> None:
        waiting = {}
        for k, job in todo.items():
            if k not in self.results and not self._load(k):
                waiting[k] = job
        running: dict[cf.Future, str] = {}
        with cf.ThreadPoolExecutor(self.jobs) as pool:
            while waiting or running:
                for k in list(waiting):
                    repo, commit, deps = waiting[k]
                    if any(d not in self.results for d in deps.values()):
                        continue
                    del waiting[k]
                    broken = next((n for n, d in deps.items() if not self.results[d].ok), None)
                    if broken:
                        self.results[k] = JobResult(False, "skipped", f"dependency {broken} failed")
                    else:
                        running[pool.submit(self._job, k, repo, commit, deps)] = k
                if not running:
                    continue
                done, _ = cf.wait(running, return_when=cf.FIRST_COMPLETED)
                for f in done:
                    k = running.pop(f)
                    self.results[k] = f.result()
                    self.run_count += 1
                    if self.results[k].flaky:
                        self.flaky.append(todo[k][0])

    def _load(self, key: str) -> bool:
        d = os.path.join(self.cache, key)
        if not os.path.isdir(d):
            return False
        self.results[key] = JobResult(True, out=d)
        return True

    def _dep_dirs(self, deps: dict[str, str]) -> dict[str, str]:
        """Direct and indirect dependencies, nearest first, which is also link order."""
        out: dict[str, str] = {}
        need = set(deps)
        stack = list(deps)
        while stack:
            for d in self.cfg.deps[stack.pop()]:
                if d not in need:
                    need.add(d)
                    stack.append(d)
        known = dict(deps)
        for r in reversed(graph.order(self.cfg.deps)):
            if r in need:
                with open(os.path.join(self.cache, known[r], "deps.json"), encoding="utf-8") as f:
                    known.update(json.load(f))
                out[r] = os.path.join(self.cache, known[r], "out")
        return out

    def _job(self, key: str, repo: str, commit: str, deps: dict[str, str]) -> JobResult:
        start = time.monotonic()
        res = JobResult(False)
        for attempt in range(self.retries + 1):
            res = self._attempt(key, repo, commit, deps)
            if res.ok:
                res.flaky = attempt > 0
                break
        res.seconds = time.monotonic() - start
        return res

    def _attempt(self, key: str, repo: str, commit: str, deps: dict[str, str]) -> JobResult:
        work = tempfile.mkdtemp(prefix=f"tmp-{repo}-", dir=self.cache)
        try:
            src, out = os.path.join(work, "src"), os.path.join(work, "out")
            os.makedirs(src)
            os.makedirs(out)
            tar = _git(self.cfg.paths[repo], "archive", "--format=tar", commit).stdout
            with tarfile.open(fileobj=io.BytesIO(tar)) as t:
                t.extractall(src, filter="data")
            env = {**os.environ, "CC": self.cc, "BB_REPO": repo, "BB_OUT": out, "BB_DEPS": json.dumps(self._dep_dirs(deps))}
            cmd = self.cfg.build[repo]
            try:
                code, log = fleet.run_command(cmd, src, env, self.cfg.timeout_s)
            except OSError as e:
                raise TrainError(f"{repo}: cannot run {cmd[0]}: {e}") from None
            if code is None:
                return JobResult(False, "timeout", f"no result after {self.cfg.timeout_s:g}s")
            if code != 0:
                return JobResult(False, "build", _reason(log) or f"exit code {code}")
            bad = self._gates(out)
            if bad:
                return bad
            with open(os.path.join(work, "deps.json"), "w", encoding="utf-8") as f:
                json.dump(deps, f)
            with open(os.path.join(work, "log.txt"), "w", encoding="utf-8") as f:
                f.write(log)
            _rmtree(src)
            final = os.path.join(self.cache, key)
            os.replace(work, final)
            return JobResult(True, out=final)
        finally:
            _rmtree(work)

    def _gates(self, out: str) -> JobResult | None:
        """A build may leave reports/coverage.* and reports/static.*. The same gates as `check` read them."""
        rep = os.path.join(out, "reports")
        names = sorted(os.listdir(rep)) if os.path.isdir(rep) else []
        for n in names:
            path = os.path.join(rep, n)
            try:
                if n.startswith("coverage.") and self.cfg.min_coverage is not None:
                    pc = coverage.pct(*coverage.read(path))
                    if pc is not None and pc < self.cfg.min_coverage:
                        return JobResult(False, "coverage", f"coverage {pc}% is below {self.cfg.min_coverage:g}%")
                if n.startswith("static."):
                    errs = static.read(path)["error"]
                    if errs > self.cfg.max_static_errors:
                        return JobResult(False, "static", f"{errs} static analysis error(s), limit is {self.cfg.max_static_errors}")
            except (coverage.CoverageError, static.StaticError) as e:
                return JobResult(False, "report", str(e))
        return None


def _digest(keys: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(keys, sort_keys=True).encode()).hexdigest()


def _reason(log: str) -> str:
    lines = [ln.strip() for ln in log.splitlines() if ln.strip()]
    for ln in lines:
        if "FAIL" in ln or any(x in ln.lower() for x in ("error:", "undefined reference", "cannot find")):
            return ln[:200]
    return lines[-1][:200] if lines else ""


def _rmtree(path: str) -> None:
    shutil.rmtree(path, ignore_errors=True)


# isolation


def smallest_failing(items: list, fails) -> list:
    """Delta debugging (ddmin). `fails` takes a list of subsets and returns a bool for each.

    Returns a set that fails and stops failing when any one item is removed.
    """
    n = 2
    while len(items) >= 2:
        size = -(-len(items) // n)
        chunks = [items[i : i + size] for i in range(0, len(items), size)]
        rest = [[x for j, c in enumerate(chunks) if j != i for x in c] for i in range(len(chunks))]
        tries = chunks + (rest if len(chunks) > 2 else [])
        hit = next((t for t, bad in zip(tries, fails(tries)) if bad), None)
        if hit is not None:
            n = 2 if len(hit) <= size else max(n - 1, 2)
            items = hit
        elif n >= len(items):
            break
        else:
            n = min(n * 2, len(items))
    return items


# releases


def _state_path(state: str, *parts: str) -> str:
    return os.path.join(state, *parts)


def known_good(state: str) -> dict | None:
    try:
        with open(_state_path(state, "known-good.json"), encoding="utf-8") as f:
            version = json.load(f)["version"]
    except FileNotFoundError:
        return None
    return read_lock(state, version)


def read_lock(state: str, version: str) -> dict:
    if version not in versions(state):
        raise TrainError(f"no release {version}. Have: {', '.join(versions(state)) or 'none'}")
    with open(_state_path(state, "releases", version, "sdk.lock.json"), encoding="utf-8") as f:
        return json.load(f)


def versions(state: str) -> list[str]:
    d = _state_path(state, "releases")
    return sorted(x for x in os.listdir(d) if not x.startswith("tmp-")) if os.path.isdir(d) else []


def _point(state: str, version: str) -> None:
    tmp = _state_path(state, "known-good.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"version": version}, f)
    os.replace(tmp, _state_path(state, "known-good.json"))
    _sync_release_branch(state)


def _release_branch(state: str) -> dict | None:
    try:
        with open(_state_path(state, "release-branch.json"), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def _sync_release_branch(state: str) -> None:
    """Point the release branch of every repo at golden. Also after a rollback, and after a crash halfway."""
    rb, good = _release_branch(state), known_good(state)
    if rb and good:
        for r, path in rb["paths"].items():
            _git(path, "update-ref", f"refs/heads/{rb['name']}", good["pins"][r])


def use_release_branch(cfg: Config, state: str, name: str) -> None:
    """Remember the branch, after checking that moving it can't lose anybody's work."""
    ours = [read_lock(state, v)["pins"] for v in versions(state)]
    for r, path in cfg.paths.items():
        ref = f"refs/heads/{name}"
        if _git(path, "check-ref-format", ref, ok=(0, 1)).returncode:
            raise TrainError(f"{name} is not a valid branch name")
        if _git(path, "symbolic-ref", "--quiet", "HEAD", ok=(0, 1)).stdout.decode().strip() == ref:
            raise TrainError(f"{r}: {name} is checked out. Pick a branch only the train writes to")
        now = _git(path, "rev-parse", "--verify", "--quiet", ref, ok=(0, 1)).stdout.decode().strip()
        if now and now not in [p.get(r) for p in ours]:
            raise TrainError(f"{r}: {name} has commits this train did not release. Pick another branch")
    tmp = _state_path(state, "release-branch.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"name": name, "paths": {r: os.path.abspath(p) for r, p in cfg.paths.items()}}, f)
    os.replace(tmp, _state_path(state, "release-branch.json"))


@contextlib.contextmanager
def locked(state: str):
    """One train at a time per state directory. A killed train leaves no lock behind, only half-written work, removed here."""
    os.makedirs(state, exist_ok=True)
    path = _state_path(state, "lock")
    try:
        with fleet.file_lock(path, wait=False):
            for d in ("cache", "releases"):
                d = _state_path(state, d)
                for name in os.listdir(d) if os.path.isdir(d) else []:
                    if name.startswith("tmp-"):
                        _rmtree(os.path.join(d, name))
            yield
    except BlockingIOError:
        raise TrainError(f"another train is running on {state}. Wait for it, or use another --state") from None


def _sha256(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def publish(cfg: Config, state: str, b: Builder, pins: dict[str, str], baseline: str, shipped: list[str], key: str | None, cards: list[str] | None = None) -> str:
    """Write a release directory in one move: pins, one archive, checksums, and a signature when there is a key."""
    keys = b.keys(pins)
    digest = _digest(keys)[:8]
    have = versions(state)
    number = int(have[-1].split("-")[0]) + 1 if have else 1
    version = f"{number:04d}-{digest}"
    root = _state_path(state, "releases")
    os.makedirs(root, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="tmp-", dir=root)
    try:
        lock = {"sdk": cfg.sdk, "version": version, "baseline": baseline, "patches": shipped, "toolchain": b.toolchain, "pins": pins}
        if cards:
            lock["devices"] = cards  # every one of them passed on this SDK
        with open(os.path.join(tmp, "sdk.lock.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(lock, f, indent=2)
            f.write("\n")
        tar = f"{cfg.sdk}-{version}.tar.gz"
        _archive(os.path.join(tmp, tar), {r: os.path.join(b.results[keys[r]].out, "out") for r in cfg.deps})
        with open(os.path.join(tmp, "SHA256SUMS"), "w", encoding="utf-8", newline="\n") as f:
            for n in sorted(["sdk.lock.json", tar]):
                f.write(f"{_sha256(os.path.join(tmp, n))}  {n}\n")
        if key:
            r = subprocess.run(["ssh-keygen", "-Y", "sign", "-f", key, "-n", NAMESPACE, os.path.join(tmp, "SHA256SUMS")], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            if r.returncode != 0:
                raise TrainError(f"signing failed: {r.stderr.strip()}")
        for r, sha in pins.items():
            # A ref keeps git from garbage collecting the pinned commit.
            _git(cfg.paths[r], "update-ref", f"refs/build-board/{cfg.sdk}/{version}", sha)
        os.replace(tmp, os.path.join(root, version))
    finally:
        _rmtree(tmp)
    return version


def _archive(path: str, dirs: dict[str, str]) -> None:
    """Same files in, same bytes out: sorted names, no times, no owners. Reports stay out of the package."""
    with open(path, "wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz, tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as t:
        for name in sorted(dirs):
            files = []
            for d, sub, fs in os.walk(dirs[name]):
                if d == dirs[name] and "reports" in sub:
                    sub.remove("reports")
                files += [os.path.join(d, f) for f in fs]
            for f in sorted(files):
                info = tarfile.TarInfo(f"{name}/{os.path.relpath(f, dirs[name]).replace(os.sep, '/')}")
                info.size, info.mode = os.path.getsize(f), 0o644
                with open(f, "rb") as fh:
                    t.addfile(info, fh)


def verify(state: str, version: str, allowed_signers: str | None) -> list[str]:
    """Problems with a published release. An empty list means it is intact, and signed if signers were given."""
    read_lock(state, version)
    d = _state_path(state, "releases", version)
    sums = os.path.join(d, "SHA256SUMS")
    problems, listed = [], set()
    with open(sums, encoding="utf-8") as f:
        for line in f:
            want, name = line.split()
            listed.add(name)
            path = os.path.join(d, os.path.basename(name))
            if not os.path.isfile(path):
                problems.append(f"{name} is missing")
            elif _sha256(path) != want:
                problems.append(f"{name} does not match its checksum")
    for extra in sorted(set(os.listdir(d)) - listed - {"SHA256SUMS", "SHA256SUMS.sig"}):
        problems.append(f"{extra} is not listed in SHA256SUMS")
    if allowed_signers:
        sig = sums + ".sig"
        if not os.path.isfile(sig):
            return problems + ["the release is not signed"]
        who = subprocess.run(["ssh-keygen", "-Y", "find-principals", "-s", sig, "-f", allowed_signers], capture_output=True, text=True)
        name = who.stdout.splitlines()[0].strip() if who.returncode == 0 and who.stdout.strip() else ""
        if not name:
            return problems + ["the signature is not from an allowed signer"]
        with open(sums, "rb") as f:
            r = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", allowed_signers, "-I", name, "-n", NAMESPACE, "-s", sig], stdin=f, capture_output=True, text=True)
        if r.returncode != 0:
            problems.append("the signature does not match SHA256SUMS")
    return problems


def rollback(state: str, to: str | None, allowed_signers: str | None) -> tuple[str, str]:
    """Move golden back to an earlier release that still verifies. Returns (from, to)."""
    with locked(state):
        now = known_good(state)
        if now is None:
            raise TrainError("nothing is published yet")
        target = to or now["baseline"]
        if not target:
            raise TrainError(f"{now['version']} is the first release, there is nothing to go back to")
        problems = verify(state, target, allowed_signers)
        if problems:
            raise TrainError(f"{target} did not verify: {'; '.join(problems)}")
        _point(state, target)
        return now["version"], target


# the train


def run(cfg: Config, state: str, jobs: int = 4, retries: int = 1, sign_key: str | None = None, say=lambda s: None, in_order: bool = False, release_branch: str | None = None) -> Report:
    start = time.monotonic()
    state = os.path.abspath(state)  # jobs run in their own directories
    if sign_key and not os.path.isfile(sign_key):
        raise TrainError(f"no signing key at {sign_key}")
    with locked(state):
        if release_branch:
            use_release_branch(cfg, state, release_branch)
        _sync_release_branch(state)
        tree, b = Tree(cfg), Builder(cfg, state, jobs, retries)
        cards = None
        if cfg.devices:
            cards = fleet.Fleet(cfg.devices, cfg.base_dir, _reason, max(0, retries), say)
        good = known_good(state)
        if good is None:
            pins = {r: tree.resolve(r, cfg.bases[r]) for r in cfg.deps}
            v = b.evaluate([pins])[0]
            if not v.ok:
                raise TrainError(f"the starting point does not build: {v.repo} {v.stage}: {v.detail}")
            if cards:
                cards.start(*b.sdk(pins))
            baseline = publish(cfg, state, b, pins, "", [], sign_key, cards and cards.healthy())
            _point(state, baseline)
            say(f"published {baseline} as the first golden")
        else:
            baseline, pins = good["version"], good["pins"]
            if set(pins) != set(cfg.deps):
                raise TrainError("the repos in the train file differ from the golden release. Use a new --state")
            v = b.evaluate([pins])[0]
            if not v.ok:
                raise TrainError(f"golden {baseline} no longer builds here: {v.repo} {v.stage}: {v.detail}")
            if cards:
                cards.start(*b.sdk(pins))
        say(f"golden is {baseline}")

        commits = {p.id: tree.resolve(p.repo, p.ref) for p in cfg.patches}

        def candidate(ps: list[Patch]) -> dict[str, str] | None:
            out = dict(pins)
            for r in {p.repo for p in ps}:
                sha = tree.apply(r, pins[r], tuple(commits[p.id] for p in ps if p.repo == r))
                if sha is None:
                    return None
                out[r] = sha
            return out

        def judge(sets: list[list[Patch]], alone: bool = False) -> list[Verdict]:
            """Build, then test on cards: one card for a patch alone, every healthy card for patches together."""
            cands = [candidate(s) for s in sets]
            real = iter(b.evaluate([c for c in cands if c is not None]))
            out = [Verdict(False, "", "conflict", "does not merge") if c is None else next(real) for c in cands]
            todo = [i for i, v in enumerate(out) if v.ok] if cards else []

            def on_cards(n: int) -> fleet.Result:
                key, dirs = b.sdk(cands[todo[n]])
                return cards.any_card(n, key, dirs) if alone else cards.every_card(key, dirs)

            with cf.ThreadPoolExecutor(len(cfg.devices.names) if cards else 1) as pool:
                for i, res in zip(todo, pool.map(on_cards, range(len(todo)))):
                    if not res.ok:
                        out[i] = Verdict(False, "", "device", res.detail)
            return out

        found: dict[str, Outcome] = {}
        alive: list[Patch] = []

        def first_look():
            """Each patch on golden, or with in_order on golden plus every patch accepted before it."""
            if not in_order:
                yield from zip(cfg.patches, judge([[p] for p in cfg.patches], alone=True))
                return
            for p in cfg.patches:
                v = judge([[*alive, p]], alone=True)[0]
                base = f"G + {len(alive)}" if alive else "G"
                say(f"{base} + {p.id}: {'test passed, moved to staging' if v.ok else 'test failed, check-in rejected'}")
                yield p, v

        for p, v in first_look():
            if v.ok:
                alive.append(p)
            else:
                where = "" if v.repo in ("", p.repo) else f"breaks {v.repo}: "
                found[p.id] = Outcome(p, "rejected", v.stage, where + v.detail)
        say(f"{'staging holds' if in_order else 'alone:'} {len(alive)} of {len(cfg.patches)} patches{'' if in_order else ' pass'}")

        while alive:
            v = judge([alive])[0]
            if v.ok:
                break
            bad = smallest_failing(alive, lambda sets: [not x.ok for x in judge(sets)])
            why = judge([bad])[0]
            held = bad[-1]
            others = [p.id for p in bad[:-1]]
            where = f"{why.repo}: " if why.repo else ""
            # On its own it passed on one card. Alone in the failing set, it fails on another one.
            found[held.id] = Outcome(held, "held" if others else "rejected", why.stage, where + why.detail, others)
            alive.remove(held)
            say(f"together: {', '.join(others + [held.id])} cannot ship together, holding {held.id}" if others else f"together: {held.id} fails on another card, rejecting it")

        version = ""
        final = candidate(alive) if alive else None
        old = {p.id for p in alive if candidate([p]) == pins}
        if final is not None and final != pins:
            version = publish(cfg, state, b, final, baseline, [p.id for p in alive if p.id not in old], sign_key, cards and cards.healthy())
            _point(state, version)
            say(f"staging merged all together: test passed, {version} is the new golden" + (f" and is on the {branch['name']} branch" if (branch := _release_branch(state)) else ""))
        for p in alive:
            found[p.id] = Outcome(p, "shipped", detail=f"already in {baseline}" if p.id in old else "")
        return Report(baseline, version, [found[p.id] for p in cfg.patches], b.run_count, b.asked, time.monotonic() - start, sorted({*b.flaky, *(cards.flaky if cards else [])}),
            {n: cards.lost.get(n, "") for n in cfg.devices.names} if cards else {}, cards.tests_run if cards else 0)
