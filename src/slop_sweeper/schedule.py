"""One per-user launchd job that runs the same read-only sweep on a schedule."""

from __future__ import annotations

import os
import plistlib
import re
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable
from xml.parsers.expat import ExpatError

from .state import ensure_private_dir, state_dir, symlink_in_path, write_atomic

LABEL = "io.github.agnostify.slop-sweeper"
LAUNCHCTL = "/bin/launchctl"
MIN_INTERVAL = 15 * 60
MAX_INTERVAL = 7 * 86400

Runner = Callable[[list[str]], tuple[int, str]]


class ScheduleError(Exception):
    pass


def default_runner(cmd: list[str]) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)
    return p.returncode, (p.stdout + p.stderr).strip()


def plist_path(home: Path) -> Path:
    return home / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def parse_spec(spec: str, at: str | None = None) -> dict:
    """'daily' (calendar, default 09:30), 'hourly', or '<n>m' / '<n>h' intervals."""
    spec = spec.strip().lower()
    if spec == "daily":
        hour, minute = 9, 30
        if at:
            m = re.fullmatch(r"(\d{1,2}):(\d{2})", at.strip())
            if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
                raise ScheduleError("--at must look like 09:30 (24-hour clock)")
            hour, minute = int(m.group(1)), int(m.group(2))
        return {"kind": "daily", "hour": hour, "minute": minute}
    if at:
        raise ScheduleError("--at only works with 'daily'")
    if spec == "hourly":
        return {"kind": "interval", "seconds": 3600}
    m = re.fullmatch(r"(\d+)\s*(m|min|h|hr)", spec)
    if not m:
        raise ScheduleError("schedule must be daily, hourly, or an interval like 30m or 6h")
    seconds = int(m.group(1)) * (60 if m.group(2) in ("m", "min") else 3600)
    if not MIN_INTERVAL <= seconds <= MAX_INTERVAL:
        raise ScheduleError("interval must be between 15m and 168h")
    return {"kind": "interval", "seconds": seconds}


def describe(parsed: dict) -> str:
    if parsed["kind"] == "daily":
        return f"daily at {parsed['hour']:02d}:{parsed['minute']:02d}"
    s = parsed["seconds"]
    return "hourly" if s == 3600 else (f"every {s // 3600}h" if s % 3600 == 0 else f"every {s // 60}m")


def installed_entry_point(executable: str | None = None, prefix: str | None = None, base_prefix: str | None = None) -> str:
    """The console script that belongs to the environment running this code.

    Only <venv>/bin/slop-sweeper next to the running interpreter is accepted; PATH is never
    searched, so the job cannot end up pointing at some other program. The path is made
    absolute but not resolved, so 'uv tool upgrade' keeps it valid.
    """
    executable = executable or sys.executable
    prefix = prefix or sys.prefix
    base_prefix = base_prefix or getattr(sys, "base_prefix", sys.prefix)
    if not executable or os.path.abspath(prefix) == os.path.abspath(base_prefix):
        raise ScheduleError("slop-sweeper is not running from its own install. "
                            "Install it with 'uv tool install' (see README), then schedule it.")
    entry = Path(os.path.abspath(executable)).parent / "slop-sweeper"
    if Path(os.path.abspath(prefix)) not in entry.parents:
        raise ScheduleError("slop-sweeper's command is not inside its install; reinstall with uv tool install")
    text = str(entry)
    if "/.cache/uv/" in text or "/archive-v0/" in text or "/builds-v0/" in text:
        raise ScheduleError("slop-sweeper is running from a temporary uvx copy. Install it with "
                            "'uv tool install' (see README), then schedule it.")
    try:
        st = os.lstat(entry)
    except OSError:
        raise ScheduleError(f"installed command not found at {entry}; reinstall with uv tool install")
    if not stat.S_ISREG(st.st_mode) or not os.access(entry, os.X_OK):
        raise ScheduleError(f"{entry} is not a runnable file; reinstall with uv tool install")
    return text


def build_plist(entry: str, parsed: dict, home: Path, roots: list[str]) -> bytes:
    args = [entry, "scan", "--quiet", "--scheduled"]
    for r in roots:
        args += ["--root", r]
    log = str(state_dir(home) / "schedule.log")
    data = {
        "Label": LABEL,
        "ProgramArguments": args,
        "RunAtLoad": False,
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "Nice": 10,
        "StandardOutPath": log,
        "StandardErrorPath": log,
        # Pin HOME so the job sweeps and saves to the same home it was scheduled from.
        "EnvironmentVariables": {"HOME": str(home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
    }
    if parsed["kind"] == "daily":
        data["StartCalendarInterval"] = {"Hour": parsed["hour"], "Minute": parsed["minute"]}
    else:
        data["StartInterval"] = parsed["seconds"]
    return plistlib.dumps(data)


def _read_existing(path: Path) -> tuple[bytes | None, dict | None]:
    try:
        fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None, None
    except OSError as e:
        raise ScheduleError(f"{path} is a symlink or unreadable; refusing to touch it ({e.strerror})")
    with os.fdopen(fd, "rb") as f:
        raw = f.read()
    try:
        data = plistlib.loads(raw)
    except (plistlib.InvalidFileException, ExpatError, ValueError, TypeError, OverflowError):
        data = None
    return raw, data if isinstance(data, dict) else None


def _is_ours(data: dict | None) -> bool:
    if not data or data.get("Label") != LABEL:
        return False
    args = data.get("ProgramArguments") or []
    return (isinstance(args, list) and len(args) >= 4 and isinstance(args[0], str)
            and os.path.basename(args[0]) == "slop-sweeper"
            and args[1:4] == ["scan", "--quiet", "--scheduled"])


def describe_plist(data: dict) -> str:
    if "StartCalendarInterval" in data:
        c = data["StartCalendarInterval"]
        return f"daily at {c.get('Hour', 0):02d}:{c.get('Minute', 0):02d}"
    if "StartInterval" in data:
        return describe({"kind": "interval", "seconds": int(data["StartInterval"])})
    return "unknown"


class Scheduler:
    def __init__(self, home: Path, run: Runner = default_runner, uid: int | None = None,
                 sleep: Callable[[float], None] = time.sleep):
        self.home = home
        self.run = run
        self.uid = os.getuid() if uid is None else uid
        self.sleep = sleep
        self.path = plist_path(home)

    @property
    def target(self) -> str:
        return f"gui/{self.uid}/{LABEL}"

    def loaded(self) -> bool:
        code, _ = self.run([LAUNCHCTL, "print", self.target])
        return code == 0

    def _check_paths(self) -> None:
        if symlink_in_path(self.path, self.home):
            raise ScheduleError(f"a folder on the way to {self.path} is a symlink; refusing to touch it")

    def _orphan_is_ours(self) -> bool:
        """A job with our label is loaded but has no job file. Only claim it if launchd
        says it runs a slop-sweeper scheduled scan."""
        code, out = self.run([LAUNCHCTL, "print", self.target])
        lines = [line.strip() for line in out.splitlines()]
        return code == 0 and any(
            line.endswith("/slop-sweeper") and lines[i + 1:i + 4] == ["scan", "--quiet", "--scheduled"]
            for i, line in enumerate(lines))

    def _guard_live_label(self, raw: bytes | None) -> None:
        if raw is None and self.loaded() and not self._orphan_is_ours():
            raise ScheduleError(f"a launchd job named {LABEL} is running that slop-sweeper did not set up; "
                                "leaving it alone")

    def _bootout(self) -> None:
        if self.loaded():
            code, out = self.run([LAUNCHCTL, "bootout", self.target])
            if code != 0 and self.loaded():
                raise ScheduleError(f"could not stop the existing job: {out}")

    def _bootstrap(self) -> None:
        code, out = self.run([LAUNCHCTL, "bootstrap", f"gui/{self.uid}", str(self.path)])
        if code == 0 or self.loaded():
            return
        self.sleep(1.0)  # launchd can lag right after a bootout; check state, then retry once
        if self.loaded():
            return
        code, out = self.run([LAUNCHCTL, "bootstrap", f"gui/{self.uid}", str(self.path)])
        if code != 0 and not self.loaded():
            raise ScheduleError(f"launchctl bootstrap failed: {out}")

    def install(self, parsed: dict, entry: str, roots: list[str]) -> str:
        if not os.path.isabs(entry):
            raise ScheduleError("the scheduled command must be an absolute path")
        self._check_paths()
        old_raw, old = _read_existing(self.path)
        if old_raw is not None and not _is_ours(old):
            raise ScheduleError(f"{self.path} exists and was not made by slop-sweeper; leaving it alone")
        self._guard_live_label(old_raw)
        new = build_plist(entry, parsed, self.home, roots)
        ensure_private_dir(state_dir(self.home), base=self.home)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._check_paths()
        self._bootout()
        write_atomic(self.path, new, mode=0o600)
        try:
            self._bootstrap()
        except ScheduleError:
            # put things back the way they were
            if old_raw is not None:
                write_atomic(self.path, old_raw, mode=0o600)
                try:
                    self._bootstrap()
                except ScheduleError:
                    pass
            else:
                self.path.unlink()
            raise
        return describe(parsed)

    def remove(self) -> str:
        self._check_paths()
        raw, data = _read_existing(self.path)
        if raw is not None and not _is_ours(data):
            raise ScheduleError(f"{self.path} was not made by slop-sweeper; leaving it alone")
        self._guard_live_label(raw)
        was_loaded = self.loaded()
        self._bootout()
        if raw is not None:
            self.path.unlink()
        if raw is None and not was_loaded:
            return "No schedule was set."
        return "Schedule removed. Manual scans still work."

    def status(self) -> dict:
        self._check_paths()
        raw, data = _read_existing(self.path)
        info = {"plist": str(self.path), "installed": raw is not None, "loaded": self.loaded(),
                "ours": _is_ours(data), "schedule": None, "program": None}
        if data and info["ours"]:
            info["schedule"] = describe_plist(data)
            info["arguments"] = data["ProgramArguments"]
            info["program"] = data["ProgramArguments"][0]
        return info
