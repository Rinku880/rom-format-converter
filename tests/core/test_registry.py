"""Adapter-independent regression coverage using deliberately tiny files."""

import json
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from rom_format_converter import cli
from rom_format_converter.core import (
    Detection,
    Failed,
    Options,
    Proof,
    Registry,
    Retention,
    Route,
    Selection,
    Skip,
    common_targets,
    run_capture,
    trash_original,
)


class FixtureBackend:
    name = "Fixture"
    extensions = ("test",)
    route = Route("out", Retention.KEEP)
    exact = False

    def detect(self, path):
        if path.read_bytes() != b"original":
            raise Skip("Unrecognized fixture")
        return Detection("Test", "test")

    def routes(self, info, cancel):
        return (self.route,)

    def plan(self, ctx):
        return ctx.source.with_suffix(".out").name, 8

    def convert(self, ctx, stage):
        ctx.step("Verify source")
        ctx.step("Convert")
        path = stage / "output"
        path.write_bytes(b"verified")
        ctx.step("Verify output")
        return Proof(path, "Verified", self.exact)


class RegistryTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "Ünicøde % $[name].TEST"
        self.source.write_bytes(b"original")
        self.final = self.source.with_suffix(".out")
        self.cancel = Event()
        self.backend = FixtureBackend()
        self.registry = Registry([self.backend])

    def execute(self, delete=False, **kwargs):
        row = self.registry.inspect(self.source, self.cancel)
        result = self.registry.run(row, "out", Options(delete), self.cancel, **kwargs)
        self.assertFalse(list(self.root.glob(".rom-format-converter-*")))
        return result

    def test_lifecycle_and_size(self):
        stages = []
        result = self.execute(progress=lambda phase, detail: stages.append(phase))
        self.assertEqual(
            stages, ["Detect/validate", "Verify source", "Convert", "Verify output", "Publish"]
        )
        self.assertEqual(result.status, "Completed")
        self.assertEqual(result.size, 8)
        self.assertEqual(self.final.read_bytes(), b"verified")
        self.assertTrue(self.source.exists())

    def test_ambiguous_detection(self):
        registry = Registry([self.backend, FixtureBackend()])
        self.assertIn("Multiple", registry.inspect(self.source, self.cancel).reason)

    def test_intersection(self):
        first = self.registry.inspect(self.source, self.cancel)
        missing = Selection(self.source, first.info, reason="Missing dependency")
        invalid = Selection(self.source, reason="Unsupported")
        self.assertEqual(common_targets([first, invalid]), ("out",))
        self.assertEqual(common_targets([first, missing]), ())

    def test_replaced_since_selection(self):
        row = self.registry.inspect(self.source, self.cancel)
        other = self.root / "other"
        other.write_bytes(b"original")
        other.replace(self.source)
        result = self.registry.run(row, "out", Options(True), self.cancel)
        self.assertEqual(result.status, "Skipped")
        self.assertFalse(self.final.exists())

    def test_cancel_during_publish(self):
        def stop(phase, detail):
            if phase == "Publish":
                self.cancel.set()

        self.assertEqual(self.execute(progress=stop).status, "Cancelled")
        self.assertFalse(self.final.exists())
        self.assertTrue(self.source.exists())

    def test_no_replace_fallback(self):
        def collide(phase, detail):
            if phase == "Publish":
                self.final.write_text("racing writer")

        with patch("rom_format_converter.core.files.ctypes.CDLL", return_value=object()):
            result = self.execute(progress=collide)
        self.assertEqual(result.status, "Skipped")
        self.assertEqual(self.final.read_text(), "racing writer")

    def test_replaced_output_is_not_reported_as_verified(self):
        def replace(_):
            other = self.root / "other"
            other.write_bytes(b"tampered")
            other.replace(self.final)

        self.backend.route = Route("out", Retention.LOSSLESS)
        self.backend.exact = True
        with patch("rom_format_converter.core.files.sync_directory", side_effect=replace):
            result = self.execute(delete=True)
        self.assertEqual(result.status, "Failed")
        self.assertTrue(self.source.exists())
        self.assertIsNone(result.trash)
        self.assertEqual(self.final.read_bytes(), b"tampered")

    def test_incomplete_proof_never_authorizes_delete(self):
        self.backend.route = Route("out", Retention.LOSSLESS)
        self.assertEqual(self.execute(delete=True).status, "Completed")
        self.assertTrue(self.source.exists())

    def test_generic_flag_cannot_bypass_retention(self):
        self.backend.exact = True
        for policy in (Retention.KEEP, Retention.MANUAL, Retention.CONFIRM):
            with self.subTest(policy=policy):
                self.backend.route = Route("out", policy)
                result = self.execute(delete=True)
                self.assertEqual(result.status, "Completed")
                self.assertTrue(self.source.exists())
                self.assertEqual(result.trash is None, policy is Retention.KEEP)
                self.final.unlink()

    def test_trash_rechecks_both_files(self):
        self.backend.route = Route("out", Retention.MANUAL)
        with patch("subprocess.run") as gio:
            for path in (self.final, self.source):
                result = self.execute()
                path.write_bytes(b"changed")
                with self.assertRaises(Skip):
                    trash_original(result)
                self.final.unlink()
            gio.assert_not_called()

    def test_reject_staged_symlink(self):
        def bad_output(ctx, stage):
            output = stage / "out"
            output.symlink_to(ctx.source)
            return Proof(output, "invalid", True)

        with patch.object(self.backend, "convert", side_effect=bad_output):
            self.assertEqual(self.execute(delete=True).status, "Failed")
        self.assertFalse(self.final.exists())

    def test_mixed_cli_batch(self):
        bad = self.root / "bad.test"
        bad.write_bytes(b"bad")
        out = StringIO()
        with (
            patch.object(cli, "default_registry", return_value=self.registry),
            patch.object(cli, "load_settings"),
            redirect_stdout(out),
        ):
            code = cli.main(["convert", "--to", "OUT", "--json", str(bad), str(self.source)])
        self.assertEqual(code, 1)
        rows = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([r["status"] for r in rows], ["Skipped", "Completed"])
        self.assertEqual(rows[1]["output"], str(self.final))

    def test_subprocess_cwd_and_arguments(self):
        code, output = run_capture(
            [sys.executable, "-c", "import sys;print(sys.argv[1])", self.source.name],
            self.cancel,
            cwd=self.root,
        )
        self.assertEqual(code, 0)
        self.assertEqual(output.strip(), self.source.name)

    def test_command_timeout(self):
        with self.assertRaises(Failed):
            run_capture([sys.executable, "-c", "import time;time.sleep(5)"], self.cancel, 0.05)
