"""Run in isolated homes. No code here changes a user's desktop or invokes a real converter."""

import argparse
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from rom_format_converter.settings import load_settings
from scripts import install, kde
from tests.backends.test_dolphin import GC_ID, make_image


class InstallerTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())) / "Demo $user %1"
        self.data = self.home / "Data"
        self.app = self.data / install.NAME
        self.app.mkdir(parents=True)
        self.bin = self.home / "bin"
        self.launcher = self.bin / install.NAME
        self.menus = self.data / "kio/servicemenus"
        self.menu = self.menus / "rom-format-converter.desktop"
        self.mime = self.data / "mime/packages/rom-format-converter.xml"
        self.config = self.home / "config"
        self.enterContext(
            patch.dict(
                os.environ,
                XDG_DATA_DIRS=str(self.home / "other"),
                XDG_CONFIG_HOME=str(self.config),
                HOME=str(self.home),
            )
        )
        self.enterContext(redirect_stdout(io.StringIO()))
        self.prepare = self.enterContext(
            patch.object(install, "prepare", return_value="#!/bin/sh\n")
        )
        self.refresh = self.enterContext(patch.object(kde, "refresh"))

    def invoke(self, **kw):
        options = dict(headless=False, no_kde=False, uninstall=False, migrate=False)
        options.update(kw)
        install.install(argparse.Namespace(**options), self.data, self.bin, self.app)

    def test_update_uninstall_preserve_foreign_files(self):
        self.invoke()
        self.assertIn(" gui -- %F", self.menu.read_text())
        self.assertIn("%%1", self.menu.read_text())
        self.assertTrue(os.access(self.menu, os.X_OK))
        self.assertEqual(self.menu.read_text().count("Exec="), 1)
        old = next(self.app.glob("build-*"))
        extra = old / "unmanaged"
        extra.write_text("unchanged")
        self.invoke()
        self.assertEqual(extra.read_text(), "unchanged")
        self.invoke(uninstall=True)
        self.invoke(uninstall=True)
        self.assertTrue(extra.exists())
        self.assertFalse(any(p.exists() for p in (self.menu, self.mime, self.launcher)))

    def test_already_registered_types(self):
        glob = self.data / "mime/globs2"
        glob.parent.mkdir()
        glob.write_text("90:application/x-my-rvz:*.rvz\n")
        foreign = glob.parent / "packages/rvz-to-iso.xml"
        foreign.parent.mkdir()
        foreign.write_text("untouched")
        self.invoke()
        self.assertNotIn("*.rvz", self.mime.read_text())
        self.assertNotIn("*.iso", self.mime.read_text())
        self.assertIn("application/x-my-rvz", self.menu.read_text())
        self.invoke(uninstall=True)
        self.assertEqual(foreign.read_text(), "untouched")

    def test_refuses_unrelated_or_edited_launcher(self):
        self.bin.mkdir()
        self.launcher.write_text("foreign")
        with self.assertRaises(RuntimeError):
            self.invoke()
        self.launcher.unlink()
        self.invoke()
        self.launcher.write_text("user-edited")
        with self.assertRaises(RuntimeError):
            self.invoke(uninstall=True)
        self.assertEqual(self.launcher.read_text(), "user-edited")

    def test_failed_upgrade_rolls_back(self):
        self.invoke()
        self.prepare.return_value = "#!/bin/sh\necho newer\n"
        self.refresh.side_effect = subprocess.CalledProcessError(1, ["update-mime-database"])
        with self.assertRaises(subprocess.CalledProcessError):
            self.invoke()
        self.assertEqual(self.launcher.read_text(), "#!/bin/sh\n")
        self.assertEqual(len(list(self.app.glob("build-*"))), 1)
        self.assertTrue(self.menu.is_file())

    def test_migration_is_opt_in_and_reversible(self):
        self.menus.mkdir(parents=True)
        menu = self.menus / "nintendo-disc-converter.desktop"
        foreign = self.menus / "rvz-to-iso.desktop"
        foreign.write_text("Type=Service\nActions=ConvertRVZToISO;\nExec=elsewhere")
        script = kde.desktop_quote(self.data / "rvz-to-iso/rvz_gui.py")
        text = (
            "Type=Service\nActions=ConvertNintendoDisc;\n[Desktop Action ConvertNintendoDisc]\n"
            f'Exec="/usr/bin/python3" {script} %F'
        )
        menu.write_text(text)
        self.invoke()
        self.assertTrue(menu.exists())
        self.invoke(migrate=True)
        self.assertFalse(menu.exists())
        self.assertTrue(foreign.exists())
        self.invoke(uninstall=True)
        self.assertEqual(menu.read_text(), text)

    def test_switch_legacy_conflict_keeps_both(self):
        self.menus.mkdir(parents=True)
        menu = self.menus / "nsz-convert.desktop"
        menu.write_text(
            "Type=Service\nActions=ConvertNSZ;\n[Desktop Action ConvertNSZ]\n"
            f'Exec="{self.bin}/nsz-converter-gui" %f'
        )
        self.invoke(migrate=True)
        menu.write_text("new owner")
        self.invoke(uninstall=True)
        self.assertEqual(menu.read_text(), "new owner")
        self.assertTrue(menu.with_name(menu.name + ".rfc-disabled").exists())

    def test_environment_overrides_file(self):
        cfg = self.config / "rom-format-converter/engines.toml"
        cfg.parent.mkdir(parents=True)
        cfg.write_text('nsz = "~/env/bin/nsz"\nnsz_box = "demo"\n')
        os.environ.pop("RFC_NSZ", None)
        os.environ["RFC_NSZ_BOX"] = "other"
        load_settings()
        self.assertEqual(os.environ["RFC_NSZ"], str(self.home / "env/bin/nsz"))
        self.assertEqual(os.environ["RFC_NSZ_BOX"], "other")


class InstalledCommandTest(unittest.TestCase):
    def test_headless_install_and_real_subprocess_boundary(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())) / "Local install"
        binary = home / ".local/bin"
        binary.mkdir(parents=True)
        (binary / "sleep").symlink_to("/usr/bin/sleep")
        (binary / "python3").symlink_to(sys.executable)
        stub = binary / "dolphin-tool"
        stub.write_text(
            "#!/usr/bin/env python3\n"
            "import hashlib,shutil,sys\n"
            "from pathlib import Path\n"
            "source=Path(sys.argv[sys.argv.index('-i')+1])\n"
            "if sys.argv[1]=='header': print('Game ID:',source.read_bytes()[:6].decode())\n"
            "elif sys.argv[1]=='verify':\n"
            "    print('SHA1:',hashlib.sha1(source.read_bytes()).hexdigest())\n"
            "    print('Problems Found: No')\n"
            "elif sys.argv[1]=='convert': shutil.copyfile(source,sys.argv[sys.argv.index('-o')+1])\n"
            "else: sys.exit(1)\n"
        )
        stub.chmod(0o755)
        titles = home / "titles"
        titles.write_text(f"{GC_ID} = Démo\n")
        selection = home / "Game $1.GCM"
        make_image(selection, "GameCube")
        # No inherited Qt, Flatpak, ROM or user configuration.
        env = dict(
            HOME=str(home),
            PATH=str(binary),
            RVZ_GAMETDB=str(titles),
            LC_ALL="C.UTF-8",
        )

        def run(*argv, expected=0):
            p = subprocess.run(argv, env=env, text=True, capture_output=True, timeout=60, cwd=home)
            self.assertEqual(p.returncode, expected, p.stderr)
            return p.stdout

        script = install.ROOT / "scripts/install.py"
        run(sys.executable, script, "--headless")
        installed = home / ".local/share" / install.NAME
        state = json.loads((installed / "installation.json").read_text())
        notice = installed / state["build"] / "LICENSE"
        self.assertEqual(notice.read_bytes(), (install.ROOT / "LICENSE").read_bytes())
        command = binary / install.NAME
        self.assertIn("iso", json.loads(run(command, "inspect", "--json", selection))["targets"])
        record = json.loads(run(command, "convert", "--json", "--to", "ISO", selection))
        self.assertEqual(record["status"], "Completed")
        self.assertEqual(Path(record["output"]).read_bytes(), selection.read_bytes())
        retry = run(command, "convert", "--json", "--to", "iso", selection, expected=1)
        self.assertEqual(json.loads(retry)["status"], "Skipped")
        run(sys.executable, script, "--uninstall")
        self.assertFalse(command.exists())
        self.assertFalse(notice.exists())
        self.assertTrue(selection.exists() and Path(record["output"]).exists())
