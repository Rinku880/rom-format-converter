"""Bound command output and stop process groups before cleaning their workspace."""

from __future__ import annotations

import os
import selectors
import signal
import subprocess
import time
from pathlib import Path
from threading import Event

from .models import Cancelled, Failed

MAX_CAPTURE = 32 * 1024 * 1024


def check_cancel(cancel: Event) -> None:
    if cancel.is_set():
        raise Cancelled("Cancelled by user")


def run_capture(
    args: list[str], cancel: Event, timeout: float | None = None, *, cwd: Path | None = None
) -> tuple[int, str]:
    """Never include argv or captured engine text in exceptions (may include key paths)."""
    check_cancel(cancel)
    deadline = None if timeout is None else time.monotonic() + timeout
    output = bytearray()
    with (
        selectors.DefaultSelector() as selector,
        subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            cwd=cwd,
            env=dict(os.environ, LC_ALL="C", LANGUAGE="C"),
        ) as proc,
    ):
        assert proc.stdout is not None
        try:
            selector.register(proc.stdout, selectors.EVENT_READ)
            while selector.get_map() or proc.poll() is None:
                check_cancel(cancel)
                if deadline is not None and time.monotonic() >= deadline:
                    raise Failed(f"Command timed out after {timeout:g} seconds")
                if not selector.get_map():
                    cancel.wait(0.05)
                    continue
                if selector.select(0.15):
                    data = os.read(proc.stdout.fileno(), 65536)
                    if not data:
                        selector.unregister(proc.stdout)
                        continue
                    if len(output) + len(data) > MAX_CAPTURE:
                        raise Failed("Engine report exceeded the safety limit")
                    output.extend(data)
            check_cancel(cancel)
            return proc.returncode, output.decode("utf-8", errors="replace")
        except BaseException:
            # Also handle Ctrl-C and descendants still holding the pipe open.
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(proc.pid, sig)
                except ProcessLookupError:
                    break
                if sig == signal.SIGTERM:
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        pass
            raise
