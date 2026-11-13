"""Command line: one pack, or every pack under a directory."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dd_previewer.pck import Pack, PackError, read_pack
from dd_previewer.pdf import write_pdf
from dd_previewer.progress import Status


def main(argv: list[str] | None = None) -> int:
    _line_buffered(sys.stdout)
    _line_buffered(sys.stderr)
    parser = argparse.ArgumentParser(
        prog="dd-preview",
        description="Create a PDF preview of the images in a Dungeondraft pack.",
    )
    parser.add_argument(
        "path",
        type=Path,
        help="A .dungeondraft_pack file, or a directory to search recursively",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help=(
            "PDF path for a single pack. When the input is a directory, "
            "this is the output directory and the folder layout is kept."
        ),
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Write the PDF even when one already exists",
    )
    args = parser.parse_args(argv)
    source: Path = args.path
    if source.is_dir():
        return _preview_directory(source, args.output, args.force)
    if source.is_file():
        return _preview_file(source, args.output, args.force)
    print(f"error: path not found: {source}", file=sys.stderr)
    return 1


def _preview_file(source: Path, output: Path | None, force: bool) -> int:
    if output is not None and output.exists() and output.is_dir():
        print(f"error: output is a directory: {output}", file=sys.stderr)
        return 1
    dest = output if output is not None else Path.cwd() / f"{source.stem}.pdf"
    with Status() as status:
        outcome = _preview_one(source, dest, status, "", force)
    return 0 if outcome != "failed" else 1


def _preview_directory(root: Path, output: Path | None, force: bool) -> int:
    if output is not None and output.exists() and not output.is_dir():
        print(f"error: output is not a directory: {output}", file=sys.stderr)
        return 1
    packs = _iter_packs(root)
    if not packs:
        print(f"error: no .dungeondraft_pack files found in {root}", file=sys.stderr)
        return 1
    print(f"{len(packs)} packs", flush=True)
    counts = {"wrote": 0, "skipped": 0, "failed": 0}
    with Status() as status:
        for index, source in enumerate(packs, start=1):
            label = f"[{index}/{len(packs)}] "
            dest = _directory_dest(root, source, output)
            counts[_preview_one(source, dest, status, label, force)] += 1
    if counts["skipped"]:
        print(f"{_count(counts['skipped'], 'pack')} skipped", flush=True)
    if counts["failed"]:
        print(f"{_count(counts['failed'], 'pack')} failed", file=sys.stderr, flush=True)
        return 1
    return 0


def _preview_one(source: Path, dest: Path, status: Status, label: str, force: bool) -> str:
    if not force and _pdf_exists(dest):
        status.finish(f"skipped {dest}")
        return "skipped"
    status.update(f"{label}reading {source.name}")
    try:
        pack = read_pack(source)
    except Exception as exc:
        status.finish(f"error: {source}: {exc}", error=True)
        return "failed"
    status.update(f"{label}{source.name} — {_describe(pack)} — writing PDF")
    try:
        write_pdf(pack, dest)
    except Exception as exc:
        status.finish(f"error: {source}: {exc}", error=True)
        return "failed"
    status.finish(f"wrote {dest}")
    return "wrote"


def _pdf_exists(dest: Path) -> bool:
    try:
        return dest.is_file() and dest.stat().st_size > 0
    except OSError:
        return False


def _describe(pack: Pack) -> str:
    parts = [_count(len(pack.images), "image")]
    if pack.fonts:
        parts.append(_count(len(pack.fonts), "font"))
    return ", ".join(parts)


def _count(number: int, word: str) -> str:
    return f"{number} {word}" if number == 1 else f"{number} {word}s"


def _line_buffered(stream: object) -> None:
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is None:
        return
    try:
        reconfigure(line_buffering=True)
    except (OSError, ValueError):
        return


def _iter_packs(root: Path) -> list[Path]:
    packs = [
        path
        for path in root.rglob("*")
        if path.is_file() and path.name.lower().endswith(".dungeondraft_pack")
    ]
    return sorted(packs, key=lambda path: path.relative_to(root).as_posix().casefold())


def _directory_dest(root: Path, source: Path, output: Path | None) -> Path:
    if output is None:
        return source.with_suffix(".pdf")
    return output / source.relative_to(root).with_suffix(".pdf")


if __name__ == "__main__":
    raise SystemExit(main())
