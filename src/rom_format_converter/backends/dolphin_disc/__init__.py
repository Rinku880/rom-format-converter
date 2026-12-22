"""Wii and GameCube routes provided by DolphinTool and optional Wiimms ISO Tools."""

from __future__ import annotations

import threading
from functools import cached_property
from pathlib import Path

from rom_format_converter.core import (
    Context,
    Detection,
    Failed,
    Fingerprint,
    Proof,
    Retention,
    Route,
    Skip,
    check_cancel,
    fingerprint,
    run_capture,
)

from .disc import INPUT_EXTENSIONS, LOADER_FORMATS, DiscInfo, allowed_targets, inspect_disc
from .tools import DolphinTool, available_wit, compression_options, safe_name
from .verify import game_id_from_header, missing_update_warning, verification, verify_wit_partitions

LOADER_WARNING = (
    "WBFS and CISO are loader copies. Unused data may be removed. "
    "Keep the original for archival use. It will always be retained."
)


def _disc(info: Detection) -> DiscInfo:
    if not isinstance(info.metadata, DiscInfo):
        raise Skip("Disc metadata is missing.")
    return info.metadata


def _needs_iso(info: DiscInfo, target: str) -> bool:
    return target in LOADER_FORMATS and info.format not in ("iso", "gcm")


class DolphinBackend:
    name = "Dolphin"
    extensions = INPUT_EXTENSIONS

    def __init__(self) -> None:
        self._tool: DolphinTool | None = None
        self._titles: dict[str, str] | None = None

    @cached_property
    def _wit(self) -> str | None:
        return available_wit()

    def detect(self, path: Path) -> Detection:
        info = inspect_disc(path)
        return Detection(info.platform, info.format, info)

    def _engine(self, cancel: threading.Event) -> DolphinTool:
        check_cancel(cancel)
        if self._tool is None:
            self._tool = DolphinTool(cancel)
        return self._tool

    def _database(self, cancel: threading.Event) -> dict[str, str]:
        if self._titles is None:
            self._titles = self._engine(cancel).titles(cancel)
        return self._titles

    def routes(self, info: Detection, cancel: threading.Event) -> tuple[Route, ...]:
        disc = _disc(info)
        self._engine(cancel)
        if not self._database(cancel).get(disc.game_id):
            raise Skip(f"No unambiguous English GameTDB title for {disc.game_id}.")
        loader_input = disc.format in LOADER_FORMATS
        routes = []
        for target in allowed_targets(disc, bool(self._wit)):
            loader_output = target in LOADER_FORMATS
            routes.append(
                Route(
                    target,
                    Retention.KEEP if loader_input or loader_output else Retention.LOSSLESS,
                    warning=LOADER_WARNING if loader_output else "",
                    allow_scrub=loader_input,
                )
            )
        return tuple(routes)

    def notice(self, info: Detection) -> str:
        if self._wit:
            return ""
        optional = set(allowed_targets(_disc(info), True)) & set(LOADER_FORMATS)
        outputs = "/".join(sorted(optional)).upper()
        return f"Install WIT for {outputs} output." if outputs else ""

    def diagnostics(self, cancel: threading.Event) -> list[str]:
        lines = []
        try:
            tool = self._engine(cancel)
            lines.append(f"DolphinTool: {'Flatpak' if tool.flatpak else 'native'}")
            lines.append(f"GameTDB: {len(self._database(cancel)):,} English titles")
        except (Skip, Failed, OSError) as exc:
            lines.append(f"Dolphin: {exc}")
        lines.append("WIT: available" if self._wit else "WIT: missing (WBFS/CISO output disabled)")
        return lines

    def plan(self, ctx: Context) -> tuple[str, int]:
        disc = _disc(ctx.info)
        target = ctx.route.target
        title = self._database(ctx.cancel).get(disc.game_id)
        if not title:
            raise Skip(f"No unambiguous English GameTDB title for {disc.game_id}.")
        filename = safe_name(title, disc.game_id, target, disc.disc_number)
        # Reserve container overhead and, when needed, a full temporary ISO for WIT.
        need = disc.estimate + max(1024 * 1024, disc.estimate // 100)
        if _needs_iso(disc, target):
            need += disc.estimate
        return filename, need

    def convert(self, ctx: Context, stage: Path) -> Proof:
        job = _DiscConversion(ctx, self._engine(ctx.cancel), self._wit)
        return job.run(stage)


class _DiscConversion:
    """One conversion. The shared core owns staging, publication and source removal."""

    def __init__(self, ctx: Context, tool: DolphinTool, wit: str | None) -> None:
        self.ctx = ctx
        self.tool = tool
        self.wit = wit
        self.source = ctx.source
        self.disc = _disc(ctx.info)
        self.target = ctx.route.target

    def _dolphin(self, args: list[str]) -> str:
        self.ctx.check()
        code, output = self.tool.run(args, self.source.parent, self.ctx.cancel)
        self.ctx.log(f"$ dolphin-tool {args[0]}\n{output.rstrip()}\nExit code: {code}")
        if code != 0:
            raise Failed(f"DolphinTool {args[0]} failed (exit {code}).")
        return output

    def _wit(self, args: list[str]) -> str:
        if not self.wit:
            raise Skip("Wiimms ISO Tools (wit) is required for this output.")
        self.ctx.check()
        code, output = run_capture([self.wit, *args], self.ctx.cancel)
        self.ctx.log(f"$ wit {args[0]}\n{output.rstrip()}\nExit code: {code}")
        if code != 0:
            raise Failed(f"WIT {args[0]} failed (exit {code}).")
        return output

    def _check_identity(self, path: Path, fmt: str) -> None:
        try:
            info = inspect_disc(path)
        except Skip as exc:
            raise Failed(f"Invalid staged disc: {exc}") from exc
        original = self.disc
        if (
            info.platform != original.platform
            or info.game_id != original.game_id
            or info.disc_number != original.disc_number
            or info.revision != original.revision
            or info.format != fmt
        ):
            raise Failed("Output platform, format, Game ID, disc number or revision mismatch.")
        if info.size is not None and original.size is not None and info.size != original.size:
            raise Failed("Converted image has an unexpected reconstructed size.")
        if game_id_from_header(self._dolphin(["header", "-i", str(path)])) != info.game_id:
            raise Failed("Output Game ID mismatch in DolphinTool header.")

    def _native_copy(self, path: Path, fmt: str) -> None:
        self._dolphin(
            [
                "convert",
                "-i",
                str(self.source),
                "-o",
                str(path),
                "-f",
                "iso" if fmt == "gcm" else fmt,
                *compression_options(fmt),
            ]
        )

    def _loader_copy(
        self, output: Path, before: str, source_clean: bool, missing_update: bool
    ) -> tuple[Path, Fingerprint]:
        raw = self.source
        raw_stamp = self.ctx.initial
        expected = {output}
        if _needs_iso(self.disc, self.target):
            raw = output.parent / "staging.iso"
            expected.add(raw)
            self.ctx.step("Convert", "Reconstructing temporary ISO")
            self._native_copy(raw, "iso")
            raw_stamp = fingerprint(raw)
            self.ctx.step("Convert", "Verifying temporary ISO")
            self._check_identity(raw, "iso")
            staged, _ = verification(
                self._dolphin(["verify", "-i", str(raw)]),
                not source_clean,
                missing_update,
                container_format="iso",
            )
            if staged != before:
                raise Failed("Temporary ISO reconstructed SHA-1 mismatch.")
        self.ctx.step("Convert", f"Writing {self.target.upper()} loader copy")
        self._wit(["COPY", "--psel", "all", "--" + self.target, str(raw), str(output)])
        if set(output.parent.iterdir()) != expected:
            raise Failed("Unexpected extra output files (possibly a split image).")
        return raw, raw_stamp

    def _compare_loader(self, raw: Path, output: Path) -> None:
        if self.disc.platform == "Wii":
            self.ctx.step("Verify output", "Checking Wii partition checksums")
            report = self._wit(["VERIFY", "--psel", "all", str(output)])
            verify_wit_partitions(report, self.disc.game_id)
            self.ctx.log("WIT Wii partition checksums passed.")
        self.ctx.step("Verify output", "Comparing preserved disc data")
        self._wit(["DIFF", "--psel", "all", "--verbose", str(raw), str(output)])
        self.ctx.log("WIT scrubbed comparison passed.")

    def run(self, stage: Path) -> Proof:
        ctx, disc, target = self.ctx, self.disc, self.target
        ctx.step("Verify source", f"{disc.game_id} {disc.format.upper()}")
        header = self._dolphin(["header", "-i", str(self.source)])
        if game_id_from_header(header) != disc.game_id:
            raise Failed("Disc header Game ID does not match DolphinTool Game ID.")
        report = self._dolphin(["verify", "-i", str(self.source)])
        before, source_clean = verification(
            report, ctx.allow_scrub and disc.format in LOADER_FORMATS, container_format=disc.format
        )
        # Never let an unrelated Low warning authorize a newly missing partition.
        missing_update = not source_clean and missing_update_warning(report)

        output = stage / ("conversion." + target)
        loader = target in LOADER_FORMATS
        ctx.step("Convert", target.upper())
        if loader:
            raw, raw_stamp = self._loader_copy(output, before, source_clean, missing_update)
        else:
            self._native_copy(output, target)

        output_stamp = fingerprint(output)
        ctx.step("Verify output", target.upper())
        self._check_identity(output, target)
        after, output_clean = verification(
            self._dolphin(["verify", "-i", str(output)]),
            loader or not source_clean,
            missing_update,
            container_format=target,
        )
        if loader:
            if not output_clean:
                ctx.log("Only recognized loader warnings found. Checking game data with WIT.")
            if before != after:
                ctx.log("Reconstructed SHA-1 differs (expected for scrubbed loader copies).")
            self._compare_loader(raw, output)
            if fingerprint(raw) != raw_stamp or fingerprint(output) != output_stamp:
                raise Failed("Disc changed during loader verification.")
            return Proof(
                output, f"{target.upper()} loader copy verified (not archival), original kept"
            )

        if fingerprint(output) != output_stamp:
            raise Failed("Disc changed during verification.")
        if before != after:
            raise Failed("Reconstructed SHA-1 mismatch.")
        ctx.log(f"Identical reconstructed SHA-1: {before}")
        if disc.format in LOADER_FORMATS:
            return Proof(
                output, f"{target.upper()} matched reconstructed loader data, original kept"
            )
        return Proof(
            output, f"{target.upper()} verified, original kept", exact=source_clean and output_clean
        )
