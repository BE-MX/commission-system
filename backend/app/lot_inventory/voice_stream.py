"""A single push-to-talk turn. Nothing is persisted or put in an HTTP URL."""
import asyncio
import gzip
import json
import logging
import struct
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, WebSocket, WebSocketDisconnect
from fastapi.security import HTTPAuthorizationCredentials
from starlette.concurrency import run_in_threadpool

from app.auth.dependencies import get_current_user
from app.core.config import get_settings
from app.invoice.read_authority import current_user
from app.lot_inventory.stock import warehouse_for
from app.lot_inventory.voice_agent import hotwords

ENDPOINT = "wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_async"
MAX_AUDIO = 16_000 * 2 * 15
_active = {}
# An isolated deployment may delegate the provider connection to a local process.
local_gateway: Path | None = None
log = logging.getLogger(__name__)


def _failure(exc, code):
    # Provider messages can contain user data. Never include the raw exception.
    message = f"Warehouse voice unavailable ({type(exc).__name__}, close {code})"
    log.warning(message)
    print(message, flush=True)


def connect(*args, **kwargs):
    from websockets.asyncio.client import connect as open_socket
    return open_socket(*args, **kwargs)


def enabled():
    if local_gateway is not None:
        return local_gateway.is_socket()
    settings = get_settings()
    return bool(settings.LOT_VOICE_ENABLED and settings.LOT_VOICE_API_KEY.strip())


def _frame(kind, payload, *, final=False):
    data = gzip.compress(payload)
    return bytes((0x11, kind << 4 | (2 if final else 0), 0x11 if kind == 1 else 1, 0)) + struct.pack(">I", len(data)) + data


def _config(words):
    body = {
        "user": {"uid": uuid4().hex},
        "audio": {"format": "pcm", "codec": "raw", "rate": 16000, "bits": 16, "channel": 1},
        "request": {"model_name": "bigmodel", "enable_itn": True, "enable_punc": False,
                    "enable_nonstream": True, "enable_ddc": False, "result_type": "full", "show_utterances": True,
                    "corpus": {"context": json.dumps({"hotwords": [{"word": w} for w in words]}, ensure_ascii=False)}},
    }
    return _frame(1, json.dumps(body).encode())


def _decode(packet):
    if not isinstance(packet, bytes) or len(packet) < 8 or packet[1] >> 4 != 9:
        raise ValueError("ASR response error")
    flags = packet[1] & 15
    start = (packet[0] & 15) * 4 + (4 if flags & 1 else 0)
    if start + 4 > len(packet) or int.from_bytes(packet[start:start+4], "big") != len(packet) - start - 4:
        raise ValueError("Invalid ASR payload")
    data = packet[start+4:]
    if packet[2] & 15 == 1:
        data = gzip.decompress(data)
    result = json.loads(data).get("result") or {}
    return str(result.get("text") or "")[:200], bool(flags & 2)


def _authorize(db, intro, permissions):
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=intro["token"])
    user = get_current_user(credentials)
    try:
        current_user(db, user, *permissions)
        warehouse_for(db, int(intro["warehouse_id"]), lock=False)
        return int(user["sub"]), hotwords(db)
    finally:
        db.rollback()


async def _send_audio(ws, provider):
    total = 0
    while True:
        message = await ws.receive()
        if message["type"] == "websocket.disconnect":
            raise WebSocketDisconnect()
        if message.get("text") == "end" and total:
            await provider.send(_frame(2, b"", final=True))
            return
        chunk = message.get("bytes")
        if not chunk or len(chunk) > 16000 or len(chunk) % 2:
            raise ValueError("Invalid PCM")
        total += len(chunk)
        if total > MAX_AUDIO:
            raise ValueError("Audio too long")
        await provider.send(_frame(2, chunk))


async def _receive_text(ws, provider):
    async for packet in provider:
        text, final = _decode(packet)
        if final or text:
            await ws.send_json({"text": text, "final": final})
        if final:
            return
    raise ValueError("No final transcription")


def _provider():
    if local_gateway is not None:
        from websockets.asyncio.client import unix_connect
        return unix_connect(str(local_gateway), open_timeout=2, close_timeout=1, max_size=256_000)
    cfg = get_settings()
    headers = {"X-Api-Key": cfg.LOT_VOICE_API_KEY.strip(), "X-Api-Resource-Id": cfg.LOT_VOICE_RESOURCE,
               "X-Api-Request-Id": str(uuid4())}
    return connect(ENDPOINT, additional_headers=headers, open_timeout=4, close_timeout=1,
                   proxy=None, max_size=256_000)


async def _relay(ws, words):
    async with _provider() as provider:
        await provider.send(_config(words))
        sending = asyncio.create_task(_send_audio(ws, provider))
        receiving = asyncio.create_task(_receive_text(ws, provider))
        try:
            done, _ = await asyncio.wait((sending, receiving), return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
            if receiving not in done:
                await asyncio.wait_for(receiving, 2)
        finally:
            sending.cancel()
            receiving.cancel()
            await asyncio.gather(sending, receiving, return_exceptions=True)


async def stream(ws: WebSocket, db, permissions):
    origin = ws.headers.get("origin")
    scheme = "https" if ws.url.scheme == "wss" else "http"
    if not enabled() or origin != f"{scheme}://{ws.headers.get('host')}" or (
        scheme != "https" and ws.url.hostname not in ("127.0.0.1", "localhost")
    ):
        await ws.close(code=1008)
        return
    await ws.accept()
    try:
        intro = json.loads(await asyncio.wait_for(ws.receive_text(), 4))
        if not isinstance(intro, dict) or not isinstance(intro.get("token"), str):
            raise ValueError("Invalid start")
        actor, words = await run_in_threadpool(_authorize, db, intro, permissions)
    except WebSocketDisconnect:
        return
    except (HTTPException, KeyError, ValueError, TypeError, asyncio.TimeoutError) as exc:
        code = 4401 if isinstance(exc, HTTPException) and exc.status_code == 401 else 4403
        _failure(exc, code)
        await ws.close(code=code)
        return

    previous = _active.get(actor)
    if previous is None and len(_active) >= 12:
        await ws.close(code=1013)
        return
    task = asyncio.create_task(_relay(ws, words))
    _active[actor] = task
    if previous is not None:
        previous.cancel()
    try:
        await asyncio.wait_for(task, 20)
    except WebSocketDisconnect:
        return
    except asyncio.CancelledError:
        if _active.get(actor) is task:
            raise
        await ws.close(code=4001)
        return
    except Exception as exc:
        _failure(exc, 1011)
        await ws.close(code=1011)
        return
    finally:
        if _active.get(actor) is task:
            del _active[actor]
    await ws.close()
