"""Reject mixed routing/release scopes before any deployment dispatch."""
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize('other', [('--office-lan-https', 'missing-plan.json'),
                                   ('--receipt-routing-only',),
                                   ('--revision', 'a' * 40)])
def test_whatsapp_mixed_scope_rejected_before_dispatch(other, tmp_path):
    source = Path(__file__).resolve().parents[1] / 'publish.py'
    result = subprocess.run([sys.executable, '-X', 'utf8', str(source),
                             '--whatsapp-routing-only', '--prepare-only', '--include-singapore', *other],
                            cwd=tmp_path, capture_output=True, encoding='utf-8', timeout=10)
    assert result.returncode == 1
    assert 'WhatsApp routing only accepts' in result.stderr
