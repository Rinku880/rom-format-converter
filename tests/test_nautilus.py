"""Exercise the installed MenuProvider without loading a desktop session."""

import io
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from scripts.file_managers import nautilus
from scripts.file_managers.common import ACTION, EXTENSIONS, Paths


def file_info(path, scheme="file", directory=False):
    info = Mock()
    info.is_directory.return_value = directory
    info.get_uri_scheme.return_value = scheme
    info.get_location.return_value.get_path.return_value = path
    return info


class NautilusTest(unittest.TestCase):
    def setUp(self):
        self.launcher = Path("/home/It's %F/映像/rom-format-converter")
        paths = Paths(Path("/custom data"), Path("/cfg"), self.launcher)
        extension = paths.data / "nautilus-python/extensions/rom_format_converter_menu.py"
        files = nautilus.files(paths)
        self.assertEqual(list(files), [extension])
        source, mode = files[extension]
        self.assertEqual(mode, 0o644)

        self.menu = Mock()
        self.spawn = Mock()
        repository = SimpleNamespace(
            Gio=SimpleNamespace(
                Subprocess=SimpleNamespace(new=self.spawn), SubprocessFlags=SimpleNamespace(NONE=0)
            ),
            GLib=SimpleNamespace(Error=OSError),
            GObject=SimpleNamespace(GObject=type("GObject", (), {})),
            Nautilus=SimpleNamespace(MenuProvider=type("MenuProvider", (), {}), MenuItem=self.menu),
        )
        namespace = {}
        with patch.dict(sys.modules, {"gi.repository": repository}):
            exec(compile(source, str(extension), "exec"), namespace)
        self.provider = namespace["RomFormatConverterMenu"]()

    def activate(self, names):
        items = self.provider.get_file_items([file_info(name) for name in names])
        self.assertEqual(items, [self.menu.return_value])
        self.assertEqual(self.menu.call_args.kwargs["label"], ACTION)
        signal, callback, paths = items[0].connect.call_args.args
        self.assertEqual(signal, "activate")
        self.spawn.assert_not_called()
        callback(items[0], paths)

    def test_single_and_multiple_preserve_each_path(self):
        first = "/games/--odd %F '名'.ISO"
        second = '/games/line\n"two" $(echo test) \\ &.RvZ'
        for names in ([first], [first, second]):
            with self.subTest(names=names):
                self.spawn.reset_mock()
                self.activate(names)
                self.spawn.assert_called_once_with([str(self.launcher), "gui", "--", *names], 0)

    def test_filter_checks_entire_selection(self):
        valid = [file_info("/game." + ext) for ext in EXTENSIONS]
        self.assertTrue(self.provider.get_file_items(valid))
        self.assertEqual(self.provider.get_file_items([]), [])
        for invalid in (
            file_info("/game.iso", directory=True),
            file_info("/game.iso", scheme="smb"),
            file_info("/game.txt"),
            file_info("/notiso"),
            file_info(None),
        ):
            self.assertEqual(self.provider.get_file_items([*valid, invalid]), [])
        self.spawn.assert_not_called()

    def test_launch_failure_stays_in_callback(self):
        self.spawn.side_effect = OSError("no launcher")
        with redirect_stderr(io.StringIO()) as errors:
            self.activate(["/game.iso"])
        self.assertIn("no launcher", errors.getvalue())
