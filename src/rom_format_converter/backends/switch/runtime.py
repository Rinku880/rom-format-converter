"""Resolve optional engines independently. Never expose their command lines or logs."""

import hashlib
import os
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from threading import Event

from ...core import Context, Failed, Fingerprint, Skip, check_cancel, fingerprint, run_capture

NSCB_SHA256 = "de5e5078581fa2f86126e5280fb617b246bc349df4ca381ab00eb2c4265cf47b"


def sha256(path: Path, check: Callable[[], None]) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            check()
            digest.update(chunk)
    return digest.hexdigest()


def _keys() -> Path:
    override = os.environ.get("RFC_SWITCH_KEYS")
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    candidates = (
        [Path(override).expanduser()]
        if override
        else [
            root / name
            for root in (Path.home() / ".switch", config / "nsz")
            for name in ("prod.keys", "keys.txt")
        ]
    )
    for path in candidates:
        try:
            if path.is_file() and os.access(path, os.R_OK) and path.stat().st_size:
                return path.absolute()
        except OSError:
            continue
    raise Skip("Local Switch keys missing, empty or unreadable. Set RFC_SWITCH_KEYS.")


def _nsz(cancel: Event) -> list[str]:
    path = shutil.which(os.path.expanduser(os.environ.get("RFC_NSZ") or "nsz"))
    if not path:
        raise Skip("NSZ 5.0.0 unavailable. Set RFC_NSZ to the venv's bin/nsz.")
    script = Path(path).resolve()
    command = [str(script.with_name("python")), "-I"]
    box = os.environ.get("RFC_NSZ_BOX")
    if box:
        distrobox = shutil.which("distrobox")
        if not distrobox or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", box):
            raise Skip("Install Distrobox and check RFC_NSZ_BOX.")
        command = [distrobox, "enter", "--name", box, "--no-tty", "--", *command]
    # NSZ parses process arguments on import. Probe just the distribution
    # metadata in the interpreter that will run its console script.
    probe = "from importlib.metadata import version; print(version('nsz'))"
    try:
        code, result = run_capture([*command, "-c", probe], cancel, timeout=30)
    except (OSError, Failed):
        raise Skip("Cannot start the NSZ environment. Check RFC_NSZ and RFC_NSZ_BOX.") from None
    if code or result.strip().splitlines()[-1:] != ["5.0.0"]:
        raise Skip("NSZ 5.0.0 is required in the selected Python environment.")
    return [*command, str(script)]


def _nscb(cancel: Event) -> tuple[list[str], Fingerprint]:
    path = shutil.which(os.path.expanduser(os.environ.get("RFC_NSCB") or "nscb"))
    if not path:
        raise Skip("NSCB Rust 0.1.18 unavailable. Set RFC_NSCB to the Linux amd64 executable.")
    binary = Path(path).resolve()
    checked = fingerprint(binary)
    if sha256(binary, lambda: check_cancel(cancel)) != NSCB_SHA256:
        raise Skip("NSCB Rust 0.1.18 Linux amd64 checksum mismatch. Executable rejected.")
    if fingerprint(binary) != checked:
        raise Skip("NSCB executable changed during checksum verification.")
    return [str(binary)], checked


@dataclass(frozen=True)
class Runtime:
    command: list[str]
    keys: Path
    checked: Fingerprint | None = None

    @classmethod
    def resolve(cls, kind: str, cancel: Event) -> "Runtime":
        if kind == "nsz":
            return cls(_nsz(cancel), _keys())
        command, checked = _nscb(cancel)
        return cls(command, _keys(), checked)

    def run(self, ctx: Context, cwd: Path, *args: str) -> str:
        ctx.check()
        if self.checked and fingerprint(Path(self.command[0])) != self.checked:
            raise Failed("NSCB executable changed after checksum verification.")
        # Stopping the host Distrobox client may leave the in-box process writing.
        # Let the current invocation end before removing any staged data.
        in_box = self.checked is None and bool(os.environ.get("RFC_NSZ_BOX"))
        if in_box:
            ctx.log("Distrobox cancellation takes effect after the current engine step.")
        code, text = run_capture(
            [*self.command, "--keys", str(self.keys), *args],
            Event() if in_box else ctx.cancel,
            cwd=cwd,
        )
        ctx.check()
        ctx.log(f"Switch engine {args[0]} exited with code {code}.")
        if code:
            raise Failed(
                f"Switch engine {args[0]} failed (exit {code}). Check runtime and local keys."
            )
        return text
