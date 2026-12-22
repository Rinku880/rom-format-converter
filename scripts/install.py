#!/usr/bin/env python3
"""Stage and test a user-local build, then activate it with rollback on error."""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

if __package__:
    from . import kde
else:
    import kde

NAME = "rom-format-converter"
ROOT = Path(__file__).resolve().parents[1]
QT = "PySide6-Essentials>=6.6,<7"


def check_runtime(python: Path) -> bool:
    return (
        subprocess.run(
            [
                str(python),
                "-I",
                "-c",
                "import PySide6 as p; assert (6,6) <= p.__version_info__[:2] < (7,0); "
                "from PySide6.QtWidgets import QApplication; app = QApplication([])",
            ],
            env=dict(os.environ, QT_QPA_PLATFORM="offscreen"),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode
        == 0
    )


def prepare(build: Path, headless: bool) -> str:
    python = Path(sys.executable)
    if not headless and not check_runtime(python):
        runtime = build / "venv"
        venv.create(runtime, with_pip=True)
        python = runtime / "bin/python"
        subprocess.run(
            [str(python), "-I", "-m", "pip", "install", "--only-binary=:all:", QT], check=True
        )
        if not check_runtime(python):
            raise RuntimeError("Qt failed its offscreen startup check")
    shutil.copytree(
        ROOT / "src/rom_format_converter",
        build / "rom_format_converter",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    shutil.copyfile(ROOT / "LICENSE", build / "LICENSE")
    # -I avoids importing code from the working directory or a caller's PYTHONPATH.
    entry = build / "start.py"
    entry.write_text(
        "import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).parent))\n"
        "from rom_format_converter.cli import main\nraise SystemExit(main())\n"
    )
    tests = [
        "tests.core.test_registry",
        "tests.backends.test_dolphin",
        "tests.backends.test_switch",
    ]
    if not headless:
        tests.append("tests.ui.test_window")
    subprocess.run(
        [
            str(python),
            "-I",
            "-B",
            "-c",
            "import sys,unittest; sys.path[:0] = sys.argv[1:3]; del sys.argv[1:3]; "
            "unittest.main(module=None)",
            str(build),
            str(ROOT),
            "-q",
            *tests,
        ],
        env=dict(
            os.environ, QT_QPA_PLATFORM="offscreen", QT_LOGGING_RULES="qt.qpa.*.warning=false"
        ),
        check=True,
    )
    return "#!/bin/sh\nexec " + shlex.join([str(python), "-I", "-B", str(entry)]) + ' "$@"\n'


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_file(path: Path) -> tuple[bytes, int] | None:
    if not os.path.lexists(path):
        return None
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise RuntimeError(f"Refusing to replace {path}")
    return path.read_bytes(), path.stat().st_mode & 0o777


def write_file(path: Path, content: tuple[bytes, int] | None) -> None:
    if content is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(content[0])
            handle.flush()
            os.fchmod(handle.fileno(), content[1])
            os.fsync(handle.fileno())
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def retire(build: Path) -> None:
    """Remove only paths recorded at install, leaving foreign files alone."""
    manifest = build / ".installed"
    if build.is_symlink() or not manifest.is_file() or manifest.is_symlink():
        return
    names = json.loads(manifest.read_text())
    for name in sorted(names, reverse=True):
        item = build / name
        if not item.is_relative_to(build) or ".." in Path(name).parts or item == build:
            continue
        if item.parent.resolve() != item.parent:
            continue
        if item.is_symlink() or item.is_file():
            item.unlink()
        elif item.is_dir():
            with contextlib.suppress(OSError):
                item.rmdir()
    manifest.unlink()
    with contextlib.suppress(OSError):
        build.rmdir()


def install(args: argparse.Namespace, data: Path, bin_dir: Path, app: Path) -> None:
    state = app / "installation.json"
    launcher = bin_dir / NAME
    menu = data / f"kio/servicemenus/{NAME}.desktop"
    mime = data / f"mime/packages/{NAME}.xml"
    previous = read_file(state)
    old = json.loads(previous[0]) if previous else {"files": {}, "legacy": {}}
    if not previous and args.uninstall:
        print("No managed installation found.")
        return
    with_kde = not (args.no_kde or args.headless or args.uninstall)
    touched = {launcher}
    if with_kde or str(menu) in old["files"]:
        touched.update((menu, mime))
    saved = {path: read_file(path) for path in touched}
    for path, content in saved.items():
        if content and digest(content[0]) != old["files"].get(str(path)):
            raise RuntimeError(f"Unmanaged or changed file, refusing to overwrite: {path}")

    build = None
    changes = {}
    archived = dict(old["legacy"])
    try:
        if not args.uninstall:
            build = Path(tempfile.mkdtemp(dir=app, prefix="build-"))
            launcher_text = prepare(build, args.headless)
            changes[launcher] = (launcher_text.encode(), 0o755)
            manifest = [str(p.relative_to(build)) for p in build.rglob("*")]
            (build / ".installed").write_text(json.dumps(manifest))
            if with_kde:
                desktop, xml = kde.definitions(data, launcher)
                changes[menu] = (desktop.encode(), 0o755)
                if xml:
                    changes[mime] = (xml.encode(), 0o644)

        with contextlib.ExitStack() as rollback:
            for path, before in saved.items():
                if read_file(path) != before:
                    raise RuntimeError(f"File changed during installation: {path}")
                if before != changes.get(path):
                    write_file(path, changes.get(path))
                    rollback.callback(write_file, path, before)
            if menu in touched:
                kde.refresh(data)
            # Migrate only after the new launcher and KDE action work.
            if args.migrate:
                for path in kde.legacy_files(data, bin_dir):
                    backup = path.with_name(path.name + ".rfc-disabled")
                    if os.path.lexists(backup):
                        raise RuntimeError(f"Migration backup already exists: {backup}")
                    os.link(path, backup)
                    rollback.callback(backup.unlink)
                    path.unlink()
                    rollback.callback(os.link, backup, path)
                    archived[str(path)] = digest(backup.read_bytes())
                    print(f"Disabled {path.name}, backup at {backup}")
            if args.uninstall:
                for original, stamp in archived.items():
                    path = Path(original)
                    backup = path.with_name(path.name + ".rfc-disabled")
                    if (
                        path.parent not in (menu.parent, bin_dir)
                        or os.path.lexists(path)
                        or backup.is_symlink()
                        or not backup.is_file()
                        or digest(backup.read_bytes()) != stamp
                    ):
                        print(f"Leaving legacy backup unchanged: {backup}")
                        continue
                    os.link(backup, path)
                    rollback.callback(path.unlink)
                    backup.unlink()
                    rollback.callback(os.link, path, backup)
            if (args.migrate or args.uninstall) and archived:
                kde.refresh(data)
            current = None
            if build:
                metadata = dict(
                    build=build.name,
                    files={str(p): digest(c[0]) for p, c in changes.items()},
                    legacy=archived,
                )
                current = (json.dumps(metadata).encode(), 0o600)
            write_file(state, current)
            rollback.pop_all()
    except BaseException:
        if build:
            shutil.rmtree(build)
        if menu in touched:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                kde.refresh(data)
        raise
    old_build = old.get("build", "")
    if old_build.startswith("build-") and Path(old_build).name == old_build:
        retire(app / old_build)
    print(f"Installed {launcher}" if build else "Uninstalled ROM Format Converter.")
    if menu in touched:
        print("Reopen Dolphin to refresh its service menu.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--headless", action="store_true", help="CLI only, no Qt or KDE")
    parser.add_argument("--no-kde", action="store_true", help="Skip KDE integration")
    parser.add_argument(
        "--migrate", action="store_true", help="Back up and disable recognized legacy actions"
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="Remove this installation and restore legacy actions",
    )
    args = parser.parse_args()
    if args.migrate and (args.uninstall or args.headless or args.no_kde):
        parser.error("--migrate requires a KDE installation")
    if sys.version_info < (3, 11) or sys.platform != "linux":
        parser.error("Use Linux with Python 3.11 or newer")
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    if not data.is_absolute():
        parser.error("XDG_DATA_HOME must be absolute")
    app = data.resolve() / NAME
    app.mkdir(mode=0o700, parents=True, exist_ok=True)
    if app.is_symlink():
        parser.error("Unexpected symlink at the installation directory")
    with contextlib.ExitStack() as stack:
        fd = os.open(app, os.O_DIRECTORY | os.O_RDONLY)
        stack.callback(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        install(args, data.resolve(), Path.home() / ".local/bin", app)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Installation failed: {error}") from None
