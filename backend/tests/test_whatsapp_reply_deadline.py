"""Exercise real cancellation against a local synthetic slow-chunk server."""

import asyncio
from contextlib import asynccontextmanager
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from app.ai import http_client


def test_reply_total_deadline_stops_slow_drip_response(monkeypatch):
    disconnected = threading.Event()
    response_started = threading.Event()
    body = b'{"reply":"' + b'x' * 300 + b'"}'
    expiration = None

    @asynccontextmanager
    async def response_deadline(seconds):
        nonlocal expiration
        assert seconds == 2
        loop = asyncio.get_running_loop()
        # Let startup finish first. The real asyncio deadline fires as soon
        # as the test server starts the response. The initial timer bounds a hang.
        async with asyncio.timeout(15) as deadline:
            expiration = lambda: loop.call_soon_threadsafe(deadline.reschedule, loop.time())
            yield

    monkeypatch.setattr(http_client, "asyncio", SimpleNamespace(run=asyncio.run, timeout=response_deadline))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            return

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body[:1])
                self.wfile.flush()
                response_started.set()
                if expiration is not None:
                    expiration()
                for byte in body[1:]:
                    time.sleep(0.04)
                    self.wfile.write(bytes([byte]))
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                disconnected.set()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with pytest.raises(TimeoutError):
            http_client.post_json(f"http://127.0.0.1:{server.server_port}", headers={}, body={"synthetic": True},
                                  timeout_sec=2, enforce_total_timeout=True)
        assert response_started.is_set(), "test must exercise an in-flight response, not only client initialization"
        assert disconnected.wait(10), "deadline must close the transport, not leave it consuming chunks"
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
