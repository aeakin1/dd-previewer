"""Tests for the dd-preview command."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from support import encode_v1, run, sample_files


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
            stdout, stderr, code = run([str(root), "-o", str(out)])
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
            _stdout, stderr, code = run([str(root)])
            self.assertEqual(code, 0, stderr)
            self.assertTrue((root / "Demo.pdf").is_file())

    def test_existing_pdf_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Keep.dungeondraft_pack").write_bytes(encode_v1(sample_files()))
            (root / "Again.dungeondraft_pack").write_bytes(encode_v1(sample_files()))
            stdout, stderr, code = run([str(root)])
            self.assertEqual(code, 0, stderr)
            keep = root / "Keep.pdf"
            original = keep.read_bytes()
            keep_mtime = keep.stat().st_mtime_ns
            (root / "Again.pdf").unlink()
            stdout, stderr, code = run([str(root)])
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
            _stdout, stderr, code = run([str(root)])
            self.assertEqual(code, 0, stderr)
            dest = root / "Demo.pdf"
            dest.write_bytes(b"%PDF-old")
            old_mtime = dest.stat().st_mtime_ns
            stdout, stderr, code = run([str(root), "--force"])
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
            _stdout, stderr, code = run([str(source), "-o", str(dest)])
            self.assertEqual(code, 0, stderr)
            self.assertTrue(dest.read_bytes().startswith(b"%PDF"))
