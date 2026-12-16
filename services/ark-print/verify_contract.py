"""Local C# wire contract check. No sockets, physical printers, or live accounts."""
import base64
import contextlib
from io import BytesIO
import json
from secrets import token_hex
from pathlib import Path
import subprocess
import sys

import pytest
from reportlab.pdfgen.canvas import Canvas

root = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(root / "backend"), str(root / "backend/tests")]
import conftest
import test_invoice_shipping as flow
from app.core.config import get_settings
from app.invoice.models import Invoice


def check(carrier, program):
    engine = conftest.engine.__wrapped__()
    assert engine.dialect.name == "sqlite"
    with pytest.MonkeyPatch.context() as mp, contextlib.closing(flow.shipping.__wrapped__(engine, mp)) as fixture:
        client, sessions, _, _ = next(fixture)
        with sessions() as db:
            db.get(Invoice, 10).express_channel = carrier
            db.commit()
        for _ in range(2):
            flow.issue(client, flow.draft(client))
        cfg = get_settings()
        with subprocess.Popen([str(program), "integration"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True, encoding="ascii") as proc:
            try:
                for value in [carrier, cfg.PRINT_SERVER_KEY, getattr(cfg, "PRINT_" + carrier + "_KEY")]:
                    print(value, file=proc.stdin, flush=True)
                calls = []
                source_key, refs = None, []

                def source(action, **body):
                    reply = client.post("/api/print-assistant/" + action, json=body,
                                        headers={"Authorization": "Bearer " + source_key})
                    assert reply.status_code == 200, (action, reply.status_code)
                    return reply.json()["data"]


                while True:
                    line = proc.stdout.readline().strip()
                    if not line:
                        raise RuntimeError(f"Assistant exited after {calls}")
                    if line == "OK":
                        break
                    if line == "ISSUE":
                        flow.issue(client, flow.draft(client))
                        print("READY", file=proc.stdin, flush=True)
                        continue
                    if line == "SUBMIT":
                        mp.setattr(cfg, "SHIPPING_SANDBOX", True)
                        assert source("source") == {"channel": "QR1", "paused": False, "ready": True}
                        buf = BytesIO()
                        page = Canvas(buf, pagesize=(288, 432))
                        page.drawString(40, 160, "TEST QR")
                        page.showPage()
                        page.save()
                        refs.append(token_hex(16))
                        result = source("submit", reference=refs[-1], pdf=base64.b64encode(buf.getvalue()).decode())
                        assert result["status"] == "pending" and result["channel"] == "QR1"
                        print("READY", file=proc.stdin, flush=True)
                        continue
                    path, key, body = line.split(" ")
                    assert path.startswith("/api/print-assistant/")
                    calls.append(path.rsplit("/", 1)[1])
                    reply = client.post(path, headers={"Authorization": "Bearer " + key,
                        "Content-Type": "application/json"}, content=base64.b64decode(body))
                    request = json.loads(base64.b64decode(body))
                    if calls[-1] == "channel":
                        if request["code"] == "QR1" and request["create"]:
                            assert request["test_source"] is True
                        else:
                            assert "test_source" not in request
                    if calls[-1] == "rotate-source" and reply.status_code == 200:
                        source_key = reply.json()["data"]["submit_key"]
                    if calls[-1] == "claim" and reply.status_code == 200:
                        job = reply.json()["data"]["job"]
                        if job:
                            assert job.get("test_source", False) is (request["role"] == "QR1")
                    print(reply.status_code, base64.b64encode(reply.content).decode(), file=proc.stdin, flush=True)
                assert proc.wait(timeout=10) == 0
                assert set(calls) == {"status", "heartbeat", "claim", "finish", "cancel", "pause",
                                      "channels", "channel", "rotate", "rotate-source", "route"}
                assert [source("result", reference=ref)["status"] for ref in refs] == ["cancelled", "sent"]
                print(carrier, len(calls), "ASGI requests; 3 simulated prints on separate printers, 2 cancellations, QR1 in sandbox")
            finally:
                if proc.poll() is None:
                    proc.kill()
    engine.dispose()


if __name__ == "__main__":
    for role in ("DHL", "FEDEX"):
        check(role, Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else root / "tmp/ark-print-build/Check.exe")
