"""Private state: a 0700 folder outside scanned trees, atomic writes, a nonblocking lock."""

from __future__ import annotations

import errno
import fcntl
import json
import os
import stat
from pathlib import Path
from typing import Optional

APP = "slop-sweeper"


class StateError(Exception):
    pass


class LockBusy(Exception):
    pass


def state_dir(home: Path) -> Path:
    return home / "Library" / "Application Support" / APP


def symlink_in_path(path: Path, base: Path) -> bool:
    """True if any component of path below base (path itself included) is a symlink.

    base itself is trusted (normally $HOME). Paths outside base are checked from /.
    """
    path = Path(os.path.abspath(path))
    base = Path(os.path.abspath(base))
    try:
        parts = path.relative_to(base).parts
        cur = base
    except ValueError:
        parts = path.parts[1:]
        cur = Path(path.anchor)
    for part in parts:
        cur = cur / part
        if os.path.islink(cur):
            return True
    return False


def ensure_private_dir(path: Path, base: Optional[Path] = None) -> Path:
    """Create path (mode 0700). Refuse if it, or any folder between base and it, is a symlink.

    base defaults to $HOME when path is inside it.
    """
    path = Path(os.path.abspath(path))
    if base is None:
        home = Path(os.path.abspath(Path.home()))
        base = home if home in path.parents else path.parent
    if symlink_in_path(path, base):
        raise StateError(f"refusing to use a state folder reached through a symlink: {path}")
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if symlink_in_path(path, base):  # re-check after creation
        raise StateError(f"refusing to use a state folder reached through a symlink: {path}")
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode):
        raise StateError(f"state path is not a folder: {path}")
    if st.st_uid != os.getuid():
        raise StateError(f"state folder is owned by another user: {path}")
    if stat.S_IMODE(st.st_mode) != 0o700:
        os.chmod(path, 0o700)
    return path


def write_atomic(path: Path, data: bytes, mode: int = 0o600) -> None:
    """Write via a fresh temp file in the same folder, then rename over the target.

    The temp file is created with O_EXCL|O_NOFOLLOW so a planted symlink is never
    written through; rename replaces a symlink at the target instead of following it.
    """
    tmp = path.parent / f".{path.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp"
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_json(path: Path, obj) -> None:
    write_atomic(path, (json.dumps(obj, indent=1, sort_keys=True) + "\n").encode())


def read_json(path: Path, default=None):
    try:
        fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return default
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise StateError(f"refusing to read symlinked state file: {path}") from e
        raise
    with os.fdopen(fd, "rb") as f:
        try:
            return json.loads(f.read().decode())
        except (ValueError, UnicodeDecodeError):
            return default


class ScanLock:
    """Nonblocking exclusive lock so manual and scheduled scans never overlap."""

    def __init__(self, folder: Path):
        self.path = folder / "scan.lock"
        self.fd = None

    def __enter__(self):
        fd = os.open(str(self.path), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            os.close(fd)
            if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN):
                raise LockBusy() from e
            raise
        self.fd = fd
        return self

    def __exit__(self, *exc):
        if self.fd is not None:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            os.close(self.fd)
            self.fd = None
        return False
