import hashlib
import json
from pathlib import Path
import re
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_shipping_calculator_pwa as pwa


def test_candidate_packages_shared_assets_under_an_unlisted_path(tmp_path):
    candidate = pwa.build("calculator.example.test", tmp_path)
    metadata = json.loads((candidate / "manifest.json").read_bytes())
    site = candidate / "site"
    app = site / metadata["path"].strip("/")

    assert re.fullmatch(r"/q-[0-9a-f]{24}/", metadata["path"])
    assert not (site / "index.html").exists()
    assert set(metadata["files"]) == {p.relative_to(site).as_posix() for p in site.rglob("*") if p.is_file()}
    for filename, digest in metadata["files"].items():
        assert hashlib.sha256((site / filename).read_bytes()).hexdigest() == digest
    for source in pwa.ASSETS.glob("*.js"):
        assert (app / source.name).read_bytes() == source.read_bytes()

    index = (app / "index.html").read_text(encoding="utf-8")
    assert 'name="robots" content="noindex, nofollow, noarchive"' in index
    assert '<script src="register.js" defer></script>' in index
    assert (site / "robots.txt").read_bytes() == b"User-agent: *\nDisallow: /\n"
    config = (candidate / "nginx.conf").read_text(encoding="utf-8")
    assert 'add_header X-Robots-Tag "noindex, nofollow, noarchive" always;' in config
    assert f'location {metadata["path"]} {{' in config
    assert "location / { return 404; }" in config
    assert metadata["release"] in (app / "sw.js").read_text(encoding="utf-8")
    assert pwa.build("calculator.example.test", tmp_path) == candidate


def test_rate_change_bumps_offline_release(tmp_path, monkeypatch):
    source = tmp_path / "shared"
    source.mkdir()
    for original in pwa.ASSETS.iterdir():
        (source / original.name).write_bytes(original.read_bytes())
    monkeypatch.setattr(pwa, "ASSETS", source)
    output = tmp_path / "candidates"
    initial = pwa.build("calculator.example.test", output)
    rates = source / "rates.js"
    rates.write_bytes(rates.read_bytes() + b"\n// updated rate edition\n")

    updated = pwa.build("calculator.example.test", output)
    assert initial != updated
    updated_worker = updated / "site" / pwa.APP_PATH / "sw.js"
    assert updated.name in updated_worker.read_text(encoding="utf-8")


def test_host_does_not_accept_nginx_directives(tmp_path):
    with pytest.raises(ValueError, match="hostname"):
        pwa.build("example.test; include other.conf", tmp_path)
