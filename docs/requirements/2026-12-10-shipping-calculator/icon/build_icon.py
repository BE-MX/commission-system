"""Build the 国际快递运费计算 icon: SVG sources with outlined text + PNG exports.

Run:  python -I build_icon.py   (needs fontTools + playwright, uses installed Chrome; font: Noto Sans SC VF, OFL)
Outputs next to this file: icon.svg, icon-maskable.svg, icon-32.svg, icon-16.svg, png/*.png
"""
from pathlib import Path
import base64

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen

HERE = Path(__file__).resolve().parent
FONT = Path("C:/Windows/Fonts/NotoSansSC-VF.ttf")

NIGHT = "#272a30"
NIGHT_TOP = "#343841"
NIGHT_BOTTOM = "#1d1f24"
GOLD_TOP = "#ffd877"
GOLD_LEFT = "#f0b73a"
GOLD_RIGHT = "#c78c1c"
BADGE_INK = "#8a5b0c"
TAPE = "#b07716"
CREAM = "#fff8e8"

_font = instantiateVariableFont(TTFont(FONT), {"wght": 800})
_cmap = _font.getBestCmap()
_glyphs = _font.getGlyphSet()
_upm = _font["head"].unitsPerEm


def text_path(text, x, baseline, size, letter=0.0):
    """Return (svg path d, advance width) for text drawn at x/baseline with font-size `size`."""
    scale = size / _upm
    pen = SVGPathPen(_glyphs)
    cursor = 0.0
    for ch in text:
        name = _cmap[ord(ch)]
        glyph = _glyphs[name]
        glyph.draw(TransformPen(pen, (scale, 0, 0, -scale, x + cursor, baseline)))
        cursor += glyph.width * scale + letter
    return pen.getCommands(), cursor - letter


def text_width(text, size, letter=0.0):
    scale = size / _upm
    return sum(_glyphs[_cmap[ord(c)]].width * scale + letter for c in text) - letter


def badge(cx, cy, height):
    """Cream pill reading 「BY 晓珍」 centred on (cx, cy)."""
    latin, han = height * 0.40, height * 0.56
    gap = height * 0.14
    w_latin = text_width("BY", latin, letter=height * 0.02)
    w_han = text_width("晓珍", han)
    pad = height * 0.30
    width = w_latin + gap + w_han + pad * 2
    left = cx - width / 2
    baseline = cy + han * 0.36
    d1, _ = text_path("BY", left + pad, baseline - height * 0.015, latin, letter=height * 0.02)
    d2, _ = text_path("晓珍", left + pad + w_latin + gap, baseline, han)
    return (
        f'<g id="badge"><rect x="{left:.1f}" y="{cy - height / 2:.1f}" width="{width:.1f}" height="{height:.1f}" '
        f'rx="{height / 2:.1f}" fill="{CREAM}" stroke="{NIGHT}" stroke-width="{height * 0.09:.1f}"/>'
        f'<path d="{d1}" fill="{BADGE_INK}"/><path d="{d2}" fill="{NIGHT}"/></g>'
    ), width


def parcel(cx, cy, s):
    """Isometric parcel, gold, centred at (cx, cy); s = half-width."""
    h = s * 0.56
    depth = s * 1.14
    top = (cx, cy - h - depth / 2)
    right = (cx + s, cy - depth / 2)
    centre = (cx, cy + h - depth / 2)
    left = (cx - s, cy - depth / 2)
    p = lambda *pts: " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    down = lambda pt: (pt[0], pt[1] + depth)
    tape_a = ((top[0] + left[0]) / 2, (top[1] + left[1]) / 2)
    tape_b = ((right[0] + centre[0]) / 2, (right[1] + centre[1]) / 2)
    tw = s * 0.11
    return (
        '<g id="parcel" stroke-linejoin="round">'
        f'<polygon points="{p(left, centre, down(centre), down(left))}" fill="{GOLD_LEFT}"/>'
        f'<polygon points="{p(centre, right, down(right), down(centre))}" fill="{GOLD_RIGHT}"/>'
        f'<polygon points="{p(top, right, centre, left)}" fill="{GOLD_TOP}"/>'
        f'<polygon points="{p((tape_a[0] - tw, tape_a[1] - tw * 0.56), (tape_a[0] + tw, tape_a[1] + tw * 0.56), (tape_b[0] + tw, tape_b[1] + tw * 0.56), (tape_b[0] - tw, tape_b[1] - tw * 0.56))}" fill="{TAPE}" opacity=".5"/>'
        '</g>'
    )


def globe(cx, cy, r, w):
    return (
        f'<g id="globe" fill="none" stroke="{GOLD_TOP}" stroke-width="{w}" opacity=".22">'
        f'<circle cx="{cx}" cy="{cy}" r="{r}"/>'
        f'<ellipse cx="{cx}" cy="{cy}" rx="{r * 0.44:.1f}" ry="{r}"/>'
        f'<path d="M{cx - r} {cy}H{cx + r}M{cx - r * 0.87:.1f} {cy - r * 0.5:.1f}H{cx + r * 0.87:.1f}M{cx - r * 0.87:.1f} {cy + r * 0.5:.1f}H{cx + r * 0.87:.1f}"/>'
        '</g>'
    )


def coin(cx, cy, r):
    size = r * 1.35
    w = text_width("$", size)
    d, _ = text_path("$", cx - w / 2, cy + size * 0.36, size)
    return (
        f'<g id="price"><circle cx="{cx}" cy="{cy}" r="{r}" fill="{CREAM}" stroke="{NIGHT}" stroke-width="{r * 0.16:.1f}"/>'
        f'<path d="{d}" fill="{NIGHT}"/></g>'
    )


def background(size, radius, full_bleed=False):
    rx = 0 if full_bleed else radius
    edge = "" if full_bleed else (
        f'<rect x="{size * 0.006:.2f}" y="{size * 0.006:.2f}" width="{size * 0.988:.2f}" height="{size * 0.988:.2f}" '
        f'rx="{rx - size * 0.006:.2f}" fill="none" stroke="#ffffff" stroke-opacity=".14" stroke-width="{size * 0.012:.2f}"/>'
    )
    return (
        f'<defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0" stop-color="{NIGHT_TOP}"/><stop offset="1" stop-color="{NIGHT_BOTTOM}"/></linearGradient></defs>'
        f'<rect width="{size}" height="{size}" rx="{rx}" fill="url(#bg)"/>{edge}'
    )


def svg(size, body, title):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" width="{size}" height="{size}" role="img">'
        f'<title>{title}</title>{body}</svg>\n'
    )


def artwork():
    """Shared 512-unit artwork: globe, parcel, price coin. Badge is placed separately."""
    return globe(232, 286, 172, 9) + parcel(232, 300, 118) + coin(352, 384, 64)


TITLE = "国际快递运费计算 BY 晓珍"


def build():
    b512, _ = badge(388, 74, 76)
    full = svg(512, background(512, 114) + artwork() + b512, TITLE)

    # Maskable: full-bleed, everything inside the 80% safe circle (r = 204.8 around the centre).
    bm, _ = badge(0, 0, 76)
    mask_body = (
        background(512, 0, full_bleed=True)
        + f'<g transform="translate(256 262) scale(.76) translate(-256 -262)">{artwork()}</g>'
        + f'<g transform="translate(326 142) scale(.78)">{bm}</g>'
    )
    mask = svg(512, mask_body, TITLE)

    # 32 px: the full badge text would be ~3 px tall. Keep parcel + coin and a corner tab with 「珍」 only.
    zw = text_width("珍", 12)
    zd, _ = text_path("珍", 31 - 1.6 - zw, 11.6, 12)
    icon32 = svg(
        32,
        background(32, 7.5)
        + f'<g transform="scale(.0625)">{parcel(216, 318, 150)}{coin(372, 404, 84)}</g>'
        + f'<rect x="{31 - zw - 3.6:.2f}" y="0.6" width="{zw + 3:.2f}" height="13.6" rx="3.4" fill="{CREAM}" stroke="{NIGHT}" stroke-width="1"/>'
        + f'<path d="{zd}" fill="{NIGHT}"/>',
        TITLE,
    )
    # 16 px: no badge at all (any glyph would be < 6 px); parcel only, slightly larger.
    icon16 = svg(16, background(16, 3.6) + f'<g transform="scale(.03125)">{parcel(256, 300, 176)}</g>', TITLE)

    files = {"icon.svg": full, "icon-maskable.svg": mask, "icon-32.svg": icon32, "icon-16.svg": icon16}
    for name, text in files.items():
        (HERE / name).write_text(text, encoding="utf-8")
    return files


def export(files):
    from playwright.sync_api import sync_playwright

    out = HERE / "png"
    out.mkdir(exist_ok=True)
    jobs = [
        ("icon-16.svg", 16, "icon-16.png"),
        ("icon-32.svg", 32, "icon-32.png"),
        ("icon.svg", 180, "icon-180.png"),
        ("icon.svg", 192, "icon-192.png"),
        ("icon.svg", 512, "icon-512.png"),
        ("icon-maskable.svg", 512, "icon-512-maskable.png"),
        ("icon-maskable.svg", 192, "icon-192-maskable.png"),
    ]
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        for src, px, name in jobs:
            page = browser.new_page(viewport={"width": px, "height": px}, device_scale_factor=1)
            data = base64.b64encode(files[src].encode()).decode()
            page.set_content(
                f'<style>html,body{{margin:0;background:transparent}}img{{display:block;width:{px}px;height:{px}px}}</style>'
                f'<img src="data:image/svg+xml;base64,{data}">'
            )
            page.wait_for_function("document.images[0].complete")
            page.screenshot(path=str(out / name), omit_background=True, clip={"x": 0, "y": 0, "width": px, "height": px})
            page.close()
        browser.close()


if __name__ == "__main__":
    export(build())
