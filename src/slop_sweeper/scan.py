"""Bounded, metadata-only filesystem sweep.

Rules this module keeps:
- only names, sizes and timestamps (lstat); never opens or reads file contents
- never follows symlinks (they are counted and skipped, never named)
- never runs project code or git, never changes anything
- skips folders it cannot read, and stops at entry and time budgets
"""

from __future__ import annotations

import os
import re
import stat
import time
from dataclasses import dataclass, field
from pathlib import Path

from .state import symlink_in_path

DAY = 86400

# Known agent tool folders under $HOME (generic; nothing user specific).
AGENT_DIRS = [
    ("Claude Code", ".claude"),
    ("Codex", ".codex"),
    ("Shared agent skills", ".agents"),
    ("Cursor", ".cursor"),
    ("Gemini CLI", ".gemini"),
    ("Continue", ".continue"),
    ("Windsurf", ".windsurf"),
    ("Codeium", ".codeium"),
    ("GitHub Copilot", ".copilot"),
]

# Session and log stores inside agent folders. Files are only stat'ed.
SESSION_STORES = [
    ("Claude Code", ".claude/projects"),
    ("Claude Code", ".claude/todos"),
    ("Claude Code", ".claude/shell-snapshots"),
    ("Claude Code", ".claude/debug"),
    ("Claude Code", ".claude/file-history"),
    ("Codex", ".codex/sessions"),
    ("Codex", ".codex/archived_sessions"),
    ("Codex", ".codex/log"),
    ("Gemini CLI", ".gemini/tmp"),
]

# Folders where agent tools keep extra checkouts; each child is one copy.
WORKTREE_STORES = [".codex/worktrees", ".claude/worktrees", ".cursor/worktrees", ".t3/worktrees"]

DEFAULT_PROJECT_ROOTS = ["Developer", "Projects"]

PROJECT_MARKERS = {
    ".git", "package.json", "pyproject.toml", "setup.py", "requirements.txt", "Cargo.toml",
    "go.mod", "pom.xml", "build.gradle", "Gemfile", "composer.json", "Package.swift",
    "deno.json",
}
DEBRIS_ALWAYS = {
    "node_modules", ".next", ".nuxt", ".turbo", ".parcel-cache", ".svelte-kit", ".angular",
    ".expo", ".vercel", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", ".gradle",
    "DerivedData", "__pycache__",
}
DEBRIS_IN_PROJECT = {"dist", "build", "out", ".output", "coverage"}
VENV_NAMES = {".venv", "venv", "env"}
SKIP_NAMES = {".git", ".hg", ".svn", ".Trash"}
COPY_SUFFIX = re.compile(
    r"(?:[ _.\-]+(?:copy|backup|bak|old|orig)(?:[ _\-]?\d+)?|[ _\-]?\(\d+\)|[ _\-]copy\d*)$",
    re.IGNORECASE,
)
SESSION_LARGE_BYTES = 100 * 1024 * 1024
ACTIVE_DAYS = 7
DIR_ENTRY_CAP = 20_000  # entries read from any single folder


@dataclass
class Budget:
    max_entries: int
    deadline: float
    entries: int = 0
    exhausted: bool = False

    def take(self, n: int = 1) -> bool:
        if self.entries + n > self.max_entries or time.monotonic() > self.deadline:
            self.exhausted = True
        else:
            self.entries += n
        return not self.exhausted


@dataclass
class Config:
    home: Path
    roots: list[Path]
    stale_days: int = 30
    max_depth: int = 6
    max_entries: int = 600_000
    max_seconds: float = 120.0
    exclude: list[Path] = field(default_factory=list)


@dataclass
class _Project:
    path: str
    activity: float
    git_file: bool  # .git is a file: linked worktree or submodule checkout
    nested: bool
    parent: _Project | None = None


class Sweeper:
    def __init__(self, cfg: Config, now: float | None = None):
        self.cfg = cfg
        self.now = now if now is not None else time.time()
        # Agent folders and sessions get their own half of the budget first, so a big
        # project tree can never make them look empty.
        self.budget = Budget(cfg.max_entries // 2, time.monotonic() + cfg.max_seconds / 2)
        self.entries_total = 0
        self.skipped = 0
        self.symlinks = 0
        self.truncated_dirs = 0
        self.worktrees_complete = True  # every worktree store was fully listed
        self.sessions_complete = True  # every session store could be checked
        self.exclude = {os.path.abspath(p) for p in cfg.exclude}
        self.exclude.add(os.path.abspath(cfg.home / "Library"))
        self.exclude.add(os.path.abspath(cfg.home / ".Trash"))

    def start_project_phase(self, started: float) -> None:
        self.entries_total += self.budget.entries
        left_entries = self.cfg.max_entries - self.budget.entries
        self.budget = Budget(max(left_entries, 0), started + self.cfg.max_seconds)

    def _dir_state(self, path: Path) -> str:
        """'dir', 'missing' or 'unreadable'. Never raises (Path.is_dir can on Python 3.9)."""
        try:
            return "dir" if stat.S_ISDIR(os.stat(path).st_mode) else "missing"
        except (FileNotFoundError, NotADirectoryError):
            return "missing"
        except OSError:
            self.skipped += 1
            return "unreadable"

    def _home_path_ok(self, path: Path) -> bool | None:
        """True if path is a real folder with no symlink anywhere below $HOME,
        False if missing or symlinked, None if it could not be checked."""
        if symlink_in_path(path, self.cfg.home):
            self.symlinks += 1
            return False
        state = self._dir_state(path)
        return None if state == "unreadable" else state == "dir"

    # ---- helpers -------------------------------------------------------
    def _scandir(self, path: str) -> tuple[list[os.DirEntry] | None, bool]:
        """Read at most DIR_ENTRY_CAP entries (and never past the budget).
        Returns (entries or None if unreadable, complete)."""
        entries: list[os.DirEntry] = []
        complete = True
        try:
            with os.scandir(path) as it:
                for e in it:
                    if len(entries) >= DIR_ENTRY_CAP or not self.budget.take():
                        complete = False
                        break
                    entries.append(e)
        except OSError:
            self.skipped += 1
            return None, False
        if len(entries) >= DIR_ENTRY_CAP and not complete:
            self.truncated_dirs += 1
        return entries, complete

    def _lstat(self, entry: os.DirEntry) -> os.stat_result | None:
        try:
            return entry.stat(follow_symlinks=False)
        except OSError:
            return None

    def measure(self, path: str, limit: int = 200_000) -> dict:
        """Total apparent size and newest mtime under path, bounded, no symlinks.
        capped=True means the number is a lower bound and must not drive decisions."""
        total, newest, count, capped = 0, 0.0, 0, False
        seen_inodes: set[tuple[int, int]] = set()  # hard links count once per measured folder
        stack = [path]
        while stack and not capped:
            entries, complete = self._scandir(stack.pop())
            if entries is None:
                capped = True  # unreadable part: size unknown
                continue
            if not complete:
                capped = True
            for e in entries:
                count += 1
                if count > limit:
                    capped = True
                    break
                st = self._lstat(e)
                if st is None:
                    continue
                newest = max(newest, st.st_mtime)
                if stat.S_ISLNK(st.st_mode):
                    continue
                if stat.S_ISDIR(st.st_mode):
                    stack.append(e.path)
                elif stat.S_ISREG(st.st_mode):
                    if st.st_nlink > 1:
                        key = (st.st_dev, st.st_ino)
                        if key in seen_inodes:
                            continue
                        seen_inodes.add(key)
                    total += st.st_size
        return {"bytes": total, "newest": newest, "capped": capped}

    def _age_state(self, ts: float) -> str:
        age = self.now - ts
        if age < ACTIVE_DAYS * DAY:
            return "active"
        if age < self.cfg.stale_days * DAY:
            return "recent"
        return "stale"

    @staticmethod
    def _debris_kind(name: str, names: dict[str, os.DirEntry], path: str, in_project: bool) -> str | None:
        if name in DEBRIS_ALWAYS:
            return name
        if name in DEBRIS_IN_PROJECT and in_project:
            return name
        if name == "target" and ("Cargo.toml" in names or "pom.xml" in names):
            return name
        if name in VENV_NAMES:
            try:
                if stat.S_ISREG(os.lstat(os.path.join(path, "pyvenv.cfg")).st_mode):
                    return "python venv"
            except OSError:
                pass
        return None

    def _project_activity(self, path: str, entries: list[os.DirEntry]) -> float:
        # The folder's own mtime is skipped on purpose: creating build output bumps it.
        newest = 0.0
        git_dir = False
        for e in entries:
            if e.name in DEBRIS_ALWAYS or e.name in DEBRIS_IN_PROJECT or e.name == ".DS_Store":
                continue
            st = self._lstat(e)
            if st is not None:
                newest = max(newest, st.st_mtime)
                if e.name == ".git" and stat.S_ISDIR(st.st_mode):
                    git_dir = True
        if git_dir:  # only look inside a real .git folder, never through a symlink
            for rel in ("index", "HEAD", "FETCH_HEAD"):
                try:
                    st = os.lstat(os.path.join(path, ".git", rel))
                except OSError:
                    continue
                if stat.S_ISREG(st.st_mode):
                    newest = max(newest, st.st_mtime)
        return newest

    # ---- sweeps --------------------------------------------------------
    def sweep_projects(self, root: Path) -> tuple[list[_Project], list[dict], list[dict], bool]:
        projects: list[_Project] = []
        debris: list[dict] = []
        worktrees: list[dict] = []
        complete_walk = True
        # stack items: (path, depth, nearest project or None)
        stack: list[tuple[str, int, _Project | None]] = [(str(root), 0, None)]
        while stack:
            if self.budget.exhausted:
                complete_walk = False
                for _, _, pending in stack:
                    if pending is not None:
                        pending.activity = self.now
                break
            path, depth, owner = stack.pop()
            entries, complete = self._scandir(path)
            if entries is None:
                complete_walk = False
                if owner is not None:
                    owner.activity = self.now
                continue
            if not complete:
                complete_walk = False
            names = {e.name: e for e in entries}
            here = owner
            if PROJECT_MARKERS & names.keys():
                git = names.get(".git")
                git_file = bool(git is not None and git.is_file(follow_symlinks=False))
                here = _Project(path, self._project_activity(path, entries), git_file, owner is not None, owner)
                if not complete:
                    here.activity = self.now  # unknown activity: treat as active, never stale
                projects.append(here)
            elif owner is not None:
                # deeper edits count as project activity
                owner.activity = max(owner.activity, self._project_activity(path, entries))
                if not complete:
                    owner.activity = self.now
            for e in entries:
                if e.is_symlink():
                    self.symlinks += 1
                    continue
                if not e.is_dir(follow_symlinks=False):
                    continue
                if os.path.abspath(e.path) in self.exclude or e.name in SKIP_NAMES:
                    continue
                kind = self._debris_kind(e.name, names, e.path, here is not None)
                if kind:
                    m = self.measure(e.path)
                    debris.append({"path": e.path, "kind": kind, "project": here.path if here else path,
                                   "bytes": m["bytes"], "newest": m["newest"], "capped": m["capped"],
                                   "_owner": here})
                    continue
                if e.name == ".claude" and here is not None:
                    wt = os.path.join(e.path, "worktrees")
                    try:
                        real_dir = stat.S_ISDIR(os.lstat(wt).st_mode)
                    except (FileNotFoundError, NotADirectoryError):
                        real_dir = False
                    except OSError:
                        real_dir = False
                        self.skipped += 1
                        self.worktrees_complete = False
                    if real_dir:
                        worktrees.extend(self._sweep_worktree_store(wt, "Claude Code (project)"))
                    continue
                if e.name.startswith("."):
                    continue
                if depth + 1 <= self.cfg.max_depth:
                    stack.append((e.path, depth + 1, here))
        # A nested package's edits keep its ancestors (a monorepo root and its hoisted
        # node_modules) active. Children are always listed after their parents.
        for p in reversed(projects):
            if p.parent is not None:
                p.parent.activity = max(p.parent.activity, p.activity)
        return projects, debris, worktrees, complete_walk

    def _sweep_worktree_store(self, store: str, source: str) -> list[dict]:
        out = []
        entries, complete = self._scandir(store)
        if not complete:
            self.worktrees_complete = False
        for e in entries or []:
            if e.is_symlink():
                self.symlinks += 1
                continue
            if not e.is_dir(follow_symlinks=False):
                continue
            m = self.measure(e.path, limit=100_000)
            state = "unknown" if m["capped"] or not m["newest"] else self._age_state(m["newest"])
            out.append({"path": e.path, "source": source, "bytes": m["bytes"], "newest": m["newest"],
                        "capped": m["capped"], "state": state})
        return out

    def sweep_sessions(self) -> list[dict]:
        out = []
        cutoff_old = self.now - self.cfg.stale_days * DAY
        for agent, rel in SESSION_STORES:
            base = self.cfg.home / rel
            ok = self._home_path_ok(base)
            if ok is None:
                self.sessions_complete = False
            if not ok:
                continue
            rec: dict = {"agent": agent, "path": str(base), "files": 0, "bytes": 0, "old_files": 0,
                   "old_bytes": 0, "large": [], "complete": True}
            stack = [str(base)]
            while stack:
                if self.budget.exhausted:
                    rec["complete"] = False
                    break
                entries, complete = self._scandir(stack.pop())
                if not complete:
                    rec["complete"] = False
                for e in entries or []:
                    st = self._lstat(e)
                    if st is None:
                        continue
                    if stat.S_ISLNK(st.st_mode):
                        self.symlinks += 1
                    elif stat.S_ISDIR(st.st_mode):
                        stack.append(e.path)
                    elif stat.S_ISREG(st.st_mode):
                        rec["files"] += 1
                        rec["bytes"] += st.st_size
                        if st.st_mtime < cutoff_old:
                            rec["old_files"] += 1
                            rec["old_bytes"] += st.st_size
                        if st.st_size >= SESSION_LARGE_BYTES:
                            rec["large"].append({"path": e.path, "bytes": st.st_size,
                                                 "state": self._age_state(st.st_mtime)})
            out.append(rec)
        return out

    def sweep_agent_dirs(self) -> tuple[list[dict], bool]:
        out = []
        checked = True
        for label, rel in AGENT_DIRS:
            p = self.cfg.home / rel
            if os.path.islink(p):
                self.symlinks += 1
                continue
            state = self._dir_state(p)
            if state == "unreadable":
                checked = False
            if state != "dir":
                continue
            m = self.measure(str(p), limit=400_000)
            out.append({"label": label, "path": str(p), "bytes": m["bytes"], "capped": m["capped"]})
        return out, checked


def copy_groups(projects: list[_Project]) -> list[dict]:
    """Projects that look like copies: copy-style names, or the same name in different roots."""
    groups: dict[str, list[str]] = {}
    for p in projects:
        if p.nested:
            continue
        name = os.path.basename(p.path)
        base = COPY_SUFFIX.sub("", name).strip().lower()
        if base:
            groups.setdefault(base, []).append(p.path)
    out = []
    for base, paths in sorted(groups.items()):
        if len(paths) < 2:
            continue
        has_suffix = any(COPY_SUFFIX.search(os.path.basename(x)) for x in paths)
        parents = {os.path.dirname(x) for x in paths}
        if has_suffix or len(parents) > 1:
            out.append({"name": base, "paths": sorted(paths)})
    return out


def _root_symlinked(root: Path, home: Path) -> bool:
    """Any symlink in the root's path (below $HOME, or anywhere for roots outside it)."""
    try:
        root.relative_to(home)
        return symlink_in_path(root, home)
    except ValueError:
        return os.path.realpath(root) != os.path.abspath(root)


def run_sweep(cfg: Config, now: float | None = None) -> dict:
    """Agent folders, sessions and worktree stores first; project roots second.

    `complete` says which sections finished inside their budget. Byte totals from an
    incomplete section are lower bounds and must not be used for growth comparisons.
    """
    started = time.monotonic()
    sw = Sweeper(cfg, now)

    # Phase 1: agent folders (own budget)
    sessions = sw.sweep_sessions()
    sessions_done = sw.sessions_complete and all(s["complete"] for s in sessions) and not sw.budget.exhausted
    worktrees: list[dict] = []
    for rel in WORKTREE_STORES:
        store = cfg.home / rel
        ok = sw._home_path_ok(store)
        if ok is None:
            sw.worktrees_complete = False
        elif ok:
            worktrees += sw._sweep_worktree_store(str(store), rel.split("/")[0].lstrip("."))
    agent_dirs, agent_dirs_checked = sw.sweep_agent_dirs()
    complete = {
        "sessions": sessions_done,
        "agent_dirs": agent_dirs_checked and not any(a["capped"] for a in agent_dirs)
        and not sw.budget.exhausted,
    }

    # Phase 2: project roots (the rest of the budget)
    sw.start_project_phase(started)
    roots_used, roots_missing, roots_symlinked = [], [], []
    projects: list[_Project] = []
    debris: list[dict] = []
    projects_complete = True
    seen_roots: set[str] = set()
    for root in cfg.roots:
        root = Path(os.path.abspath(root))
        if str(root) in seen_roots:
            continue
        seen_roots.add(str(root))
        if _root_symlinked(root, cfg.home):
            roots_symlinked.append(str(root))
            continue
        state = sw._dir_state(root)
        if state == "unreadable":
            projects_complete = False
            continue
        if state != "dir":
            roots_missing.append(str(root))
            continue
        roots_used.append(str(root))
        p, outputs, w, ok = sw.sweep_projects(root)
        projects += p
        debris += outputs
        worktrees += w
        projects_complete = projects_complete and ok
    complete["worktrees"] = sw.worktrees_complete and not any(w["capped"] for w in worktrees)
    complete["projects"] = projects_complete and not any(d["capped"] for d in debris)

    for d in debris:
        owner = d.pop("_owner")
        activity = owner.activity if owner is not None and owner.activity > 0 else 0.0
        # recently (re)generated output is not stale even in a quiet project
        activity = max(activity, d["newest"])
        d["project_activity"] = activity
        d["state"] = "unknown" if d["capped"] else sw._age_state(activity)

    linked = [p for p in projects if p.git_file and not p.nested]
    linked_checkouts = [{"path": p.path, "state": sw._age_state(p.activity)} for p in linked]
    entries = sw.entries_total + sw.budget.entries

    return {
        "roots": roots_used,
        "roots_missing": roots_missing,
        "roots_symlinked": roots_symlinked,
        "projects": len(projects),
        "active_projects": sum(1 for p in projects if not p.nested and sw._age_state(p.activity) == "active"),
        "agent_dirs": agent_dirs,
        "debris": debris,
        "sessions": sessions,
        "worktrees": worktrees,
        "linked_checkouts": linked_checkouts,
        "copies": copy_groups(projects),
        "skipped": sw.skipped,
        "symlinks_skipped": sw.symlinks,
        "truncated_dirs": sw.truncated_dirs,
        "entries": entries,
        "complete": complete,
        "partial": not all(complete.values()),
        "stale_days": cfg.stale_days,
        "duration_s": round(time.monotonic() - started, 2),
    }
