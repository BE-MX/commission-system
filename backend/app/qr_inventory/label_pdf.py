"""Rasterize the label at 3x the 203 dpi design grid, with a separate QR quiet zone."""
from io import BytesIO
from functools import lru_cache
from itertools import groupby
import unicodedata
from pathlib import Path

import reportlab
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.ttfonts import TTFontFile
from reportlab.pdfgen.canvas import Canvas

from app.core.config import get_settings
from app.qr_inventory.print_agent_service import PDF_PAGES
from app.qr_inventory.print_service import LABEL_H, LABEL_W, TEXT_X, _pdf_qr_layout, _rows

SCALE = 3
LATIN = Path(reportlab.__file__).resolve().parent / "fonts/VeraBd.ttf"
FONT = Path(__file__).resolve().parents[2] / "assets/fonts/huakang-haibao-w12.ttf"


@lru_cache(maxsize=None)
def _covered(path: Path) -> frozenset[int]:
    return frozenset(TTFontFile(str(path)).charToGlyph)


def _face(ch: str) -> Path | None:
    """Wide (CJK) characters prefer the CJK face, everything else the Latin face; fall back to
    whichever face has the glyph (the CJK face lacks "–", "Ø", "½"). None: no face can draw it."""
    order = (FONT, LATIN) if unicodedata.east_asian_width(ch) in ("W", "F") else (LATIN, FONT)
    return next((path for path in order if ord(ch) in _covered(path)), None)


def _row_mask(text: str, size: int) -> Image.Image | None:
    runs = []
    fonts = {}
    x = 0
    for path, chars in groupby(text, key=_face):
        if path is None:
            continue  # e.g. zero-width or emoji: never draw a missing-glyph box
        if path not in fonts:
            fonts[path] = ImageFont.truetype(str(path), size)
        font = fonts[path]
        run = "".join(chars)
        runs.append((x, run, font))
        x += font.getlength(run)
    mask = Image.new("L", (round(x) + size, 2 * size))
    draw = ImageDraw.Draw(mask)
    baseline = round(size * 1.4)
    for x, run, font in runs:
        draw.text((x, baseline), run, font=font, fill=255, anchor="ls")
    box = mask.getbbox()
    return mask.crop(box) if box else None


def _watermark(area: Image.Image, ink: int) -> None:
    target_width = area.width - 2 * TEXT_X * SCALE
    measure = ImageFont.truetype(str(LATIN), 10)
    size = int(min(10 * target_width / measure.getlength("TEST"), area.height * 0.62))
    font = ImageFont.truetype(str(LATIN), size)
    # A 2-dot outline survives the 300 dpi re-rasterization and the 203 dpi print head.
    stroke = 2 * SCALE
    left, top, right, bottom = font.getbbox("TEST", stroke_width=stroke)
    xy = ((area.width - right - left) // 2, (area.height - bottom - top) // 2)
    ImageDraw.Draw(area).text(xy, "TEST", font=font, fill=255 - ink, stroke_width=stroke, stroke_fill=ink)


def _image(item):
    layout = _pdf_qr_layout(item["code"])
    ink = 255 if item.get("inverse") else 0
    # Clip all lettering, including the halo, to the text side of the quiet zone.
    area = Image.new("L", (layout.text_right * SCALE, LABEL_H * SCALE), 255 - ink)
    watermark = get_settings().QR_LABEL_TEST_WATERMARK
    if watermark:
        _watermark(area, ink)
    for top, scale, text in _rows(item, layout.text_right):
        size = 21 * scale * SCALE
        mask = _row_mask(text, size)
        if mask is None:
            continue
        ratio = min(1, (layout.text_right - TEXT_X - 6) * SCALE / mask.width, size / mask.height)
        if ratio < 1:
            mask = mask.resize((max(1, round(mask.width * ratio)), max(1, round(mask.height * ratio))),
                               Image.Resampling.LANCZOS)
        x = TEXT_X * SCALE
        y = top * SCALE + (24 * scale * SCALE - mask.height) // 2
        if watermark:
            pad = 2 * SCALE
            halo = ImageOps.expand(mask, pad).filter(ImageFilter.MaxFilter(2 * pad + 1))
            area.paste(255 - ink, (x - pad, y - pad), halo)
        area.paste(ink, (x, y), mask)

    paper = Image.new("L", (LABEL_W * SCALE, LABEL_H * SCALE), 255)
    paper.paste(area, (0, 0))
    matrix = layout.qr.make_image().get_image()
    side = matrix.width * layout.cell * SCALE
    qr_image = matrix.resize((side, side), Image.Resampling.NEAREST)
    paper.paste(qr_image, (layout.x * SCALE, (paper.height - side) // 2))
    return ImageReader(paper)


def render(items):
    if not 1 <= len(items) <= PDF_PAGES:
        raise ValueError("标签页数不正确")
    target = BytesIO()
    size = (50 * mm, 30 * mm)
    canvas = Canvas(target, pagesize=size, pageCompression=1)
    previous = None
    for item in items:
        if item != previous:
            image = _image(item)
            previous = item
        canvas.drawImage(image, 0, 0, *size)
        canvas.showPage()
    canvas.save()
    return target.getvalue()
