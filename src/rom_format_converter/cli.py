"""Shared command line, with no GUI dependency for headless use."""

from __future__ import annotations

import argparse
import json
import signal
import sys
from pathlib import Path
from threading import Event

from .backends import default_registry
from .core import Cancelled, Options
from .settings import load_settings


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="rom-format-converter")
    commands = parser.add_subparsers(dest="action")
    commands.add_parser("doctor", help="Check optional engines and runtime configuration")
    for action, help_text in (
        ("gui", "Open the batch window (default)"),
        ("inspect", "Detect local files and list valid destinations"),
        ("convert", "Convert files sequentially beside each source"),
    ):
        command = commands.add_parser(action, help=help_text)
        command.add_argument("paths", type=Path, nargs="*" if action == "gui" else "+")
        if action != "inspect":
            command.add_argument(
                "--to", type=str.lower, required=action == "convert", help="Target format, e.g. rvz"
            )
        if action != "gui":
            command.add_argument("--json", action="store_true", help="One JSON record per file")
        if action == "convert":
            command.add_argument(
                "--delete-lossless",
                action="store_true",
                help="Permanently remove eligible, verified native disc originals",
            )
            command.add_argument(
                "--allow-loader-warnings",
                action="store_true",
                help="Accept only known Low warnings on loader inputs",
            )
            command.add_argument("--verbose", action="store_true", help="Write progress to stderr")
    return parser.parse_args(argv)


def headless(args: argparse.Namespace, cancel: Event) -> int:
    registry = default_registry()
    code = 0
    if args.action == "doctor":
        for backend in registry.backends:
            print(backend.name)
            try:
                for line in backend.diagnostics(cancel):
                    print(f"  {line}")
            except (OSError, RuntimeError, ValueError) as exc:
                print(f"  Diagnostic failed: {exc}")
                code = 1
        return 130 if cancel.is_set() else code
    for path in args.paths:
        row = registry.inspect(path, cancel)
        if cancel.is_set():
            return 130
        platform = row.info.platform if row.info else None
        fmt = row.info.format if row.info else None
        record = {"source": str(row.source), "platform": platform, "format": fmt}
        if args.action == "inspect":
            record.update(targets=row.targets, detail=row.reason or row.notice)
            if not row.targets:
                code = 1
            text = (
                f"{platform} {fmt.upper()} → {', '.join(row.targets)}"
                if row.targets
                else row.reason
            )
            if row.notice:
                text += f" · {row.notice}"
        else:

            def log(line: str) -> None:
                if args.verbose:
                    print(line, file=sys.stderr, flush=True)

            result = registry.run(
                row,
                args.to,
                Options(args.delete_lossless, args.allow_loader_warnings),
                cancel,
                log=log,
            )
            if result.status != "Completed":
                code = 1
            record.update(
                status=result.status,
                detail=result.detail,
                target=args.to,
                output=str(result.output) if result.output else None,
                size=result.size,
            )
            text = f"{result.status} · {result.detail}"
            if result.output:
                text += f" → {result.output} ({result.size:,} bytes)"
        print(json.dumps(record) if args.json else f"{row.source}  {text}", flush=True)
        if cancel.is_set():
            return 130
    return code


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        load_settings()
    except (OSError, ValueError, RuntimeError):
        print(
            "Invalid engines.toml. Check the names and paths in the configuration.", file=sys.stderr
        )
        return 2
    if args.action in (None, "gui"):
        try:
            from .ui import launch
        except ImportError as exc:
            print(f"GUI unavailable ({exc}). Check the Qt installation.", file=sys.stderr)
            return 2
        return launch(getattr(args, "paths", []), getattr(args, "to", None))
    cancel = Event()
    previous = {
        sig: signal.signal(sig, lambda *_: cancel.set()) for sig in (signal.SIGINT, signal.SIGTERM)
    }
    try:
        return headless(args, cancel)
    except (Cancelled, KeyboardInterrupt):
        return 130
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
