"""One private DingTalk work notice per office certificate, based on live TLS."""
import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import re
import socket
import ssl
import sys
import time
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import hashes

ROOT = Path(__file__).resolve().parent
DOMAIN = "lan.leshine.cloud"
BEIJING = timezone(timedelta(hours=8))


def active_certificate():
    context = ssl.create_default_context()
    try:
        with socket.create_connection(("192.168.100.3", 443), timeout=10) as sock:
            with context.wrap_socket(sock, server_hostname=DOMAIN) as tls:
                return x509.load_der_x509_certificate(tls.getpeercert(binary_form=True))
    except ssl.SSLCertVerificationError as error:
        if error.verify_code != 10:  # X509_V_ERR_CERT_HAS_EXPIRED
            raise
        cert = x509.load_pem_x509_certificate((ROOT / "certs/fullchain.pem").read_bytes())
        if cert.not_valid_after_utc.timestamp() > time.time():
            raise
        return cert


def save(path, state):
    tmp = path.with_name(path.name + "." + uuid4().hex)
    try:
        tmp.write_text(json.dumps(state), encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def message(expiry, now):
    when = expiry.strftime("%Y-%m-%d %H:%M:%S")
    timing = "已于" if now >= expiry else "将于"
    title = "办公室扫码页证书续期提醒"
    text = (f"### {title}\n\n[出库扫码页](https://{DOMAIN}/shipping/scan) 的证书"
            f"{timing}北京时间 **{when}** 到期。\n\n"
            "请安排续签 lan.leshine.cloud 证书。证书过期会影响手机扫码。"
            "续签后，办公室服务器会自动检查并更新证书。")
    return title, text


def evaluate(root, cert, now, recipient, send, check=False):
    expiry = cert.not_valid_after_utc.astimezone(BEIJING)
    due = expiry - timedelta(days=7)
    fingerprint = cert.fingerprint(hashes.SHA256()).hex()
    receipt = root / "reminder-receipt.json"
    previous = json.loads(receipt.read_bytes()) if receipt.exists() else {}
    result = dict(checked_at=now.isoformat(), expires_at=expiry.isoformat(),
                  due_at=due.isoformat(), fingerprint=fingerprint)
    if now < due:
        return dict(result, status="not_due")
    if previous.get("fingerprint") == fingerprint and previous.get("status") != "rejected":
        return dict(result, status=previous["status"])
    if check:
        return dict(result, status="due")
    save(receipt, dict(result, status="pending"))
    status, task = send(recipient, *message(expiry, now))
    if status == "unconfigured":
        status = "rejected"
    save(receipt, dict(result, status=status, task_id=task))
    return dict(result, status=status)


def main(check):
    logging.disable(logging.CRITICAL)
    sys.path.insert(0, "D:/commission-system/backend")
    from app.dingtalk.work_notify import WorkNotifier, worknotice_configured
    from app.dingtalk.client import get_dingtalk_client

    recipient = (ROOT / "reminder-recipient.txt").read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[0-9]{10,32}", recipient) or not worknotice_configured():
        raise ValueError("Missing single recipient or work notification configuration")
    if check:
        if not asyncio.run(get_dingtalk_client().get_access_token()):
            raise RuntimeError("DingTalk authentication failed")

    def send(user_id, title, text):
        return asyncio.run(WorkNotifier().send_with_receipt(
            user_id, title, text, retry_definite_failures=True))

    result = evaluate(ROOT, active_certificate(), datetime.fromtimestamp(time.time(), BEIJING),
                      recipient, send, check)
    print(json.dumps(result))
    if not check:
        save(ROOT / "reminder-status.json", result)
    return int(result["status"] not in ("not_due", "accepted", "due"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check authentication and timing without sending")
    try:
        sys.exit(main(parser.parse_args().check))
    except Exception as exc:
        print("Certificate reminder failed:", type(exc).__name__, flush=True)
        sys.exit(1)
