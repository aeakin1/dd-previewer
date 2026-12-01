"""Render a pack preview as a letter-size PDF."""

from __future__ import annotations

import io
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from fontTools.ttLib import TTFont
from fpdf import FPDF
from PIL import Image

from dd_previewer.pack import Asset, FontAsset, Pack

MARGIN = 12.7
COLS = 3
GAP = 4.0
IMG_MAX_H = 42.0
CAPTION_H = 9.0
CELL_H = IMG_MAX_H + CAPTION_H + 3.0
PAGE_BOTTOM = 279.4 - MARGIN
# 150 dpi at the size each image is drawn: about 61x42 mm in the grid,
# and 70x55 mm for the pack preview.
GRID_THUMB = (360, 250)
PREVIEW_THUMB = (420, 420)
JPEG_QUALITY = 80

_FONT_CANDIDATES = (
    (
        "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
    ),
    (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
    (
        "/usr/share/fonts/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    ),
    (
        "/Library/Fonts/Arial Unicode.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
    ),
)


def write_pdf(pack: Pack, dest: Path) -> None:
    pdf = render_pdf(pack)
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        pdf.output(str(dest))
    finally:
        release_preview(pdf)


def output_pdf(pdf: FPDF) -> bytes:
    try:
        return bytes(pdf.output())
    finally:
        release_preview(pdf)


def release_preview(pdf: FPDF) -> None:
    for font in getattr(pdf, "fonts", {}).values():
        parsed = getattr(font, "ttfont", None)
        if parsed is not None:
            try:
                parsed.close()
            except Exception:
                pass
    temporary = getattr(pdf, "_preview_tmpdir", None)
    if temporary is not None:
        temporary.cleanup()
        pdf._preview_tmpdir = None


def render_pdf(pack: Pack) -> FPDF:
    pdf = FPDF(format="letter", unit="mm")
    pdf.set_left_margin(MARGIN)
    pdf.set_right_margin(MARGIN)
    pdf.set_top_margin(MARGIN)
    pdf.set_auto_page_break(auto=True, margin=MARGIN)
    pdf.set_title(pack.name)
    if pack.author:
        pdf.set_author(pack.author)
    pdf.set_creator("dd-preview")
    pdf.set_image_filter("DCTDecode")
    family = _use_font(pdf)
    pdf.add_page()
    _header(pdf, pack, family)
    groups = pack.grouped_images()
    if not groups:
        _ensure(pdf, 10)
        pdf.set_font(family, size=11)
        pdf.set_x(MARGIN)
        pdf.cell(0, 6, _text(family, "This pack has no images."))
        pdf.ln(8)
    for category, assets in groups:
        _section(pdf, family, category, assets)
    if pack.fonts:
        _font_section(pdf, pack, family)
    if pack.tags:
        _tag_appendix(pdf, pack, family)
    return pdf


@dataclass(frozen=True)
class Thumbnail:
    data: bytes
    width: int
    height: int


def prepare_image(data: bytes, max_size: tuple[int, int] = GRID_THUMB) -> Thumbnail:
    with Image.open(io.BytesIO(data)) as opened:
        image = opened.copy()
    if image.mode == "P":
        image = image.convert("RGBA")
    if image.mode in ("RGBA", "LA") or (image.mode == "RGB" and "A" in image.getbands()):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        image = background
    elif image.mode != "RGB":
        image = image.convert("RGB")
    image.thumbnail(max_size, Image.Resampling.LANCZOS)
    if image.width <= 0 or image.height <= 0:
        raise ValueError("empty image")
    encoded = io.BytesIO()
    image.save(encoded, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return Thumbnail(encoded.getvalue(), image.width, image.height)


def _use_font(pdf: FPDF) -> str:
    for regular, bold in _FONT_CANDIDATES:
        if Path(regular).is_file():
            pdf.add_font("Body", "", regular)
            pdf.add_font("Body", "B", bold if Path(bold).is_file() else regular)
            return "Body"
    return "Helvetica"


def _text(family: str, value: str) -> str:
    if family == "Helvetica":
        return value.encode("latin-1", "replace").decode("latin-1")
    return value


def _header(pdf: FPDF, pack: Pack, family: str) -> None:
    pdf.set_x(MARGIN)
    pdf.set_font(family, "B", 16)
    pdf.multi_cell(0, 8, _text(family, pack.name))
    pdf.set_font(family, size=10)
    details = []
    if pack.author:
        details.append(f"Author: {pack.author}")
    if pack.version:
        details.append(f"Version: {pack.version}")
    if pack.pack_id:
        details.append(f"Id: {pack.pack_id}")
    count = len(pack.images)
    details.append(f"{count} image" if count == 1 else f"{count} images")
    if pack.fonts:
        font_count = len(pack.fonts)
        details.append(f"{font_count} font" if font_count == 1 else f"{font_count} fonts")
    pdf.set_x(MARGIN)
    pdf.multi_cell(0, 5, _text(family, "    ".join(details)))
    if pack.preview:
        _draw_preview(pdf, pack.preview)
    y = pdf.get_y() + 2
    pdf.set_draw_color(180, 180, 180)
    pdf.line(MARGIN, y, 215.9 - MARGIN, y)
    pdf.set_y(y + 4)


def _draw_preview(pdf: FPDF, data: bytes) -> None:
    try:
        image = prepare_image(data, PREVIEW_THUMB)
    except Exception:
        return
    width, height = _fit(image.width, image.height, 70, 55)
    if width <= 0 or height <= 0:
        return
    _ensure(pdf, height + 2)
    pdf.image(image.data, x=MARGIN, y=pdf.get_y(), w=width, h=height)
    pdf.set_y(pdf.get_y() + height + 2)


def _section(pdf: FPDF, family: str, category: str, assets: list[Asset]) -> None:
    _ensure(pdf, 10 + CELL_H)
    pdf.set_x(MARGIN)
    pdf.set_font(family, "B", 13)
    title = category[:1].upper() + category[1:] if category else "Other"
    pdf.cell(0, 7, _text(family, title), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1)
    col_w = (215.9 - 2 * MARGIN - GAP * (COLS - 1)) / COLS
    column = 0
    row_y = pdf.get_y()
    for asset in assets:
        if column == 0:
            _ensure(pdf, CELL_H)
            row_y = pdf.get_y()
        x = MARGIN + column * (col_w + GAP)
        _draw_asset(pdf, family, asset, x, row_y, col_w)
        column += 1
        if column == COLS:
            column = 0
            pdf.set_y(row_y + CELL_H)
    if column != 0:
        pdf.set_y(row_y + CELL_H)
    pdf.ln(2)


def _draw_asset(pdf: FPDF, family: str, asset: Asset, x: float, y: float, col_w: float) -> None:
    image = _safe_image(asset.data)
    if image is None:
        pdf.set_fill_color(235, 235, 235)
        pdf.rect(x, y, col_w, IMG_MAX_H, style="F")
        pdf.set_font(family, size=8)
        pdf.set_xy(x, y + IMG_MAX_H / 2 - 2)
        pdf.cell(col_w, 4, _text(family, "unreadable image"), align="C")
    else:
        width, height = _fit(image.width, image.height, col_w, IMG_MAX_H)
        pdf.image(
            image.data,
            x=x + (col_w - width) / 2,
            y=y + (IMG_MAX_H - height) / 2,
            w=width,
            h=height,
        )
    pdf.set_font(family, size=8)
    caption_y = y + IMG_MAX_H + 1
    for line in _clip_lines(pdf, _text(family, asset.name), col_w, 2):
        pdf.set_xy(x, caption_y)
        pdf.cell(col_w, 4, line, align="C")
        caption_y += 4


_SPECIMEN = (
    (18, "ABCDEFGHIJKLMNOPQRSTUVWXYZ"),
    (18, "abcdefghijklmnopqrstuvwxyz"),
    (14, "0123456789   The quick brown fox jumps over the lazy dog."),
)


def _font_section(pdf: FPDF, pack: Pack, family: str) -> None:
    _ensure(pdf, 36)
    pdf.set_text_color(0, 0, 0)
    pdf.set_x(MARGIN)
    pdf.set_font(family, "B", 13)
    pdf.cell(0, 7, "Fonts", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1)
    usable = 215.9 - 2 * MARGIN
    for index, font in enumerate(pack.fonts):
        _draw_font(pdf, family, font, index, usable)
        pdf.ln(3)


def _draw_font(pdf: FPDF, body: str, font: FontAsset, index: int, usable: float) -> None:
    _ensure(pdf, 28)
    pdf.set_x(MARGIN)
    pdf.set_font(body, "B", 11)
    pdf.multi_cell(usable, 5, _text(body, _font_label(font)))
    specimen = f"Specimen{index}"
    if not _font_is_readable(font.data):
        _font_error(pdf, body, "unreadable font")
        return
    path = _write_temp_font(pdf, font, index)
    if path is None:
        _font_error(pdf, body, "unreadable font")
        return
    try:
        pdf.add_font(specimen, "", str(path))
        for size, line in _SPECIMEN:
            pdf.set_x(MARGIN)
            pdf.set_font(specimen, size=size)
            pdf.multi_cell(usable, size * 0.45, line)
    except Exception:
        _font_error(pdf, body, "unreadable font")


def _font_error(pdf: FPDF, body: str, message: str) -> None:
    pdf.set_x(MARGIN)
    pdf.set_font(body, size=10)
    pdf.cell(0, 5, _text(body, message), new_x="LMARGIN", new_y="NEXT")


def _write_temp_font(pdf: FPDF, font: FontAsset, index: int) -> Path | None:
    suffix = PurePosixPath(font.rel_path).suffix.lower()
    if suffix not in {".ttf", ".otf", ".ttc", ".otc"}:
        suffix = ".ttf"
    if not hasattr(pdf, "_preview_tmpdir"):
        pdf._preview_tmpdir = tempfile.TemporaryDirectory(prefix="dd-preview-")
    path = Path(pdf._preview_tmpdir.name) / f"font-{index}{suffix}"
    try:
        path.write_bytes(font.data)
    except OSError:
        return None
    return path


def _font_label(font: FontAsset) -> str:
    full_name = _font_full_name(font.data)
    if full_name and full_name.casefold() != font.name.casefold():
        return f"{font.name}  ({full_name})"
    return font.name


def _font_is_readable(data: bytes) -> bool:
    try:
        parsed = TTFont(io.BytesIO(data), lazy=True, fontNumber=0)
    except Exception:
        return False
    try:
        return "name" in parsed and "head" in parsed
    except Exception:
        return False
    finally:
        parsed.close()


def _font_full_name(data: bytes) -> str | None:
    try:
        parsed = TTFont(io.BytesIO(data), lazy=True, fontNumber=0)
    except Exception:
        return None
    try:
        table = parsed["name"]
        for name_id in (4, 16, 1):
            for platform, encoding, language in ((3, 1, 0x409), (1, 0, 0), (0, 3, 0)):
                record = table.getName(name_id, platform, encoding, language)
                if record is None:
                    continue
                try:
                    text = record.toUnicode().strip()
                except Exception:
                    continue
                if text:
                    return text
        return None
    except Exception:
        return None
    finally:
        parsed.close()


def _tag_appendix(pdf: FPDF, pack: Pack, family: str) -> None:
    _ensure(pdf, 16)
    pdf.set_x(MARGIN)
    pdf.set_font(family, "B", 13)
    pdf.cell(0, 7, "Tags", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1)
    usable = 215.9 - 2 * MARGIN
    for group in pack.tags:
        pdf.set_x(MARGIN)
        pdf.set_font(family, "B", 10)
        _ensure(pdf, 12)
        pdf.multi_cell(usable, 5, _text(family, group.name))
        pdf.set_font(family, size=9)
        body = ", ".join(group.names) if group.names else "(none)"
        pdf.set_x(MARGIN)
        pdf.multi_cell(usable, 4.5, _text(family, body))
        pdf.ln(1)


def _safe_image(data: bytes) -> Thumbnail | None:
    try:
        return prepare_image(data)
    except Exception:
        return None


def _ensure(pdf: FPDF, height: float) -> None:
    if pdf.get_y() + height > PAGE_BOTTOM:
        pdf.add_page()
        pdf.set_y(MARGIN)


def _fit(width: int, height: int, max_w: float, max_h: float) -> tuple[float, float]:
    if width <= 0 or height <= 0:
        return 0.0, 0.0
    scale = min(max_w / width, max_h / height)
    return width * scale, height * scale


def _clip_lines(pdf: FPDF, text: str, width: float, max_lines: int) -> list[str]:
    words = text.split() or [text]
    lines: list[str] = []
    current = ""
    extra = False
    for word in words:
        candidate = word if not current else f"{current} {word}"
        if pdf.get_string_width(candidate) <= width:
            current = candidate
            continue
        if current:
            lines.append(current)
            current = ""
            if len(lines) == max_lines:
                extra = True
                break
        if pdf.get_string_width(word) <= width:
            current = word
            continue
        lines.append(_ellipsis(pdf, word, width))
        if len(lines) == max_lines:
            extra = True
            current = ""
            break
    if current:
        if len(lines) < max_lines:
            lines.append(current)
        else:
            extra = True
    if extra and lines:
        lines[-1] = _ellipsis(pdf, lines[-1], width)
    return lines or [""]


def _ellipsis(pdf: FPDF, text: str, width: float) -> str:
    if pdf.get_string_width(text) <= width:
        return text
    trimmed = text
    while trimmed and pdf.get_string_width(trimmed + "...") > width:
        trimmed = trimmed[:-1]
    return (trimmed + "...") if trimmed else "..."
