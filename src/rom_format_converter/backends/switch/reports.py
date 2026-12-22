"""Parse the pinned engines' verdicts. Raw engine output can contain private data."""

import re
from pathlib import Path

from ...core import Failed, fingerprint

_NAME = re.compile(r"[0-9a-f]{32}(?:\.cnmt)?\.nca")
_SHA = re.compile(r"[0-9a-f]{64}")
Hashes = dict[str, dict[str, str]]


def nsz_result(text: str, *, converting: bool = False) -> str:
    if re.search(
        r"\[(ERROR|FAILED|CORRUPTED|MISMATCH)\]|Traceback \(most recent call last\)"
        r"|Summary of errors|Error while (?:processing|verifying)",
        text,
        re.IGNORECASE,
    ):
        raise Failed("NSZ reported a verification or conversion error.")
    lines = [line.strip() for line in text.splitlines()]
    if converting:
        if not any(re.match(r"^\[DONE\](?:\s|$)", line) for line in lines):
            raise Failed("NSZ did not confirm decompression.")
        return ""
    if not any(re.match(r"^\[VERIFIED\](?:\s|$)", line) for line in lines):
        raise Failed("NSZ did not confirm content verification.")
    fields = [
        line.removeprefix("[NSP SHA256]").strip().lower()
        for line in lines
        if line.startswith("[NSP SHA256]")
    ]
    if len(fields) != 1 or not _SHA.fullmatch(fields[0]):
        raise Failed("NSZ did not return one reconstructed NSP SHA-256.")
    return fields[0]


def nca_report(directory: Path, kind: str, expected: frozenset[str]) -> Hashes:
    bad = directory / "badfiles.txt"
    if bad.is_symlink() or (bad.exists() and fingerprint(bad)[2]):
        raise Failed(f"{kind} verification listed an incorrect package.")
    reports = list((directory / "INFO" / "MASSVERIFY").glob("*-verify.txt"))
    if len(reports) != 1 or not 0 < fingerprint(reports[0])[2] <= 16 << 20:
        raise Failed(f"{kind} requires one bounded, nonempty NSCB verification report.")
    lines = [line.strip() for line in reports[0].read_text(encoding="utf-8").strip().splitlines()]
    correct = f"VERDICT: {kind} FILE IS CORRECT"
    # NSCB 0.1.18 reports three verdicts, including two spaces before FILE IS SAFE.
    # Require each one in order, even when the executable returned success.
    stages = ["DECRYPTION TEST", "SIGNATURE 1 TEST", "HASH TEST"]
    markers = [
        " ".join(line.split())
        for line in lines
        if line in stages or line.upper().startswith("VERDICT")
    ]
    if markers != [
        stages[0],
        correct,
        stages[1],
        f"VERDICT: {kind} FILE IS SAFE",
        stages[2],
        correct,
    ]:
        raise Failed(f"{kind} level-3 verification was incomplete, ambiguous or unsuccessful.")
    if lines[-1] != correct or any("FILE IS CORRUPT" in line.upper() for line in lines):
        raise Failed(f"{kind} content verification failed.")

    entries: Hashes = {}
    current = None
    for line in lines[lines.index("HASH TEST") + 1 :]:
        if line.startswith("VERDICT:"):
            break
        if line.startswith("- File name:"):
            name = line.removeprefix("- File name:").strip().lower()
            if not _NAME.fullmatch(name) or name in entries:
                raise Failed(f"{kind} contains an invalid or duplicate NCA name.")
            current = entries[name] = {}
        elif line.startswith(("- SHA256:", "- ORIG_SHA256:")):
            field, value = line[2:].split(":", 1)
            value = value.strip().lower()
            if current is None or field in current or not _SHA.fullmatch(value):
                raise Failed(f"{kind} contains ambiguous or malformed NCA hashes.")
            current[field] = value
    if (
        not entries
        or entries.keys() != expected
        or any("SHA256" not in v for v in entries.values())
    ):
        raise Failed(f"{kind} does not have a full hash for each NCA in the package.")
    return entries


def compare_ncas(source: Hashes, target: Hashes) -> None:
    if source.keys() != target.keys():
        raise Failed("The secure XCI and output NSP contain different NCA sets.")
    for name, hashes in source.items():
        # NSCB can rewrite the distribution flag. Only the complete restored
        # hash of the output may substitute for its unchanged content digest.
        actual = target[name]
        if hashes["SHA256"] not in (actual["SHA256"], actual.get("ORIG_SHA256")):
            raise Failed("NCA SHA-256 mismatch, including restored headers.")
