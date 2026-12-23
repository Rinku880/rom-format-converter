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

from rom_format_converter.backends import default_registry
from rom_format_converter.settings import load_settings
from scripts import install, kde
from scripts.file_managers.common import EXTENSIONS, Adapter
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
        # Exercise executable discovery independently of the test runner's desktop.
        self.tools = self.home / "tools"
        self.tools.mkdir()
        (self.tools / "dolphin").symlink_to(sys.executable)
        self.enterContext(patch.dict(os.environ, PATH=str(self.tools), XDG_CURRENT_DESKTOP="GNOME"))
        self.refresh = self.enterContext(patch.object(kde, "refresh"))

    def invoke(self, **kw):
        options = dict(headless=False, no_dolphin=False, uninstall=False, migrate=False)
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

    def test_menu_hints_match_converter_inputs(self):
        actual = {ext for backend in default_registry().backends for ext in backend.extensions}
        self.assertEqual(set(EXTENSIONS), actual)

    def test_detection_and_exclusions_are_independent_of_desktop(self):
        self.invoke()
        self.assertTrue(self.menu.is_file())
        for option in ("no_dolphin", "no_file_managers", "headless"):
            self.invoke(**{option: True})
            self.assertFalse(self.menu.exists())
            self.assertTrue(self.launcher.is_file())
            self.invoke()
            self.assertTrue(self.menu.is_file())
        (self.tools / "dolphin").unlink()
        with self.assertRaisesRegex(RuntimeError, "Dolphin"):
            self.invoke(migrate=True)
        self.invoke()
        self.assertFalse(self.menu.exists())
        self.assertTrue(self.launcher.is_file())

    def test_uninstall_old_manifest_does_not_depend_on_detection(self):
        self.invoke()
        state = self.app / "installation.json"
        old = json.loads(state.read_bytes())
        del old["integrations"], old["shared"]
        state.write_text(json.dumps(old))
        with patch.object(Adapter, "installed", side_effect=AssertionError):
            self.invoke(uninstall=True)
        self.assertFalse(self.launcher.exists() or self.menu.exists() or self.mime.exists())

    def test_upgrade_with_home_alias_preserves_owned_launcher_and_backup(self):
        alias = self.home.parent / "home-link"
        alias.symlink_to(self.home)
        self.bin = self.home / ".local/bin"
        self.launcher = self.bin / install.NAME
        self.invoke()
        state = self.app / "installation.json"
        old = json.loads(state.read_bytes())
        old_bin = alias / ".local/bin"
        old["files"][str(old_bin / install.NAME)] = old["files"].pop(str(self.launcher))
        backup = self.bin / "nsz-convert.rfc-disabled"
        backup.write_bytes(b"old converter")
        old["legacy"][str(old_bin / "nsz-convert")] = install.digest(backup.read_bytes())
        state.write_text(json.dumps(old))
        with patch.dict(os.environ, HOME=str(alias)):
            self.invoke()
            self.assertTrue(self.launcher.is_file())
            self.invoke(uninstall=True)
        self.assertFalse(self.launcher.exists())
        self.assertEqual((self.bin / "nsz-convert").read_bytes(), b"old converter")

    def test_unexpected_manifest_path_is_never_removed(self):
        self.invoke()
        path = self.home / "foreign"
        path.write_bytes(b"keep")
        state = self.app / "installation.json"
        old = json.loads(state.read_bytes())
        old["files"][str(path)] = install.digest(b"keep")
        state.write_text(json.dumps(old))
        with self.assertRaisesRegex(RuntimeError, "paths"):
            self.invoke(uninstall=True)
        self.assertEqual(path.read_bytes(), b"keep")

    def test_shared_action_rolls_back_and_rejects_moved_config(self):
        config = self.config / "test/settings"
        config.parent.mkdir(parents=True)
        config.write_bytes(b"user")
        config.chmod(0o640)

        def edit(paths, content, enabled, previous):
            if enabled:
                return content + b" managed", {"test": True}
            self.assertEqual(previous, {"test": True})
            return content.removesuffix(b" managed"), None

        adapter = Adapter(
            "test",
            "Test",
            ("test",),
            shared_path=lambda paths: paths.config / "test/settings",
            edit=edit,
            detect=lambda: True,
        )
        with patch.object(install, "ADAPTERS", (*install.ADAPTERS, adapter)):
            self.refresh.side_effect = OSError("failed refresh")
            with self.assertRaises(OSError):
                self.invoke()
            self.assertEqual(config.read_bytes(), b"user")
            self.assertFalse(self.launcher.exists())
            self.refresh.side_effect = None
            self.invoke()
            self.assertEqual(config.read_bytes(), b"user managed")
            self.assertEqual(config.stat().st_mode & 0o777, 0o640)
            with patch.dict(os.environ, XDG_CONFIG_HOME="/other"):
                with self.assertRaisesRegex(RuntimeError, "XDG_CONFIG_HOME"):
                    self.invoke(uninstall=True)
            self.invoke(uninstall=True)
            self.assertEqual(config.read_bytes(), b"user")

    def test_concurrent_edits_survive_failed_install(self):
        self.invoke()
        self.prepare.side_effect = lambda *args: self.menu.write_bytes(b"user") and "replacement"
        with self.assertRaisesRegex(RuntimeError, "changed during"):
            self.invoke()
        self.assertEqual(self.menu.read_bytes(), b"user")
        self.assertEqual(self.launcher.read_bytes(), b"#!/bin/sh\n")

    def test_symlinked_destination_is_never_followed(self):
        other = self.home / "other"
        other.mkdir()
        (self.data / "kio").symlink_to(other)
        with self.assertRaisesRegex(RuntimeError, "symlinked"):
            self.invoke()
        self.assertFalse(list(other.iterdir()))

    def test_read_only_detection_and_legacy_flag(self):
        for flag in ([], ["--no-kde"], ["--no-dolphin"]):
            env = dict(os.environ, XDG_DATA_HOME=str(self.data))
            p = subprocess.run(
                [
                    sys.executable,
                    install.ROOT / "scripts/install.py",
                    "--list-file-managers",
                    *flag,
                ],
                env=env,
                text=True,
                capture_output=True,
                check=True,
                timeout=10,
            )
            self.assertIn("Dolphin: excluded" if flag else "Dolphin: enabled", p.stdout)
            self.assertIn(str(self.config), p.stdout)
        self.assertFalse(self.launcher.exists())
        self.assertFalse(list(self.app.iterdir()))

    def test_all_five_coexist_and_each_can_be_removed_independently(self):
        for command in ("nautilus", "nemo", "Thunar", "cosmic-files"):
            binary = self.tools / command
            binary.write_text('#!/bin/sh\necho "nemo 6.6.1"\n')
            binary.chmod(0o755)
        nautilus = self.data / "nautilus-python/extensions/rom_format_converter_menu.py"
        nemo = self.data / "nemo/actions/rom-format-converter.nemo_action"
        thunar = self.config / "Thunar/uca.xml"
        cosmic = self.config / "cosmic/com.system76.CosmicFiles/v1/context_actions"
        originals = {
            thunar: b"<actions><!-- Mine --></actions>",
            cosmic: b'[(name:"Mine", steps:["tool %F"])]',
        }
        for path, content in originals.items():
            path.parent.mkdir(parents=True)
            path.write_bytes(content)
            path.chmod(0o640)
        actions = dict(
            dolphin=self.menu, nautilus=nautilus, nemo=nemo, thunar=thunar, cosmic=cosmic
        )
        self.invoke()
        first = {path: path.read_bytes() for path in actions.values()}
        self.invoke()
        for path, content in first.items():
            self.assertEqual(path.read_bytes(), content)
            self.assertEqual(content.count("Convert ROM format…".encode()), 1)
            self.assertIn(b"rom-format-converter", content)
        for key in actions:
            with self.subTest(key=key):
                self.invoke(**{"no_" + key: True})
                for name, path in actions.items():
                    expected = originals.get(path) if name == key else first[path]
                    self.assertEqual(path.read_bytes() if path.exists() else None, expected)
                self.assertEqual(self.mime.exists(), key != "dolphin")
        self.invoke()
        for path in originals:
            path.write_bytes(path.read_bytes().replace(b"Mine", b"Updated"))
        for tool in self.tools.iterdir():
            tool.unlink()
        self.invoke(uninstall=True)
        for path, content in originals.items():
            self.assertEqual(path.read_bytes(), content.replace(b"Mine", b"Updated"))
            self.assertEqual(path.stat().st_mode & 0o777, 0o640)
        for path in (nautilus, nemo, self.menu, self.mime, self.launcher):
            self.assertFalse(path.exists())

    def test_unrecognized_cosmic_config_aborts_before_modifying_other_menus(self):
        (self.tools / "cosmic-files").symlink_to(sys.executable)
        (self.tools / "thunar").symlink_to(sys.executable)
        cosmic = self.config / "cosmic/com.system76.CosmicFiles/v1/context_actions"
        cosmic.parent.mkdir(parents=True)
        cosmic.write_bytes(b"partial edit")
        with self.assertRaisesRegex(RuntimeError, "COSMIC"):
            self.invoke()
        self.assertEqual(cosmic.read_bytes(), b"partial edit")
        self.assertFalse((self.config / "Thunar/uca.xml").exists())
        self.assertFalse(self.menu.exists() or self.launcher.exists())
        self.prepare.assert_not_called()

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
