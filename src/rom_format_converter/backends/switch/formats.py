"""Bounded Switch package inspection. Engines perform all content verification."""

from dataclasses import dataclass
from pathlib import Path
from struct import unpack_from
from typing import BinaryIO

from ...core import Skip, fingerprint


@dataclass(frozen=True)
class Package:
    reserve: int
    ncas: frozenset[str]


def _read(file: BinaryIO, position: int, length: int) -> bytes:
    file.seek(position)
    data = file.read(length)
    if len(data) != length:
        raise Skip("Truncated Switch package.")
    return data


def _index(file: BinaryIO, offset: int, size: int, magic: bytes) -> dict[str, tuple[int, int]]:
    """Read only the file table, with offsets bounded by the containing partition."""
    if size < 16:
        raise Skip("Truncated package header.")
    marker, count, string_size = unpack_from("<4sII", _read(file, offset, 16))
    stride = 64 if magic == b"HFS0" else 24
    header = 16 + stride * count + string_size
    if marker != magic or not 1 <= count <= 4096 or header > min(size, 2 << 20):
        raise Skip(f"Invalid or unsupported {magic.decode()} file table.")
    records = _read(file, offset + 16, stride * count)
    names = _read(file, offset + 16 + len(records), string_size)
    if magic == b"HFS0":
        header = (header + 511) & ~511
    files: dict[str, tuple[int, int]] = {}
    for i in range(count):
        start, length, pos = unpack_from("<QQI", records, stride * i)
        end = names.find(b"\0", pos, pos + 256)
        if end <= pos or header + start + length > size:
            raise Skip("Package entry outside the container.")
        name = names[pos:end].decode("utf-8", errors="replace")
        if (
            name in files
            or name in (".", "..")
            or not name.isprintable()
            or "/" in name
            or "\\" in name
            or "\ufffd" in name
        ):
            raise Skip("Unsafe or duplicate package entry.")
        files[name] = offset + header + start, length
    previous = 0
    for start, length in sorted(files.values()):
        if start < previous:
            raise Skip("Overlapping package entries.")
        previous = start + length
    return files


def _ncz_space(file: BinaryIO, offset: int, length: int) -> int:
    # Each NCZ starts with an uncompressed 16 KiB header. Only read the
    # position and size from each section descriptor, skipping key material.
    if length <= 0x4010:
        raise Skip("Truncated NCZ entry.")
    magic, count = unpack_from("<8sQ", _read(file, offset + 0x4000, 16))
    if magic != b"NCZSECTN" or not 1 <= count <= 64 or 0x4010 + 64 * count >= length:
        raise Skip("Invalid NCZ section table.")
    reserve = 0x4000
    for i in range(count):
        start, size = unpack_from("<QQ", _read(file, offset + 0x4010 + 64 * i, 16))
        reserve = max(reserve, start) + size
    return reserve


def inspect_package(path: Path, kind: str) -> Package:
    size = fingerprint(path)[2]
    with path.open("rb") as file:
        if kind == "xci":
            header = _read(file, 0x100, 64)
            root = unpack_from("<Q", header, 0x30)[0]
            if header[:4] != b"HEAD" or not 0x200 <= root < size:
                raise Skip("Invalid XCI cartridge header.")
            partitions = _index(file, root, size - root, b"HFS0")
            if "secure" not in partitions:
                raise Skip("Missing XCI secure partition.")
            entries = _index(file, *partitions["secure"], b"HFS0")
        else:
            entries = _index(file, 0, size, b"PFS0")
        compressed = [entry for name, entry in entries.items() if name.endswith(".ncz")]
        ncas = frozenset(name for name in entries if name.endswith(".nca"))
        reserve = size
        if kind == "nsz":
            if not compressed:
                raise Skip("Expected a compressed NSZ package with NCZ content.")
            for offset, length in compressed:
                reserve += _ncz_space(file, offset, length) - length
        elif compressed or not ncas:
            raise Skip(f"Expected uncompressed NCA content in {kind.upper()}.")
    return Package(reserve + (16 << 20), ncas)
