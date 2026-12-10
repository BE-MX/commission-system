import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_shipping_calculator_pwa as pwa


def test_candidate_packages_shared_assets_at_the_fixed_origin_root(tmp_path):
    candidate = pwa.build(tmp_path)
    metadata = json.loads((candidate / "manifest.json").read_bytes())
    site = candidate / "site"

    assert metadata["host"] == "fee.leshine.cloud"
    assert metadata["path"] == "/"
    assert (site / "index.html").is_file()
    assert set(metadata["files"]) == {p.relative_to(site).as_posix() for p in site.rglob("*") if p.is_file()}
    for filename, digest in metadata["files"].items():
        assert hashlib.sha256((site / filename).read_bytes()).hexdigest() == digest
    for source in pwa.ASSETS.glob("*.js"):
        assert (site / source.name).read_bytes() == source.read_bytes()

    index = (site / "index.html").read_text(encoding="utf-8")
    assert 'name="robots" content="noindex, nofollow, noarchive"' in index
    assert '<script src="register.js" defer></script>' in index
    assert (site / "robots.txt").read_bytes() == b"User-agent: *\nDisallow: /\n"
    config = (candidate / "nginx.conf").read_text(encoding="utf-8")
    assert 'add_header X-Robots-Tag "noindex, nofollow, noarchive" always;' in config
    assert "server_name fee.leshine.cloud;" in config
    assert 'return 308 https://fee.leshine.cloud$request_uri;' in config
    assert "location / { try_files $uri $uri/ =404; }" in config
    assert metadata["release"] in (site / "sw.js").read_text(encoding="utf-8")
    assert pwa.build(tmp_path) == candidate


def test_rate_change_bumps_offline_release(tmp_path, monkeypatch):
    source = tmp_path / "shared"
    source.mkdir()
    for original in pwa.ASSETS.iterdir():
        (source / original.name).write_bytes(original.read_bytes())
    monkeypatch.setattr(pwa, "ASSETS", source)
    output = tmp_path / "candidates"
    initial = pwa.build(output)
    rates = source / "rates.js"
    rates.write_bytes(rates.read_bytes() + b"\n// updated rate edition\n")

    updated = pwa.build(output)
    assert initial != updated
    updated_worker = updated / "site" / "sw.js"
    assert updated.name in updated_worker.read_text(encoding="utf-8")


def test_frame_ancestors_lists_only_ark_main_site_origins(tmp_path):
    candidate = pwa.build(tmp_path)
    config = (candidate / "nginx.conf").read_text(encoding="utf-8")
    directive = config.split('add_header Content-Security-Policy "frame-ancestors ', 1)[1]
    assert set(directive.split('" always;', 1)[0].split()) == {
        "https://leshine.cloud",
        "https://www.leshine.cloud",
        "https://leshine.work",
        "https://www.leshine.work",
        "https://lan.leshine.cloud",
        "http://192.168.100.3:8001",
    }
