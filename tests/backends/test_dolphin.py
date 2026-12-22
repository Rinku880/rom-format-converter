"""Synthetic format fixtures and offline pipeline tests. No commercial games."""

from __future__ import annotations

import hashlib
import tempfile
import threading
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from rom_format_converter.backends import dolphin_disc
from rom_format_converter.backends.dolphin_disc import DolphinBackend, tools
from rom_format_converter.backends.dolphin_disc.disc import (
    LOADER_FORMATS,
    allowed_targets,
    inspect_disc,
    iso_disc_info,
    rvz_size,
)
from rom_format_converter.backends.dolphin_disc.tools import (
    compression_options,
    parse_titles,
    safe_name,
)
from rom_format_converter.backends.dolphin_disc.verify import (
    game_id_from_header,
    verification,
    verified_sha1,
    verify_wit_partitions,
)
from rom_format_converter.core import Cancelled, Failed, Options, Registry, Skip, run_capture

GAME_ID = "SB4P01"
GC_ID = "GMSE01"
TITLE = "Sample Game"
MISSING_SIZE = (
    "The format that the disc image is saved in does not store the size of the disc image."
)
UNUSED_BLOCKS = "Errors were found in 28703 unused blocks in the DATA partition."


def loader_warning_report(sha):
    # Regression: the two low-severity messages from the reported RVZ -> WBFS conversion.
    return (
        f"CRC32: 4cf8dc6e\nMD5 not computed\nSHA1: {sha}\nProblems Found: Yes\n\n"
        f"Severity: Low\nSummary: {MISSING_SIZE}\n\n\n"
        f"Severity: Low\nSummary: {UNUSED_BLOCKS}\n"
    )


def disc_bytes(platform="Wii", gid=None, disc=0, revision=0):
    gid = gid or (GAME_ID if platform == "Wii" else GC_ID)
    data = bytearray(4096)
    data[:6] = gid.encode("ascii")
    data[6:8] = bytes([disc, revision])
    if platform == "Wii":
        data[0x18:0x1C] = bytes.fromhex("5d1c9ea3")
    else:
        data[0x1C:0x20] = bytes.fromhex("c2339f3d")
    return bytes(data)


def make_image(path, platform="Wii", fmt=None, data=None, compressed=True):
    path = Path(path)
    fmt = fmt or path.suffix[1:].lower()
    data = data if data is not None else disc_bytes(platform)
    if fmt in ("iso", "gcm"):
        blob = data
    elif fmt in ("rvz", "wia"):
        metadata = bytearray(0xDC)
        metadata[0:4] = (2 if platform == "Wii" else 1).to_bytes(4, "big")
        metadata[0x10:0x90] = data[:0x80]
        header = bytearray(0x48)
        header[:4] = fmt.upper().encode() + b"\x01"
        header[0xC:0x10] = len(metadata).to_bytes(4, "big")
        header[0x10:0x24] = hashlib.sha1(metadata).digest()
        header[0x24:0x2C] = len(data).to_bytes(8, "big")
        header[0x2C:0x34] = (len(header) + len(metadata)).to_bytes(8, "big")
        header[0x34:] = hashlib.sha1(header[:0x34]).digest()
        blob = header + metadata
    elif fmt == "gcz":
        block = zlib.compress(data) if compressed else data
        header = bytearray(32)
        header[:4] = bytes.fromhex("01c00bb1")
        header[8:16] = len(block).to_bytes(8, "little")
        header[16:24] = len(data).to_bytes(8, "little")
        header[24:28] = len(data).to_bytes(4, "little")
        header[28:32] = (1).to_bytes(4, "little")
        blob = (
            header
            + (0 if compressed else 1 << 63).to_bytes(8, "little")
            + zlib.adler32(block).to_bytes(4, "little")
            + block
        )
    elif fmt in ("ciso", "wbi"):
        header = bytearray(0x8000)
        header[:4] = b"CISO"
        header[4:8] = (0x8000).to_bytes(4, "little")
        header[8] = 1
        blob = header + data.ljust(0x8000, b"\0")
    elif fmt == "wbfs":
        header = bytearray(512)
        header[:4] = b"WBFS"
        header[4:8] = (2).to_bytes(4, "big")
        header[8:10] = bytes([9, 21])
        header[12] = 1
        blob = header + data[:512]
    else:
        raise AssertionError(fmt)
    path.write_bytes(blob)
    return data


class FakeTool:
    def __init__(self, source, mode="success", data=None):
        self.source = source
        self.mode = mode
        self.calls = []
        self.info = inspect_disc(source)
        self.data = data or disc_bytes(
            self.info.platform, self.info.game_id, self.info.disc_number, self.info.revision
        )
        self.sha = hashlib.sha1(self.data).hexdigest()

    def titles(self, cancel):
        return self.database

    def run(self, args, folder, cancel):
        self.calls.append(args[0])
        src = Path(args[args.index("-i") + 1])
        source = src == self.source
        if args[0] == "header":
            gid = (
                "ABC123"
                if self.mode == ("header_mismatch" if source else "wrong_output_header")
                else inspect_disc(src).game_id
            )
            return 0, f"Game ID: {gid}\n"
        if args[0] == "verify":
            h = self.sha if source or self.mode != "hash_mismatch" else "b" * 40
            base = f"SHA1: {h}\nProblems Found: No\n"
            if self.mode == ("bad_source" if source else "bad_output"):
                base = base.replace(
                    "Problems Found: No",
                    "Problems Found: Yes\nSeverity: Medium\nSummary: Errors were found.",
                )
            elif (
                self.mode == ("scrubbed_source" if source else "scrubbed_output")
                or self.mode == "scrubbed_both"
            ):
                base = base.replace(
                    "Problems Found: No",
                    "Problems Found: Yes\nSeverity: Low\nSummary: Errors were found in 42 unused blocks in the DATA partition.",
                )
            elif self.mode == "unknown_report":
                base = h + "\n"
            elif (
                self.mode == "loader_size_unused"
                and not source
                and src.suffix[1:] in LOADER_FORMATS
            ):
                # The staging ISO must still match the original exactly.
                base = loader_warning_report("fc1715ede42e71a3ed20ed1b5843239ff996f3ad")
            elif self.mode == "loader_size_source" and source:
                base = loader_warning_report(h)
            elif self.mode in {"inherited_update", "new_missing_update"}:
                if source and self.mode == "new_missing_update":
                    base = loader_warning_report(h)
                else:
                    base = (
                        f"SHA1: {h}\nProblems Found: Yes\nSeverity: Low\n"
                        "Summary: The update partition is missing.\n"
                    )
            elif (
                self.mode == "loader_used_error" and not source and src.suffix[1:] in LOADER_FORMATS
            ):
                base = (
                    loader_warning_report(h)
                    + "\nSeverity: Low\nSummary: Errors were found in 3 used blocks in the DATA partition.\n"
                )
            elif (
                self.mode == "loader_missing_update"
                and not source
                and src.suffix[1:] in LOADER_FORMATS
            ):
                base = (
                    loader_warning_report(h)
                    + "\nSeverity: Low\nSummary: The update partition is missing.\n"
                )
            if not source and self.mode == "changed_output":
                src.write_bytes(b"changed while verifying")
            if not source and self.mode == "collision_during":
                (
                    self.source.parent / safe_name(TITLE, self.info.game_id, src.suffix[1:])
                ).write_bytes(b"existing")
            return 0, base
        if args[0] == "convert":
            assert "-s" not in args and "--scrub" not in args
            out = Path(args[args.index("-o") + 1])
            target = args[args.index("-f") + 1]
            assert args[args.index("-f") + 2 :] == compression_options(out.suffix[1:])
            assert target == ("iso" if out.suffix == ".gcm" else out.suffix[1:])
            if self.mode == "cancel":
                out.write_bytes(b"partial")
                cancel.set()
                raise Cancelled("cancelled")
            if self.mode == "convert_fail":
                out.write_bytes(b"partial")
                return 1, "Error: conversion failed"
            if self.mode == "wrong_size":
                out.write_bytes(b"partial")
            elif self.mode == "wrong_id":
                make_image(out, self.info.platform, data=disc_bytes(self.info.platform, "BAD123"))
            elif self.mode == "wrong_platform":
                make_image(
                    out,
                    "GameCube" if self.info.platform == "Wii" else "Wii",
                    data=disc_bytes(
                        "GameCube" if self.info.platform == "Wii" else "Wii", self.info.game_id
                    ),
                )
            elif self.mode == "wrong_disc":
                make_image(
                    out,
                    self.info.platform,
                    data=disc_bytes(self.info.platform, self.info.game_id, disc=1),
                )
            elif self.mode == "wrong_revision":
                make_image(
                    out,
                    self.info.platform,
                    data=disc_bytes(self.info.platform, self.info.game_id, revision=3),
                )
            else:
                make_image(out, self.info.platform, data=self.data)
            if self.mode == "changed_source":
                self.source.write_bytes(b"changed source")
            return 0, ""
        raise AssertionError(args)


class FormatTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_all_supported_headers(self):
        for platform, fmts in [
            ("Wii", ("iso", "rvz", "wia", "gcz", "wbfs", "ciso", "wbi")),
            ("GameCube", ("iso", "gcm", "rvz", "wia", "gcz", "ciso", "wbi")),
        ]:
            for fmt in fmts:
                with self.subTest(platform=platform, fmt=fmt):
                    p = self.root / f"game.{fmt}"
                    make_image(p, platform)
                    info = inspect_disc(p)
                    self.assertEqual(info.platform, platform)
                    self.assertEqual(info.format, "ciso" if fmt == "wbi" else fmt)
                    self.assertEqual(info.game_id, GAME_ID if platform == "Wii" else GC_ID)
                    self.assertNotIn(info.format, allowed_targets(info, True))
                    self.assertEqual(
                        "wbfs" in allowed_targets(info, True), platform == "Wii" and fmt != "wbfs"
                    )
                    self.assertEqual(
                        "gcm" in allowed_targets(info, True),
                        platform == "GameCube" and fmt != "gcm",
                    )
                    self.assertFalse(set(LOADER_FORMATS) & set(allowed_targets(info, False)))
                    self.assertEqual(info.size, None if info.format in LOADER_FORMATS else 4096)

    def test_gcz_uncompressed_block(self):
        p = self.root / "raw.gcz"
        make_image(p, compressed=False)
        self.assertEqual(inspect_disc(p).platform, "Wii")

    def test_wii_gcm_rejected(self):
        p = self.root / "wii.gcm"
        make_image(p)
        with self.assertRaises(Skip):
            inspect_disc(p)

    def test_gc_wbfs_rejected(self):
        p = self.root / "gc.wbfs"
        make_image(p, "GameCube")
        with self.assertRaises(Skip):
            inspect_disc(p)

    def test_ordinary_iso_rejected(self):
        p = self.root / "linux.iso"
        p.write_bytes(b"\0" * 65536)
        with self.assertRaises(Skip):
            inspect_disc(p)

    def test_psp_ciso_rejected(self):
        p = self.root / "psp.ciso"
        p.write_bytes(b"CISO\x18\x00\x00\x00" + b"\0" * 65536)
        with self.assertRaises(Skip):
            inspect_disc(p)

    def test_conflicting_magic(self):
        p = self.root / "both.iso"
        data = bytearray(disc_bytes())
        data[0x1C:0x20] = bytes.fromhex("c2339f3d")
        p.write_bytes(data)
        with self.assertRaises(Skip):
            inspect_disc(p)

    def test_bad_id(self):
        p = self.root / "no-id.iso"
        make_image(p, data=disc_bytes(gid="!!!!!!"))
        with self.assertRaises(Skip):
            inspect_disc(p)

    def test_header_checksum(self):
        for fmt in ("rvz", "wia"):
            p = self.root / f"bad.{fmt}"
            make_image(p)
            data = bytearray(p.read_bytes())
            data[0x60] ^= 1
            p.write_bytes(data)
            with self.assertRaises(Skip):
                inspect_disc(p)

    def test_incorrect_suffix(self):
        p = self.root / "bad.iso"
        make_image(p, fmt="rvz")
        with self.assertRaises(Skip):
            inspect_disc(p)

    def test_invalid_gcz_bounds(self):
        p = self.root / "bad.gcz"
        make_image(p)
        data = bytearray(p.read_bytes())
        data[28:32] = b"\xff" * 4
        p.write_bytes(data)
        with self.assertRaises(Skip):
            inspect_disc(p)

    def test_truncated_ciso(self):
        p = self.root / "bad.ciso"
        make_image(p)
        p.write_bytes(p.read_bytes()[:-1])
        with self.assertRaises(Skip):
            inspect_disc(p)

    def test_multiple_wbfs_discs(self):
        p = self.root / "multiple.wbfs"
        make_image(p)
        data = bytearray(p.read_bytes())
        data[13] = 1
        p.write_bytes(data)
        with self.assertRaises(Skip):
            inspect_disc(p)

    def test_wbfs_split_refused(self):
        p = self.root / "game.wbfs"
        make_image(p)
        p.with_suffix(".wbf1").touch()
        with self.assertRaises(Skip):
            inspect_disc(p)

    def test_mixed_case_split_refused(self):
        for extension, companion in (("WbFS", ".wBf1"), ("IsO", ".iSo.1")):
            path = self.root / f"game.{extension}"
            make_image(path)
            self.assertEqual(inspect_disc(path).format, extension.lower())
            part = path.with_suffix(companion)
            part.touch()
            with self.assertRaises(Skip):
                inspect_disc(path)
            part.unlink()

    def test_renamed_nkit_refused(self):
        path = self.root / "game.iso"
        data = bytearray(disc_bytes())
        data[0x200:0x204] = b"NKit"
        path.write_bytes(data)
        with self.assertRaises(Skip):
            inspect_disc(path)

    def test_duplicate_header_fields_refused(self):
        with self.assertRaises(Failed):
            game_id_from_header(f"Game ID: {GAME_ID}\n Game ID: broken\n")
        with self.assertRaises(Failed):
            verification(f"SHA1: {'a' * 40}\nProblems Found: No\n SHA1: invalid\n")

    def test_nkit_refused(self):
        p = self.root / "game.nkit.iso"
        make_image(p)
        with self.assertRaises(Skip):
            inspect_disc(p)

    def test_legacy_helpers(self):
        p = self.root / "test.rvz"
        make_image(p)
        self.assertEqual(rvz_size(p), 4096)
        p = self.root / "test.iso"
        make_image(p)
        self.assertEqual(iso_disc_info(p), ("Wii", GAME_ID, 4096))
        self.assertEqual(game_id_from_header(f"Game ID: {GAME_ID}\n"), GAME_ID)
        self.assertEqual(parse_titles(f"TITLES = website\n{GAME_ID} = {TITLE}\n"), {GAME_ID: TITLE})
        self.assertEqual(parse_titles(f"{GAME_ID} = A\n{GAME_ID} = B\n"), {})
        self.assertEqual(
            safe_name("PokéPark 2: Wonders Beyond", "S2LP01", "wia"),
            "PokéPark 2 - Wonders Beyond [S2LP01].wia",
        )

    def test_verification_policy(self):
        h = "a" * 40
        base = f"SHA1: {h}\nProblems Found: "
        self.assertEqual(verified_sha1(base + "No\n"), h)
        for summary in (
            "Errors were found in 2 unused blocks in the DATA partition.",
            "The update partition is missing.",
        ):
            report = base + "Yes\nSeverity: Low\nSummary: " + summary + "\n"
            with self.assertRaises(Failed):
                verified_sha1(report)
            self.assertEqual(verification(report, True), (h, False))
        with self.assertRaises(Failed):
            verification(
                base + "Yes\nSeverity: Low\nSummary: The update partition is missing.\n",
                True,
                False,
            )
        for report in (
            base + "Yes\nSeverity: Low\nSummary: Unknown error.",
            base + "Yes\nSeverity: Medium\nSummary: The update partition is missing.",
            base + "Yes",
            h,
            base + "No\nSeverity: Low\nSummary: The update partition is missing.",
        ):
            with self.assertRaises(Failed):
                verification(report, True)

    def test_loader_size_and_scrubbing_regression(self):
        sha = "fc1715ede42e71a3ed20ed1b5843239ff996f3ad"
        report = loader_warning_report(sha)
        for fmt in LOADER_FORMATS:
            self.assertEqual(verification(report, True, False, container_format=fmt), (sha, False))
            with self.assertRaises(Failed):
                verification(report, False, container_format=fmt)
        for fmt in ("iso", "gcm", "rvz", "gcz", "wia", None):
            with self.subTest(format=fmt), self.assertRaises(Failed):
                verification(report, True, container_format=fmt)
        for bad in (
            report.replace("Severity: Low", "Severity: Medium", 1),
            report + "\nSeverity: Low\nSummary: Unrecognized error.\n",
            report.replace("unused blocks", "used blocks"),
            report + "\nSeverity: Low\n",
            report.replace("Severity: Low\nSummary:", "Summary:"),
            report + "\nProblems Found: Unexpected\n",
            report + "\nSHA1: invalid\n",
        ):
            with self.assertRaises(Failed):
                verification(bad, True, container_format="wbfs")

    def test_wit_partition_status(self):
        ok = f"+OK 0 DATA {GAME_ID} test.wbfs\n"
        verify_wit_partitions(ok, GAME_ID)
        for bad in (
            "",
            f">scan 0 DATA {GAME_ID} test.wbfs\n",
            f"+OK 0 UPDATE {GAME_ID} test.wbfs\n",
            "+OK 0 DATA WRONG1 test.wbfs\n",
            ok + f"!H0-ERR 1 UPDATE {GAME_ID} test.wbfs\n",
        ):
            with self.assertRaises(Failed):
                verify_wit_partitions(bad, GAME_ID)

    def test_cancellation(self):
        cancel = threading.Event()
        timer = threading.Timer(0.1, cancel.set)
        timer.start()
        try:
            with self.assertRaises(Cancelled):
                run_capture(["sleep", "30"], cancel)
        finally:
            timer.cancel()

    def test_timeout(self):
        with self.assertRaises(Failed):
            run_capture(["sleep", "30"], threading.Event(), timeout=0.1)


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.cancel = threading.Event()

    def test_native_fallback_on_flatpak_timeout(self):
        with (
            patch.object(
                tools.shutil, "which", side_effect=["/usr/bin/dolphin-tool", "/bin/flatpak"]
            ),
            patch.object(tools, "run_capture", side_effect=Failed("timeout")),
        ):
            engine = tools.DolphinTool(self.cancel)
        self.assertFalse(engine.flatpak)
        self.assertEqual(engine.executable, "/usr/bin/dolphin-tool")

    def test_flatpak_with_filenames_containing_special_characters(self):
        folder = Path("/games/Späces & $#")
        args = ["header", "-i", str(folder / "A; B.iso")]
        with (
            patch.object(tools.shutil, "which", side_effect=[None, "/usr/bin/flatpak"]),
            patch.object(tools, "run_capture", return_value=(0, "")) as run,
        ):
            engine = tools.DolphinTool(self.cancel)
            engine.run(args, folder, self.cancel)
            command = run.call_args.args[0]
        self.assertIn(f"--filesystem={folder}:rw", command)
        self.assertIn("--die-with-parent", command)
        self.assertIn("--command=dolphin-tool", command)
        self.assertEqual(command[-4:], [tools.FLATPAK_ID, *args])

    def test_native_title_override(self):
        with tempfile.TemporaryDirectory() as folder:
            filename = Path(folder) / "wiitdb-en.txt"
            filename.write_text(f"{GAME_ID} = {TITLE}", encoding="utf-8-sig")
            with (
                patch.object(tools.shutil, "which", side_effect=["/usr/bin/dolphin-tool", None]),
                patch.dict(tools.os.environ, {"RVZ_GAMETDB": str(filename)}),
            ):
                engine = tools.DolphinTool(self.cancel)
                self.assertEqual(engine.titles(self.cancel), {GAME_ID: TITLE})

    def test_missing_dolphin_omits_all_routes(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(tools.shutil, "which", return_value=None),
        ):
            path = Path(folder) / "Game.iso"
            make_image(path)
            row = Registry([DolphinBackend()]).inspect(path, self.cancel)
            self.assertFalse(row.routes)
            self.assertIn("DolphinTool", row.reason)

    def test_compression_defaults(self):
        self.assertEqual(compression_options("rvz"), ["-b", "131072", "-c", "zstd", "-l", "5"])
        self.assertEqual(compression_options("gcz"), ["-b", "16384"])
        self.assertEqual(compression_options("wia"), ["-b", "2097152", "-c", "lzma2", "-l", "5"])
        self.assertEqual(compression_options("iso"), [])


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cancel = threading.Event()
        self.logs = []
        free = patch(
            "rom_format_converter.core.files.shutil.disk_usage",
            return_value=SimpleNamespace(free=100 * 1024**3),
        )
        free.start()
        self.addCleanup(free.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def go(
        self,
        source,
        target="rvz",
        mode="success",
        delete=True,
        wit=None,
        allow_scrub=False,
        titles=None,
        mutate=None,
    ):
        tool = FakeTool(source, mode)
        tool.database = {GAME_ID: TITLE, GC_ID: TITLE} if titles is None else titles
        with (
            patch.object(dolphin_disc, "DolphinTool", return_value=tool),
            patch.object(dolphin_disc, "available_wit", return_value=wit),
        ):
            registry = Registry([DolphinBackend()])
            row = registry.inspect(source, self.cancel)
            if mutate is not None:
                mutate()
            result = registry.run(
                row,
                target,
                Options(delete=delete, allow_scrub=allow_scrub),
                self.cancel,
                log=self.logs.append,
            )
        self.assertFalse(list(self.root.glob(".rom-format-converter-*")))
        return result, tool

    def make(self, fmt="iso", platform="Wii", name="input", data=None):
        p = self.root / f"{name}.{fmt}"
        make_image(p, platform, data=data)
        return p

    def test_all_lossless_routes(self):
        for platform, sources in [
            ("Wii", ("iso", "rvz", "gcz", "wia")),
            ("GameCube", ("iso", "gcm", "rvz", "gcz", "wia")),
        ]:
            for fmt in sources:
                for target in sources:
                    if target == fmt:
                        continue
                    with self.subTest(platform=platform, source=fmt, target=target):
                        source = self.make(fmt, platform)
                        r, _ = self.go(source, target)
                        self.assertEqual(r.status, "Completed", r)
                        self.assertFalse(source.exists())
                        self.assertEqual(inspect_disc(r.output).platform, platform)
                        self.assertEqual(inspect_disc(r.output).format, target)
                        r.output.unlink()

    def test_loader_inputs_clean(self):
        for fmt, platform in [("wbfs", "Wii"), ("ciso", "Wii"), ("ciso", "GameCube")]:
            for target in ("iso", "rvz", "gcz", "wia"):
                source = self.make(fmt, platform)
                r, _ = self.go(source, target, delete=True)
                self.assertEqual(r.status, "Completed", r)
                self.assertTrue(source.exists())
                r.output.unlink()
                source.unlink()

    def test_keep_source(self):
        source = self.make()
        r, _ = self.go(source, delete=False)
        self.assertEqual(r.status, "Completed")
        self.assertTrue(source.exists())

    def test_failure_modes(self):
        for mode in (
            "bad_source",
            "bad_output",
            "hash_mismatch",
            "header_mismatch",
            "wrong_output_header",
            "wrong_id",
            "wrong_platform",
            "wrong_revision",
            "wrong_disc",
            "wrong_size",
            "convert_fail",
            "changed_source",
            "changed_output",
            "unknown_report",
        ):
            with self.subTest(mode=mode):
                source = self.make()
                r, _ = self.go(source, mode=mode)
                self.assertEqual(r.status, "Skipped" if mode == "changed_source" else "Failed", r)
                self.assertTrue(source.exists())
                self.assertFalse((self.root / safe_name(TITLE, GAME_ID, "rvz")).exists())

    def test_same_format(self):
        source = self.make()
        r, tool = self.go(source, target="iso")
        self.assertEqual(r.status, "Skipped")
        self.assertFalse(tool.calls)
        self.assertTrue(source.exists())

    def test_wii_gcm_forbidden(self):
        source = self.make()
        r, tool = self.go(source, "gcm")
        self.assertEqual(r.status, "Skipped")
        self.assertFalse(tool.calls)

    def test_gc_wbfs_forbidden(self):
        source = self.make(platform="GameCube")
        r, tool = self.go(source, "wbfs", wit="/fake/wit")
        self.assertEqual(r.status, "Skipped")
        self.assertFalse(tool.calls)

    def test_wit_missing(self):
        source = self.make()
        r, tool = self.go(source, "wbfs")
        self.assertEqual(r.status, "Skipped")
        self.assertFalse(tool.calls)

    def test_no_title(self):
        source = self.make()
        r, _ = self.go(source, titles={})
        self.assertEqual(r.status, "Skipped")
        self.assertTrue(source.exists())

    def test_collision(self):
        source = self.make()
        final = self.root / safe_name(TITLE, GAME_ID, "rvz")
        final.write_bytes(b"old")
        r, _ = self.go(source)
        self.assertEqual(r.status, "Skipped")
        self.assertEqual(final.read_bytes(), b"old")
        self.assertTrue(source.exists())

    def test_dangling_symlink(self):
        source = self.make()
        final = self.root / safe_name(TITLE, GAME_ID, "rvz")
        final.symlink_to(self.root / "gone")
        r, _ = self.go(source)
        self.assertEqual(r.status, "Skipped")
        self.assertTrue(final.is_symlink())
        self.assertTrue(source.exists())

    def test_late_collision(self):
        source = self.make()
        r, _ = self.go(source, mode="collision_during")
        self.assertEqual(r.status, "Skipped")
        self.assertEqual((self.root / safe_name(TITLE, GAME_ID, "rvz")).read_bytes(), b"existing")

    def test_cancel(self):
        source = self.make()
        r, _ = self.go(source, mode="cancel")
        self.assertEqual(r.status, "Cancelled")
        self.assertTrue(source.exists())

    def test_disk_space(self):
        source = self.make()
        with patch(
            "rom_format_converter.core.files.shutil.disk_usage",
            return_value=SimpleNamespace(free=1),
        ):
            r, _ = self.go(source)
        self.assertEqual(r.status, "Skipped")
        self.assertTrue(source.exists())

    def test_sync_failure(self):
        source = self.make()
        with patch(
            "rom_format_converter.core.files.sync_directory", side_effect=OSError("failure")
        ):
            r, _ = self.go(source)
        self.assertEqual(r.status, "Completed")
        self.assertTrue(source.exists())
        self.assertTrue(r.output.exists())

    def test_first_disc_keeps_original_naming_convention(self):
        source = self.make(platform="GameCube")
        result, _ = self.go(source, delete=False)
        self.assertEqual(result.output.name, f"{TITLE} [{GC_ID}].rvz")

    def test_disc_suffix_survives_truncation(self):
        name = safe_name("遊" * 200, GC_ID, "gcm", 2)
        self.assertLessEqual(len(name.encode()), 255)
        self.assertTrue(name.endswith(f" (Disc 3) [{GC_ID}].gcm"))

    def test_disc_two_name(self):
        source = self.make(platform="GameCube", data=disc_bytes("GameCube", disc=1))
        r, _ = self.go(source)
        self.assertIn("(Disc 2)", r.output.name)

    def test_metadata_change(self):
        source = self.make()
        r, _ = self.go(source, mutate=lambda: make_image(source, data=disc_bytes(revision=1)))
        self.assertEqual(r.status, "Skipped")
        self.assertTrue(source.exists())

    def test_scrubbed_input_opt_in(self):
        source = self.make("wbfs")
        r, _ = self.go(source, mode="scrubbed_source")
        self.assertEqual(r.status, "Failed")
        self.assertTrue(source.exists())
        r, _ = self.go(source, mode="scrubbed_both", allow_scrub=True)
        self.assertEqual(r.status, "Completed", r)
        self.assertTrue(source.exists())

    def test_nonloader_source_not_relaxed(self):
        source = self.make()
        r, _ = self.go(source, mode="scrubbed_source", allow_scrub=True)
        self.assertEqual(r.status, "Failed")

    def fake_wit(self, platform, mode="success"):
        def run(args, cancel):
            if args[1] == "COPY":
                make_image(Path(args[-1]), platform)
                if mode == "extra_part":
                    Path(args[-1]).with_suffix(".wbf1").touch()
                return 0, ""
            if args[1] == "DIFF":
                if mode == "change_stage":
                    Path(args[-2]).write_bytes(b"changed staging ISO")
                return (1, "different") if mode == "diff_fail" else (0, "equal")
            if args[1] == "VERIFY":
                assert platform == "Wii", "GameCube does not have Wii partition hashes"
                assert args[2:4] == ["--psel", "all"]
                if mode == "verify_fail":
                    return 1, f"!H0-ERR 0 DATA {GAME_ID} {args[-1]}"
                if mode == "verify_empty":
                    return 0, "No images verified"
                if mode == "verify_report_error":
                    return (
                        0,
                        f"+OK 0 DATA {GAME_ID} test.wbfs\n!H0-ERR 1 UPDATE {GAME_ID} test.wbfs",
                    )
                return 0, f"+OK 0 DATA {GAME_ID} {args[-1]}"
            raise AssertionError(args)

        return run

    def test_wit_outputs_keep_original(self):
        for platform, source_fmt, target in [
            ("Wii", "iso", "wbfs"),
            ("Wii", "rvz", "wbfs"),
            ("Wii", "gcz", "ciso"),
            ("GameCube", "rvz", "ciso"),
            ("GameCube", "gcm", "ciso"),
        ]:
            with self.subTest(platform=platform, source=source_fmt, target=target):
                source = self.make(source_fmt, platform)
                with patch.object(dolphin_disc, "run_capture", side_effect=self.fake_wit(platform)):
                    r, _ = self.go(source, target, wit="/fake/wit")
                self.assertEqual(r.status, "Completed", r)
                self.assertTrue(source.exists())
                r.output.unlink()
                source.unlink()

    def test_loader_expected_warnings_keep(self):
        source = self.make()
        with patch.object(dolphin_disc, "run_capture", side_effect=self.fake_wit("Wii")):
            r, _ = self.go(source, "wbfs", mode="scrubbed_output", wit="/fake/wit")
        self.assertEqual(r.status, "Completed", r)
        self.assertTrue(source.exists())

    def test_reported_rvz_to_wbfs_regression(self):
        source = self.make("rvz")
        with patch.object(dolphin_disc, "run_capture", side_effect=self.fake_wit("Wii")) as wit:
            r, _ = self.go(
                source, "wbfs", mode="loader_size_unused", wit="/fake/wit", allow_scrub=False
            )
        self.assertEqual(r.status, "Completed", r)
        self.assertEqual(
            [call.args[0][1] for call in wit.call_args_list], ["COPY", "VERIFY", "DIFF"]
        )
        self.assertTrue(source.exists())
        self.assertTrue(r.output.exists())
        self.assertIn("WIT Wii partition checksums passed.", self.logs)
        self.assertTrue(any("Reconstructed SHA-1 differs" in line for line in self.logs))

    def test_ciso_size_warning(self):
        for platform in ("Wii", "GameCube"):
            with self.subTest(platform=platform):
                source = self.make("rvz", platform)
                with patch.object(
                    dolphin_disc, "run_capture", side_effect=self.fake_wit(platform)
                ) as wit:
                    r, _ = self.go(source, "ciso", mode="loader_size_unused", wit="/fake/wit")
                self.assertEqual(r.status, "Completed", r)
                self.assertTrue(source.exists())
                self.assertEqual(
                    [c.args[0][1] for c in wit.call_args_list],
                    ["COPY", "VERIFY", "DIFF"] if platform == "Wii" else ["COPY", "DIFF"],
                )
                r.output.unlink()
                source.unlink()

    def test_loader_size_source_opt_in(self):
        source = self.make("wbfs")
        r, _ = self.go(source, mode="loader_size_source")
        self.assertEqual(r.status, "Failed")
        r, _ = self.go(source, mode="loader_size_source", allow_scrub=True)
        self.assertEqual(r.status, "Completed", r)
        self.assertTrue(source.exists())

    def test_loader_must_not_lose_an_update_partition(self):
        source = self.make("wbfs")
        result, _ = self.go(source, mode="new_missing_update", allow_scrub=True)
        self.assertEqual(result.status, "Failed", result)
        self.assertTrue(source.exists())
        result, _ = self.go(source, mode="inherited_update", allow_scrub=True)
        self.assertEqual(result.status, "Completed", result)
        self.assertTrue(source.exists())

    def test_wit_never_runs_after_staging_hash_mismatch(self):
        source = self.make("rvz")
        with patch.object(dolphin_disc, "run_capture") as wit:
            result, _ = self.go(source, "wbfs", mode="hash_mismatch", wit="/fake/wit")
        wit.assert_not_called()
        self.assertTrue(source.exists())
        self.assertEqual(result.status, "Failed", result)
        self.assertIn("Temporary ISO", result.detail)

    def test_loader_output_used_error_or_missing_update(self):
        for mode in ("loader_used_error", "loader_missing_update"):
            source = self.make("rvz")
            with patch.object(dolphin_disc, "run_capture", side_effect=self.fake_wit("Wii")) as wit:
                r, _ = self.go(source, "wbfs", mode=mode, wit="/fake/wit")
            self.assertEqual(r.status, "Failed", r)
            self.assertTrue(source.exists())
            self.assertFalse((self.root / safe_name(TITLE, GAME_ID, "wbfs")).exists())
            self.assertEqual([c.args[0][1] for c in wit.call_args_list], ["COPY"])

    def test_changed_staging_iso_is_not_published(self):
        source = self.make("rvz")
        with patch.object(
            dolphin_disc, "run_capture", side_effect=self.fake_wit("Wii", "change_stage")
        ):
            result, _ = self.go(source, "wbfs", wit="/fake/wit")
        self.assertEqual(result.status, "Failed", result)
        self.assertFalse((self.root / safe_name(TITLE, GAME_ID, "wbfs")).exists())
        self.assertTrue(source.exists())

    def test_wit_verify_failure(self):
        for mode in ("verify_fail", "verify_empty", "verify_report_error"):
            source = self.make("rvz")
            with patch.object(
                dolphin_disc, "run_capture", side_effect=self.fake_wit("Wii", mode)
            ) as wit:
                r, _ = self.go(source, "wbfs", mode="loader_size_unused", wit="/fake/wit")
            self.assertEqual(r.status, "Failed", r)
            self.assertTrue(source.exists())
            self.assertFalse((self.root / safe_name(TITLE, GAME_ID, "wbfs")).exists())
            self.assertEqual([c.args[0][1] for c in wit.call_args_list], ["COPY", "VERIFY"])

    def test_wit_diff_failure(self):
        source = self.make()
        with patch.object(
            dolphin_disc, "run_capture", side_effect=self.fake_wit("Wii", "diff_fail")
        ):
            r, _ = self.go(source, "wbfs", wit="/fake/wit")
        self.assertEqual(r.status, "Failed")
        self.assertTrue(source.exists())
        self.assertFalse((self.root / safe_name(TITLE, GAME_ID, "wbfs")).exists())

    def test_wit_unexpected_extra(self):
        source = self.make()
        with patch.object(
            dolphin_disc, "run_capture", side_effect=self.fake_wit("Wii", "extra_part")
        ):
            r, _ = self.go(source, "wbfs", wit="/fake/wit")
        self.assertEqual(r.status, "Failed")
        self.assertTrue(source.exists())

    def test_symlink_no_processing(self):
        source = self.make()
        link = self.root / "link.iso"
        link.symlink_to(source)
        tool = FakeTool(source)
        with patch.object(dolphin_disc, "DolphinTool", return_value=tool):
            registry = Registry([DolphinBackend()])
            r = registry.run(
                registry.inspect(link, self.cancel), "rvz", Options(delete=True), self.cancel
            )
        self.assertEqual(r.status, "Skipped")
        self.assertFalse(tool.calls)
        self.assertTrue(source.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
