"""Install the bundled Agent Skill without ever overwriting an existing one."""

from __future__ import annotations

import os
from importlib.resources import files
from pathlib import Path

from .state import symlink_in_path

SKILL_NAME = "slop-sweeper"
TARGETS = {
    "claude": (".claude", "skills"),
    "codex": (".agents", "skills"),
}


class SkillError(Exception):
    pass


def bundled() -> bytes:
    return files("slop_sweeper").joinpath("skill").joinpath("SKILL.md").read_bytes()


def destination(home: Path, target: str) -> Path:
    if target not in TARGETS:
        raise SkillError(f"unknown target {target!r}; use one of: {', '.join(TARGETS)}")
    return home.joinpath(*TARGETS[target], SKILL_NAME, "SKILL.md")


def install(home: Path, target: str) -> str:
    dest = destination(home, target)
    folder = dest.parent
    content = bundled()
    if symlink_in_path(dest, home):
        raise SkillError(f"a folder on the way to {dest} is a symlink; not touching it")
    if dest.exists():
        if dest.is_file() and dest.read_bytes() == content:
            return f"Already installed (same version): {dest}"
        raise SkillError(f"{dest} already exists and differs; not overwriting. "
                         "Move it aside yourself if you want this version.")
    folder.mkdir(parents=True, exist_ok=True)
    if symlink_in_path(dest, home):  # re-check after creating folders
        raise SkillError(f"a folder on the way to {dest} is a symlink; not touching it")
    fd = os.open(str(dest), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "wb") as f:
        f.write(content)
    return f"Installed skill: {dest}"
