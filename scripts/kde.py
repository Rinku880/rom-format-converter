"""Refresh KDE caches and recognize pre-converter Dolphin actions."""

import hashlib
import shutil
import subprocess
from pathlib import Path

if __package__:
    from .file_managers.common import desktop_quote
else:
    from file_managers.common import desktop_quote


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
