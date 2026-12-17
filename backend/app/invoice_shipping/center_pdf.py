"""Turn a test station's PDF into non-interactive, visibly marked thermal labels."""
from contextlib import closing
from io import BytesIO
import math
from pathlib import Path
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont, ImageOps

_MAX_BYTES = 8 * 1024 * 1024
_MAX_PAGES = 12
_MAX_PIXELS = 27_000_000  # Includes twelve 4 x 6 inch pages at 300 dpi.
_DPI = 300
_SCALE = math.nextafter(_DPI / 72, 0)
_MM = 72 / 25.4


def prepare(pdf: bytes) -> bytes:
    """Validate the entire job before returning anything to the print queue."""
    if not isinstance(pdf, bytes) or len(pdf) > _MAX_BYTES or not pdf.startswith(b"%PDF-"):
        raise ValueError("请提交不超过 8 MB 的标签 PDF。")
    try:
        result = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).resolve())],
            input=pdf, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        raise ValueError("标签处理超时，请减少页数或简化文件。") from None
    except OSError:
        raise ValueError("标签处理服务暂时不可用，请联系管理员。") from None
    if result.returncode or len(result.stdout) > _MAX_BYTES or not result.stdout.startswith(b"%PDF-"):
        raise ValueError("无法处理标签。请检查 PDF 是否有效，含 1 至 12 页且无空白页，短边 20 至 112 毫米，长边不超过 160 毫米。")
    return result.stdout


def _marked(image: Image.Image, font: ImageFont.FreeTypeFont) -> Image.Image:
    if image.getextrema()[0] == 255:
        raise ValueError("Blank page")

    # Reserve 5 mm on the longer axis. Preserve the full image including QR quiet zones.
    width, height = image.size
    band = round(5 * _DPI / 25.4)
    landscape = width > height
    area = (width - band, height) if landscape else (width, height - band)
    canvas = Image.new("L", image.size, 255)
    with ImageOps.contain(image, area, method=Image.Resampling.LANCZOS) as content:
        canvas.paste(content, ((area[0] - content.width) // 2, (area[1] - content.height) // 2))
    with Image.new("L", (min(width, height), band), 255) as stripe:
        ImageDraw.Draw(stripe).text((stripe.width // 2, band // 2), "TEST", font=font, fill=0, anchor="mm")
        if landscape:
            canvas.paste(stripe.transpose(Image.Transpose.ROTATE_90), (area[0], 0))
        else:
            canvas.paste(stripe, (0, area[1]))
    return canvas


def _render(pdf: bytes) -> bytes:
    import pypdfium2 as pdfium
    import reportlab
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas

    output = BytesIO()
    with pdfium.PdfDocument(pdf) as doc:
        if not 1 <= len(doc) <= _MAX_PAGES:
            raise ValueError("Invalid page count")
        sizes = [doc.get_page_size(index) for index in range(len(doc))]
        pixels = 0
        for width, height in sizes:
            short, long = sorted((width, height))
            # Allow sub-point rounding in PDF media boxes.
            if not (20 * _MM - 0.1 <= short <= 112 * _MM + 0.1 and short <= long <= 160 * _MM + 0.1):
                raise ValueError("Invalid label dimensions")
            pixels += math.ceil(width * _SCALE) * math.ceil(height * _SCALE)
        if pixels > _MAX_PIXELS:
            raise ValueError("Pixel budget exceeded")

        font_path = Path(reportlab.__file__).parent / "fonts" / "VeraBd.ttf"
        font = ImageFont.truetype(str(font_path), size=round(10 * _SCALE))
        result = Canvas(output, pageCompression=1, invariant=1)
        for index, size in enumerate(sizes):
            with closing(doc[index]) as page, closing(page.render(scale=_SCALE, grayscale=True)) as bitmap:
                with bitmap.to_pil() as image, _marked(image, font) as label:
                    result.setPageSize(size)
                    result.drawImage(ImageReader(label), 0, 0, width=size[0], height=size[1])
                    result.showPage()
        result.save()
    if output.tell() > _MAX_BYTES:
        raise ValueError("Output too large")
    return output.getvalue()


if __name__ == "__main__":
    sys.stdout.buffer.write(_render(sys.stdin.buffer.read(_MAX_BYTES + 1)))
