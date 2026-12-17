"""Refresh the office Caddy certificate. --check never writes or restarts."""
import argparse
from datetime import datetime, timedelta, timezone
import http.client
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import time
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.x509.verification import PolicyBuilder, Store

ROOT = Path(__file__).resolve().parent
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT / 'deployer/deploy'))
    import office_lan_https as h
else:
    from deploy import office_lan_https as h

ADDRESS = '192.168.100.3'
LIMIT = 65536
RESOURCE = '/.well-known/acme-challenge/office-lan-fullchain.pem'


def fetch():
    # Direct connection, no redirect or proxy handlers. The bytes are untrusted.
    connection = http.client.HTTPConnection('leshine.cloud', timeout=15)
    try:
        connection.request('GET', RESOURCE)
        with connection.getresponse() as response:
            if response.status != 200:
                raise RuntimeError(f'Certificate download returned HTTP {response.status}')
            data = response.read(LIMIT + 1)
            if len(data) > LIMIT:
                raise ValueError('Certificate response exceeds size limit')
            return data
    finally:
        connection.close()


def system_store():
    roots = []
    for der in ssl.create_default_context().get_ca_certs(binary_form=True):
        try:
            roots.append(x509.load_der_x509_certificate(der))
        except ValueError:
            # Legacy roots unsupported by cryptography cannot establish trust.
            continue
    return Store(roots)


def authenticate(data, key_file):
    chain = x509.load_pem_x509_certificates(data)
    canonical = b''.join(cert.public_bytes(serialization.Encoding.PEM) for cert in chain)
    if data.replace(b'\r\n', b'\n').strip() != canonical.strip():
        raise ValueError('Expected only canonical PEM certificates')
    leaf = chain[0]
    name = x509.DNSName(h.DOMAIN)
    if list(leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value) != [name]:
        raise ValueError('Unexpected subject alternative names')
    key = serialization.load_pem_private_key(key_file.read_bytes(), password=None)
    if key.public_key() != leaf.public_key():
        raise ValueError('Certificate key mismatch')
    verifier = PolicyBuilder().store(system_store()).build_server_verifier(name)
    verified = verifier.verify(leaf, chain[1:])
    if verified[:len(chain)] != chain:
        raise ValueError('Unrelated or out-of-order certificates')
    return leaf


def atomic_write(path, data):
    temp = path.with_name(path.name + '.' + uuid4().hex)
    try:
        with temp.open('xb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def owned_service(directory):
    import winreg
    config = directory / 'Caddyfile'
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                        rf'SYSTEM\CurrentControlSet\Services\{h.SERVICE}\Parameters') as key:
        application = winreg.QueryValueEx(key, 'Application')[0]
        working = winreg.QueryValueEx(key, 'AppDirectory')[0]
        parameters = winreg.QueryValueEx(key, 'AppParameters')[0]
    if (Path(application).resolve() != directory / 'caddy.exe'
            or Path(working).resolve() != directory
            or parameters.replace('"', '') != f'run --config {config} --adapter caddyfile'
            or config.read_text(encoding='utf-8') != h.configuration(ADDRESS, directory)):
        raise RuntimeError('Office HTTPS service configuration has drifted')


def restart(directory):
    shell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    subprocess.run([str(shell), '-NoProfile', '-NonInteractive', '-Command',
                    f'Restart-Service -Name {h.SERVICE} -ErrorAction Stop'], check=True, timeout=60)
    for attempt in range(10):
        try:
            h.verify(ADDRESS, directory)
            return
        except (OSError, RuntimeError):
            if attempt == 9:
                raise
            time.sleep(1)


def renew(directory, check):
    marker = directory / 'installed.json'
    record = json.loads(marker.read_text(encoding='utf-8-sig'))
    expected = {'domain': h.DOMAIN, 'address': ADDRESS, 'version': h.VERSION}
    if any(record.get(k) != v for k, v in expected.items()):
        raise RuntimeError('Unexpected HTTPS installation')
    owned_service(directory)
    path = directory / 'certs/fullchain.pem'
    original = path.read_bytes()
    current = x509.load_pem_x509_certificate(original)
    data = fetch()
    candidate = authenticate(data, path.with_name('privkey.pem'))
    expiry = candidate.not_valid_after_utc
    if candidate != current and expiry <= current.not_valid_after_utc:
        raise ValueError('Certificate does not extend validity')
    if check or candidate == current:
        h.verify(ADDRESS, directory)
        status = 'unchanged' if candidate == current else 'available'
        active = current.not_valid_after_utc
    else:
        atomic_write(path.with_name('fullchain.previous.pem'), original)
        atomic_write(path, data)
        restarting = False
        try:
            h.run(directory / 'caddy.exe', 'validate', '--config', directory / 'Caddyfile',
                  '--adapter', 'caddyfile')
            restarting = True
            restart(directory)
            record['expires_at'] = expiry.isoformat()
            atomic_write(marker, json.dumps(record).encode())
        except Exception:
            atomic_write(path, original)
            if restarting:
                restart(directory)
            raise
        active = expiry
        status = 'renewed'
    return {'status': status, 'expires_at': active.isoformat(), 'candidate_expires_at': expiry.isoformat()}


def alert():
    subprocess.run([str(Path(os.environ['SystemRoot']) / 'System32/eventcreate.exe'),
                    '/L', 'APPLICATION', '/T', 'ERROR', '/SO', 'ArkOfficeHttpsRenewal',
                    '/ID', '401', '/D', 'Office HTTPS renewal failed or expires within 14 days. '
                    'Check renewal-status.json for lan.leshine.cloud.'], check=True, timeout=15)


def main(check=False):
    try:
        result = renew(ROOT, check)
        expiry = datetime.fromisoformat(result['expires_at'])
        failed = expiry < datetime.now(timezone.utc) + timedelta(days=14)
        if failed:
            result['warning'] = 'Active certificate expires in less than 14 days'
    except Exception as exc:
        failed = True
        result = {'status': 'failed', 'error': f'{type(exc).__name__}: {str(exc)[:300]}'}
    result['checked_at'] = datetime.now(timezone(timedelta(hours=8))).isoformat()
    print(json.dumps(result))
    if not check:
        try:
            atomic_write(ROOT / 'renewal-status.json', json.dumps(result).encode())
        except OSError:
            alert()
            raise
        if failed:
            alert()
    return int(failed)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    sys.exit(main(parser.parse_args().check))
