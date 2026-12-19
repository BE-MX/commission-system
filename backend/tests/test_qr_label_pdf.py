"""Pixel checks for 50 x 30 mm LOT labels and snapshots of the legacy printer streams."""

import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps
from reportlab.lib.units import mm

from app.core.config import Settings, get_settings
from app.qr_inventory import label_pdf
from app.qr_inventory.print_service import _pdf_qr_layout, build_label_payload, product_label_item

CODE = "ARK-LOT:ARK-86457570738159:SIM-7570738159:5f8d"
BATCH = "SIM-7570738159"


def _item(grade):
    meta = {"model": f"{grade} 中间打孔发帘", "weight_grams": 60, "size": "18", "color": "#1006 & #9ATP9A/613"}
    return product_label_item(CODE, meta, batch_no=BATCH)


def _render(monkeypatch, item, watermark):
    monkeypatch.setattr(get_settings(), "QR_LABEL_TEST_WATERMARK", watermark)
    with pdfium.PdfDocument(label_pdf.render([item])) as doc:
        assert len(doc) == 1
        page = doc[0]
        assert page.get_size() == pytest.approx((50 * mm, 30 * mm), abs=0.001)
        # PDFium rounds dimensions up. Stay just inside the native 3x grid.
        image = page.render(scale=1199.9 / page.get_width()).to_pil().convert("L")
        assert image.size == (1200, 720)
        return image


@pytest.mark.parametrize("grade, background", [("B1", 255), ("b3", 0)])
def test_watermark_preserves_qr_quiet_zone_and_glyph_clearance(monkeypatch, grade, background):
    item = _item(grade)
    plain = _render(monkeypatch, item, False)
    marked = _render(monkeypatch, item, True)
    # The encoder fits this sample in version 3 (29 modules) despite its byte length.
    right = (400 - 8 - (29 + 4) * 3) * 3
    assert _pdf_qr_layout(CODE).text_right * 3 == right
    assert plain.crop((0, 0, right, 30)).getextrema() == (background, background)
    qr = marked.crop((right, 0, 1200, 720))
    assert qr.tobytes() == plain.crop((right, 0, 1200, 720)).tobytes()
    assert qr.crop((0, 0, 36, 720)).getextrema() == (255, 255)
    assert set(qr.tobytes()) == {0, 255}
    assert ImageOps.invert(qr).getbbox() == (36, 229, qr.width - 24, 490)

    delta = ImageChops.difference(plain, marked).crop((0, 0, right, 720))
    assert delta.getbbox() is not None
    glyphs = plain.crop((0, 0, right, 720))
    if background == 255:
        glyphs = ImageOps.invert(glyphs)
    # No visible watermark pixel within two printer dots of a solid text pixel.
    protected = glyphs.point(lambda v: 255 if v == 255 else 0).filter(ImageFilter.MaxFilter(13))
    assert ImageChops.multiply(delta, protected).getbbox() is None


def test_watermark_is_opt_in_hollow_and_centered(monkeypatch):
    assert Settings.model_fields["QR_LABEL_TEST_WATERMARK"].default is False
    blank = {"code": CODE, "lines": []}
    area = (0, 0, 293 * 3, 720)
    assert _render(monkeypatch, blank, False).crop(area).getextrema() == (255, 255)
    mask = ImageOps.invert(_render(monkeypatch, blank, True).crop(area))
    left, top, right, bottom = mask.getbbox()
    assert abs(left + right - mask.width) < 10
    assert abs(top + bottom - mask.height) < 10
    assert right - left > 0.85 * mask.width
    assert 0.25 * mask.height < bottom - top <= 0.62 * mask.height
    assert 0.01 < mask.histogram()[255] / (mask.width * mask.height) < 0.05


def test_mixed_row_uses_latin_grade_and_unit_on_cjk_baseline():
    size = 63
    latin = ImageFont.truetype(str(label_pdf.LATIN), size)
    cjk = ImageFont.truetype(str(label_pdf.FONT), size)
    expected = Image.new("L", (500, 150))
    draw = ImageDraw.Draw(expected)
    draw.text((0, 100), "B1 ", font=latin, anchor="ls", fill=255)
    offset = latin.getlength("B1 ")
    draw.text((offset, 100), "发帘", font=cjk, anchor="ls", fill=255)
    draw.text((offset + cjk.getlength("发帘"), 100), " 60g", font=latin, anchor="ls", fill=255)
    assert label_pdf._row_mask("B1 发帘 60g", size) == expected.crop(expected.getbbox())


@pytest.mark.parametrize("code", ["ARK-LOT:S:TEST:ABCD", f"ARK-LOT:{'x' * 64}:{'N' * 24}:abcd"])
def test_short_and_maximum_lot_codes_keep_three_dot_cells(code):
    layout = _pdf_qr_layout(code)
    assert layout.cell == 3
    assert layout.qr.border == 0
    assert layout.x + layout.qr.make_image().width * layout.cell == 400 - 8
    assert layout.x - layout.text_right == 4 * layout.cell


def test_model_truncation_uses_actual_pdf_width():
    # 293 dots allow 22 half-width units per line, or 34 model units after unit and padding.
    for length, expected in [(34, "X" * 34), (35, "X" * 32 + "..")]:
        item = product_label_item(CODE, {"model": "X" * length, "weight_grams": 60}, batch_no=BATCH)
        assert item["lines"][0] == expected + " 60g"


def test_legacy_printer_byte_streams():
    item = _item("B3")
    tspl = [
        "SIZE 50 mm, 30 mm", "GAP 2 mm, 0 mm", "DIRECTION 1", "REFERENCE 0,0", "CLS",
        'TEXT 12,24,"TSS24.BF2",0,1,1,"B3 中间打孔发帘 60g"',
        'TEXT 12,68,"TSS24.BF2",0,2,2,"18"',
        'TEXT 12,136,"TSS24.BF2",0,1,1,"#1006 & #9ATP9A/613"',
        'TEXT 12,192,"TSS24.BF2",0,1,1,"SIM-7570738159"',
        "REVERSE 0,0,277,240", f'QRCODE 289,70,M,3,A,0,"{CODE}"', "PRINT 1,1", "",
    ]
    zpl = [
        "^XA", "^CI28", "^PW400", "^LL240", "^LH0,0", "^FO0,0^GB277,240,240^FS",
        "^FO12,24^FR^A0N,24,12^FDB3 中间打孔发帘 60g^FS",
        "^FO12,68^FR^A0N,48,24^FD18^FS",
        "^FO12,136^FR^A0N,24,12^FD#1006 & #9ATP9A/613^FS",
        "^FO12,192^FR^A0N,24,12^FDSIM-7570738159^FS",
        f"^FO289,60^BQN,2,3^FDMA,{CODE}^FS", "^XZ", "",
    ]
    assert build_label_payload([item], "TSPL").encode() == "\r\n".join(tspl).encode()
    assert build_label_payload([item], "ZPL").encode() == "\r\n".join(zpl).encode()


def test_latin1_symbols_fall_back_to_the_latin_face():
    # The CJK face has no glyphs for these; they must not silently disappear from colours or sizes.
    size = 63
    latin = ImageFont.truetype(str(label_pdf.LATIN), size)
    text = "18–20 Ombré Ø½"
    expected = Image.new("L", (900, 150))
    ImageDraw.Draw(expected).text((0, 100), text, font=latin, anchor="ls", fill=255)
    assert label_pdf._row_mask(text, size) == expected.crop(expected.getbbox())


def test_rows_without_visible_glyphs_are_skipped(monkeypatch):
    assert label_pdf._row_mask("​", 63) is None
    item = {"code": CODE, "lines": ["​", "18", "", BATCH], "inverse": False}
    _render(monkeypatch, item, False)
