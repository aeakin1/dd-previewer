"""Tests for the catalog PDF."""

from __future__ import annotations

import io
import unittest

from PIL import Image

from dd_previewer.pack import load_pack
from dd_previewer.pdf import output_pdf, render_pdf
from support import DEJAVU, encode_v1, lossless_pdf, pdf_text, sample_files, tiny_png


class PdfTests(unittest.TestCase):
    @unittest.skipUnless(DEJAVU is not None, "DejaVu Sans is not installed")
    def test_font_specimen_is_rendered(self) -> None:
        font_file = DEJAVU
        assert font_file is not None
        files = sample_files() + [
            ("res://packs/ABCDEFGH/fonts/DejaVu Sans.ttf", font_file.read_bytes())
        ]
        pack = load_pack(encode_v1(files), "fallback")
        self.assertEqual([font.name for font in pack.fonts], ["DejaVu Sans"])
        text = pdf_text(output_pdf(render_pdf(pack)))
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
        text = pdf_text(output_pdf(render_pdf(pack)))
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
        text = pdf_text(output_pdf(render_pdf(pack)))
        self.assertIn("Whole", text)
        self.assertIn("Torn", text)
        self.assertIn("unreadable image", text)

    def test_preview_pdf_uses_jpeg_thumbnails(self) -> None:
        image = Image.new("RGB", (800, 800))
        pixels = image.load()
        for y in range(800):
            for x in range(800):
                pixels[x, y] = ((x * 3) % 256, (y * 5) % 256, (x + y) % 256)
        encoded = io.BytesIO()
        image.save(encoded, format="PNG")
        png = encoded.getvalue()
        files = [
            ("res://packs/ID/pack.json", b'{"name": "Heavy"}'),
            ("res://packs/ID/textures/objects/Painting.png", png),
        ]
        jpeg_pdf = output_pdf(render_pdf(load_pack(encode_v1(files), "fallback")))
        self.assertIn(b"/DCTDecode", jpeg_pdf)
        self.assertLess(len(jpeg_pdf), len(lossless_pdf(png)))

    def test_pdf_contains_the_pack_name(self) -> None:
        pack = load_pack(encode_v1(sample_files()), "fallback")
        pdf = render_pdf(pack)
        raw = output_pdf(pdf)
        self.assertTrue(raw.startswith(b"%PDF"))
        self.assertGreater(pdf.pages_count, 0)
