"""Small synthetic package indexes and simulated verification reports, never game data."""

import hashlib
import os
import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from rom_format_converter.backends.switch import SwitchBackend, runtime
from rom_format_converter.backends.switch.reports import compare_ncas, nca_report, nsz_result
from rom_format_converter.core import Failed, Options, Registry, Retention, Skip, trash_original

NAME = "a" * 32 + ".nca"
HASH = "a" * 64
OTHER = "b" * 64


def _index(name: str, data: bytes, magic: bytes = b"PFS0") -> bytes:
    names = name.encode() + b"\0"
    record = struct.pack("<QQII", 0, len(data), 0, 0)
    if magic == b"HFS0":
        record = record.ljust(64, b"\0")
        names = names.ljust(512 - 16 - 64, b"\0")
    return struct.pack("<4sIII", magic, 1, len(names), 0) + record + names + data


def make_nsz(path: Path) -> None:
    meta = struct.pack("<8sQQQ", b"NCZSECTN", 1, 0x4000, 8192).ljust(80, b"\0")
    path.write_bytes(_index("a" * 32 + ".ncz", bytes(0x4000) + meta + b"stub"))


def make_xci(path: Path) -> None:
    header = bytearray(512)
    header[256:260] = b"HEAD"
    struct.pack_into("<Q", header, 0x130, 512)
    secure = _index(NAME, b"synthetic", b"HFS0")
    path.write_bytes(header + _index("secure", secure, b"HFS0"))


def _report(kind: str) -> str:
    return (
        f"DECRYPTION TEST\nVERDICT: {kind} FILE IS CORRECT\n"
        f"SIGNATURE 1 TEST\nVERDICT: {kind}  FILE IS SAFE\n"
        f"HASH TEST\n  - File name: {NAME}\n  - SHA256: {HASH}\n"
        f"   > FILE IS CORRECT\nVERDICT: {kind} FILE IS CORRECT\n"
    )


def _write_report(root: Path, text: str) -> Path:
    folder = root / "INFO" / "MASSVERIFY"
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / "package-verify.txt"
    file.write_text(text, encoding="utf-8")
    return file


class SwitchTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.nsz = self.root / "Pöké $ one.NSZ"
        self.xci = self.root / "Two [!].XCI"
        make_nsz(self.nsz)
        make_xci(self.xci)
        self.cancel = Event()
        self.adapter = SwitchBackend()
        self.registry = Registry([self.adapter])
        self.logs = []
        self.keys = self.root / "private-path"
        self.keys.write_bytes(b"synthetic")
        self.script = self.root / "fake"
        self.script.write_bytes(b"not an executable")
        self.script.chmod(0o700)
        self.enterContext(
            patch.dict(
                os.environ,
                RFC_NSZ=str(self.script),
                RFC_NSZ_BOX="",
                RFC_NSCB=str(self.script),
                RFC_SWITCH_KEYS=str(self.keys),
            )
        )
        self.command = self.enterContext(
            patch.object(runtime, "run_capture", side_effect=self.engine)
        )
        self.pin = hashlib.sha256(self.script.read_bytes()).hexdigest()
        self.enterContext(patch.object(runtime, "NSCB_SHA256", self.pin))
        self.output = _index(NAME, b"synthetic")
        self.digest = hashlib.sha256(self.output).hexdigest()
        self.issue = ""

    def engine(self, args, cancel, timeout=None, *, cwd=None):
        if "-c" in args:
            return 0, "4.6" if self.issue == "version" else "5.0.0"
        self.assertEqual(args[args.index("--keys") + 1], str(self.keys))
        self.assertTrue(cwd.is_dir())
        if self.issue == "engine":
            return 1, "private-content"
        if "--text_file" in args:
            self.assertEqual(args[args.index("--vertype") + 1], "lv3")
            path = Path((cwd / "files.txt").read_text().rstrip("\n"))
            self.assertTrue(path.is_file())
            kind = path.suffix[1:].upper()
            report = _report(kind)
            if self.issue == "substitution":
                self.script.write_bytes(b"replaced")
            if self.issue == "badfiles":
                (cwd / "badfiles.txt").write_text("wrong")
            if self.issue == "duplicate":
                _write_report(cwd, report).rename(cwd / "INFO/MASSVERIFY/extra-verify.txt")
            if self.issue == "mismatch" and kind == "NSP":
                report = report.replace(HASH, OTHER)
            if self.issue != "missing":
                _write_report(cwd, report)
        elif "--verify" in args:
            self.assertIn(Path(args[-1]).suffix, (".nsz", ".nsp"))
            digest = (
                OTHER
                if self.issue == "disk" or (self.issue == "hash" and args[-1].endswith(".nsp"))
                else self.digest
            )
            return 0, f"[VERIFIED] {NAME}\n[NSP SHA256] {digest}\nprivate-content"
        else:
            if "-D" in args:
                source = Path(args[-1])
                self.assertEqual(source.suffix, ".nsz")
                self.assertEqual(source.read_bytes(), self.nsz.read_bytes())
                if self.nsz.suffix == ".nsz":
                    self.assertEqual(source, self.nsz)
                else:
                    self.assertFalse(source.samefile(self.nsz))
                target = Path(args[args.index("-o") + 1]) / self.nsz.with_suffix(".nsp").name
            else:
                self.assertEqual(args[args.index("--direct_creation") + 1], str(self.xci))
                target = cwd / "generated.nsp"
            if self.issue == "symlink":
                target.symlink_to(self.nsz)
            else:
                target.write_bytes(self.output)
            if self.issue == "multiple":
                (cwd / "extra.nsp").touch()
            if self.issue == "cancel":
                cancel.set()
            if self.issue == "source":
                self.nsz.touch()
                self.nsz.write_bytes(b"changed")
            if self.issue == "incomplete":
                return 0, "exited"
            return 0, "[DONE]\nprivate-content"
        return 0, "private-content"

    def convert(self, path):
        row = self.registry.inspect(path, self.cancel)
        result = self.registry.run(row, "nsp", Options(delete=True), self.cancel, self.logs.append)
        self.assertTrue(path.exists())
        self.assertFalse(any(self.root.glob(".rom-format-converter-*")))
        self.assertNotIn("private-", "\n".join(self.logs))
        return result

    def test_nsz_verified_file_and_post_success_trash(self):
        result = self.convert(self.nsz)
        self.assertEqual(result.status, "Completed", result.detail)
        self.assertEqual(result.output.read_bytes(), self.output)
        self.assertIs(result.trash.retention, Retention.MANUAL)
        self.nsz.write_bytes(b"changed")
        with self.assertRaises(Skip), patch("subprocess.run") as gio:
            trash_original(result)
        gio.assert_not_called()

    def test_regular_lowercase_nsz_uses_original(self):
        self.nsz = self.nsz.rename(self.nsz.with_suffix(".nsz"))
        result = self.convert(self.nsz)
        self.assertEqual(result.status, "Completed", result.detail)

    def test_mixed_case_falls_back_to_copy_when_clone_unsupported(self):
        import errno
        import fcntl

        with (
            patch.object(fcntl, "FICLONE", 1, create=True),
            patch.object(fcntl, "ioctl", side_effect=OSError(errno.EOPNOTSUPP, "no clone")),
        ):
            result = self.convert(self.nsz)
        self.assertEqual(result.status, "Completed", result.detail)

    def test_mid_job_nscb_substitution(self):
        self.issue = "substitution"
        result = self.convert(self.xci)
        self.assertEqual(result.status, "Failed", result.detail)
        self.assertIn("executable changed", result.detail)
        self.assertEqual(self.command.call_count, 1)

    def test_xci_verified_secure_content_and_extra_confirmation(self):
        result = self.convert(self.xci)
        self.assertEqual(result.status, "Completed", result.detail)
        self.assertIs(result.trash.retention, Retention.CONFIRM)
        self.assertIn("cartridge-only", result.trash.warning)
        self.assertEqual(result.output, self.xci.with_suffix(".nsp"))

    def test_incomplete_or_incorrect_verification(self):
        for path, issues in (
            (self.xci, ("mismatch", "badfiles", "missing", "duplicate", "multiple")),
            (self.nsz, ("engine", "incomplete", "hash", "disk", "symlink")),
        ):
            for self.issue in issues:
                with self.subTest(self.issue):
                    result = self.convert(path)
                    self.assertEqual(result.status, "Failed", result.detail)
                    self.assertFalse(path.with_suffix(".nsp").exists())

    def test_changed_source(self):
        self.issue = "source"
        self.assertEqual(self.convert(self.nsz).status, "Skipped")
        self.assertFalse(self.nsz.with_suffix(".nsp").exists())

    def test_cancel_before_output_verification(self):
        self.issue = "cancel"
        self.assertEqual(self.convert(self.xci).status, "Cancelled")
        self.assertFalse(self.xci.with_suffix(".nsp").exists())

    def test_wrong_version_and_checksum_disable_only_their_own_route(self):
        self.issue = "version"
        self.assertFalse(self.registry.inspect(self.nsz, self.cancel).targets)
        self.assertEqual(self.registry.inspect(self.xci, self.cancel).targets, ("nsp",))
        self.issue = ""
        self.script.write_bytes(b"changed")
        self.assertIn("checksum", self.registry.inspect(self.xci, self.cancel).reason)
        self.assertEqual(self.registry.inspect(self.nsz, self.cancel).targets, ("nsp",))

    def test_no_keys(self):
        self.keys.unlink()
        for path in (self.xci, self.nsz):
            row = self.registry.inspect(path, self.cancel)
            self.assertEqual(row.targets, ())
            self.assertIn("RFC_SWITCH_KEYS", row.reason)
            self.assertNotIn(str(self.keys), row.reason)

    def test_venv_in_distrobox(self):
        with (
            patch.dict(os.environ, RFC_NSZ_BOX="example"),
            patch.object(runtime.shutil, "which", side_effect=lambda path: path),
        ):
            row = self.registry.inspect(self.nsz, self.cancel)
        self.assertEqual(row.targets, ("nsp",))
        argv = self.command.call_args.args[0]
        self.assertEqual(argv[:6], ["distrobox", "enter", "--name", "example", "--no-tty", "--"])
        self.assertEqual(argv[6:9], [str(self.root / "python"), "-I", "-c"])

    def test_distrobox_waits_until_engine_step_finishes_on_cancel(self):
        def cancel_during_verify(args, event, timeout=None, *, cwd=None):
            if "--verify" in args:
                self.cancel.set()
                self.assertFalse(event.is_set())
            return self.engine(args, event, timeout, cwd=cwd)

        with (
            patch.dict(os.environ, RFC_NSZ_BOX="example"),
            patch.object(runtime.shutil, "which", side_effect=lambda path: path),
        ):
            self.command.side_effect = cancel_during_verify
            result = self.convert(self.nsz)
        self.assertEqual(result.status, "Cancelled")
        self.assertFalse(self.nsz.with_suffix(".nsp").exists())
        self.assertFalse(any("-D" in c.args[0] for c in self.command.call_args_list))

    def test_wrong_container_or_corrupt_index(self):
        for path, data in (
            (self.nsz, self.output),
            (self.nsz, _index("stub.ncz", bytes(0x5000))),
            (self.nsz, b"PFS0" + b"\xff" * 64),
            (self.nsz, _index("../invalid.ncz", b"stub")),
            (self.xci, bytes(256) + b"HEAD" + bytes(256)),
            (self.xci, self.nsz.read_bytes()),
            (self.root / "bad\nname.xci", self.xci.read_bytes()),
        ):
            with self.subTest(path=path.name), self.assertRaises(Skip):
                path.write_bytes(data)
                self.adapter.detect(path)

    def test_nsz_markers_must_be_unambiguous(self):
        report = f"[VERIFIED] content\n[NSP SHA256] {HASH}\n"
        for text in (
            "",
            report * 2,
            report.replace("VERIFIED", "SUCCESS"),
            report.replace(HASH, HASH[:-1]),
            report + "[FAILED]",
            report + "[MISMATCH]",
            report + "Traceback (most recent call last)",
        ):
            with self.subTest(text=text), self.assertRaises(Failed):
                nsz_result(text)
        with self.assertRaises(Failed):
            nsz_result("[DONE]\n[ERROR]", converting=True)

    def test_reject_ambiguous_or_negative_level_three_proof(self):
        report = _report("NSP")
        for text in (
            report + report,
            report.replace(" IS SAFE", " IS CORRUPT"),
            report.replace("HASH TEST", "HASH"),
            report.replace(HASH, ""),
            report.replace(HASH, f"{HASH}\n- SHA256: {OTHER}"),
            report.replace(NAME, f"{NAME}\n- File name: {NAME}"),
            report.replace(NAME, "b" * 32 + ".nca"),
            report.replace(HASH, f"{HASH}\n- ORIG_SHA256: malformed"),
        ):
            with self.subTest(text=text), self.assertRaises(Failed):
                _write_report(self.root, text)
                nca_report(self.root, "NSP", frozenset([NAME]))

    def test_matching_restored_header_and_exact_coverage(self):
        source = {NAME: {"SHA256": HASH}}
        report = _report("NSP").replace(HASH, f"{OTHER}\n- ORIG_SHA256: {HASH}")
        _write_report(self.root, report)
        hashes = nca_report(self.root, "NSP", frozenset([NAME]))
        compare_ncas(source, hashes)
        with self.assertRaises(Failed):
            compare_ncas(hashes, source)
        with self.assertRaises(Failed):
            compare_ncas(source, {**hashes, "extra.nca": {"SHA256": HASH}})
