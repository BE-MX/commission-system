"""PDF preview regression tests. Windows spooler tests live with ArkPrint in DeviceTest.cs."""
from io import BytesIO
from unittest.mock import Mock

from PIL import Image
import pytest
from reportlab.pdfgen.canvas import Canvas

from app.invoice_shipping import printer


def _pdf(*sizes):
    buffer = BytesIO()
    canvas = Canvas(buffer)
    for index, size in enumerate(sizes):
        canvas.setPageSize(size)
        canvas.drawString(30, 50, f"page {index + 1}")
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def test_real_preview_only_reads_requested_page_and_keeps_content_margin():
    buffer = BytesIO()
    canvas = Canvas(buffer, pagesize=(612, 792))
    canvas.showPage()  # A blank first page would make whole-document rendering fail.
    canvas.rect(40, 100, 270, 414, fill=1, stroke=0)
    canvas.showPage()
    canvas.save()
    with Image.open(BytesIO(printer.render_preview(buffer.getvalue(), 2))) as label:
        assert label.format == "PNG"
        assert label.height == 1350 and 880 < label.width < 920
        assert label.getpixel((0, 0)) == 255 and label.getpixel((400, 600)) == 0
    with pytest.raises(printer.PrintError):
        printer.render_preview(buffer.getvalue(), 1)


def test_ambiguous_letter_page_preserves_extra_content():
    page = Image.new("L", (2550, 3300), 255)
    page.paste(0, (200, 100, 1250, 1800))
    page.putpixel((2000, 2900), 0)
    assert printer._trim_label(page).size == page.size


@pytest.mark.parametrize("bad", [b"", b"%PDF-invalid", b"%PDF-" + b"0" * (8 * 1024 * 1024)],
                         ids=["empty", "malformed", "oversize"])
def test_bad_pdf_cannot_render(bad):
    with pytest.raises(printer.PrintError):
        printer.render_preview(bad, 1)


def test_excessive_pages_are_rejected():
    with pytest.raises(printer.PrintError):
        printer.render_preview(_pdf(*([(288, 432)] * 13)), 1)


def test_timeout_redacts_pdf(monkeypatch):
    task = Mock(side_effect=printer.subprocess.TimeoutExpired("internal", 20))
    monkeypatch.setattr(printer.subprocess, "run", task)
    with pytest.raises(printer.PrintError) as error:
        printer.render_preview(b"%PDF-private", 1)
    task.assert_called_once()
    assert not any("private" in arg for arg in task.call_args.args[0])
    assert "private" not in str(error.value) and "internal" not in str(error.value)
