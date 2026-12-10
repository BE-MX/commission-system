"""Pack the shared calculator assets into one self-contained HTML file.

Run:  python -I build_single.py
Styles, scripts and icons are inlined; app.js and the rate/data files are copied byte-for-byte.
Re-run whenever the shared assets change and distribute the new file.
"""
import base64
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parents[3] / "backend" / "app" / "shipping_calculator" / "assets"
ICONS = HERE.parent / "icon" / "png"
OUT = HERE / "国际快递运费查询.html"
SCRIPTS = ["rates.js", "remote-data.js", "fedex-oda-data.js", "remote.js", "app.js", "quote-bar.js"]


def data_uri(name):
    return "data:image/png;base64," + base64.b64encode((ICONS / name).read_bytes()).decode()


def inline_js(name):
    code = (TOOL / name).read_text(encoding="utf-8")
    if re.search(r"</script|<!--", code, re.I):
        raise SystemExit(f"{name} contains a sequence that cannot be inlined safely")
    return f"<script>/* {name} */\n{code}\n</script>"


html = (TOOL / "index.html").read_text(encoding="utf-8")

# Deferred external scripts -> run at the end of <body>, same order, after the DOM exists.
for name in SCRIPTS:
    html, n = re.subn(rf'\s*<script src="{re.escape(name)}" defer></script>', "", html)
    assert n == 1, name
html = html.replace("</body>", "\n".join(inline_js(n) for n in SCRIPTS) + "\n</body>")

css = (TOOL / "styles.css").read_text(encoding="utf-8")
html = html.replace('<link rel="stylesheet" href="styles.css">', f"<style>\n{css}\n</style>")

# Icons as data URIs; the manifest needs a web address, so it is dropped from the single file.
for size in ("16", "32", "180"):
    html = html.replace(f'href="icons/icon-{size}.png"', f'href="{data_uri(f"icon-{size}.png")}"')
html = html.replace('  <link rel="manifest" href="manifest.webmanifest">\n', "")
assert "icons/" not in html and 'src="' not in html.split("<body>")[0], "unresolved local reference"

OUT.write_text(html, encoding="utf-8", newline="\n")
print(f"{OUT.name}: {OUT.stat().st_size / 1024 / 1024:.2f} MB")
