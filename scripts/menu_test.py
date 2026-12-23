#!/usr/bin/env python3
"""Try the menus in a separate home and D-Bus session. Run inside the target environment."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

INSTALL = [sys.executable, str(Path(__file__).resolve().with_name("install.py"))]
MANAGERS = {
    "nautilus": ["nautilus"],
    "nemo": ["nemo", "--no-desktop", "--debug"],
    "thunar": ["thunar"],
    "cosmic": ["cosmic-files", "--no-daemon"],
    "dolphin": ["dolphin", "--new-window"],
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=["check", "install", "install-dolphin", "doctor", "gui", *MANAGERS, "uninstall"],
    )
    action = parser.parse_args().action
    home = Path.home().resolve() / ".rfc-menu-test"
    if home.is_symlink():
        parser.error(f"Refusing a symlink at {home}")
    home.mkdir(mode=0o700, exist_ok=True)
    samples = home / "Samples"
    logs = home / "Logs"
    for folder in (samples, logs, home / ".local", home / ".config", home / ".cache"):
        if folder.is_symlink():
            parser.error(f"Refusing a symlink at {folder}")
        folder.mkdir(exist_ok=True)
    env = dict(
        os.environ,
        HOME=str(home),
        GSETTINGS_BACKEND="memory",
        PYTHONUNBUFFERED="1",
        XDG_CONFIG_DIRS="/etc/xdg",
        XDG_DATA_DIRS="/usr/local/share:/usr/share",
        NAUTILUS_PYTHON_DEBUG="misc",
        NEMO_DEBUG="Actions",
    )
    for key, relative in {
        "XDG_DATA_HOME": ".local/share",
        "XDG_CONFIG_HOME": ".config",
        "XDG_CACHE_HOME": ".cache",
        "XDG_STATE_HOME": ".local/state",
    }.items():
        path = home / relative
        if path.is_symlink():
            parser.error(f"Refusing a symlink at {path}")
        env[key] = str(path)

    launcher = str(home / ".local/bin/rom-format-converter")
    if action in MANAGERS:
        # A running file manager on the normal bus might handle the request
        # with a different HOME. Keep the graphical display and runtime dir.
        if not shutil.which("dbus-run-session"):
            parser.error("The menu test needs dbus-run-session in the test environment")
        command = ["dbus-run-session", "--", *MANAGERS[action], str(samples)]
    elif action in ("gui", "doctor"):
        command = [launcher, action]
    elif action == "check":
        command = [*INSTALL, "--list-file-managers"]
    elif action == "uninstall":
        command = [*INSTALL, "--uninstall"]
    else:
        flags = (
            ["--no-dolphin"]
            if action == "install"
            else ["--no-nautilus", "--no-nemo", "--no-thunar", "--no-cosmic"]
        )
        command = [*INSTALL, *flags]
        # Never truncate existing files. These intentionally lack valid ROM headers.
        for name in ('--Démo "1" & $HOME.iso', "L'estate %F 名 (2).rVz", "unrelated.txt"):
            try:
                with (samples / name).open("xb") as sample:
                    sample.write(bytes(128))
            except FileExistsError:
                pass

    with tempfile.NamedTemporaryFile(
        dir=logs, prefix=action + "-", suffix=".log", delete=False
    ) as log:
        print(f"Test home: {home}\nLog: {log.name}", flush=True)
        try:
            with subprocess.Popen(
                command,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            ) as child:
                for line in child.stdout:
                    log.write(line)
                    log.flush()
                    sys.stdout.buffer.write(line)
                    sys.stdout.buffer.flush()
                return child.wait()
        except FileNotFoundError as error:
            parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
