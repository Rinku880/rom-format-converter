"""Offscreen widgets, real registry and file publication, simulated external engines."""

import os
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rom_format_converter.backends import dolphin_disc, switch
from rom_format_converter.core import Failed, Proof, Registry, Skip
from tests.backends.test_dolphin import GAME_ID, GC_ID, make_image
from tests.backends.test_switch import make_nsz, make_xci

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QMimeData, QUrl
    from PySide6.QtWidgets import QApplication, QMessageBox
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    raise unittest.SkipTest("The optional PySide6 window requires the gui extra") from exc

from rom_format_converter.ui.theme import apply_theme
from rom_format_converter.ui.window import ConverterWindow


def values(combo):
    return {combo.itemData(index) for index in range(combo.count())}


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.wii = root / "Wii.rvz"
        self.gc = root / "GC.iso"
        self.invalid = root / "Linux.iso"
        self.loader = root / "Loader.wbfs"
        self.nsz = root / "Café $1.NSZ"
        self.xci = root / "Cartridge.xci"
        make_image(self.wii)
        make_image(self.gc, "GameCube")
        self.invalid.write_bytes(b"bad")
        make_image(self.loader)
        make_nsz(self.nsz)
        make_xci(self.xci)

        disc = dolphin_disc.DolphinBackend()
        package = switch.SwitchBackend()
        self.registry = Registry([disc, package])
        # The synthetic WBFS fixture still carries a full dual-layer space estimate.
        self.enterContext(
            patch("rom_format_converter.core.files.shutil.disk_usage")
        ).return_value.free = 32 * 2**30
        self.wit = self.enterContext(
            patch.object(dolphin_disc, "available_wit", return_value="/wit")
        )
        self.tool = self.enterContext(patch.object(dolphin_disc, "DolphinTool"))
        self.tool.return_value.titles.return_value = {GAME_ID: "Test", GC_ID: "Other"}
        self.runtime = self.enterContext(patch.object(switch.Runtime, "resolve"))
        self.disc_convert = self.enterContext(
            patch.object(disc, "convert", side_effect=self.convert)
        )
        self.package_convert = self.enterContext(
            patch.object(package, "convert", side_effect=self.convert)
        )
        self.ask = self.enterContext(
            patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No)
        )
        self.calls = []

    def convert(self, ctx, stage):
        self.assertIsNot(threading.current_thread(), threading.main_thread())
        self.calls.append(ctx.source)
        ctx.step("Verify source", "Testing")
        ctx.step("Convert", "Testing")
        path = stage / f"one.{ctx.route.target}"
        path.write_bytes(b"synthetic")
        ctx.step("Verify output", "Testing")
        return Proof(path, "Synthetic conversion", exact=True)

    def open(self, files, target=None):
        window = ConverterWindow(files, target, self.registry)
        window.show()
        self.addCleanup(window.close)
        self.wait(window)
        self.assertFalse(window.error)
        return window

    def wait(self, window):
        deadline = time.monotonic() + 5
        while window.worker is not None and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.002)
        if window.worker:
            window.worker.cancel.set()
            window.worker.wait(1000)
            self.fail("Window did not receive worker completion")
        self.app.processEvents()

    def test_disc_choices_common_target_skip_and_completion(self):
        window = self.open([self.wii, self.gc, self.invalid])
        q = window.queue
        self.assertEqual(q.table.item(0, 1).text(), "Wii")
        self.assertEqual(q.table.item(1, 1).text(), "GameCube")
        self.assertEqual(q.table.item(2, 4).text(), "Skipped")
        self.assertEqual(values(q.choices[0]), {"", "iso", "gcz", "wia", "wbfs", "ciso"})
        self.assertEqual(values(q.choices[1]), {"", "gcm", "gcz", "wia", "rvz", "ciso"})
        self.assertEqual(values(q.choices[2]), {""})
        self.assertEqual(values(q.bulk), {"", "gcz", "wia", "ciso"})
        q.bulk.setCurrentIndex(q.bulk.findData("wia"))
        self.assertEqual([x.currentData() for x in q.choices], ["wia", "wia", ""])
        self.assertFalse(window.delete.isChecked())
        window.convert.click()
        self.wait(window)
        self.assertEqual(self.calls, [self.wii, self.gc])
        self.assertIn("Completed: 2", window.operation.text())
        self.assertIn("Skipped: 1", window.operation.text())
        self.assertIn("Incomplete disc header", q.table.item(2, 5).text())
        self.assertTrue(self.wii.exists() and self.gc.exists())
        self.assertEqual(window.convert.text(), "Done")
        self.assertTrue(window.elapsed.text())
        q.table.selectRow(0)
        self.assertIn(str(window.results[0].output), window.path.text())
        self.assertIn("9 B", window.path.text())
        window.show_logs.click()
        window.logs.copy.click()
        self.assertIn("Completed: 2", self.app.clipboard().text())
        self.assertIn("Verify output", self.app.clipboard().text())
        window.clear.click()
        self.assertFalse(window.results)
        self.assertFalse(window.convert.isEnabled())

    def test_missing_optional_engine_and_unavailable_preselection(self):
        self.wit.return_value = None
        window = self.open([self.wii, self.gc], "wbfs")
        self.assertNotIn("wbfs", values(window.queue.choices[0]))
        self.assertNotIn("ciso", values(window.queue.choices[1]))
        self.assertIn("WIT", window.detail.text())
        self.assertFalse(window.convert.isEnabled())

    def test_loader_source_and_output_keep_original(self):
        window = self.open([self.loader], "rvz")
        self.assertFalse(window.delete.isEnabled())
        self.assertTrue(window.scrub.isEnabled())
        self.assertFalse(window.scrub.isChecked())
        window.scrub.setChecked(True)
        window.start()
        self.wait(window)
        self.assertTrue(self.disc_convert.call_args.args[0].allow_scrub)
        self.assertTrue(self.loader.exists())

        window = self.open([self.wii], "wbfs")
        self.assertFalse(window.delete.isEnabled())
        window.start()
        self.assertIsNone(window.worker)
        self.assertIn("loader copies", self.ask.call_args.args[2])
        self.ask.return_value = QMessageBox.StandardButton.Yes
        window.start()
        self.wait(window)
        self.assertIn("Completed: 1", window.operation.text())
        self.assertTrue(self.wii.exists())
        self.assertTrue(window.trash.isHidden())

    def test_mixed_selection_and_explicit_permanent_delete(self):
        window = self.open([self.wii, self.nsz, self.xci])
        self.assertTrue(window.queue.bulk.isHidden())
        self.assertEqual(values(window.queue.choices[1]), {"", "nsp"})
        window.delete.click()
        window.start()
        self.assertIn("permanently deleted", self.ask.call_args.args[2])
        self.assertFalse(self.calls)
        self.ask.return_value = QMessageBox.StandardButton.Yes
        window.start()
        self.wait(window)
        self.assertEqual(self.calls, [self.wii, self.nsz, self.xci])
        self.assertFalse(self.wii.exists())
        self.assertTrue(self.nsz.exists() and self.xci.exists())

    def test_changed_original_and_individual_cartridge_warning(self):
        window = self.open([self.nsz, self.xci])
        self.assertEqual(values(window.queue.bulk), {"", "nsp"})
        self.assertFalse(window.delete.isEnabled())
        window.start()
        self.wait(window)
        self.assertIn("Completed: 2", window.operation.text())
        window.queue.table.selectRow(1)
        window.trash.click()
        self.assertIn("cartridge-only", self.ask.call_args.args[2])
        self.assertIn(str(self.xci), self.ask.call_args.args[2])
        self.assertTrue(self.xci.exists())
        self.ask.return_value = QMessageBox.StandardButton.Yes
        with patch("rom_format_converter.core.files.subprocess.run") as gio:
            window.queue.table.selectRow(0)
            self.nsz.write_bytes(b"changed")
            window.trash.click()
            self.wait(window)
            gio.assert_not_called()
            self.assertIn("changed", window.operation.text())
            self.assertTrue(self.nsz.exists())
            gio.return_value.returncode = 0
            gio.side_effect = lambda *a, **k: self.xci.unlink() or gio.return_value
            window.queue.table.selectRow(1)
            window.trash.click()
            self.wait(window)
            self.assertEqual(gio.call_args.args[0], ["gio", "trash", "--", str(self.xci)])
            self.assertEqual(window.trashed, {1})
            self.assertTrue(window.trash.isHidden())
            self.assertTrue(self.xci.with_suffix(".nsp").exists())

    def test_missing_switch_runtime_does_not_disable_disc_jobs(self):
        self.runtime.side_effect = Skip("Missing engine")
        window = self.open([self.wii, self.nsz])
        self.assertTrue(window.queue.bulk.isHidden())
        self.assertFalse(window.queue.choices[1].isEnabled())
        self.assertIn("Missing engine", window.queue.table.item(1, 5).text())
        window.start()
        self.wait(window)
        self.assertEqual(self.calls, [self.wii])
        self.assertIn("Skipped: 1", window.operation.text())

    def test_failed_conversion_keeps_others_independent(self):
        self.package_convert.side_effect = Failed("Failed to verify")
        window = self.open([self.nsz, self.xci, self.wii])
        window.queue.choices[1].setCurrentIndex(0)
        window.start()
        self.wait(window)
        self.assertEqual(
            [r.status for r in window.results.values()], ["Failed", "Skipped", "Completed"]
        )
        window.queue.table.selectRow(0)
        self.assertTrue(window.trash.isHidden())
        self.assertIn("Failed to verify", window.detail.text())

    def test_cancel_waits_for_worker_and_keeps_sources(self):
        entered = threading.Event()

        def wait_until_cancelled(ctx, stage):
            ctx.step("Convert", "Working")
            entered.set()
            ctx.cancel.wait(3)
            ctx.check()

        self.disc_convert.side_effect = wait_until_cancelled
        window = self.open([self.wii, self.gc])
        window.start()
        self.assertTrue(entered.wait(2))
        self.app.processEvents()
        self.assertIn("Working", window.operation.text())
        self.assertTrue(window.progress.isVisible())
        self.assertFalse(window.close())
        self.assertFalse(window.worker.cancel.is_set())
        self.ask.return_value = QMessageBox.StandardButton.Yes
        window.cancel.click()
        self.wait(window)
        self.assertEqual([r.status for r in window.results.values()], ["Cancelled", "Cancelled"])
        self.assertTrue(self.wii.exists() and self.gc.exists())
        self.assertTrue(window.isVisible())

    def test_add_and_drop_filters_local_files_and_duplicates(self):
        window = self.open([])
        mime = QMimeData()
        mime.setUrls([QUrl("https://example.invalid/a.iso"), QUrl.fromLocalFile(str(self.wii))])
        self.assertEqual(window.local_paths(mime), [self.wii])
        window.add_files(window.local_paths(mime) * 2)
        self.wait(window)
        window.add_files([self.wii, self.nsz])
        self.wait(window)
        self.assertEqual([s.source for s in window.queue.rows], [self.wii, self.nsz])
