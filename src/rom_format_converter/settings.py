"""One optional, data-only configuration for desktop and terminal invocations."""

import os
import tomllib
from pathlib import Path

SETTINGS = {
    "nsz": "RFC_NSZ",
    "nsz_box": "RFC_NSZ_BOX",
    "nscb": "RFC_NSCB",
    "switch_keys": "RFC_SWITCH_KEYS",
    "wit": "WIT_PATH",
    "gametdb": "RVZ_GAMETDB",
}


def load_settings() -> None:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    path = base / "rom-format-converter/engines.toml"
    if not base.is_absolute() or not path.is_file():
        return
    if path.stat().st_size > 65536:
        raise ValueError("Configuration too large")
    config = tomllib.loads(path.read_text(encoding="utf-8"))
    for name, value in config.items():
        if name not in SETTINGS or not isinstance(value, str) or not value.strip() or "\0" in value:
            raise ValueError("Invalid engine setting")
    for name, value in config.items():
        os.environ.setdefault(SETTINGS[name], os.path.expanduser(value))
