"""Read a Dungeondraft pack (a Godot PCK) without unpacking it to disk."""

from __future__ import annotations

import json
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath


class PackError(Exception):
    """The file is not a usable Dungeondraft pack."""


MAGIC = b"GDPC"
PACK_DIR_ENCRYPTED = 1
PACK_SPARSE_BUNDLE = 4
FILE_ENCRYPTED = 1
FILE_REMOVAL = 2
FILE_DELTA = 4
IMAGE_SUFFIXES = {".png", ".webp", ".jpg", ".jpeg"}
FONT_SUFFIXES = {".ttf", ".otf", ".ttc", ".otc"}
_CATEGORY_ORDER = (
    "objects",
    "tilesets",
    "paths",
    "walls",
    "portals",
    "patterns",
    "materials",
)


@dataclass
class _Entry:
    path: str
    offset: int
    size: int


@dataclass
class Asset:
    category: str
    name: str
    rel_path: str
    data: bytes


@dataclass
class FontAsset:
    name: str
    rel_path: str
    data: bytes


@dataclass
class TagGroup:
    name: str
    names: list[str]


@dataclass
class Pack:
    name: str
    author: str
    version: str
    pack_id: str
    preview: bytes | None
    images: list[Asset] = field(default_factory=list)
    fonts: list[FontAsset] = field(default_factory=list)
    tags: list[TagGroup] = field(default_factory=list)

    def grouped_images(self) -> list[tuple[str, list[Asset]]]:
        groups: dict[str, list[Asset]] = {}
        for asset in self.images:
            groups.setdefault(asset.category, []).append(asset)
        ordered = sorted(groups, key=_category_key)
        return [(category, groups[category]) for category in ordered]


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def _need(self, size: int) -> None:
        if size < 0 or self.pos + size > len(self.data):
            raise PackError("pack directory is truncated")

    def bytes(self, size: int) -> bytes:
        self._need(size)
        chunk = self.data[self.pos : self.pos + size]
        self.pos += size
        return chunk

    def u32(self) -> int:
        return struct.unpack("<I", self.bytes(4))[0]

    def u64(self) -> int:
        return struct.unpack("<Q", self.bytes(8))[0]

    def seek(self, pos: int) -> None:
        if pos < 0 or pos > len(self.data):
            raise PackError("pack directory is truncated")
        self.pos = pos


def read_pack(path: Path) -> Pack:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise PackError(str(exc)) from exc
    return load_pack(data, path.stem)


def load_pack(data: bytes, fallback_name: str) -> Pack:
    entries = _read_entries(data)
    blobs = {entry.path: data[entry.offset : entry.offset + entry.size] for entry in entries}
    meta = _metadata(blobs)
    known = {pack_relative(path) for path in blobs}
    preview = _preview(blobs)
    images = _images(blobs, preview)
    return Pack(
        name=(meta.get("name") or "").strip() or fallback_name,
        author=(meta.get("author") or "").strip(),
        version=(meta.get("version") or "").strip(),
        pack_id=(meta.get("id") or "").strip(),
        preview=preview[1] if preview else None,
        images=images,
        fonts=_fonts(blobs),
        tags=_tags(blobs, known),
    )


def pack_relative(path: str) -> str:
    """Path inside the pack folder, without the res://packs/<id>/ prefix."""
    text = path.replace("\\", "/").lstrip("/")
    if text.startswith("res://"):
        text = text[6:]
    parts = text.split("/")
    if len(parts) >= 3 and parts[0] == "packs":
        return "/".join(parts[2:])
    return text


def _read_entries(data: bytes) -> list[_Entry]:
    reader = _Reader(data)
    if reader.bytes(4) != MAGIC:
        raise PackError("not a Dungeondraft pack (missing GDPC header)")
    version = reader.u32()
    reader.u32()  # engine major
    reader.u32()  # engine minor
    reader.u32()  # engine patch
    if version > 4:
        raise PackError(f"unsupported pack version {version}")

    file_base = 0
    if version >= 2:
        flags = reader.u32()
        if flags & PACK_DIR_ENCRYPTED:
            raise PackError("encrypted packs are not supported")
        if flags & PACK_SPARSE_BUNDLE:
            raise PackError("sparse bundle packs are not supported")
        file_base = reader.u64()
        # Versions 3 and 4, and version 2 with the relative-base flag, store
        # file_base relative to the GDPC magic. A standalone pack starts at 0,
        # so the stored base is already the absolute base.
        if version >= 3:
            reader.seek(reader.u64())
        else:
            reader.bytes(16 * 4)
    else:
        reader.bytes(16 * 4)

    count = reader.u32()
    if count > 1_000_000:
        raise PackError("unreasonable file count")

    entries: list[_Entry] = []
    for _ in range(count):
        length = reader.u32()
        if length > 1_000_000:
            raise PackError("unreasonable path length")
        raw_path = _read_path(reader, length, version, file_base).split(b"\x00", 1)[0]
        path = raw_path.decode("utf-8", "replace")
        offset = reader.u64()
        size = reader.u64()
        reader.bytes(16)
        flags = reader.u32() if version >= 2 else 0
        if flags & FILE_REMOVAL:
            continue
        if flags & FILE_ENCRYPTED:
            raise PackError("encrypted packs are not supported")
        if flags & FILE_DELTA:
            raise PackError("delta packs are not supported")
        absolute = (file_base + offset) if version >= 2 else offset
        entries.append(_Entry(path, absolute, size))
    bias = _offset_bias(data, entries)
    adjusted: list[_Entry] = []
    for entry in entries:
        start = entry.offset + bias
        if start < 0 or start + entry.size > len(data):
            raise PackError(f"entry extends past the end of the pack: {entry.path}")
        adjusted.append(_Entry(entry.path, start, entry.size))
    return adjusted


def _read_path(reader: _Reader, length: int, version: int, file_base: int) -> bytes:
    """Read a directory path.

    Godot stores the UTF-8 byte length. Some Dungeondraft packs store the
    Unicode character count instead, which is shorter when the name contains
    characters such as ı. Try the byte length first, and use the character
    count when that would put the file past the end of the pack.
    """
    start = reader.pos
    if _record_fits(reader.data, start + length, version, file_base):
        return reader.bytes(length)
    try:
        end = _utf8_codepoint_end(reader.data, start, length)
    except PackError:
        end = start + length
    if end != start + length and _record_fits(reader.data, end, version, file_base):
        return reader.bytes(end - start)
    if start + length > len(reader.data):
        raise PackError("pack directory is truncated")
    return reader.bytes(length)


def _record_fits(data: bytes, pos: int, version: int, file_base: int) -> bool:
    if pos < 0 or pos + 16 > len(data):
        return False
    offset, size = struct.unpack_from("<QQ", data, pos)
    absolute = (file_base + offset) if version >= 2 else offset
    return absolute >= 0 and absolute + size <= len(data)


def _utf8_codepoint_end(data: bytes, start: int, count: int) -> int:
    pos = start
    seen = 0
    while seen < count:
        if pos >= len(data):
            raise PackError("pack directory is truncated")
        lead = data[pos]
        if lead < 0x80:
            size = 1
        elif lead & 0xE0 == 0xC0:
            size = 2
        elif lead & 0xF0 == 0xE0:
            size = 3
        elif lead & 0xF8 == 0xF0:
            size = 4
        else:
            raise PackError("pack directory is truncated")
        if pos + size > len(data):
            raise PackError("pack directory is truncated")
        pos += size
        seen += 1
    return pos


_PAYLOAD_MAGIC = (
    b"\x89PNG",
    b"\xff\xd8\xff",
    b"RIFF",
    b"OTTO",
    b"\x00\x01\x00\x00",
    b"{",
    b"[",
    b"\xef\xbb\xbf{",
)


def _offset_bias(data: bytes, entries: list[_Entry]) -> int:
    """Some packs store every file offset a couple of bytes early."""

    def hits(delta: int) -> int:
        score = 0
        for entry in entries:
            if entry.size < 4:
                continue
            start = entry.offset + delta
            if start < 0 or start + entry.size > len(data):
                continue
            if data[start : start + 8].startswith(_PAYLOAD_MAGIC):
                score += 1
        return score

    best = 0
    best_hits = hits(0)
    for delta in (2, -2):
        score = hits(delta)
        if score > best_hits:
            best = delta
            best_hits = score
    return best


def _metadata(blobs: dict[str, bytes]) -> dict[str, str]:
    paths = [path for path in blobs if path.replace("\\", "/").endswith(".json")]
    paths.sort(key=lambda path: (0 if path.endswith("/pack.json") else 1, path))
    for path in paths:
        meta = _load_json(blobs[path])
        if isinstance(meta, dict):
            return {key: str(value) for key, value in meta.items() if value is not None}
    return {}


def _preview(blobs: dict[str, bytes]) -> tuple[str, bytes] | None:
    found: list[tuple[str, bytes]] = []
    for path, blob in blobs.items():
        if _is_preview(path):
            found.append((path, blob))
    if not found:
        return None
    found.sort(key=lambda item: item[0])
    return found[0]


def _is_preview(path: str) -> bool:
    parts = [part.lower() for part in path.replace("\\", "/").split("/") if part]
    return bool(parts) and parts[-1] == "preview.png" and "textures" not in parts


def _is_thumbnail(path: str) -> bool:
    """UI thumbnails are hash-named copies of the named textures."""
    parts = [part.lower() for part in path.replace("\\", "/").split("/") if part]
    return "thumbnails" in parts


def _images(blobs: dict[str, bytes], preview: tuple[str, bytes] | None) -> list[Asset]:
    preview_path = preview[0] if preview else None
    assets: list[Asset] = []
    for path, blob in blobs.items():
        if path == preview_path or _is_preview(path) or _is_thumbnail(path):
            continue
        suffix = PurePosixPath(path.replace("\\", "/")).suffix.lower()
        if suffix not in IMAGE_SUFFIXES:
            continue
        rel = pack_relative(path)
        assets.append(
            Asset(
                category=_category(rel),
                name=PurePosixPath(rel).stem or rel,
                rel_path=rel,
                data=blob,
            )
        )
    assets.sort(key=lambda asset: (asset.category.lower(), asset.name.casefold(), asset.rel_path))
    return assets


def _fonts(blobs: dict[str, bytes]) -> list[FontAsset]:
    fonts: list[FontAsset] = []
    for path, blob in blobs.items():
        suffix = PurePosixPath(path.replace("\\", "/")).suffix.lower()
        if suffix not in FONT_SUFFIXES:
            continue
        rel = pack_relative(path)
        fonts.append(FontAsset(name=PurePosixPath(rel).stem or rel, rel_path=rel, data=blob))
    fonts.sort(key=lambda font: (font.name.casefold(), font.rel_path))
    return fonts


def _category(rel_path: str) -> str:
    parts = [part for part in rel_path.split("/") if part]
    if "textures" in parts:
        index = parts.index("textures")
        if index + 1 < len(parts) - 1:
            return parts[index + 1]
    return "other"


def _category_key(category: str) -> tuple[int, int, str]:
    lowered = category.lower()
    try:
        return (0, _CATEGORY_ORDER.index(lowered), lowered)
    except ValueError:
        return (1, 0, lowered)


def _tags(blobs: dict[str, bytes], known: set[str]) -> list[TagGroup]:
    groups: dict[str, list[str]] = {}
    order: list[str] = []
    tag_files = sorted(path for path in blobs if path.endswith(".dungeondraft_tags"))
    for path in tag_files:
        payload = _load_json(blobs[path])
        if not isinstance(payload, dict):
            continue
        raw_tags = payload.get("tags")
        if not isinstance(raw_tags, dict):
            continue
        for tag_name, listed in raw_tags.items():
            if not isinstance(listed, list):
                continue
            label = str(tag_name)
            if label not in groups:
                groups[label] = []
                order.append(label)
            seen = set(groups[label])
            for item in listed:
                if not isinstance(item, str):
                    continue
                rel = item.replace("\\", "/").lstrip("/")
                stem = PurePosixPath(rel).stem or rel
                text = stem if rel in known else f"{stem} (missing)"
                if text not in seen:
                    groups[label].append(text)
                    seen.add(text)
    return [TagGroup(name, groups[name]) for name in order]


def _load_json(blob: bytes) -> object | None:
    try:
        text = blob.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Dungeondraft writes trailing commas in .dungeondraft_tags files.
        cleaned = re.sub(r",(\s*[}\]])", r"\1", text)
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            return None
