"""Synthetic print center jobs only. No application settings, spooler or database."""
from contextlib import closing
from io import BytesIO
import subprocess

import pypdfium2 as pdfium
import pytest
import qrcode
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from app.invoice_shipping import center_pdf


_PAYLOAD = "ARK-TEST-50x30"
_PRIVATE = "discard-source-metadata"
_LABEL = (50 * mm, 30 * mm)


def _pdf(*sizes, blank=None):
    stream = BytesIO()
    canvas = Canvas(stream, invariant=1)
    canvas.setTitle(_PRIVATE)
    qr = ImageReader(qrcode.make(_PAYLOAD).convert("L"))
    for index, size in enumerate(sizes):
        canvas.setPageSize(size)
        if index != blank:
            # Right up against the edge where the test strip will be inserted.
            side = min(*size, 24 * mm)
            canvas.drawImage(qr, size[0] - side, 0, width=side, height=side)
            canvas.linkURL(f"https://example.invalid/{_PRIVATE}", (0, 0, *size))
        canvas.showPage()
    canvas.save()
    return stream.getvalue()


def test_each_page_keeps_stock_and_only_contains_a_marked_raster():
    sizes = [_LABEL, _LABEL[::-1], (288, 432)]
    source = _pdf(*sizes)
    assert _PRIVATE.encode() in source
    result = center_pdf.prepare(source)
    assert _PRIVATE.encode() not in result
    assert b"/Annots" not in result
    with pdfium.PdfDocument(result) as doc:
        assert len(doc) == len(sizes)
        for index, size in enumerate(sizes):
            with closing(doc[index]) as page:
                assert page.get_size() == pytest.approx(size, abs=0.001)
                objects = list(page.get_objects())
                assert len(objects) == 1 and isinstance(objects[0], pdfium.PdfImage)
                with closing(objects[0].get_bitmap()) as bitmap, bitmap.to_pil() as image:
                    width, height = image.size
                    assert (width, height) == pytest.approx([v * 300 / 72 for v in size], abs=1)
                    band = round(5 * 300 / 25.4)
                    crop = (width - band, 0, width, height) if width > height else (0, height - band, width, height)
                    with image.crop(crop) as mark:
                        # A bold, centered mark with white space separating it from the artwork.
                        assert mark.convert("L").histogram()[0] > 500
                        assert mark.getpixel((0, 0)) == 255


def test_qr_decodes_before_and_after_marking_at_thermal_resolutions():
    cv2 = pytest.importorskip("cv2")
    import numpy as np

    original = _pdf(_LABEL)
    for data in (original, center_pdf.prepare(original)):
        with pdfium.PdfDocument(data) as doc, closing(doc[0]) as page:
            for dpi in (203, 300):
                with closing(page.render(scale=dpi / 72, grayscale=True)) as bitmap, bitmap.to_pil() as image:
                    decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(np.asarray(image))
                    assert decoded == _PAYLOAD


def test_twelve_standard_shipping_labels_fit_the_budget():
    with pdfium.PdfDocument(center_pdf.prepare(_pdf(*([(288, 432)] * 12)))) as doc:
        assert len(doc) == 12


@pytest.mark.parametrize("sizes, blank", [
    ([_LABEL] * 13, None),
    ([_LABEL, _LABEL], 1),
    ([(10 * mm, 30 * mm)], None),
    ([(210 * mm, 297 * mm)], None),
    ([(50 * mm, 5000 * mm)], None),
    ([(112 * mm, 160 * mm)] * 12, None),
])
def test_invalid_page_or_excessive_total_pixels_reject_entire_job(sizes, blank):
    with pytest.raises(ValueError) as error:
        center_pdf.prepare(_pdf(*sizes, blank=blank))
    assert _PRIVATE not in str(error.value)


def test_invalid_documents_are_rejected_without_echoing_source():
    for data in (None, b"", b"not a PDF", b"%PDF-" + _PRIVATE.encode(), b"%PDF-" + bytes(8 * 1024 * 1024)):
        with pytest.raises(ValueError) as error:
            center_pdf.prepare(data)
        assert _PRIVATE not in str(error.value)


def test_timeout_and_invalid_worker_results_fail_closed(monkeypatch):
    source = _pdf(_LABEL)

    def timeout(args, **options):
        assert "-I" in args and options["input"] == source
        assert options["timeout"] == 20
        assert options["stderr"] == subprocess.DEVNULL
        raise subprocess.TimeoutExpired(args, 20, output=source)

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(ValueError, match="超时"):
        center_pdf.prepare(source)
    for status, output in ((1, source), (0, b""), (0, b"%PDF-" + bytes(8 * 1024 * 1024))):
        monkeypatch.setattr(subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, status, output))
        with pytest.raises(ValueError):
            center_pdf.prepare(source)
