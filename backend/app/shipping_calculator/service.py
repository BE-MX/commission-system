from functools import lru_cache
from pathlib import Path

ASSETS = Path(__file__).resolve().parent / "assets"
FILES = (
    "index.html",
    "styles.css",
    "rates.js",
    "remote-data.js",
    "fedex-oda-data.js",
    "remote.js",
    "app.js",
    "quote-bar.js",
)


@lru_cache(maxsize=1)
def load_calculator_files() -> dict[str, str]:
    return {name: (ASSETS / name).read_text(encoding="utf-8") for name in FILES}
