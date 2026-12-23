"""Check profile isolation and launch commands without connecting to a desktop."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts import menu_test


class MenuProfileTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())) / "Demo '名' $HOME"
        self.home.mkdir()
        self.test_home = self.home / ".rfc-menu-test"
        self.tools = self.home / "tools"
        self.tools.mkdir()

    def invoke(self, action, expected=0):
        host = str(self.home / "normal desktop")
        env = dict(
            os.environ,
            HOME=str(self.home),
            PATH=str(self.tools),
            XDG_DATA_HOME=host,
            XDG_CONFIG_HOME=host,
            XDG_STATE_HOME=host,
            XDG_CACHE_HOME=host,
        )
        result = subprocess.run(
            [sys.executable, menu_test.__file__, action],
            env=env,
            text=True,
            capture_output=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, expected, result.stderr)
        self.assertFalse(Path(host).exists())
        return result.stdout

    def test_check_and_uninstall_ignore_normal_installation(self):
        normal = self.home / ".local/bin/rom-format-converter"
        normal.parent.mkdir(parents=True)
        normal.write_bytes(b"untouched")
        self.assertIn(str(self.test_home / ".local/bin"), self.invoke("check"))
        self.assertIn("No managed installation", self.invoke("uninstall"))
        self.assertEqual(normal.read_bytes(), b"untouched")

    def test_each_manager_requests_a_new_bus_and_the_same_profile(self):
        probe = self.tools / "dbus-run-session"
        probe.write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys\n"
            "print(json.dumps([sys.argv[1:], os.environ['HOME'], "
            "{k:v for k,v in os.environ.items() if k.startswith('XDG_') and k.endswith('_HOME')}]))\n"
        )
        probe.chmod(0o755)
        for key, command in menu_test.MANAGERS.items():
            output = self.invoke(key)
            log = next((self.test_home / "Logs").glob(f"{key}-*.log"))
            self.assertIn(str(log), output)
            argv, home, xdg = json.loads(log.read_bytes())
            self.assertEqual(argv, ["--", *command, str(self.test_home / "Samples")])
            self.assertEqual(home, str(self.test_home))
            for kind in ("CACHE", "STATE", "CONFIG", "DATA"):
                self.assertTrue(Path(xdg[f"XDG_{kind}_HOME"]).is_relative_to(home))

    def test_never_fall_back_to_existing_session_or_symlinked_profile(self):
        self.invoke("thunar", 2)
        (self.test_home / ".config").rmdir()
        (self.test_home / ".config").symlink_to(self.home)
        self.invoke("check", 2)
