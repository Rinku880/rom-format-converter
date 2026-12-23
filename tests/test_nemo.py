"""Check native Nemo action fields and version-dependent path handling."""

import configparser
import io
import shlex
import subprocess
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from scripts.file_managers import nemo
from scripts.file_managers.common import ACTION, EXTENSIONS, Paths


class NemoTest(unittest.TestCase):
    def setUp(self):
        self.launcher = Path("/home/It's %F '名' $HOME \\ %U/bin/rom-format-converter")
        paths = Paths(Path("/custom data"), Path("/cfg"), self.launcher)
        action = paths.data / "nemo/actions/rom-format-converter.nemo_action"
        files = nemo.files(paths)
        self.assertEqual(list(files), [action])
        content, mode = files[action]
        self.assertEqual(mode, 0o644)
        config = configparser.ConfigParser(interpolation=None)
        config.optionxform = str
        config.read_string(content.decode())
        self.action = config["Nemo Action"]

    def test_native_filters_and_selection(self):
        self.assertEqual(self.action["Name"], ACTION)
        self.assertEqual(self.action["Selection"], "notnone")
        self.assertEqual(self.action["UriScheme"], "file")
        self.assertEqual(self.action["Quote"], "double")
        self.assertFalse(self.action.getboolean("Terminal"))
        self.assertEqual(self.action["Extensions"], "".join(f".{ext};" for ext in EXTENSIONS))

    def test_command_preserves_individual_arguments(self):
        command = self.action["Exec"]
        self.assertTrue(command.endswith(" gui -- %F"))
        self.assertIn("%%F", command)
        self.assertIn("%%U", command)
        # Model GKeyFile unescaping and Nemo's one-pass %F expansion with Quote=double.
        prefix = command[:-2].replace("\\\\", "\\").replace("%%", "%")
        first = "/games/$(echo test) `command` '名' %U.iso"
        second = '/games/line\n"two" \\ $HOME %F.rvZ'
        for names in ([first], [first, second]):
            with self.subTest(names=names):
                quoted = [
                    '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"' for name in names
                ]
                self.assertEqual(
                    shlex.split(prefix + " ".join(quoted)),
                    [str(self.launcher), "gui", "--", *names],
                )

    @patch("shutil.which", return_value="/usr/bin/nemo")
    @patch("subprocess.run")
    def test_safe_version_required(self, run, which):
        self.enterContext(redirect_stderr(io.StringIO()))
        for output, supported in (
            (b"nemo 5.4.1\n", False),
            (b"nemo 5.4.2\n", True),
            (b"nemo 6.6.1\n", True),
            (b"unknown", False),
        ):
            with self.subTest(output=output):
                run.return_value.stdout = output
                self.assertEqual(nemo.detect(), supported)
        self.assertEqual(run.call_args.args[0], [which.return_value, "--version"])
        self.assertEqual(run.call_args.kwargs["env"]["LC_ALL"], "C")
        run.side_effect = subprocess.TimeoutExpired("nemo", timeout=5)
        self.assertFalse(nemo.detect())
        run.reset_mock()
        which.return_value = None
        self.assertFalse(nemo.detect())
        run.assert_not_called()
