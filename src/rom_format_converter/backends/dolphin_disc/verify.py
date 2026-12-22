"""Strict recognition of Dolphin and WIT verification reports."""

from __future__ import annotations

import re

from rom_format_converter.core import Failed

from .disc import LOADER_FORMATS


def game_id_from_header(report: str) -> str:
    matches = re.findall(r"^[ \t]*Game ID:[ \t]*(.*)$", report, re.MULTILINE)
    if len(matches) != 1 or not re.fullmatch(r"[A-Z0-9]{6}", matches[0].strip()):
        raise Failed("DolphinTool did not report one valid six-character Game ID.")
    return matches[0].strip()


def missing_update_warning(report: str) -> bool:
    """Only inherit a missing update partition if the source itself reported one."""
    return bool(
        re.search(
            r"^[ \t]*Summary:[ \t]*The update partition is missing\.[ \t\r]*$", report, re.MULTILINE
        )
    )


def verification(
    report: str,
    allow_scrub: bool = False,
    allow_missing_update: bool = True,
    *,
    container_format: str | None = None,
) -> tuple[str, bool]:
    # Parse complete fields, not just matching values: malformed or duplicate
    # status/hash fields must not accidentally pass verification.
    statuses = re.findall(r"^[ \t]*Problems Found:[ \t]*(.*)$", report, re.MULTILINE)
    hashes = re.findall(r"^[ \t]*SHA1:[ \t]*(.*)$", report, re.MULTILINE)
    statuses = [value.strip() for value in statuses]
    hashes = [value.strip() for value in hashes]
    if len(hashes) != 1 or not re.fullmatch(r"[a-fA-F0-9]{40}", hashes[0]):
        raise Failed("Dolphin verification did not provide a unique SHA-1 hash.")
    fields = re.findall(r"^[ \t]*(Severity|Summary):[ \t]*(.*)$", report, re.MULTILINE)
    if statuses == ["No"] and not fields:
        return hashes[0].lower(), True
    if allow_scrub and statuses == ["Yes"] and fields and len(fields) % 2 == 0:
        # A scrubbed copy is not a corrupt disc merely because unused blocks
        # cannot reproduce their original contents. Never allow generic Low
        # warnings or the missing-size warning on a size-preserving container.
        patterns = [r"Errors were found in [0-9,]+ unused blocks in the .+ partition\."]
        if container_format in LOADER_FORMATS:
            patterns.append(
                r"The format that the disc image is saved in does not store the size of the disc image\."
            )
        if allow_missing_update:
            patterns.append(r"The update partition is missing\.")
        for i in range(0, len(fields), 2):
            severity, summary = fields[i : i + 2]
            if severity[0] != "Severity" or severity[1].strip() != "Low" or summary[0] != "Summary":
                break
            if not any(re.fullmatch(pattern, summary[1].strip()) for pattern in patterns):
                break
        else:
            return hashes[0].lower(), False
    raise Failed("Dolphin integrity verification reported problems or an unrecognized result.")


def verified_sha1(report: str) -> str:
    return verification(report)[0]


def verify_wit_partitions(report: str, game_id: str) -> None:
    """Require a positive WIT result for the Wii DATA partition, not just exit 0.

    WIT VERIFY reports STATUS, COUNTER, PARTITION, ID6 and NAME. Reject any
    error status, or a report with no success for this game's data partition.
    GameCube has no Wii partition hash tree and uses WIT DIFF instead.
    """
    data_ok = False
    for line in report.splitlines():
        columns = line.split(maxsplit=4)
        if not columns:
            continue
        if columns[0].startswith("!"):
            raise Failed("WIT reported a Wii partition verification error.")
        if len(columns) >= 4 and columns[0] == "+OK" and columns[2:4] == ["DATA", game_id]:
            data_ok = True
    if not data_ok:
        raise Failed("WIT verification did not confirm the Wii DATA partition.")
