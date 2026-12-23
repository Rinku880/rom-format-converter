"""Install a local Nemo action. Nemo 5.4.2 fixed quoting in selected paths."""

import os
import re
import shlex
import shutil
import subprocess
import sys

from .common import ACTION, EXTENSIONS, Adapter, Files, Paths


def detect() -> bool:
    executable = shutil.which("nemo")
    if not executable:
        return False
    try:
        result = subprocess.run(
            [executable, "--version"],
            env=dict(os.environ, LC_ALL="C"),
            capture_output=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        print("Skipping Nemo. Check 'nemo --version' in a graphical session.", file=sys.stderr)
        return False
    version = re.search(rb"^nemo (\d+)\.(\d+)\.(\d+)\b", result.stdout, re.MULTILINE)
    if not version or tuple(map(int, version.groups())) < (5, 4, 2):
        print("Skipping Nemo. Safe filename quoting requires Nemo 5.4.2+.", file=sys.stderr)
        return False
    return True


def files(paths: Paths) -> Files:
    action = paths.data / "nemo/actions/rom-format-converter.nemo_action"
    # GKeyFile unescapes first, then Nemo expands % tokens before GLib parses argv.
    escapes = str.maketrans({"\\": "\\\\", "\n": "\\n", "\r": "\\r", "%": "%%"})
    launcher = shlex.quote(str(paths.launcher)).translate(escapes)
    # Nemo compares literal suffixes, so include the dot to avoid matching e.g. "discoiso".
    extensions = "".join(f".{ext};" for ext in EXTENSIONS)
    text = f"""[Nemo Action]
Name={ACTION}
Icon-Name=media-optical
Exec={launcher} gui -- %F
Selection=notnone
Extensions={extensions}
UriScheme=file
Quote=double
Terminal=false
"""
    return {action: (text.encode(), 0o644)}


ADAPTER = Adapter(
    "nemo",
    "Nemo",
    ("nemo",),
    files,
    detect=detect,
    notice="Nemo 5.4.2+ required. Reopen Nemo to refresh its actions.",
)
