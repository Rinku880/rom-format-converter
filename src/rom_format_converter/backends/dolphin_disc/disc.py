"""Bounded detection for single-file Nintendo discs."""

from __future__ import annotations

import hashlib
import os
import re
import zlib
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from typing import BinaryIO

from rom_format_converter.core import Skip, fingerprint

GB = 1024**3
GC_SIZE = 1_459_978_240
WII_MAX_SIZE = 9_399_959_552
NATIVE_FORMATS = ("iso", "gcm", "rvz", "gcz", "wia")
LOADER_FORMATS = ("wbfs", "ciso")
ALL_FORMATS = NATIVE_FORMATS + LOADER_FORMATS
INPUT_EXTENSIONS = ALL_FORMATS + ("wbi",)
# Check only the known companion names, without rescanning a large ROM directory per job.
SPLIT_SUFFIXES = tuple(
    "".join(letters)
    for suffix in (".wbf1", ".iso.1")
    for letters in product(*(sorted({c.lower(), c.upper()}) for c in suffix))
)


@dataclass(frozen=True)
class DiscInfo:
    platform: str
    game_id: str
    format: str
    size: int | None  # logical size, when the container records it exactly
    disc_number: int
    revision: int

    @property
    def estimate(self) -> int:
        return self.size or (GC_SIZE if self.platform == "GameCube" else WII_MAX_SIZE)


def disc_header(header: bytes) -> tuple[str, str, int, int]:
    if len(header) < 0x20:
        raise Skip("Incomplete disc header.")
    wii = header[0x18:0x1C] == bytes.fromhex("5d1c9ea3")
    gc = header[0x1C:0x20] == bytes.fromhex("c2339f3d")
    if wii == gc:
        raise Skip("Not an unambiguous Wii or GameCube disc (magic mismatch).")
    try:
        gid = header[:6].decode("ascii")
    except UnicodeError:
        raise Skip("Invalid disc Game ID.") from None
    if not re.fullmatch(r"[A-Z0-9]{6}", gid):
        raise Skip("Invalid disc Game ID.")
    return "Wii" if wii else "GameCube", gid, header[6], header[7]


def checked_size(size: int) -> int:
    if not 0x100 <= size <= 16 * GB:
        raise Skip("Invalid reconstructed disc size.")
    return size


def wia_rvz_info(file: BinaryIO, length: int, header: bytes) -> DiscInfo:
    if len(header) < 0x48 or hashlib.sha1(header[:0x34]).digest() != header[0x34:0x48]:
        raise Skip("WIA/RVZ file header checksum mismatch.")
    metadata_size = int.from_bytes(header[0xC:0x10], "big")
    size = checked_size(int.from_bytes(header[0x24:0x2C], "big"))
    if (
        int.from_bytes(header[0x2C:0x34], "big") != length
        or not 0x90 <= metadata_size <= 1024 * 1024
    ):
        raise Skip("Invalid WIA/RVZ header size.")
    file.seek(0x48)
    metadata = file.read(metadata_size)
    if len(metadata) != metadata_size or hashlib.sha1(metadata).digest() != header[0x10:0x24]:
        raise Skip("WIA/RVZ disc metadata checksum mismatch.")
    platform, gid, disc, revision = disc_header(metadata[0x10:0x90])
    if int.from_bytes(metadata[:4], "big") != (1 if platform == "GameCube" else 2):
        raise Skip("WIA/RVZ platform fields disagree.")
    return DiscInfo(platform, gid, "rvz" if header[:3] == b"RVZ" else "wia", size, disc, revision)


def gcz_info(file: BinaryIO, length: int, header: bytes) -> DiscInfo:
    if len(header) < 32:
        raise Skip("Incomplete GCZ header.")
    packed = int.from_bytes(header[8:16], "little")
    size = checked_size(int.from_bytes(header[16:24], "little"))
    block_size = int.from_bytes(header[24:28], "little")
    count = int.from_bytes(header[28:32], "little")
    base = 32 + 12 * count
    if (
        not 32 <= block_size <= 2 * 1024 * 1024
        or block_size & (block_size - 1)
        or count != (size + block_size - 1) // block_size
        or base + packed != length
    ):
        raise Skip("Invalid GCZ block table.")
    file.seek(32)
    offsets = file.read(16 if count > 1 else 8)
    first = int.from_bytes(offsets[:8], "little")
    flag = 1 << 63
    start = first & (flag - 1)
    end = int.from_bytes(offsets[8:16], "little") & (flag - 1) if count > 1 else packed
    if start != 0 or not start < end <= packed or end - start > block_size + 1024:
        raise Skip("Invalid first GCZ block.")
    file.seek(base + start)
    block = file.read(end - start)
    if len(block) != end - start:
        raise Skip("Truncated GCZ block.")
    if not first & flag:
        try:
            block = zlib.decompressobj().decompress(block, 32)
        except zlib.error as exc:
            raise Skip("Invalid compressed GCZ header.") from exc
    platform, gid, disc, revision = disc_header(block)
    return DiscInfo(platform, gid, "gcz", size, disc, revision)


def inspect_disc(path: Path) -> DiscInfo:
    """Bounded format/platform detection; never decompress a full image."""
    length = fingerprint(path)[2]
    if ".nkit." in path.name.lower() or path.suffix.lower() == ".nkit":
        raise Skip(
            "NKit restoration is not supported; converting it does not restore missing data."
        )
    # Split sources are not safe to delete or fingerprint as a single file.
    if any(os.path.lexists(path.with_suffix(s)) for s in SPLIT_SUFFIXES) or os.path.lexists(
        str(path) + ".1"
    ):
        raise Skip("Split disc images are not supported by this converter.")
    with path.open("rb") as file:
        header = file.read(0x48)
        magic = header[:4]
        if magic in (b"RVZ\x01", b"WIA\x01"):
            info = wia_rvz_info(file, length, header)
        elif magic == bytes.fromhex("01c00bb1"):
            info = gcz_info(file, length, header)
        elif magic == b"CISO":
            block = int.from_bytes(header[4:8], "little")
            if not 0x8000 <= block <= 32 * 1024 * 1024 or block & (block - 1):
                raise Skip("Not Nintendo CISO (possibly PSP CSO).")
            file.seek(0)
            map_header = file.read(0x8000)
            mapping = map_header[8:]
            if (
                len(map_header) != 0x8000
                or not mapping
                or mapping[0] != 1
                or any(v not in (0, 1) for v in mapping)
                or length != 0x8000 + sum(mapping) * block
            ):
                raise Skip("Invalid or truncated Nintendo CISO map.")
            platform, gid, disc, revision = disc_header(file.read(32))
            info = DiscInfo(platform, gid, "ciso", None, disc, revision)
        elif magic == b"WBFS":
            if len(header) < 12 or not 9 <= header[8] <= 16 or not header[8] <= header[9] <= 26:
                raise Skip("Invalid WBFS sector sizes.")
            sector = 1 << header[8]
            file.seek(0)
            table = file.read(sector)
            # Dolphin expects a single-disc file with slot zero. Never silently lose other discs.
            if len(table) != sector or not table[12] or any(table[13:]):
                raise Skip("Only single-disc WBFS files in slot zero are supported.")
            if int.from_bytes(header[4:8], "big") * sector != length:
                raise Skip("Truncated or split WBFS file.")
            platform, gid, disc, revision = disc_header(file.read(32))
            if platform != "Wii":
                raise Skip("WBFS is only supported for Wii discs.")
            info = DiscInfo(platform, gid, "wbfs", None, disc, revision)
        else:
            # Even a renamed raw NKit image can still contain the original disc magic.
            file.seek(0x200)
            if file.read(4) == b"NKit":
                raise Skip("NKit restoration is not supported.")
            platform, gid, disc, revision = disc_header(header)
            fmt = "gcm" if path.suffix.lower() == ".gcm" and platform == "GameCube" else "iso"
            info = DiscInfo(platform, gid, fmt, checked_size(length), disc, revision)
    # Prevent a selected PS2 ISO, mislabeled image or other file from taking the wrong route.
    suffix = path.suffix.lower().lstrip(".")
    aliases = {"wbi": "ciso"}
    if aliases.get(suffix, suffix) != info.format:
        raise Skip(f"File extension does not match detected {info.format.upper()} container.")
    return info


def rvz_size(path: Path) -> int:
    info = inspect_disc(path)
    if info.format != "rvz" or info.size is None:
        raise Skip("Not an RVZ image.")
    return info.size


def iso_disc_info(path: Path) -> tuple[str, str, int]:
    info = inspect_disc(path)
    if info.format not in ("iso", "gcm") or info.size is None:
        raise Skip("Not a raw Nintendo disc image.")
    return info.platform, info.game_id, info.size


def allowed_targets(info: DiscInfo, wit: bool = False) -> tuple[str, ...]:
    formats = ["iso", "rvz", "gcz", "wia"]
    if info.platform == "GameCube":
        formats.insert(1, "gcm")
    if wit:
        if info.platform == "Wii":
            formats.append("wbfs")
        formats.append("ciso")
    return tuple(fmt for fmt in formats if fmt != info.format)
