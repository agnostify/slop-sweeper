from __future__ import annotations

import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

DAY = 86400
CANARY = "SYNTHETIC_CONTENT_MARKER"


def write(path: Path, size: int = 0, age_days: float = 0, content: bytes = b"", now: float | None = None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        if content:
            f.write(content)
        if size:
            f.truncate(size)
    age(path, age_days, now)
    return path


def age(path: Path, days: float, now: float | None = None):
    t = (now or time.time()) - days * DAY
    os.utime(path, (t, t), follow_symlinks=False)


class HomeCase(unittest.TestCase):
    """Each test gets a throwaway HOME; nothing touches the real one."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="slop-sweeper-test-")).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.now = time.time()

    def tearDown(self):
        for root, dirs, _ in os.walk(self.tmp):
            for d in dirs:
                p = os.path.join(root, d)
                if not os.path.islink(p):
                    os.chmod(p, 0o700)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def build_fixture(self):
        h, now = self.home, self.now
        dev = h / "Developer"
        # stale project with heavy build output
        write(dev / "oldapp" / "package.json", content=b"{}", age_days=90, now=now)
        write(dev / "oldapp" / "src" / "index.js", content=CANARY.encode(), age_days=90, now=now)
        write(dev / "oldapp" / "node_modules" / "dep" / "big.js", size=300 * 1024 * 1024, age_days=90, now=now)
        for d in ("src", "node_modules/dep", "node_modules"):
            age(dev / "oldapp" / d, 90, now)
        # active project: build output must be left alone
        write(dev / "liveapp" / "package.json", content=b"{}", now=now)
        write(dev / "liveapp" / ".next" / "cache.bin", size=200 * 1024 * 1024, age_days=60, now=now)
        # copy-style names
        write(dev / "site" / "package.json", content=b"{}", age_days=40, now=now)
        write(dev / "site copy" / "package.json", content=b"{}", age_days=40, now=now)
        # symlink pointing outside: must not be followed or named
        outside = self.tmp / "offlimits"
        write(outside / "PRIVATE_CANARY", size=500 * 1024 * 1024, age_days=100, now=now)
        os.symlink(outside, dev / "linked")
        # unreadable folder: skipped, not fatal
        locked = dev / "locked"
        write(locked / "package.json", content=b"{}", age_days=50, now=now)
        os.chmod(locked, 0)
        # agent sessions
        for i in range(3):
            write(h / ".claude" / "projects" / "p" / f"PRIVATE_CHAT{i}.jsonl", size=120 * 1024 * 1024,
                  content=CANARY.encode(), age_days=45, now=now)
        write(h / ".codex" / "sessions" / "2026" / "TEST_SAMPLE.jsonl", size=1024, age_days=1, now=now)
        # stale agent worktree
        write(h / ".codex" / "worktrees" / "abc" / "repo" / "file.txt", size=10 * 1024 * 1024,
              age_days=40, now=now)
        for p in (h / ".codex" / "worktrees" / "abc" / "repo", h / ".codex" / "worktrees" / "abc"):
            age(p, 40, now)
        return dev

    def snapshot(self):
        out = {}
        tops = [self.home / "Developer", self.home / ".claude", self.home / ".codex", self.tmp / "offlimits"]
        for top in tops:
            for root, dirs, files in os.walk(top):
                for name in files + dirs:
                    p = os.path.join(root, name)
                    try:
                        st = os.lstat(p)
                    except OSError:
                        continue
                    out[p] = (st.st_size, st.st_mtime_ns, st.st_mode)
        return out
