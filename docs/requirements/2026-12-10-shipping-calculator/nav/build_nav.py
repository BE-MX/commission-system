"""Render nav-prototype.html from nav-template.html with Element Plus icon SVGs inlined.

Icons were exported once from @element-plus/icons-vue (see icons.json); run:  python -I build_nav.py
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
icons = json.loads((HERE / "icons.json").read_text(encoding="utf-8"))
html = (HERE / "nav-template.html").read_text(encoding="utf-8")
for name, svg in icons.items():
    html = html.replace("{{" + name + "}}", svg)
assert "{{" not in html, "unknown icon placeholder"
(HERE / "nav-prototype.html").write_text(html, encoding="utf-8")
print("nav-prototype.html written")
