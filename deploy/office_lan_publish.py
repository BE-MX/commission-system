"""Export only the LAN public certificate chain from the Beijing Certbot lineage."""
import hashlib
import os
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile

from cryptography import x509
from cryptography.hazmat.primitives import serialization

DOMAIN = "lan.leshine.cloud"
LINEAGE = Path("/etc/letsencrypt/live") / DOMAIN
TARGET = Path("/var/www/letsencrypt/.well-known/acme-challenge/office-lan-fullchain.pem")
PUBLIC_KEY_SHA256 = "0be78439f23ad60bde4b6a4f834f24d4b9b49f74e7630c1620a9ad35bbee4cdb"


def checked_chain(data):
    certs = x509.load_pem_x509_certificates(data)
    pem = b"".join(c.public_bytes(serialization.Encoding.PEM) for c in certs)
    if len(certs) < 2 or pem.strip() != data.strip():
        raise ValueError("Unexpected certificate chain contents")
    leaf = certs[0]
    names = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    if list(names) != [x509.DNSName(DOMAIN)]:
        raise ValueError("Unexpected certificate names")
    public_key = leaf.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    if hashlib.sha256(public_key).hexdigest() != PUBLIC_KEY_SHA256:
        raise ValueError("Office public key changed, check Certbot reuse_key")
    subprocess.run(["/usr/bin/openssl", "verify", "-purpose", "sslserver", "-verify_hostname",
                    DOMAIN, "-untrusted", str(LINEAGE / "chain.pem")],
                   input=leaf.public_bytes(serialization.Encoding.PEM), check=True, timeout=15)
    return pem


def publish():
    pem = checked_chain((LINEAGE / "fullchain.pem").read_bytes())
    if TARGET.is_symlink() or TARGET.parent.resolve() != TARGET.parent:
        raise RuntimeError("Unexpected public directory or link")
    if not TARGET.exists() or TARGET.read_bytes() != pem:
        with NamedTemporaryFile(dir=TARGET.parent, delete=False) as out:
            tmp = Path(out.name)
            out.write(pem)
        try:
            tmp.chmod(0o644)
            os.replace(tmp, TARGET)
        finally:
            tmp.unlink(missing_ok=True)
    if TARGET.read_bytes() != pem:
        raise RuntimeError("Published chain differs from Certbot")
    print("LAN chain SHA256", hashlib.sha256(pem).hexdigest(), flush=True)
    subprocess.run(["/usr/bin/openssl", "x509", "-checkend", str(14 * 86400), "-noout"],
                   input=pem, check=True, timeout=15)


if __name__ == "__main__":
    publish()
