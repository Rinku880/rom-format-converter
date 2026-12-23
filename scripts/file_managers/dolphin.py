"""Install one local-only KIO service menu for Dolphin."""

import os
import re
from pathlib import Path

from .common import ACTION, EXTENSIONS, Adapter, Files, Paths, desktop_quote

MENU = "kio/servicemenus/rom-format-converter.desktop"
MIME = "mime/packages/rom-format-converter.xml"
FALLBACK = "application/x-rom-format-converter"
GLOBS = set(EXTENSIONS) - {"iso"}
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


def files(paths: Paths) -> Files:
    """Bind to installed types, supplying only missing, low-priority globs."""
    missing = GLOBS.copy()
    types = TYPES.copy()
    dirs = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    for base in [paths.data, *map(Path, dirs)]:
        path = base / "mime/globs2"
        if not base.is_absolute() or not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split(":")
            if len(parts) < 3 or not parts[2].startswith("*."):
                continue
            mime, ext = parts[1], parts[2][2:].lower()
            if ext in GLOBS and mime not in (FALLBACK, "application/octet-stream"):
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
Name={ACTION}
Icon=media-optical
Exec={desktop_quote(paths.launcher)} gui -- %F
"""
    result = {paths.data / MENU: (menu.encode(), 0o755)}
    if xml:
        result[paths.data / MIME] = (xml.encode(), 0o644)
    return result


ADAPTER = Adapter(
    "dolphin", "Dolphin", ("dolphin",), files, notice="Reopen Dolphin to refresh its service menu."
)
