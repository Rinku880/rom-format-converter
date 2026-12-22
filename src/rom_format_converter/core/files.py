"""Source guards and atomic Linux publication, shared by every adapter."""

from __future__ import annotations

import ctypes
import errno
import os
import shutil
import stat
import subprocess
from pathlib import Path

from .models import Failed, Fingerprint, Result, Retention, Skip


def fingerprint(path: Path) -> Fingerprint:
    s = path.lstat()
    if not stat.S_ISREG(s.st_mode):
        raise Skip("Not a regular file (symlinks are not processed).")
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def same_source(path: Path, initial: Fingerprint) -> None:
    if fingerprint(path) != initial:
        raise Skip("Source file changed during conversion; original preserved.")


def publish_no_overwrite(temp: Path, final: Path) -> None:
    """Atomic Linux no-replace rename. Fall back to an atomic hard link if needed."""
    libc = ctypes.CDLL(None, use_errno=True)
    rename = getattr(libc, "renameat2", None)
    if rename is not None:
        rename.argtypes = [
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint,
        ]
        rename.restype = ctypes.c_int
        if rename(-100, os.fsencode(temp), -100, os.fsencode(final), 1) == 0:
            return
        error = ctypes.get_errno()
        if error == errno.EEXIST:
            raise FileExistsError(error, os.strerror(error), str(final))
        if error not in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
            raise OSError(error, os.strerror(error), str(final))
    # No check-then-rename race: link creation also refuses existing destinations.
    os.link(temp, final, follow_symlinks=False)
    try:
        temp.unlink()
    except OSError:
        pass
    # temp is cleaned in finally; a failed unlink here cannot invalidate final.


def sync_directory(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def destination(source: Path, name: str, required: int) -> Path:
    if not name or Path(name).name != name or name in (".", "..") or required < 0:
        raise Failed("Invalid backend output plan")
    final = source.with_name(name)
    if os.path.lexists(final):
        raise Skip(f"{final.suffix[1:].upper()} already exists: {name}")
    free = shutil.disk_usage(source.parent).free
    if free < required:
        raise Skip(f"Insufficient free space: reserve {required:,} bytes, have {free:,} bytes.")
    return final


def sync_output(path: Path, stage: Path) -> Fingerprint:
    if not path.is_relative_to(stage) or path.resolve(strict=True) != path:
        raise Failed("Expected a regular staged file inside the job directory")
    before = fingerprint(path)
    if not before[2] or path.stat().st_nlink != 1:
        raise Failed("Empty or linked output")
    with path.open("rb") as stream:
        os.fsync(stream.fileno())
    if before != fingerprint(path):
        raise Failed("Staged output changed before publishing")
    return before


def trash_original(result: Result) -> None:
    """The UI confirms one completed result at a time, showing its warning first."""
    if (
        result.status != "Completed"
        or not result.trash
        or result.trash.retention not in (Retention.MANUAL, Retention.CONFIRM)
        or not result.output
        or not result.published
        or not result.initial
    ):
        raise Skip("This original cannot be moved to Trash")
    if fingerprint(result.output) != result.published:
        raise Skip("Output changed after verification. Original preserved.")
    same_source(result.source, result.initial)
    proc = subprocess.run(
        ["gio", "trash", "--", str(result.source)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
    )
    if proc.returncode or os.path.lexists(result.source):
        raise Failed("Could not confirm the move to Trash. Check the original location.")
