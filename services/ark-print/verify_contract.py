"""Local C# wire contract check. No sockets, physical printers, or live accounts."""
import base64
import contextlib
from pathlib import Path
import subprocess
import sys

import pytest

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
                    path, key, body = line.split(" ")
                    assert path.startswith("/api/print-assistant/")
                    calls.append(path.rsplit("/", 1)[1])
                    reply = client.post(path, headers={"Authorization": "Bearer " + key,
                        "Content-Type": "application/json"}, content=base64.b64decode(body))
                    print(reply.status_code, base64.b64encode(reply.content).decode(), file=proc.stdin, flush=True)
                assert proc.wait(timeout=10) == 0
                assert set(calls) == {"status", "heartbeat", "claim", "finish", "cancel", "pause",
                                      "channels", "channel", "rotate", "route"}
                print(carrier, len(calls), "ASGI requests; 2 synthetic jobs on separate printers completed and 1 cancelled")
            finally:
                if proc.poll() is None:
                    proc.kill()
    engine.dispose()


if __name__ == "__main__":
    for role in ("DHL", "FEDEX"):
        check(role, Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else root / "tmp/ark-print-build/Check.exe")
