"""Shared pack fixtures for the tests."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

from fpdf import FPDF
from PIL import Image

from dd_previewer.cli import main

SAMPLE = Path("/srv/projects/Gaming/previewer/2MT Sinister Spider Plus.dungeondraft_pack")
MAD_TV = Path(
    "/srv/projects/Gaming/Dungeondraft packs/The MAD Cartogtapher/TMC MAD TV.dungeondraft_pack"
)
FILE_REMOVAL = 2
FILE_ENCRYPTED = 1


def dejavu() -> Path | None:
    candidates = (
        Path("/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/dejavu/DejaVuSans.ttf"),
    )
    return next((path for path in candidates if path.is_file()), None)


DEJAVU = dejavu()


def tiny_png(color: tuple[int, int, int] = (200, 20, 20)) -> bytes:
    image = Image.new("RGB", (8, 8), color)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def encode_v1_character_length(files: list[tuple[str, bytes]]) -> bytes:
    """Like a normal pack, but the path length is a character count."""
    header = struct.pack("<4sIIII", b"GDPC", 1, 3, 1, 0) + (b"\x00" * 64)
    directory = bytearray(struct.pack("<I", len(files)))
    slots: list[int] = []
    encoded: list[bytes] = []
    for path, data in files:
        raw = path.encode("utf-8")
        encoded.append(raw)
        directory += struct.pack("<I", len(path)) + raw
        slots.append(len(directory))
        directory += struct.pack("<QQ", 0, len(data)) + (b"\x00" * 16)
    blob = bytearray(header + directory)
    for data, slot in zip((item[1] for item in files), slots):
        struct.pack_into("<Q", blob, len(header) + slot, len(blob))
        blob += data
    return bytes(blob)


def encode_v1(files: list[tuple[str, bytes]]) -> bytes:
    header = struct.pack("<4sIIII", b"GDPC", 1, 3, 1, 0) + (b"\x00" * 64)
    directory = bytearray(struct.pack("<I", len(files)))
    slots: list[int] = []
    for path, data in files:
        raw = path.encode("utf-8")
        directory += struct.pack("<I", len(raw)) + raw
        slots.append(len(directory))
        directory += struct.pack("<QQ", 0, len(data)) + (b"\x00" * 16)
    blob = bytearray(header + directory)
    for (_path, data), slot in zip(files, slots):
        struct.pack_into("<Q", blob, len(header) + slot, len(blob))
        blob += data
    return bytes(blob)


def encode_v2(files: list[tuple[str, bytes, int]]) -> bytes:
    header = struct.pack("<4sIIIIIQ", b"GDPC", 2, 4, 2, 0, 0, 0) + (b"\x00" * 64)
    directory = bytearray(struct.pack("<I", len(files)))
    slots: list[int] = []
    for path, data, flags in files:
        raw = path.encode("utf-8")
        directory += struct.pack("<I", len(raw)) + raw
        slots.append(len(directory))
        directory += struct.pack("<QQ", 0, len(data)) + (b"\x00" * 16) + struct.pack("<I", flags)
    blob = bytearray(header + directory)
    for (_path, data, flags), slot in zip(files, slots):
        if flags & FILE_REMOVAL:
            continue
        struct.pack_into("<Q", blob, len(header) + slot, len(blob))
        blob += data
    return bytes(blob)


def encode_v3(files: list[tuple[str, bytes]]) -> bytes:
    header_size = 104
    offset = header_size
    records: list[tuple[str, int, int]] = []
    chunks: list[bytes] = []
    for path, data in files:
        records.append((path, offset, len(data)))
        chunks.append(data)
        offset += len(data)
    payload = b"".join(chunks)
    header = struct.pack("<4sIIIIIQQ", b"GDPC", 3, 4, 3, 0, 0, 0, header_size + len(payload))
    header += b"\x00" * 64
    if len(header) != header_size:
        raise AssertionError(len(header))
    directory = struct.pack("<I", len(records))
    for path, file_offset, size in records:
        raw = path.encode("utf-8")
        directory += struct.pack("<I", len(raw)) + raw
        directory += struct.pack("<QQ", file_offset, size) + (b"\x00" * 16) + struct.pack("<I", 0)
    return header + payload + directory


def sample_files() -> list[tuple[str, bytes]]:
    meta = json.dumps(
        {"name": "Test Pack", "id": "ABCDEFGH", "version": "1.0", "author": "Tester"}
    ).encode()
    red = tiny_png((200, 20, 20))
    blue = tiny_png((20, 20, 200))
    tags = (
        b'{\r\n  "tags": {\r\n'
        b'    "Critters": ["textures/objects/Red Dot.png"],\r\n'
        b'    "Gone": ["textures/objects/Nope.png",]\r\n'
        b"  }\r\n}\r\n"
    )
    return [
        ("res://packs/ABCDEFGH/pack.json", meta),
        ("res://packs/ABCDEFGH/preview.png", red),
        ("res://packs/ABCDEFGH/textures/paths/Blue Path.png", blue),
        ("res://packs/ABCDEFGH/textures/objects/Red Dot.png", red),
        ("res://packs/ABCDEFGH/data/default.dungeondraft_tags", tags),
    ]


def lossless_pdf(png: bytes) -> bytes:
    """The previous embedding: a 400 pixel thumbnail stored as a PNG."""
    image = Image.open(io.BytesIO(png))
    image.thumbnail((400, 400), Image.Resampling.LANCZOS)
    pdf = FPDF(format="letter", unit="mm")
    pdf.add_page()
    pdf.image(image, x=12.7, y=12.7, w=60, h=40)
    return bytes(pdf.output())


def pdf_text(raw: bytes) -> str:
    if not raw.startswith(b"%PDF"):
        raise AssertionError("output is not a PDF")
    pdftotext = shutil.which("pdftotext")
    if pdftotext is None:
        return raw.decode("latin-1", "replace")
    with tempfile.NamedTemporaryFile(suffix=".pdf") as handle:
        handle.write(raw)
        handle.flush()
        result = subprocess.run(
            [pdftotext, handle.name, "-"],
            check=True,
            capture_output=True,
        )
    return result.stdout.decode("utf-8", "replace")


def run(argv: list[str]) -> tuple[str, str, int]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = main(argv)
    return stdout.getvalue(), stderr.getvalue(), code
