"""Parser, PDF, and directory-walk tests for dd-preview."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from dd_previewer.__main__ import main
from dd_previewer.pck import PackError, load_pack, read_pack
from dd_previewer.pdf import output_pdf, render_pdf

SAMPLE = Path("/srv/projects/Gaming/previewer/2MT Sinister Spider Plus.dungeondraft_pack")
MAD_TV = Path(
    "/srv/projects/Gaming/Dungeondraft packs/The MAD Cartogtapher/TMC MAD TV.dungeondraft_pack"
)
def _dejavu() -> Path | None:
    candidates = (
        Path("/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/dejavu/DejaVuSans.ttf"),
    )
    return next((path for path in candidates if path.is_file()), None)


DEJAVU = _dejavu()
FILE_REMOVAL = 2
FILE_ENCRYPTED = 1


def tiny_png(color: tuple[int, int, int] = (200, 20, 20)) -> bytes:
    image = Image.new("RGB", (8, 8), color)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _encode_v1_character_length(files: list[tuple[str, bytes]]) -> bytes:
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


class ParserTests(unittest.TestCase):
    def test_v1_images_metadata_and_tags(self) -> None:
        pack = load_pack(encode_v1(sample_files()), "fallback")
        self.assertEqual(pack.name, "Test Pack")
        self.assertEqual(pack.author, "Tester")
        self.assertEqual(pack.version, "1.0")
        self.assertEqual(pack.pack_id, "ABCDEFGH")
        self.assertIsNotNone(pack.preview)
        self.assertEqual([asset.name for asset in pack.images], ["Red Dot", "Blue Path"])
        self.assertEqual([asset.category for asset in pack.images], ["objects", "paths"])
        self.assertEqual(pack.preview, pack.images[0].data)
        groups = dict(pack.grouped_images())
        self.assertEqual(list(groups), ["objects", "paths"])
        self.assertEqual([(tag.name, tag.names) for tag in pack.tags], [
            ("Critters", ["Red Dot"]),
            ("Gone", ["Nope (missing)"]),
        ])

    def test_v2_skips_removal_entries(self) -> None:
        red = tiny_png()
        meta = b'{"name": "V2 Pack", "author": "Ada"}'
        blob = encode_v2(
            [
                ("res://packs/ID/pack.json", meta, 0),
                ("res://packs/ID/textures/objects/Kept.png", red, 0),
                ("res://packs/ID/textures/objects/Removed.png", b"", FILE_REMOVAL),
            ]
        )
        pack = load_pack(blob, "fallback")
        self.assertEqual(pack.name, "V2 Pack")
        self.assertEqual([asset.name for asset in pack.images], ["Kept"])

    def test_v3_directory_at_end(self) -> None:
        pack = load_pack(encode_v3(sample_files()), "fallback")
        self.assertEqual(pack.name, "Test Pack")
        self.assertEqual([asset.name for asset in pack.images], ["Red Dot", "Blue Path"])

    def test_encrypted_pack_is_rejected(self) -> None:
        blob = encode_v2(
            [("res://packs/ID/textures/objects/Secret.png", tiny_png(), FILE_ENCRYPTED)]
        )
        with self.assertRaises(PackError):
            load_pack(blob, "secret")

    def test_character_length_path_and_early_offsets(self) -> None:
        name = "res://packs/ID/textures/objects/SkeleHangedSıttıng.png"
        png = tiny_png()
        packed = _encode_v1_character_length([(name, png)])
        # Move the stored offset two bytes early, leaving the PNG bytes in place.
        directory_offset = packed.find(name.encode("utf-8")) + len(name.encode("utf-8"))
        shifted = bytearray(packed)
        offset = struct.unpack_from("<Q", shifted, directory_offset)[0]
        struct.pack_into("<Q", shifted, directory_offset, offset - 2)
        pack = load_pack(bytes(shifted), "fallback")
        self.assertEqual([asset.name for asset in pack.images], ["SkeleHangedSıttıng"])
        self.assertEqual(pack.images[0].data, png)

    def test_bad_magic(self) -> None:
        with self.assertRaises(PackError):
            load_pack(b"not a pack", "nope")

    @unittest.skipUnless(DEJAVU is not None, "DejaVu Sans is not installed")
    def test_font_specimen_is_rendered(self) -> None:
        font_file = DEJAVU
        assert font_file is not None
        files = sample_files() + [
            ("res://packs/ABCDEFGH/fonts/DejaVu Sans.ttf", font_file.read_bytes())
        ]
        pack = load_pack(encode_v1(files), "fallback")
        self.assertEqual([font.name for font in pack.fonts], ["DejaVu Sans"])
        text = _pdf_text(output_pdf(render_pdf(pack)))
        self.assertIn("Fonts", text)
        self.assertIn("DejaVu Sans", text)
        self.assertIn("The quick brown fox jumps over the lazy dog.", text)
        self.assertIn("ABCDEFGHIJKLMNOPQRSTUVWXYZ", text)

    def test_broken_font_does_not_fail_the_pdf(self) -> None:
        files = [
            ("res://packs/ID/pack.json", b'{"name": "Broken Font Pack"}'),
            ("res://packs/ID/fonts/Broken.ttf", b"this is not a font"),
        ]
        pack = load_pack(encode_v1(files), "fallback")
        self.assertEqual([font.name for font in pack.fonts], ["Broken"])
        text = _pdf_text(output_pdf(render_pdf(pack)))
        self.assertIn("Broken", text)
        self.assertIn("unreadable font", text)

    def test_broken_png_is_skipped(self) -> None:
        good = tiny_png((20, 20, 200))
        broken = bytearray(good)
        # Shorten the IDAT chunk so the following bytes are read as a chunk
        # header. Pillow then raises SyntaxError while loading the pixels.
        idat = broken.find(b"IDAT")
        broken[idat - 4 : idat] = b"\x00\x00\x00\x00"
        files = [
            ("res://packs/ID/pack.json", b'{"name": "Broken Image"}'),
            ("res://packs/ID/textures/objects/Whole.png", good),
            ("res://packs/ID/textures/objects/Torn.png", bytes(broken)),
        ]
        pack = load_pack(encode_v1(files), "fallback")
        text = _pdf_text(output_pdf(render_pdf(pack)))
        self.assertIn("Whole", text)
        self.assertIn("Torn", text)
        self.assertIn("unreadable image", text)

    def test_pdf_contains_the_pack_name(self) -> None:
        pack = load_pack(encode_v1(sample_files()), "fallback")
        pdf = render_pdf(pack)
        raw = output_pdf(pdf)
        self.assertTrue(raw.startswith(b"%PDF"))
        self.assertGreater(pdf.pages_count, 0)


class CommandTests(unittest.TestCase):
    def test_directory_writes_one_pdf_per_pack(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "packs"
            nested = root / "a" / "nested"
            nested.mkdir(parents=True)
            (root / "One.dungeondraft_pack").write_bytes(encode_v1(sample_files()))
            (nested / "Two.dungeondraft_pack").write_bytes(encode_v1(sample_files()))
            (root / "notes.txt").write_text("ignore me")
            (root / "broken.dungeondraft_pack").write_bytes(b"this is not a pack")
            out = Path(tmp) / "pdfs"
            stdout, stderr, code = _run([str(root), "-o", str(out)])
            self.assertEqual(code, 1, stderr)
            self.assertTrue((out / "One.pdf").read_bytes().startswith(b"%PDF"))
            self.assertTrue((out / "a" / "nested" / "Two.pdf").is_file())
            self.assertFalse((out / "broken.pdf").exists())
            self.assertFalse((out / "notes.txt").exists())
            self.assertIn("broken.dungeondraft_pack", stderr)
            self.assertIn("1 pack failed", stderr)
            self.assertIn("3 packs", stdout)
            self.assertIn("reading One.dungeondraft_pack", stdout)
            self.assertIn("2 images", stdout)
            self.assertIn("writing PDF", stdout)
            self.assertIn("wrote", stdout)

    def test_directory_without_output_writes_beside_each_pack(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Demo.dungeondraft_pack").write_bytes(encode_v1(sample_files()))
            _stdout, stderr, code = _run([str(root)])
            self.assertEqual(code, 0, stderr)
            self.assertTrue((root / "Demo.pdf").is_file())

    def test_existing_pdf_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Keep.dungeondraft_pack").write_bytes(encode_v1(sample_files()))
            (root / "Again.dungeondraft_pack").write_bytes(encode_v1(sample_files()))
            stdout, stderr, code = _run([str(root)])
            self.assertEqual(code, 0, stderr)
            keep = root / "Keep.pdf"
            original = keep.read_bytes()
            keep_mtime = keep.stat().st_mtime_ns
            (root / "Again.pdf").unlink()
            stdout, stderr, code = _run([str(root)])
            self.assertEqual(code, 0, stderr)
            self.assertEqual(keep.read_bytes(), original)
            self.assertEqual(keep.stat().st_mtime_ns, keep_mtime)
            self.assertIn(f"skipped {keep}", stdout)
            self.assertIn("1 pack skipped", stdout)
            self.assertTrue((root / "Again.pdf").read_bytes().startswith(b"%PDF"))
            self.assertIn("wrote", stdout)

    def test_force_rewrites_an_existing_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Demo.dungeondraft_pack").write_bytes(encode_v1(sample_files()))
            _stdout, stderr, code = _run([str(root)])
            self.assertEqual(code, 0, stderr)
            dest = root / "Demo.pdf"
            dest.write_bytes(b"%PDF-old")
            old_mtime = dest.stat().st_mtime_ns
            stdout, stderr, code = _run([str(root), "--force"])
            self.assertEqual(code, 0, stderr)
            self.assertTrue(dest.read_bytes().startswith(b"%PDF"))
            self.assertNotEqual(dest.read_bytes(), b"%PDF-old")
            self.assertGreaterEqual(dest.stat().st_mtime_ns, old_mtime)
            self.assertIn(f"wrote {dest}", stdout)
            self.assertNotIn("skipped", stdout)

    def test_single_pack_output_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "Demo.dungeondraft_pack"
            source.write_bytes(encode_v1(sample_files()))
            dest = Path(tmp) / "custom" / "preview.pdf"
            _stdout, stderr, code = _run([str(source), "-o", str(dest)])
            self.assertEqual(code, 0, stderr)
            self.assertTrue(dest.read_bytes().startswith(b"%PDF"))


@unittest.skipUnless(SAMPLE.is_file(), "sample pack is not available")
class SamplePackTests(unittest.TestCase):
    def test_sinister_spider_pack(self) -> None:
        pack = read_pack(SAMPLE)
        self.assertEqual(pack.name, "2MT Sinister Spider Plus")
        self.assertEqual(pack.author, "2-Minute Tabletop")
        self.assertEqual(pack.version, "2.2")
        self.assertEqual(pack.pack_id, "GmY3S6YC")
        self.assertIsNotNone(pack.preview)
        self.assertEqual(len(pack.images), 55)
        self.assertTrue(all(asset.category == "objects" for asset in pack.images))
        self.assertEqual(pack.images[0].name, "Beetle Light 1 - 1x1")
        colorable = next(tag for tag in pack.tags if tag.name == "Colorable")
        self.assertTrue(any(name.endswith("(missing)") for name in colorable.names))
        pdf = render_pdf(pack)
        output_pdf(pdf)
        self.assertGreater(pdf.pages_count, 1)


@unittest.skipUnless(MAD_TV.is_file(), "MAD TV pack is not available")
class MadTvPackTests(unittest.TestCase):
    def test_unicode_filename_is_a_png(self) -> None:
        pack = read_pack(MAD_TV)
        image = next(asset for asset in pack.images if "SkeleHanged" in asset.name)
        self.assertEqual(image.name, "MAD_MADTV_Print_SkeleHangedSıttıng_1x1")
        self.assertTrue(image.data.startswith(b"\x89PNG"))


def _pdf_text(raw: bytes) -> str:
    self_check = raw.startswith(b"%PDF")
    if not self_check:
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


def _run(argv: list[str]) -> tuple[str, str, int]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = main(argv)
    return stdout.getvalue(), stderr.getvalue(), code


if __name__ == "__main__":
    unittest.main()
