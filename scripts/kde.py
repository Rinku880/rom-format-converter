"""Generate one service menu. Leave every other application's MIME packages intact."""

import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path

FALLBACK = "application/x-rom-format-converter"
EXTENSIONS = {"gcm", "rvz", "gcz", "wia", "wbfs", "ciso", "wbi", "nsz", "xci"}
TYPES = {
    "application/x-cd-image",
    "application/vnd.efi.iso",
    "application/x-iso9660-image",
    "application/x-wii-rom",
    "application/x-gamecube-rom",
    "application/x-rvz",
    "application/x-nintendo-disc-container",
    "application/x-compressed-iso",
    "application/x-nintendo-switch-nsz",
    "application/x-nintendo-switch-xci",
    "application/x-gcz",
    "application/x-wia",
    "application/x-gcm",
    "application/x-wbfs",
    "application/x-ciso",
}


def desktop_quote(value: Path) -> str:
    text = str(value).replace("%", "%%")
    if "\n" in text or "\r" in text:
        raise ValueError("Newlines in installation paths are unsupported")
    escaped = "".join("\\" + c if c in '\\"$`' else c for c in text)
    return '"' + escaped.replace("\\", "\\\\") + '"'


def definitions(data: Path, binary: Path) -> tuple[str, str | None]:
    """Bind to installed types, supplying only missing, low-priority globs."""
    missing = EXTENSIONS.copy()
    types = TYPES.copy()
    dirs = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    for base in [data, *map(Path, dirs)]:
        path = base / "mime/globs2"
        if not base.is_absolute() or not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split(":")
            if len(parts) < 3 or not parts[2].startswith("*."):
                continue
            mime, ext = parts[1], parts[2][2:].lower()
            if ext in EXTENSIONS and mime not in (FALLBACK, "application/octet-stream"):
                if re.fullmatch(r"[\w.+-]+/[\w.+-]+", mime):
                    types.add(mime)
                    missing.discard(ext)
    xml = None
    if missing:
        types.add(FALLBACK)
        globs = "\n".join(f'    <glob pattern="*.{ext}" weight="10"/>' for ext in sorted(missing))
        xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="{FALLBACK}">
    <comment>ROM image container</comment>
{globs}
  </mime-type>
</mime-info>
"""
    menu = f"""[Desktop Entry]
Type=Service
MimeType={";".join(sorted(types))};
Actions=ConvertRomFormat;
X-KDE-Protocol=file
X-KDE-Priority=TopLevel

[Desktop Action ConvertRomFormat]
Name=Convert ROM format…
Icon=media-optical
Exec={desktop_quote(binary)} gui -- %F
"""
    return menu, xml


def refresh(data: Path) -> None:
    if (data / "mime").is_dir():
        subprocess.run(["update-mime-database", str(data / "mime")], check=True)
    if shutil.which("kbuildsycoca6"):
        subprocess.run(["kbuildsycoca6", "--noincremental"], check=False)


def legacy_files(data: Path, bin_dir: Path) -> list[Path]:
    """Only recognize old menus by both action identity and their installed command."""
    menus = data / "kio/servicemenus"
    result = []
    for name, action in (
        ("nintendo-disc-converter", "ConvertNintendoDisc"),
        ("rvz-to-iso", "ConvertRVZToISO"),
        ("iso-to-rvz", "ConvertISOToRVZ"),
        ("nsz-convert", "ConvertNSZ"),
    ):
        menu = menus / f"{name}.desktop"
        if menu.is_symlink() or not menu.is_file() or menu.stat().st_size > 32768:
            continue
        lines = menu.read_text(errors="replace").splitlines()
        commands = [s for s in lines if s.startswith("Exec=")]
        if (
            len(commands) != 1
            or f"Actions={action};" not in lines
            or f"[Desktop Action {action}]" not in lines
            or "Type=Service" not in lines
        ):
            continue
        if name != "nsz-convert":
            script = desktop_quote(data / "rvz-to-iso/rvz_gui.py")
            if commands[0].endswith(f" {script} %F"):
                result.append(menu)
            continue
        gui, cli = bin_dir / "nsz-converter-gui", bin_dir / "nsz-convert"
        if commands[0] == f'Exec="{gui}" %f':
            result.append(menu)
            if gui.is_file() and not gui.is_symlink() and gui.stat().st_size < 32768:
                app = gui.read_text(errors="replace")
                if (
                    app.startswith("#!/usr/bin/env bash\n# NSZ Dolphin GUI launcher\n")
                    and "nsz-dolphin-gui" in app
                ):
                    result.append(gui)
        elif commands[0] == f'Exec=konsole --hold -e "{cli}" %f':
            result.append(menu)
        # Exact SHA-256 of the historical bootstrap worker. Never move an edited script.
        if menu in result and cli.is_file() and not cli.is_symlink() and cli.stat().st_size < 32768:
            if (
                hashlib.sha256(cli.read_bytes()).hexdigest()
                == "a1457d4dc3e61473c325833c0952a1f6476b5041b22d6b7cd2bee90e24e56da9"
            ):
                result.append(cli)
    return result
