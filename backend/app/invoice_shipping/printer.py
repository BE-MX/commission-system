"""Render a private, one-page preview in a separate PDFium process. The Windows service owns all spooling."""
from contextlib import closing
import math
from pathlib import Path
import subprocess
import sys

from PIL import Image, ImageOps


class PrintError(Exception):
    """A preview error that is safe to display to the operator."""


_DPI = 300
_MAX_PAGES = 12


def _trim_label(image: Image.Image) -> Image.Image:
    """Keep native stock margins. Cut only blank paper around a single label on Letter/A4."""
    box = ImageOps.invert(image).getbbox()
    if not box:
        raise PrintError("面单包含空白页，请核对承运商返回的文件。")
    if min(image.size) < 7 * _DPI:
        return image
    left, top, right, bottom = box
    short, long = sorted(((right - left) / _DPI, (bottom - top) / _DPI))
    if 2.5 <= short <= 4.25 and 4 <= long <= 6.25:
        pad = round(0.1 * _DPI)
        return image.crop((max(0, left - pad), max(0, top - pad),
                           min(image.width, right + pad), min(image.height, bottom + pad)))
    return image


def _render_child(page: int) -> None:
    import pypdfium2 as pdfium

    with pdfium.PdfDocument(sys.stdin.buffer.read()) as doc:
        if not 1 <= page <= len(doc) <= _MAX_PAGES:
            raise ValueError("Page out of range")
        with closing(doc[page - 1]) as source:
            if not all(math.isfinite(v) and 0 < v <= 14 * 72 for v in source.get_size()):
                raise ValueError("Invalid label size")
            with closing(source.render(scale=math.nextafter(_DPI / 72, 0), grayscale=True)) as bitmap:
                with bitmap.to_pil() as image:
                    label = _trim_label(image)
                    label.thumbnail((1350, 1350), Image.Resampling.LANCZOS)
                    label.save(sys.stdout.buffer, "PNG", compress_level=1)


def render_preview(pdf: bytes, page: int) -> bytes:
    if type(page) is not int or not 1 <= page <= _MAX_PAGES:
        raise PrintError("面单页码无效。")
    if not isinstance(pdf, bytes) or not pdf.startswith(b"%PDF-") or len(pdf) > 8 * 1024 * 1024:
        raise PrintError("面单须为不超过 8 MB 的 PDF。")
    try:
        # Only a fixed local program and an integer page number enter argv. No files on disk.
        result = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).resolve()), str(page)],
            input=pdf, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode or not result.stdout.startswith(b"\x89PNG"):
            raise PrintError("无法读取面单，请检查 PDF 内容和页码，最多支持 12 页。")
        return result.stdout
    except PrintError:
        raise
    except Exception:
        raise PrintError("面单渲染失败，请检查服务环境和面单文件。") from None


if __name__ == "__main__":
    _render_child(int(sys.argv[1]))
