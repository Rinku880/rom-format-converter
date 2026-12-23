"""Verify Thunar command expansion and ownership in a shared uca.xml."""

import os
import shlex
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from scripts.file_managers import thunar
from scripts.file_managers.common import ACTION, EXTENSIONS, Paths

DEFAULTS = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE actions [<!ELEMENT actions (action)+>]>
<!-- user comment, including </actions> -->
<actions>
  <action>
    <name>Open Terminal Here</name>
    <name xml:lang="de">Terminal öffnen</name>
    <command>custom &amp; more</command>
    <directories/>
  </action>
</actions>
""".encode()


class ThunarTest(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        launcher = home / "It's %F %d $HOME & 名" / "rom-format-converter"
        self.paths = Paths(home / "data", home / "config", launcher)
        self.assertEqual(thunar.ADAPTER.shared_path(self.paths), home / "config/Thunar/uca.xml")
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_DIRS=str(home / "system")))
        self.system = home / "system/Thunar/uca.xml"
        self.system.parent.mkdir(parents=True)
        self.system.write_bytes(DEFAULTS)

    def test_native_filters_and_command(self):
        data, _ = thunar.edit(self.paths, b"<actions/>", True, None)
        action = ET.fromstring(data).find("action")
        self.assertEqual(action.findtext("name"), ACTION)
        self.assertIsNone(action.find("directories"))
        self.assertIsNotNone(action.find("other-files"))
        patterns = action.findtext("patterns").split(";")
        self.assertEqual({p.lower() for p in patterns}, {f"*.{ext}" for ext in EXTENSIONS})
        self.assertIn("*.rVz", patterns)
        command = action.findtext("command")
        self.assertTrue(command.endswith(" gui -- %F"))
        self.assertIn("%%F %%d", command)
        # Model Xfce's handling of literal %% and individually shell-quoted %F.
        prefix = command[:-2].replace("%%", "%")
        first = "/roms/Édition '名' $() %F.iso"
        second = '/roms/--second\n&; "\\%d.rVz'
        for selected in ([first], [first, second]):
            self.assertEqual(
                shlex.split(prefix + shlex.join(selected)),
                [str(self.paths.launcher), "gui", "--", *selected],
            )

    def test_round_trip_and_reinstall(self):
        for original in (None, DEFAULTS, b"<actions />\n", b"<actions></actions>"):
            with self.subTest(original=original):
                data, state = thunar.edit(self.paths, original, True, None)
                self.assertEqual(data.count(b"<unique-id>rom-format-converter"), 1)
                self.assertEqual(thunar.edit(self.paths, data, True, state), (data, state))
                self.assertEqual(thunar.edit(self.paths, data, False, state), (original, None))

    def test_invalid_launcher_cannot_corrupt_shared_xml(self):
        paths = Paths(self.paths.data, self.paths.config, Path("/invalid\x01/launcher"))
        with self.assertRaises(RuntimeError):
            thunar.edit(paths, DEFAULTS, True, None)

    def test_preserve_inherited_actions_and_later_edits(self):
        data, state = thunar.edit(self.paths, None, True, None)
        self.assertIn(b"Open Terminal Here", data)
        self.assertEqual(self.system.read_bytes(), DEFAULTS)
        user = b"<action><name>Later</name></action>\n</actions>"
        changed = data.replace(b"\n</actions>", b"\n" + user)
        expected = DEFAULTS.replace(b"\n</actions>", b"\n" + user)
        updated = Paths(self.paths.data, self.paths.config, Path("/new launcher"))
        data, state = thunar.edit(updated, changed, True, state)
        self.assertIn(b"/new launcher", data)
        self.assertEqual(thunar.edit(updated, data, False, state), (expected, None))

    def test_thunar_can_resave_and_generate_missing_ids(self):
        data, state = thunar.edit(self.paths, None, True, None)
        # Thunar writes out an ID for any system action missing one on first use.
        root = ET.fromstring(data)
        ET.SubElement(root.find("action"), "unique-id").text = "1234-1"
        ET.indent(root, space="  ")
        saved = ET.tostring(root, encoding="utf-8", short_empty_elements=False)
        saved = saved.replace(b"'", b"&apos;")
        rest, _ = thunar.edit(self.paths, saved, False, state)
        self.assertEqual(ET.fromstring(rest).findtext("action/unique-id"), "1234-1")
        self.assertNotIn(b"rom-format-converter", rest)

    def test_refuse_unsafe_config_and_unowned_or_modified_actions(self):
        data, state = thunar.edit(self.paths, b"<actions/>", True, None)
        for content in (
            b"<actions>",
            b"<wrong/>",
            b'<!DOCTYPE actions [<!ENTITY x "test">]><actions/>',
            "<actions/>".encode("utf-16"),
            data,
            data.replace(b"<unique-id>rom-format-converter", b"<unique-id>another"),
        ):
            with self.subTest(content=content), self.assertRaises(RuntimeError):
                thunar.edit(self.paths, content, True, None)
        changed = data.replace(b" gui -- %F", b" custom %F")
        doubled = data.replace(b"</actions>", data[len(b"<actions>") :])
        for content in (changed, doubled):
            for enabled in (True, False):
                with self.subTest(enabled=enabled), self.assertRaises(RuntimeError):
                    thunar.edit(self.paths, content, enabled, state)
