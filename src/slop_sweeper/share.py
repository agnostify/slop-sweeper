"""Share graphic: a local PNG built from fixed labels and a few bounded numbers.

The saved report holds paths, program names and other local text. metrics() is the only
way from that report to the picture, and it returns numbers and fixed states, never text.
Anything unexpected in the report raises ShareError instead of being drawn.
"""

from __future__ import annotations

import errno
import os
from pathlib import Path

from . import pixel as px
from .report import GB, MB, REPEAT_MIN, REPEAT_WINDOW

DEFAULT_NAME = "slop-sweeper.png"
MAX_BYTES = 2 ** 63 - 1
MAX_COUNT = 10 ** 12
MAX_FLAGS = 10    # five CPU and five memory names per sample
SHOW_COUNT = 99_999
SHOW_DAYS = 999
LINK = "github.com/agnostify/slop-sweeper"


class ShareError(Exception):
    pass


# ---- report to numbers --------------------------------------------------------

def _bad() -> ShareError:
    return ShareError("the saved report has unexpected data, so no image was made. Run: slop-sweeper scan")


def _int(value, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise _bad()
    return value


def _typed(source: dict, key: str, kind: type):
    value = source.get(key)
    if type(value) is not kind:
        raise _bad()
    return value


def _paths(rows: list) -> list:
    if not all(type(r) is dict and type(r.get("path")) is str for r in rows):
        raise _bad()
    return [tuple(Path(r["path"].casefold()).parts) for r in rows]


def _double_counted(sweep: dict) -> bool:
    """True if overlapping --root folders made the sweep count the same thing twice."""
    roots = _typed(sweep, "roots", list)
    roots = sorted(_paths([{"path": r} for r in roots]))
    if any(b[:len(a)] == a for a, b in zip(roots, roots[1:])):
        return True
    trees = _paths(_typed(sweep, "worktrees", list))
    linked = _paths(_typed(sweep, "linked_checkouts", list))
    known = set(trees)
    return (len(known) < len(trees) or len(set(linked)) < len(linked)
            or any(p[:n] in known for p in linked for n in range(1, len(p) + 1)))


def metrics(report) -> dict:
    """Allowlisted numbers from a saved report. None means unknown, 0 means none flagged."""
    if type(report) is not dict or report.get("tool") != "slop-sweeper" or \
            type(report.get("schema")) is not int or report["schema"] != 1:
        raise _bad()
    sweep = _typed(report, "sweep", dict)
    resources = _typed(report, "resources", dict)
    complete = _typed(sweep, "complete", dict)
    done = {k: _typed(complete, k, bool) for k in ("sessions", "agent_dirs", "worktrees", "projects")}
    if _double_counted(sweep):
        raise ShareError("the last scan used overlapping folders, so its totals may count things twice. "
                         "Scan again with separate --root folders")

    single = {"stale_build": ("bytes", MAX_BYTES), "stale_copies": ("copies", MAX_COUNT),
              "old_sessions": ("files", MAX_COUNT)}
    found: dict = {}
    repeats = 0
    for rec in _typed(report, "recommendations", list):
        if type(rec) is not dict:
            raise _bad()
        category = _typed(rec, "category", str)
        if category in single:
            if category in found:
                raise _bad()
            key, high = single[category]
            found[category] = _int(_typed(rec, "metrics", dict).get(key), 0, high)
        elif category in ("cpu_hog", "memory_hog"):
            values = _typed(rec, "metrics", dict)
            samples = _int(values.get("samples"), 1, REPEAT_WINDOW)
            repeats += _int(values.get("hits"), 0, samples) >= REPEAT_MIN
    _int(repeats, 0, MAX_FLAGS)

    # Project folders count as fully checked only if some were found and none were skipped as links.
    projects = done["projects"] and bool(sweep["roots"]) and not _typed(sweep, "roots_symlinked", list)
    checked = {"stale_build": projects, "stale_copies": projects and done["worktrees"],
               "old_sessions": done["sessions"]}
    out = {name: {"value": found.get(name, 0) or (0 if ok else None), "partial": not ok}
           for name, ok in checked.items()}
    out["repeats"] = {"value": repeats if _typed(resources, "available", bool) else None, "partial": False}
    out["days"] = min(_int(sweep.get("stale_days"), 1, MAX_COUNT), SHOW_DAYS)
    out["partial"] = (_typed(sweep, "partial", bool) or not all(done.values()) or not projects
                      or _int(sweep.get("skipped"), 0, MAX_COUNT) > 0)
    return out


def size_text(n: int) -> tuple:
    """Number and unit, at most five characters of number."""
    if n < MB:
        return "<1", "MB"
    if round(n / MB) < 1000:
        return str(round(n / MB)), "MB"
    for unit, size in (("GB", GB), ("TB", 1024 * GB)):
        value = n / size
        if round(value, 1) < 100:
            return f"{value:.1f}", unit
        if round(value) < 1000:
            return str(round(value)), unit
    return "999+", "TB"


def count_text(n: int) -> str:
    return f"{n:,}" if n <= SHOW_COUNT else f"{SHOW_COUNT:,}+"


# ---- numbers to picture -------------------------------------------------------

CARD_W, CARD_H = 126, 61


def _card(c: px.Canvas, x: int, y: int, fill: int, label: str, detail: str, item: dict,
          unit: str = "", number: str = "", unknown: str = "NOT FULLY SCANNED") -> None:
    c.rect(x + 4, y + 4, CARD_W, CARD_H, px.INK, cut=3)
    c.rect(x, y, CARD_W, CARD_H, px.INK, cut=3)
    c.rect(x + 2, y + 2, CARD_W - 4, CARD_H - 4, fill, cut=2)
    value = item["value"]
    if value is None:
        number, unit, detail = "?", "", unknown
    elif value == 0:
        number, unit, detail = "NONE", "", "FLAGGED THIS SCAN"
    left, room = x + 9, CARD_W - 16
    scale = 3
    if px.text_width(number, px.HEAVY, 3) + (4 + px.text_width(unit, px.HEAVY, 2) if unit else 0) > room:
        scale = 2
    end = c.text(left, y + 8 + (3 - scale) * 8, number, px.HEAVY, px.INK, scale)
    if unit:
        c.text(end + 1, y + 16, unit, px.HEAVY, px.INK, 2)
    c.text(left, y + 37, label, px.HEAVY, px.INK)
    c.text(left, y + 48, detail, px.LIGHT, px.INK)
    if item["partial"] and value:
        w = px.text_width("PARTIAL", px.LIGHT) + 8
        c.rect(x + CARD_W - w - 6, y - 5, w, 13, px.INK, cut=1)
        c.text(x + CARD_W - w - 2, y - 2, "PARTIAL", px.LIGHT, px.WHITE)


def render(m: dict) -> bytes:
    """Draw the poster from metrics() output. Deterministic, with no text or time metadata."""
    c = px.Canvas()
    # Headline and illustration
    c.rect(18, 15, px.text_width("MY MAC'S SCAN", px.HEAVY) + 12, 16, px.INK, cut=1)
    c.text(24, 19, "MY MAC'S SCAN", px.HEAVY, px.YELLOW)
    c.text(18, 38, "SLOP", px.HEAVY, px.RED, 4)
    c.text(18, 75, "SWEEPER", px.HEAVY, px.INK, 4)
    px.broom(c, 199, 10, 32)
    px.ladybug(c, 162, 52)
    for x0, y0, x1, y1 in ((181, 42, 189, 37), (183, 51, 193, 51), (181, 60, 189, 65)):
        c.put(px.thick(px.line(x0, y0, x1, y1)), px.INK)
    px.sparkle(c, 266, 30, 11, px.YELLOW)
    px.sparkle(c, 279, 54, 6, px.MINT)
    px.sparkle(c, 242, 19, 5, px.WHITE)

    # Findings
    days = m["days"]
    builds = m["stale_build"]
    number, unit = size_text(builds["value"] or 0)
    left, right, top, low = 18, 152, 122, 192
    _card(c, left, top, px.YELLOW, "OLD BUILD OUTPUT", "ESTIMATED SIZE", builds, unit, number)
    _card(c, right, top, px.MINT, "IDLE CHECKOUTS", f"{days}+ DAYS INACTIVE", m["stale_copies"],
          number=count_text(m["stale_copies"]["value"] or 0))
    _card(c, left, low, px.WHITE, "SESSION/LOG FILES", f"{days}+ DAYS OLD", m["old_sessions"],
          number=count_text(m["old_sessions"]["value"] or 0))
    _card(c, right, low, px.RED, "CPU/MEM REPEATS", f"HIGH IN {REPEAT_MIN}+ SWEEPS", m["repeats"],
          number=count_text(m["repeats"]["value"] or 0), unknown="NOT SAMPLED")

    # Footer
    c.rect(0, 264, px.SIZE, 36, px.INK)
    note = "PARTIAL SCAN: NUMBERS MAY BE LOW" if m["partial"] else "READ-ONLY SCAN. FLAGGED FOR REVIEW."
    c.text((px.SIZE - px.text_width(note, px.LIGHT)) // 2, 270, note, px.LIGHT, px.YELLOW)
    c.text((px.SIZE - px.text_width(LINK, px.LIGHT)) // 2, 284, LINK, px.LIGHT, px.WHITE)
    return c.png()


# ---- saving -------------------------------------------------------------------

def save(output: str | None, data: bytes) -> Path:
    """Create a new 0600 file. Never replaces anything and never goes through a link."""
    path = Path(os.path.abspath(os.path.expanduser(output if output is not None else DEFAULT_NAME)))
    if path.suffix.lower() != ".png":
        raise ShareError("--output must be a file name ending in .png")
    shown = "".join(ch if ch.isprintable() else "?" for ch in str(path))
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    folder = os.open(path.anchor, flags)
    try:
        # Open one folder at a time so a link anywhere on the way is refused, not followed.
        for part in path.parts[1:-1]:
            try:
                deeper = os.open(part, flags, dir_fd=folder)
            except OSError as e:
                if e.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise ShareError(f"the folder is a link or not a folder; use its real path: {shown}") from e
                raise ShareError(f"cannot open the output folder ({e.strerror}): {shown}") from e
            os.close(folder)
            folder = deeper
        try:
            fd = os.open(path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
        except FileExistsError as e:
            raise ShareError(f"already exists, left alone: {shown}. Choose another name with --output") from e
        except OSError as e:
            raise ShareError(f"cannot create the image ({e.strerror}): {shown}") from e
        try:
            with os.fdopen(fd, "wb") as f:
                os.fchmod(f.fileno(), 0o600)
                f.write(data)
        except BaseException:
            os.unlink(path.name, dir_fd=folder)
            raise
    finally:
        os.close(folder)
    return Path(shown)
