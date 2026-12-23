"""Check the COSMIC Files preset against its RON and argv contracts."""

import json
import os
import shlex
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.file_managers import cosmic
from scripts.file_managers.common import ACTION, Paths


class CosmicTest(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.system = home / "system"
        self.enterContext(patch.dict(os.environ, XDG_DATA_DIRS=str(self.system)))
        launcher = home / r"""It's \500% %F "名" $HOME & `echo`""" / "rom-format-converter"
        self.paths = Paths(home / "user data", home / "cfg", launcher)

    def test_native_files_preset_for_one_or_many(self):
        self.assertEqual(
            cosmic.ADAPTER.shared_path(self.paths),
            self.paths.config / "cosmic/com.system76.CosmicFiles/v1/context_actions",
        )
        data, state = cosmic.edit(self.paths, None, True, None)
        text = data.decode()
        self.assertIn(f'name: "{ACTION}", confirm: false, selection: Files', text)
        # COSMIC splits the command before replacing a separate %F with every selected path.
        steps, _ = json.JSONDecoder().raw_decode(text.split("steps: ", 1)[1])
        self.assertEqual(len(steps), 1)
        self.assertEqual(shlex.split(steps[0]), [str(self.paths.launcher), "gui", "--", "%F"])
        self.assertEqual(cosmic.edit(self.paths, data, True, state), (data, state))
        self.assertEqual(cosmic.edit(self.paths, data, False, state), (None, None))
        self.assertEqual(cosmic.edit(self.paths, None, False, state), (None, None))

    def test_lossless_round_trip_with_other_presets(self):
        for original in (
            b"[]",
            b"// [not the list]\r\n[ /* comment */ ]\r\n",
            b'[(name:"Mine",confirm:true,selection:Folders,steps:["cmd %F",]),]',
            b'[(steps:[r#"echo ], ) "quoted" /*["#,"other"],name:"Mine",selection:any)]',
            f'[(steps:["echo {ACTION}"], name:"Other")]'.encode(),
        ):
            with self.subTest(original=original):
                data, state = cosmic.edit(self.paths, original, True, None)
                self.assertEqual(cosmic.edit(self.paths, data, True, state), (data, state))
                self.assertEqual(cosmic.edit(self.paths, data, False, state), (original, None))

    def test_edits_outside_our_preset_survive(self):
        data, state = cosmic.edit(self.paths, None, True, None)
        other = b'(name:"Mine",steps:["external %F"])'
        edited = data.replace(b"\n]\n", b"\n" + other + b"\n]\n")
        changed, state = cosmic.edit(self.paths, edited, True, state)
        self.assertEqual(changed, edited)
        rest, _ = cosmic.edit(self.paths, changed, False, state)
        self.assertEqual(rest, b"[\n" + other + b"\n]\n")

    def test_inherited_actions_and_user_changes(self):
        default = self.system / cosmic.CONFIG
        default.parent.mkdir(parents=True)
        default.write_bytes(b'[(name:"System",steps:["cmd %F"])]')
        data, state = cosmic.edit(self.paths, None, True, None)
        self.assertIn(b"System", data)
        self.assertEqual(cosmic.edit(self.paths, data, False, state), (None, None))
        edited = data.replace(b"System", b"Mine")
        rest, _ = cosmic.edit(self.paths, edited, False, state)
        self.assertEqual(rest, b'[(name:"Mine",steps:["cmd %F"])]')
        self.assertEqual(default.read_bytes(), b'[(name:"System",steps:["cmd %F"])]')

    def test_conflicts_and_unrecognized_input_fail_closed(self):
        for original in (
            f'[(name:r#"{ACTION}"#,steps:["mine %F"])]'.encode(),
            b"invalid",
            b"\xff",
            b'[(name:"unclosed)]',
            rb'[(name:"bad\q")]',
            b'[(name:"bad",name:"bad")]',
            b"[() ()]",
            b"[] []",
            b"[(steps:[garbage])]",
            b"[(foreign_field:true)]",
            b"/* unterminated [",
        ):
            with self.subTest(original=original), self.assertRaises(RuntimeError):
                cosmic.edit(self.paths, original, True, None)

    def test_does_not_claim_foreign_or_modified_actions(self):
        data, state = cosmic.edit(self.paths, b"[]", True, None)
        with self.assertRaises(RuntimeError):
            cosmic.edit(self.paths, data, True, None)
        for edited in (
            data.replace(b"confirm: false", b"confirm: true"),
            data.replace(ACTION.encode(), b"renamed"),
        ):
            for enabled in (False, True):
                with self.subTest(edited=edited, enabled=enabled), self.assertRaises(RuntimeError):
                    cosmic.edit(self.paths, edited, enabled, state)
