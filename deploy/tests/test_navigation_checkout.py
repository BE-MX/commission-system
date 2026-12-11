"""Keep release checkout bytes compatible with the frontend navigation generator."""

from pathlib import Path
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize('name', ['navigation_access_manifest.json', 'navigation_config_catalog.json'])
def test_generated_navigation_checks_out_as_lf_with_autocrlf(tmp_path, name):
    path = f'backend/app/system/{name}'
    subprocess.run(
        ['git', '-c', 'core.autocrlf=true', 'checkout-index', f'--prefix={tmp_path.as_posix()}/', '--', path],
        cwd=ROOT, check=True,
    )
    source = subprocess.check_output(['git', 'show', f':{path}'], cwd=ROOT)
    checked_out = (tmp_path / path).read_bytes()
    assert b'\r' not in source, f'{path} must be committed with LF line endings'
    assert checked_out == source, f'Pin {path} to LF in .gitattributes to match the build output'
