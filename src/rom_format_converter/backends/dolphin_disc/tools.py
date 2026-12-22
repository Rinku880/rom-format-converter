"""Discovery, subprocess arguments and English GameTDB output names."""

from __future__ import annotations

import os
import re
import shutil
import threading
import unicodedata
from pathlib import Path

from rom_format_converter.core import Failed, Skip, check_cancel, run_capture

from .disc import ALL_FORMATS

FLATPAK_ID = "org.DolphinEmu.dolphin-emu"


class DolphinTool:
    def __init__(self, cancel: threading.Event | None = None) -> None:
        cancel = cancel if cancel is not None else threading.Event()
        self.flatpak = False
        self.executable = shutil.which("dolphin-tool")
        flatpak = shutil.which("flatpak")
        if flatpak:
            try:
                code, _ = run_capture([flatpak, "info", FLATPAK_ID], cancel, timeout=15)
            except (Failed, OSError):
                # A broken optional Flatpak install should not block native use.
                if not self.executable:
                    raise
            else:
                if code == 0:
                    self.flatpak, self.executable = True, flatpak
        if not self.executable:
            raise Skip("DolphinTool not found. Install Dolphin Emulator (Flatpak or native).")

    def run(self, args: list[str], directory: Path, cancel: threading.Event) -> tuple[int, str]:
        if self.flatpak:
            # Limit added write access to this game's directory, for this process only.
            # --die-with-parent ensures cancellation kills the Flatpak sandbox as well.
            command = [
                self.executable,
                "run",
                "--die-with-parent",
                f"--filesystem={directory}:rw",
                "--env=LC_ALL=C",
                "--env=LANGUAGE=C",
                "--command=dolphin-tool",
                FLATPAK_ID,
                *args,
            ]
        else:
            command = [self.executable, *args]
        return run_capture(command, cancel)

    def titles(self, cancel: threading.Event) -> dict[str, str]:
        """Find the GameTDB English data bundled with the installed emulator."""
        candidates: list[Path] = []
        if self.flatpak:
            code, where = run_capture(
                [self.executable, "info", "--show-location", FLATPAK_ID], cancel, timeout=15
            )
            if code == 0 and where.strip():
                base = Path(where.strip()) / "files" / "share"
                for name in ("dolphin-emu", "dolphin", "dolphin-emu/sys", "dolphin-emu/Sys"):
                    candidates.append(base / name / "wiitdb-en.txt")
        else:
            prefix = Path(self.executable).resolve().parent.parent
            for base in (prefix / "share", Path("/usr/share"), Path("/usr/local/share")):
                for name in ("dolphin-emu", "dolphin", "dolphin-emu/sys", "dolphin-emu/Sys"):
                    candidates.append(base / name / "wiitdb-en.txt")
        # For a manually supplied English GameTDB file, no network or downloading is needed.
        override = os.environ.get("RVZ_GAMETDB")
        if override:
            candidates.insert(0, Path(override).expanduser())
        for file in candidates:
            check_cancel(cancel)
            try:
                titles = parse_titles(file.read_text(encoding="utf-8-sig"))
                if titles:
                    return titles
            except (OSError, UnicodeError):
                continue
        # A Flatpak install may not expose installation files on the host. Read the
        # bundled data from inside the sandbox as a fallback.
        if self.flatpak:
            code, out = run_capture(
                [
                    self.executable,
                    "run",
                    "--die-with-parent",
                    "--command=find",
                    FLATPAK_ID,
                    "/app/share",
                    "-name",
                    "wiitdb-en.txt",
                    "-exec",
                    "cat",
                    "{}",
                    ";",
                    "-quit",
                ],
                cancel,
                timeout=15,
            )
            if code == 0:
                titles = parse_titles(out)
                if titles:
                    return titles
        raise Skip(
            "English GameTDB database (wiitdb-en.txt) not found in Dolphin. No files converted."
        )


def parse_titles(data: str) -> dict[str, str]:
    result: dict[str, str] = {}
    ambiguous: set[str] = set()
    for line in data.splitlines():
        m = re.fullmatch(r"\s*([A-Z0-9]{6})\s*=\s*(\S.*?)\s*", line)
        if m:
            gid, title = m.groups()
            if gid == "TITLES":  # GameTDB metadata record, not a Game ID
                continue
            if gid in result and result[gid] != title:
                ambiguous.add(gid)
            result[gid] = title
    for gid in ambiguous:
        result.pop(gid, None)
    return result


def safe_name(title: str, game_id: str, extension: str = "iso", disc_number: int = 0) -> str:
    if extension not in ALL_FORMATS:
        raise ValueError("Unsupported destination format")
    title = unicodedata.normalize("NFC", title)
    # Keep names portable to Windows/FAT32 while preserving accents and Unicode.
    title = re.sub(r"\s*[:/\\|]\s*", " - ", title)
    title = re.sub(r'[<>"?*\x00-\x1f\x7f]', "", title)
    title = re.sub(r"\s+", " ", title).strip(" .")
    if not title:
        raise Skip("GameTDB title is empty after filename sanitization.")
    disc = f" (Disc {disc_number + 1})" if disc_number else ""
    suffix = f"{disc} [{game_id}].{extension}"
    # Keep the entire suffix even when a title exceeds the filesystem name limit.
    budget = 255 - len(suffix.encode("utf-8"))
    title = title.encode("utf-8")[:budget].decode("utf-8", errors="ignore").rstrip(" .")
    return title + suffix


def available_wit() -> str | None:
    # KDE service menus may not inherit the user's interactive shell PATH.
    override = os.environ.get("WIT_PATH")
    if override:
        return shutil.which(override)
    return (
        shutil.which("wit")
        or shutil.which(str(Path.home() / ".local/bin/wit"))
        or shutil.which(str(Path.home() / "bin/wit"))
    )


def compression_options(target: str) -> list[str]:
    return {
        "rvz": ["-b", "131072", "-c", "zstd", "-l", "5"],
        "gcz": ["-b", "16384"],
        "wia": ["-b", "2097152", "-c", "lzma2", "-l", "5"],
    }.get(target, [])
