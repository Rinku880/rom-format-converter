"""Install one native COSMIC Files preset in its shared RON list."""

import hashlib
import json
import os
import re
import shlex
from pathlib import Path

from .common import ACTION, Adapter, Paths

CONFIG = Path("cosmic/com.system76.CosmicFiles/v1/context_actions")

# Accept the documented list of presets, including comments and raw command
# strings. Never reserialize other actions or search and replace inside commands.
_TOKEN = re.compile(
    r'\s+|//[^\n]*|/\*(?:(?!/\*|\*/).)*\*/|r(?P<fence>#{0,255})".*?"(?P=fence)'
    r"""|"(?:[^"\\]|\\['"\\nrt0])*"|\w+|[][,:()]""",
    re.DOTALL,
)
_INVALID = "Unrecognized COSMIC context_actions. Check the RON list or use --no-cosmic."
_INDENT = "\n    "


def _defaults(paths: Paths) -> bytes:
    # libcosmic falls back to the first XDG data directory with this config.
    dirs = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    for base in [paths.data, *map(Path, dirs)]:
        path = base / CONFIG
        if base.is_absolute() and path.parent.is_dir():
            if path.is_file():
                return path.read_bytes()
            break
    return b"[\n]\n"


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _presets(text: str, step: str) -> tuple[int, list[tuple[int, int]]]:
    """Return the insertion point and ranges of presets with our name or command."""
    tokens = []
    pos = 0
    while pos < len(text):
        token = _TOKEN.match(text, pos)
        if not token:
            raise RuntimeError(_INVALID)
        pos = token.end()
        if not token[0].isspace() and not token[0].startswith("/"):
            tokens.append(token)

    index = 0

    def consume(*choices: str) -> str:
        nonlocal index
        if index == len(tokens) or (choices and tokens[index][0] not in choices):
            raise RuntimeError(_INVALID)
        index += 1
        return tokens[index - 1][0]

    def at(value: str) -> bool:
        return index < len(tokens) and tokens[index][0] == value

    def string() -> str:
        value = consume()
        if '"' not in value:
            raise RuntimeError(_INVALID)
        return value[value.index('"') + 1 : value.rindex('"')]

    consume("[")
    insert = tokens[0].end()
    spans = []
    while not at("]"):
        consume("(")
        start = tokens[index - 1].start()
        name = None
        steps = []
        fields = set()
        while not at(")"):
            field = consume("name", "confirm", "selection", "steps")
            if field in fields:
                raise RuntimeError(_INVALID)
            fields.add(field)
            consume(":")
            if field == "name":
                name = string()
            elif field == "confirm":
                consume("true", "false")
            elif field == "selection":
                consume("Files", "Folders", "Any", "files", "folders", "any")
            else:
                consume("[")
                while not at("]"):
                    steps.append(string())
                    if not at("]"):
                        consume(",")
                consume("]")
            if not at(")"):
                consume(",")
        consume(")")
        if not at("]"):
            consume(",")
        if name == ACTION or step in steps:
            spans.append((start, tokens[index - 1].end()))
    consume("]")
    if index != len(tokens):
        raise RuntimeError(_INVALID)
    return insert, spans


def edit(
    paths: Paths, content: bytes | None, enabled: bool, previous: dict | None
) -> tuple[bytes | None, dict | None]:
    """Prepend one preset so a missing trailing comma on a user preset is harmless."""
    state = dict(previous or {})
    if content is None:
        if not enabled:
            return None, None
        content = _defaults(paths)
        state = {"inherited": _digest(content)}
    try:
        text = content.decode()
    except UnicodeDecodeError as error:
        raise RuntimeError(_INVALID) from error
    # COSMIC splits the command with shlex, then expands %F into separate argv
    # entries. Its executable token is literal, including percent signs.
    command = shlex.join([str(paths.launcher), "gui", "--", "%F"])
    step = json.dumps(command, ensure_ascii=False)
    if not _TOKEN.fullmatch(step):
        raise RuntimeError("Unsupported control character in COSMIC launcher path")
    insert, matches = _presets(text, step[1:-1])
    if matches:
        start, end = matches[0]
        if len(matches) != 1 or state.get("action") != _digest(text[start:end].encode()):
            raise RuntimeError("Conflicting or modified converter action in COSMIC context_actions")
        if text[:start].endswith(_INDENT):
            start -= len(_INDENT)
        text = text[:start] + text[end:]
    if not enabled:
        rest = text.encode()
        return (None if matches and state.get("inherited") == _digest(rest) else rest), None

    preset = f'(name: "{ACTION}", confirm: false, selection: Files, steps: [{step}]),'
    data = text[:insert] + _INDENT + preset + text[insert:]
    state["action"] = _digest(preset.encode())
    return data.encode(), state


ADAPTER = Adapter(
    "cosmic",
    "COSMIC Files",
    ("cosmic-files",),
    shared_path=lambda paths: paths.config / CONFIG,
    edit=edit,
    notice="COSMIC Files requires epoch-1.0.10+. Reopen it. The action appears on all files.",
)
