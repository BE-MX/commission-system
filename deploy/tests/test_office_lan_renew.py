from datetime import datetime, timedelta, timezone
import json
from unittest.mock import Mock

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from deploy import office_lan_renew as r


@pytest.fixture
def office(tmp_path, monkeypatch):
    ca = ec.generate_private_key(ec.SECP256R1())
    key = ec.generate_private_key(ec.SECP256R1())
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Offline CA')])
    now = datetime.now(timezone.utc)
    base = (x509.CertificateBuilder().issuer_name(issuer).not_valid_before(now - timedelta(days=3))
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca.public_key()), False))
    root = (base.public_key(ca.public_key()).subject_name(issuer).serial_number(1)
            .not_valid_after(now + timedelta(days=365)).add_extension(x509.BasicConstraints(True, None), True)
            .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca.public_key()), False)
            .sign(ca, hashes.SHA256()))

    def issue(days=90, names=(r.h.DOMAIN,), private=key):
        leaf = (base.public_key(private.public_key()).subject_name(x509.Name([]))
                .serial_number(x509.random_serial_number()).not_valid_after(now + timedelta(days=days))
                .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names]), True)
                .sign(ca, hashes.SHA256()))
        return leaf.public_bytes(serialization.Encoding.PEM)

    certs = tmp_path / 'certs'
    certs.mkdir()
    (certs / 'privkey.pem').write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    (certs / 'fullchain.pem').write_bytes(issue(30))
    (tmp_path / 'installed.json').write_text(json.dumps({
        'domain': r.h.DOMAIN, 'address': r.ADDRESS, 'version': r.h.VERSION, 'expires_at': 'old'}))
    monkeypatch.setattr(r, 'ROOT', tmp_path)
    monkeypatch.setattr(r, 'system_store', lambda: r.Store([root]))
    monkeypatch.setattr(r, 'owned_service', Mock())
    monkeypatch.setattr(r, 'fetch', Mock(return_value=issue()))
    monkeypatch.setattr(r.h, 'verify', Mock())
    monkeypatch.setattr(r.h, 'run', Mock())
    monkeypatch.setattr(r.subprocess, 'run', Mock())
    monkeypatch.setattr(r, 'alert', Mock())
    return issue


def test_apply_once_then_verify_without_restart(office):
    path = r.ROOT / 'certs/fullchain.pem'
    old = path.read_bytes()
    key = path.with_name('privkey.pem').read_bytes()
    assert r.main(True) == 0
    assert path.read_bytes() == old
    assert not (r.ROOT / 'renewal-status.json').exists()
    r.subprocess.run.assert_not_called()
    assert r.main() == 0
    assert path.read_bytes() == r.fetch.return_value
    assert path.with_name('fullchain.previous.pem').read_bytes() == old
    assert path.with_name('privkey.pem').read_bytes() == key
    assert json.loads((r.ROOT / 'installed.json').read_text())['expires_at'] == r.h.validate_certificate(r.ROOT)
    assert r.main() == 0
    assert r.h.verify.call_count == 3
    r.subprocess.run.assert_called_once()
    assert 'Restart-Service -Name ArkOfficeHttps ' in r.subprocess.run.call_args.args[0][-1]


@pytest.mark.parametrize('stage', ['validate', 'verify'])
def test_restore_failed_update(office, stage):
    path = r.ROOT / 'certs/fullchain.pem'
    old = path.read_bytes()
    if stage == 'validate':
        r.h.run.side_effect = ValueError('Caddy validation failed')
    else:
        r.h.verify.side_effect = [ValueError('bad response'), None]
    assert r.main() == 1
    assert path.read_bytes() == old
    assert json.loads((r.ROOT / 'installed.json').read_text())['expires_at'] == 'old'
    assert r.subprocess.run.call_count == (2 if stage == 'verify' else 0)
    r.alert.assert_called_once()


def test_reject_invalid_candidates(office, monkeypatch):
    path = r.ROOT / 'certs/fullchain.pem'
    old = path.read_bytes()
    for candidate in [office(-1), office(5), office(30), office(names=(r.h.DOMAIN, 'example.org')),
                      office(private=ec.generate_private_key(ec.SECP256R1())),
                      office() + b'garbage', office() + office()]:
        r.fetch.return_value = candidate
        assert r.main() == 1
    r.fetch.return_value = office()
    monkeypatch.setattr(r, 'system_store', lambda: r.Store([x509.load_pem_x509_certificate(old)]))
    assert r.main() == 1
    assert path.read_bytes() == old
    r.subprocess.run.assert_not_called()


def test_warning_only_writes_in_apply_mode(office):
    r.fetch.return_value = office(13)
    (r.ROOT / 'certs/fullchain.pem').write_bytes(r.fetch.return_value)
    assert r.main(True) == 1
    r.alert.assert_not_called()
    assert r.main() == 1
    r.alert.assert_called_once()
    r.subprocess.run.assert_not_called()


@pytest.mark.parametrize('status', [302, 200])
def test_download_refuses_redirect_and_oversize(monkeypatch, status):
    connection = Mock()
    response = Mock(status=status)
    response.read.return_value = b'x' * (r.LIMIT + 1)
    from unittest.mock import MagicMock
    connection.getresponse.return_value = MagicMock()
    connection.getresponse.return_value.__enter__.return_value = response
    monkeypatch.setattr(r.http.client, 'HTTPConnection', Mock(return_value=connection))
    with pytest.raises((RuntimeError, ValueError)):
        r.fetch()
    connection.request.assert_called_once_with('GET', r.RESOURCE)
    connection.close.assert_called_once()

def test_status_uses_beijing_midnight_with_utc_host(office, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 14, 16, 0, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(r, 'datetime', Clock)
    monkeypatch.setattr(r, 'renew', Mock(return_value={
        'status': 'unchanged', 'expires_at': '2026-12-28T16:00:00+00:00'}))
    assert r.main() == 0
    assert json.loads((r.ROOT / 'renewal-status.json').read_text())['checked_at'] == '2026-12-15T00:00:00+08:00'
    r.alert.assert_not_called()
