"""Build the calculator PWA and its Nginx configuration without deploying."""

import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "backend/app/shipping_calculator/assets"
DESIGN = ROOT / "docs/requirements/2026-12-10-shipping-calculator"
STATE = ROOT / ".deploy_state/shipping-calculator"
APP_PATH = "q-693917822c769aca291f7357"
DEFAULT_HOST = "freight.leshine.cloud"
ROBOTS = b"User-agent: *\nDisallow: /\n"


def build(host: str, state: Path = STATE) -> Path:
    if not re.fullmatch(r"[a-z0-9]+(?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9]+(?:[a-z0-9-]*[a-z0-9])?)+", host):
        raise ValueError("Provide the dedicated PWA hostname without a scheme or path")

    templates = DESIGN / "pwa"
    files = {source.name: source.read_bytes() for source in ASSETS.iterdir() if source.suffix in {".html", ".js", ".css"}}
    index = files["index.html"].decode("utf-8")
    files["index.html"] = index.replace(
        "</head>", '  <script src="register.js" defer></script>\n</head>', 1,
    ).encode("utf-8")
    files["manifest.webmanifest"] = (templates / "manifest.webmanifest").read_bytes()
    files["register.js"] = (templates / "register.js").read_bytes()
    for icon in sorted((DESIGN / "icon/png").glob("icon-*.png")):
        files[f"icons/{icon.name}"] = icon.read_bytes()

    worker = (templates / "sw.js").read_text(encoding="utf-8")
    payload_hashes = {name: hashlib.sha256(content).hexdigest() for name, content in files.items()}
    payload_hashes["sw.js"] = hashlib.sha256(worker.encode("utf-8")).hexdigest()
    release = hashlib.sha256(json.dumps(payload_hashes, sort_keys=True).encode()).hexdigest()
    files["sw.js"] = worker.replace("__RELEASE__", release).replace(
        "__PRECACHE_FILES__", json.dumps(sorted(files), ensure_ascii=True),
    ).encode("utf-8")
    config = (ROOT / "deploy/nginx/shipping-calculator.conf.template").read_text(encoding="utf-8")
    config = config.replace("__HOST__", host).replace("__APP_PATH__", APP_PATH)

    candidate = state / host / release
    site = candidate / "site"
    deployed = {"robots.txt": ROBOTS, **{f"{APP_PATH}/{name}": content for name, content in files.items()}}
    existing = {p.relative_to(site).as_posix() for p in site.rglob("*") if p.is_file()}
    if existing - deployed.keys():
        raise ValueError(f"Unexpected files in candidate {site}")
    for name, content in deployed.items():
        filename = site / name
        filename.parent.mkdir(parents=True, exist_ok=True)
        filename.write_bytes(content)

    manifest = {name: hashlib.sha256(content).hexdigest() for name, content in sorted(deployed.items())}
    (candidate / "nginx.conf").write_text(config, encoding="utf-8", newline="\n")
    (candidate / "manifest.json").write_text(
        json.dumps({"host": host, "path": f"/{APP_PATH}/", "release": release, "files": manifest}, indent=2) + "\n",
        encoding="utf-8", newline="\n",
    )
    return candidate


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=DEFAULT_HOST)
    args = parser.parse_args()
    print(build(args.host))
