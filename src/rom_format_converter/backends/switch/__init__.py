"""Switch adapters for the NSZ 5.0.0 and NSCB Rust 0.1.18 workers."""

import errno
import fcntl
from pathlib import Path
from threading import Event

from ...core import Context, Detection, Failed, Proof, Retention, Route, Skip, fingerprint
from .formats import Package, inspect_package
from .reports import Hashes, compare_ncas, nca_report, nsz_result
from .runtime import Runtime, sha256

XCI_WARNING = (
    "This experimental conversion preserves only secure-partition content. "
    "Moving the original XCI to Trash can lose cartridge-only data. "
    "The NSP cannot restore the complete cartridge."
)


def _nsz_source(ctx: Context, stage: Path) -> Path:
    # NSZ 5.0.0 resolves symlinks before comparing suffixes case-sensitively.
    # Hard links change ctime, which would invalidate the source fingerprint.
    if ctx.source.suffix == ".nsz":
        return ctx.source
    ctx.step("Verify source", "Prepare a lowercase NSZ filename")
    alias = stage / ctx.source.with_suffix(".nsz").name
    with ctx.source.open("rb") as source, alias.open("xb") as target:
        try:
            if not hasattr(fcntl, "FICLONE"):
                raise OSError(errno.ENOTTY, "Clone ioctl unavailable")
            fcntl.ioctl(target, fcntl.FICLONE, source.fileno())
        except OSError as exc:
            if exc.errno not in (
                errno.ENOTTY,
                errno.EOPNOTSUPP,
                errno.EINVAL,
                errno.EXDEV,
                errno.ENOSYS,
            ):
                raise
            while chunk := source.read(1024 * 1024):
                ctx.check()
                target.write(chunk)
    ctx.check()
    if fingerprint(alias)[2] != ctx.initial[2]:
        raise Failed("Incomplete temporary NSZ copy.")
    return alias


def _verify(
    runtime: Runtime, ctx: Context, directory: Path, path: Path, kind: str, package: Package
) -> Hashes:
    directory.mkdir()
    listing = directory / "files.txt"
    listing.write_text(f"{path}\n", encoding="utf-8")
    # Text-list mode avoids prompts. In the pinned release "full" selects
    # only lv1, while explicit lv3 produces the required content digests.
    runtime.run(ctx, directory, "--verify", "all", "--text_file", str(listing), "--vertype", "lv3")
    return nca_report(directory, kind, package.ncas)


class SwitchBackend:
    name = "Nintendo Switch"
    extensions = ("nsz", "xci")

    def detect(self, path: Path) -> Detection:
        kind = path.suffix[1:].lower()
        if kind not in self.extensions or any(c in str(path) for c in "\n\r"):
            raise Skip("Select one regular .nsz or .xci per row, without newlines in the path.")
        return Detection(self.name, kind, inspect_package(path, kind))

    def routes(self, info: Detection, cancel: Event) -> tuple[Route, ...]:
        Runtime.resolve(info.format, cancel)
        if info.format == "nsz":
            return (Route("nsp", Retention.MANUAL),)
        return (Route("nsp", Retention.CONFIRM, XCI_WARNING),)

    def diagnostics(self, cancel: Event) -> list[str]:
        messages = []
        for kind in self.extensions:
            try:
                Runtime.resolve(kind, cancel)
                status = "NSZ 5.0.0" if kind == "nsz" else "NSCB Rust 0.1.18 (experimental)"
            except (Skip, OSError) as exc:
                status = str(exc)
            messages.append(f"{kind.upper()} to NSP: {status}")
        return messages

    def plan(self, ctx: Context) -> tuple[str, int]:
        package = ctx.info.metadata
        if not isinstance(package, Package) or ctx.route.target != "nsp":
            raise Skip("Invalid Switch route.")
        reserve = package.reserve
        if ctx.info.format == "nsz" and ctx.source.suffix != ".nsz":
            reserve += ctx.initial[2]
        return ctx.source.with_suffix(".nsp").name, reserve

    def convert(self, ctx: Context, stage: Path) -> Proof:
        package = ctx.info.metadata
        assert isinstance(package, Package)
        kind = ctx.info.format
        runtime = Runtime.resolve(kind, ctx.cancel)
        output = stage / "output"
        output.mkdir()
        ctx.step("Verify source", kind.upper())
        if kind == "nsz":
            input_path = _nsz_source(ctx, stage)
            snapshot = fingerprint(input_path)
            expected = nsz_result(runtime.run(ctx, stage, "--verify", str(input_path)))
            ctx.step("Convert", "Decompress NSZ")
            nsz_result(
                runtime.run(ctx, stage, "-D", "-o", str(output), str(input_path)), converting=True
            )
            if fingerprint(input_path) != snapshot:
                raise Failed("NSZ input changed during conversion.")
        else:
            source = _verify(runtime, ctx, stage / "source", ctx.source, "XCI", package)
            ctx.step("Convert", "Copy secure XCI content to NSP")
            runtime.run(
                ctx,
                output,
                "--direct_creation",
                str(ctx.source),
                "--type",
                "nsp",
                "--ofolder",
                str(output),
            )

        ctx.step("Verify output", "NSP")
        files = list(output.iterdir())
        if len(files) != 1 or files[0].suffix.lower() != ".nsp":
            raise Failed("Expected exactly one NSP from the Switch engine.")
        path = files[0]
        if kind == "nsz" and path.name != ctx.source.with_suffix(".nsp").name:
            raise Failed("NSZ returned an unexpected output filename.")
        try:
            before = fingerprint(path)
            target = inspect_package(path, "nsp")
        except Skip as exc:
            raise Failed(f"Invalid staged output: {exc}") from exc

        if kind == "nsz":
            reported = nsz_result(runtime.run(ctx, stage, "--verify", str(path)))
            if expected != reported:
                raise Failed("Reconstructed NSP SHA-256 values differ.")
            ctx.step("Verify output", "Compare on-disk NSP SHA-256")
            if expected != sha256(path, ctx.check):
                raise Failed("On-disk NSP SHA-256 differs from the verification reports.")
            detail = "NSP verified against both reconstructed hashes and the file on disk"
        else:
            hashes = _verify(runtime, ctx, stage / "target", path, "NSP", target)
            ctx.step("Verify output", "Compare NCA content hashes")
            compare_ncas(source, hashes)
            detail = (
                f"Matched {len(hashes)} secure NCA files. Cartridge-only data remains in the XCI"
            )
        if before != fingerprint(path):
            raise Failed("Staged NSP changed during verification.")
        return Proof(path, detail)
