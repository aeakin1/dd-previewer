# dd-previewer

Write a PDF preview of the images and fonts in a Dungeondraft pack.

A `.dungeondraft_pack` file is a Godot package. This tool reads it and writes a letter-size PDF with the pack name, author, and version, then each image with its filename. Images are grouped by folder (objects, tilesets, walls, and so on). If the pack includes a `.ttf` or `.otf` font, the PDF also shows a short specimen in that font. Tag lists from the pack are included at the end.

## Install

Python 3.9 or newer.

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
```

The command is `.venv/bin/dd-preview`. Activate the virtualenv so `dd-preview` is on your PATH:

```bash
source .venv/bin/activate
```

## Usage

One pack. With no `-o`, the PDF is written in the current directory.

```bash
dd-preview "My Pack.dungeondraft_pack"
dd-preview "My Pack.dungeondraft_pack" -o preview.pdf
```

A directory is searched recursively. Each pack gets its own PDF. With no `-o`, the PDF is written next to the pack. With `-o`, that path is an output directory and the folder layout under the input is kept.

```bash
dd-preview "/path/to/packs"
dd-preview "/path/to/packs" -o "/path/to/pdfs"
```

A pack is skipped when its PDF is already there. Pass `--force` to write it again. A pack that cannot be read is reported and skipped. The command exits non-zero if any pack failed, or if a directory contains no packs. Encrypted packs are not supported.

## Tests

```bash
python -m unittest discover -s tests -q
```

## License

MIT. See [LICENSE](LICENSE).
