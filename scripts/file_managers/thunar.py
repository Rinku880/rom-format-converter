"""Splice one Thunar custom action into uca.xml without rewriting the user's XML."""

import hashlib
import os
import re
import shlex
from itertools import product
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.parsers import expat

from .common import ACTION, EXTENSIONS, Adapter, Paths

CONFIG = Path("Thunar/uca.xml")
ACTION_ID = "rom-format-converter"


def _defaults() -> bytes:
    # A user uca.xml shadows *all* system actions. Follow xfce_resource_lookup.
    for directory in [*os.environ.get("XDG_CONFIG_DIRS", "").split(":"), "/etc/xdg"]:
        path = Path(directory) / CONFIG
        if path.is_absolute() and path.is_file():
            return path.read_bytes()
    return b'<?xml version="1.0" encoding="UTF-8"?>\n<actions>\n</actions>\n'


def _action(paths: Paths) -> ET.Element:
    # GPatternSpec is case-sensitive and does not support [aA] character classes.
    patterns = (
        "*." + "".join(letters)
        for ext in EXTENSIONS
        for letters in product(*[(c, c.upper()) for c in ext])
    )
    # Thunar invokes /bin/sh and quotes each %F path itself.
    launcher = shlex.quote(str(paths.launcher).replace("%", "%%"))
    if re.search(r"[\x00-\x1f\ud800-\udfff\ufffe\uffff]", launcher):
        raise RuntimeError("Cannot express this launcher path in a Thunar XML command")
    action = ET.Element("action")
    for field, value in {
        "icon": "media-optical",
        "name": ACTION,
        "submenu": "",
        "unique-id": ACTION_ID,
        "command": f"{launcher} gui -- %F",
        "description": "",
        "range": "",
        "patterns": ";".join(patterns),
    }.items():
        ET.SubElement(action, field).text = value
    for category in ("audio", "image", "other", "text", "video"):
        ET.SubElement(action, f"{category}-files")
    return action


def _parse(data: bytes):
    """Track byte offsets so comments, translations and unrelated edits survive."""
    if b"\0" in data:  # Expat also recognizes UTF-16, but GMarkup expects UTF-8.
        raise RuntimeError("Expected UTF-8 in Thunar/uca.xml")
    parser = expat.ParserCreate("UTF-8")
    tree = ET.TreeBuilder(insert_comments=True, insert_pis=True)
    starts, ends = {}, {}

    def start(name, attrs):
        node = tree.start(name, attrs)
        if name == "action":
            starts[node] = parser.CurrentByteIndex

    def end(name):
        node = tree.end(name)
        if name in ("action", "actions"):
            ends[node] = parser.CurrentByteIndex

    def reject_entity(*args):
        # Thunar's default file contains an inline DTD, but requires no entities.
        raise RuntimeError("Unsupported entity declaration in Thunar/uca.xml")

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = tree.data
    parser.CommentHandler = tree.comment
    parser.ProcessingInstructionHandler = tree.pi
    parser.EntityDeclHandler = reject_entity
    try:
        parser.Parse(data, True)
        root = tree.close()
    except expat.ExpatError as exc:
        raise RuntimeError(f"Invalid Thunar/uca.xml: {exc}") from exc
    if root.tag != "actions":
        raise RuntimeError("Expected <actions> in Thunar/uca.xml")
    return root.findall("action"), starts, ends, ends[root]


def _serialize(action: ET.Element) -> bytes:
    # Ignore indentation and equivalent XML escapes when Thunar saves its model.
    action.tail = None
    ET.indent(action, space="\t")
    return ET.tostring(action, encoding="utf-8")


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def edit(
    paths: Paths, content: bytes | None, enabled: bool, previous: dict | None
) -> tuple[bytes | None, dict | None]:
    state = dict(previous or {})
    if content is None:
        if not enabled:
            return None, None
        content = _defaults()
        state = {"inherited": _digest(content)}

    actions, starts, ends, closing = _parse(content)
    owned = None
    for action in actions:
        if any(node.text == ACTION_ID for node in action.findall("unique-id")):
            if owned is not None or state.get("action") != _digest(_serialize(action)):
                raise RuntimeError("Conflicting or modified ROM converter action in Thunar/uca.xml")
            owned = action
        elif enabled and any(node.text == ACTION for node in action.findall("name")):
            raise RuntimeError(f"An unrelated Thunar action already uses the name {ACTION}")

    start = end = closing
    if owned is not None:
        start = starts[owned]
        end = content.index(b">", ends[owned]) + 1
        if content.startswith(b"\n", end):
            end += 1
    if not enabled:
        if owned is None:
            return content, None
        rest = content[:start] + content[end:]
        if state.get("expanded") == _digest(rest):
            rest = content[: start - 1] + b"/>" + content[closing + len(b"</actions>") :]
        return (None if state.get("inherited") == _digest(rest) else rest), None

    if not content.startswith(b"</", closing):  # Self-closing <actions/>.
        start = end = closing - 1
        content = content[: closing - 2] + b"></actions>" + content[closing:]
        state["expanded"] = _digest(content)
    block = _serialize(_action(paths))
    state["action"] = _digest(block)
    return content[:start] + block + b"\n" + content[end:], state


ADAPTER = Adapter(
    "thunar",
    "Thunar",
    ("thunar", "Thunar"),
    shared_path=lambda paths: paths.config / CONFIG,
    edit=edit,
    notice="Quit Thunar (thunar -q), then reopen it to reload Custom Actions.",
)
