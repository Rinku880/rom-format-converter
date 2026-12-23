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
    from .file_managers import ADAPTERS, dolphin
    from .file_managers.common import Files, Paths
else:
    import kde
    from file_managers import ADAPTERS, dolphin
    from file_managers.common import Files, Paths

MAX_SIZE = 1024 * 1024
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
    if path.parent.resolve() != path.parent:
        raise RuntimeError(f"Refusing a symlinked installation directory: {path.parent}")
    if not os.path.lexists(path):
        return None
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_SIZE:
        raise RuntimeError(f"Refusing to replace {path}")
    return path.read_bytes(), path.stat().st_mode & 0o777


def write_file(path: Path, content: tuple[bytes, int] | None) -> None:
    if content and len(content[0]) > MAX_SIZE:
        raise RuntimeError(f"Refusing to write more than 1 MiB to {path}")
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


def xdg_home(name: str, default: str) -> Path:
    path = Path(os.environ.get(name) or Path.home() / default)
    if not path.is_absolute():
        raise ValueError(f"{name} must be absolute")
    return path.resolve()


def select(args: argparse.Namespace) -> set[str]:
    if args.uninstall or args.headless or getattr(args, "no_file_managers", False):
        return set()
    enabled = set()
    for adapter in ADAPTERS:
        if getattr(args, "no_" + adapter.key, False):
            print(f"{adapter.label}: excluded")
        elif adapter.installed():
            enabled.add(adapter.key)
            print(f"{adapter.label}: enabled. {adapter.notice}")
        else:
            print(f"{adapter.label}: unavailable")
    return enabled


def normalize_legacy_home(old: dict, bin_dir: Path) -> None:
    """Older builds recorded $HOME literally, e.g. /home on a /var/home system."""
    alias = Path.home() / ".local/bin"
    if alias == bin_dir or Path.home().resolve() / ".local/bin" != bin_dir:
        return
    for group, names in (("files", (NAME,)), ("legacy", ("nsz-convert", "nsz-converter-gui"))):
        entries = old[group]
        for name in names:
            source, dest = str(alias / name), str(bin_dir / name)
            if source in entries:
                if dest in entries:
                    raise RuntimeError(f"Ambiguous installation paths for {name}")
                entries[dest] = entries.pop(source)


def plan(paths: Paths, enabled: set[str], old: dict):
    """Preflight every destination before preparing Qt or touching live files."""
    owned = {Path(p) for p in old["files"]}
    known = {paths.launcher, paths.data / dolphin.MIME}
    changes: Files = {}
    shared = {}
    previous = old.get("shared", {})
    if previous.keys() - {a.key for a in ADAPTERS if a.edit}:
        raise RuntimeError("Unknown integration in manifest. Use the installer that created it.")
    for adapter in ADAPTERS:
        if adapter.files and (adapter.key in enabled or owned - known):
            files = adapter.files(paths)
            known.update(files)
            if adapter.key in enabled:
                changes.update(files)
    if owned - known:
        raise RuntimeError("Unexpected installation paths. Check HOME and XDG_DATA_HOME.")

    saved = {}
    for path in sorted(owned | changes.keys() | {paths.launcher}):
        before = read_file(path)
        if before and digest(before[0]) != old["files"].get(str(path)):
            raise RuntimeError(f"Unmanaged or changed file, refusing to overwrite: {path}")
        saved[path] = before

    for adapter in ADAPTERS:
        active = adapter.key in enabled
        record = previous.get(adapter.key)
        if not adapter.edit or not (active or record):
            continue
        path = adapter.shared_path(paths)
        if record and record["path"] != str(path):
            raise RuntimeError(f"Check XDG_CONFIG_HOME before editing {adapter.label} settings")
        before = saved[path] = read_file(path)
        content, info = adapter.edit(
            paths, before[0] if before else None, active, record["state"] if record else None
        )
        if content is not None:
            changes[path] = (content, before[1] if before else 0o600)
        if info is not None:
            shared[adapter.key] = {"path": str(path), "state": info}
    return saved, changes, shared


def restore(path: Path, expected, before) -> None:
    if read_file(path) == expected:
        write_file(path, before)
    else:
        print(f"Preserving concurrent changes to {path}", file=sys.stderr)


def install(args: argparse.Namespace, data: Path, bin_dir: Path, app: Path) -> None:
    state = app / "installation.json"
    launcher = bin_dir / NAME
    menu = data / dolphin.MENU
    paths = Paths(data, xdg_home("XDG_CONFIG_HOME", ".config"), launcher)
    previous = read_file(state)
    old = json.loads(previous[0]) if previous else {"files": {}, "legacy": {}}
    if not previous and args.uninstall:
        print("No managed installation found.")
        return
    normalize_legacy_home(old, bin_dir)
    enabled = select(args)
    if args.migrate and "dolphin" not in enabled:
        raise RuntimeError("--migrate requires an enabled Dolphin integration")
    saved, changes, shared = plan(paths, enabled, old)
    build = None
    archived = dict(old["legacy"])
    try:
        if not args.uninstall:
            build = Path(tempfile.mkdtemp(dir=app, prefix="build-"))
            launcher_text = prepare(build, args.headless)
            changes[launcher] = (launcher_text.encode(), 0o755)
            manifest = [str(p.relative_to(build)) for p in build.rglob("*")]
            (build / ".installed").write_text(json.dumps(manifest))

        with contextlib.ExitStack() as rollback:
            for path, before in saved.items():
                if read_file(path) != before:
                    raise RuntimeError(f"File changed during installation: {path}")
                if before != changes.get(path):
                    write_file(path, changes.get(path))
                    rollback.callback(restore, path, changes.get(path), before)
            if menu in saved:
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
                shared_paths = {a.shared_path(paths) for a in ADAPTERS if a.shared_path}
                metadata = dict(
                    build=build.name,
                    files={
                        str(p): digest(c[0]) for p, c in changes.items() if p not in shared_paths
                    },
                    shared=shared,
                    integrations=sorted(enabled),
                    legacy=archived,
                )
                current = (json.dumps(metadata).encode(), 0o600)
            if read_file(state) != previous:
                raise RuntimeError(f"File changed during installation: {state}")
            write_file(state, current)
            rollback.pop_all()
    except BaseException:
        if build:
            shutil.rmtree(build)
        if menu in saved:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                kde.refresh(data)
        raise
    old_build = old.get("build", "")
    if old_build.startswith("build-") and Path(old_build).name == old_build:
        retire(app / old_build)
    print(f"Installed {launcher}" if build else "Uninstalled ROM Format Converter.")
    for adapter in ADAPTERS:
        if adapter.key in old.get("integrations", []) and adapter.key not in enabled:
            print(f"Removed {adapter.label} integration. Restart {adapter.label}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--headless", action="store_true", help="CLI only, no Qt or menus")
    parser.add_argument("--no-file-managers", action="store_true", help="GUI and CLI without menus")
    aliases = {"dolphin": ["--no-kde"], "cosmic": ["--no-cosmic-files"]}
    for adapter in ADAPTERS:
        parser.add_argument(
            "--no-" + adapter.key,
            *aliases.get(adapter.key, []),
            action="store_true",
            help=f"Skip {adapter.label} integration",
        )
    parser.add_argument(
        "--list-file-managers",
        action="store_true",
        help="Show detection and paths without installing",
    )
    parser.add_argument(
        "--migrate",
        action="store_true",
        help="Back up and disable recognized legacy Dolphin actions",
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="Remove this installation and restore legacy actions",
    )
    args = parser.parse_args()
    if args.migrate and (
        args.uninstall or args.headless or args.no_dolphin or args.no_file_managers
    ):
        parser.error("--migrate requires a Dolphin installation")
    if sys.version_info < (3, 11) or sys.platform != "linux":
        parser.error("Use Linux with Python 3.11 or newer")
    data = xdg_home("XDG_DATA_HOME", ".local/share")
    config = xdg_home("XDG_CONFIG_HOME", ".config")
    bin_dir = Path.home().resolve() / ".local/bin"
    if args.list_file_managers:
        print(f"Launcher: {bin_dir / NAME}\nData: {data}\nConfig: {config}")
        select(args)
        return
    app = data / NAME
    app.mkdir(mode=0o700, parents=True, exist_ok=True)
    if app.is_symlink():
        parser.error("Unexpected symlink at the installation directory")
    with contextlib.ExitStack() as stack:
        fd = os.open(app, os.O_DIRECTORY | os.O_RDONLY)
        stack.callback(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        install(args, data, bin_dir, app)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Installation failed: {error}") from None
