"""Tests for reading a Dungeondraft pack."""

from __future__ import annotations

import struct
import unittest

from dd_previewer.pack import PackError, load_pack
from dd_previewer.pdf import output_pdf, render_pdf
from support import (
    FILE_ENCRYPTED,
    FILE_REMOVAL,
    encode_v1,
    encode_v1_character_length,
    encode_v2,
    encode_v3,
    pdf_text,
    sample_files,
    tiny_png,
)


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
        packed = encode_v1_character_length([(name, png)])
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

    def test_thumbnail_hashes_are_not_cataloged(self) -> None:
        files = [
            ("res://packs/ID/pack.json", b'{"name": "Named"}'),
            ("res://packs/ID/textures/objects/Altar.png", tiny_png((180, 40, 40))),
            (
                "res://packs/ID/thumbnails/000f27f9874fbaa3ab969c51754e97eb.png",
                tiny_png(),
            ),
        ]
        pack = load_pack(encode_v1(files), "fallback")
        self.assertEqual([asset.name for asset in pack.images], ["Altar"])
        text = pdf_text(output_pdf(render_pdf(pack)))
        self.assertIn("Altar", text)
        self.assertNotIn("000f27f9874fbaa3ab969c51754e97eb", text)
