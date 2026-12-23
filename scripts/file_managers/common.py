"""Small installer-side adapters. Only the converter inspects or converts files."""

import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ACTION = "Convert ROM format…"
# Menu hints only. A parity test checks these against the backend registry.
EXTENSIONS = ("iso", "gcm", "rvz", "gcz", "wia", "wbfs", "ciso", "wbi", "nsz", "xci")


@dataclass(frozen=True)
class Paths:
    data: Path
    config: Path
    launcher: Path


Files = dict[Path, tuple[bytes, int]]
Edit = Callable[[Paths, bytes | None, bool, dict | None], tuple[bytes | None, dict | None]]


@dataclass(frozen=True)
class Adapter:
    key: str
    label: str
    executables: tuple[str, ...]
    files: Callable[[Paths], Files] | None = None
    shared_path: Callable[[Paths], Path] | None = None
    edit: Edit | None = None
    detect: Callable[[], bool] | None = None
    notice: str = ""

    def installed(self) -> bool:
        if self.detect:
            return self.detect()
        return any(shutil.which(name) for name in self.executables)


def desktop_quote(value: Path) -> str:
    text = str(value).replace("%", "%%")
    if "\n" in text or "\r" in text:
        raise ValueError("Newlines in installation paths are unsupported")
    escaped = "".join("\\" + c if c in '\\"$`' else c for c in text)
    return '"' + escaped.replace("\\", "\\\\") + '"'
