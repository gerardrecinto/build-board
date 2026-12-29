"""Run device tests on a pool of cards, and tell a bad card from a bad patch.

- One test at a time per card. The lock is per machine, so two trains can share the pool.
- A failure is followed by a health check. If the card is unhealthy the card is taken out and the test moves
  to another one. If the card is fine, the patch failed.
- A candidate that takes down two cards is blamed itself, so one bad patch can't use up the pool.
"""

from __future__ import annotations

import concurrent.futures as cf
import contextlib
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, field


class FleetError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    names: list[str]
    test: list[str]
    health: list[str]
    min_healthy: int
    timeout_s: float

    @staticmethod
    def parse(data: dict) -> Config:
        names = list(data["names"])
        if not names or len(set(names)) != len(names):
            raise FleetError("devices: names must be a list of different cards")
        least = int(data.get("min_healthy", len(names)))
        if not 1 <= least <= len(names):
            raise FleetError(f"devices: min_healthy must be between 1 and {len(names)}")
        return Config(names, list(data["test"]), list(data["health"]), least, float(data.get("timeout_s", 60)))


def run_command(cmd: list[str], cwd: str, env: dict, timeout_s: float) -> tuple[int | None, str]:
    """Exit code and output. The code is None on a timeout, and then every process it started is killed too."""
    cmd = [sys.executable if c == "{python}" else c for c in cmd]
    posix = os.name == "posix"
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=posix)
    try:
        out = p.communicate(timeout=timeout_s)[0]
        return p.returncode, out.decode(errors="replace")
    except subprocess.TimeoutExpired:
        if posix:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(p.pid, signal.SIGKILL)
        else:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        return None, p.communicate()[0].decode(errors="replace")


@contextlib.contextmanager
def file_lock(path: str, wait: bool = True):
    """The system drops this lock when the process ends, also after a crash. Raises BlockingIOError if it is taken and wait is False."""
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o666)
    try:
        if os.name == "posix":
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        else:
            import msvcrt

            while True:
                try:
                    msvcrt.locking(fd, msvcrt.LK_LOCK if wait else msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if not wait:
                        raise BlockingIOError(path) from None
        yield
    finally:
        os.close(fd)


@dataclass
class Result:
    ok: bool
    detail: str = ""


@dataclass
class Fleet:
    cfg: Config
    cwd: str
    reason: object  # turns a log into one line
    retries: int = 1
    say: object = lambda s: None
    lost: dict[str, str] = field(default_factory=dict)
    tests_run: int = 0
    flaky: list[str] = field(default_factory=list)

    def __post_init__(self):
        self._mutex = threading.Lock()
        self._memo: dict[tuple[str, str], Result] = {}  # (candidate, card)
        self._cards = {n: threading.Lock() for n in self.cfg.names}

    def healthy(self) -> list[str]:
        return [n for n in self.cfg.names if n not in self.lost]

    @contextlib.contextmanager
    def _lease(self, card: str):
        name = hashlib.sha256(card.encode()).hexdigest()[:16]
        with self._cards[card], file_lock(os.path.join(tempfile.gettempdir(), f"build-board-device-{name}.lock")):
            yield

    def _command(self, cmd: list[str], card: str, sdk: dict[str, str]) -> str:
        """Empty when it passed, otherwise why not."""
        env = {**os.environ, "BB_DEVICE": card, "BB_SDK": json.dumps(sdk)}
        try:
            code, log = run_command(cmd, self.cwd, env, self.cfg.timeout_s)
        except OSError as e:
            raise FleetError(f"cannot run {cmd[0]}: {e}") from None
        if code is None:
            return f"no result after {self.cfg.timeout_s:g}s"
        return "" if code == 0 else self.reason(log) or f"exit code {code}"

    def _lose(self, card: str, why: str) -> None:
        with self._mutex:
            if card in self.lost:
                return
            self.lost[card] = why
        self.say(f"{card} is out: {why}")

    def _require_enough(self) -> None:
        have = len(self.healthy())
        if have < self.cfg.min_healthy:
            raise FleetError(f"{have} of {len(self.cfg.names)} cards are healthy, {self.cfg.min_healthy} needed. known-good did not move")

    def start(self, key: str, sdk: dict[str, str]) -> None:
        """Health check every card, then prove it on the known-good SDK. A card that fails what already works is the problem."""

        def one(card: str) -> str:
            with self._lease(card):
                why = self._command(self.cfg.health, card, {})
                if why:
                    return f"health check: {why}"
                with self._mutex:
                    self.tests_run += 1
                why = self._command(self.cfg.test, card, sdk)
                self._memo[key, card] = Result(not why)
                return f"fails on known-good: {why}" if why else ""

        for card, why in zip(self.cfg.names, self._map(one, self.cfg.names)):
            if why:
                self._lose(card, why)
        self._require_enough()

    def _map(self, fn, items: list) -> list:
        with cf.ThreadPoolExecutor(max(1, len(items))) as pool:
            return list(pool.map(fn, items))

    def _on(self, key: str, sdk: dict[str, str], card: str) -> Result | None:
        """None when the card went down during the test, so there is no verdict."""
        with self._lease(card):
            if card in self.lost:
                return None
            if (key, card) in self._memo:
                return self._memo[key, card]
            why = ""
            for attempt in range(self.retries + 1):
                with self._mutex:
                    self.tests_run += 1
                why = self._command(self.cfg.test, card, sdk)
                if not why:
                    if attempt:
                        self.flaky.append(card)
                    break
                sick = self._command(self.cfg.health, card, {})
                if sick:
                    self._lose(card, f"{sick}, after: {why}")
                    return None
            self._memo[key, card] = Result(not why, f"{card}: {why}" if why else "")
            return self._memo[key, card]

    def any_card(self, index: int, key: str, sdk: dict[str, str]) -> Result:
        """Test on one card. The index picks it, so the same train uses the same cards every time."""
        downed = []
        while True:
            self._require_enough()
            cards = self.healthy()
            card = cards[index % len(cards)]
            r = self._on(key, sdk, card)
            if r is not None:
                return r
            downed.append(card)
            if len(downed) == 2:
                return Result(False, f"took down {downed[0]} and {downed[1]}")

    def every_card(self, key: str, sdk: dict[str, str]) -> Result:
        """Test on all healthy cards. A release must pass this."""
        cards = self.healthy()
        results = self._map(lambda c: self._on(key, sdk, c), cards)
        bad = next((r for r in results if r is not None and not r.ok), None)
        if bad:
            return bad
        downed = [c for c, r in zip(cards, results) if r is None]
        if len(downed) >= 2:
            return Result(False, f"took down {' and '.join(downed)}")
        self._require_enough()
        return Result(True)
