"""Bounded process-local JPEG cache. Call only between fresh authorization checks."""
from collections import OrderedDict
from concurrent.futures import Future
from threading import Lock

MAX_CACHE_BYTES = 16 * 1024 * 1024
_cache = OrderedDict()
_bytes = 0
_guard = Lock()
_pending = {}


def rendition(path, ticket, size, generate, *, verified=False):
    # materialize() has already verified cloud bytes. Local immutable-key assets
    # include filesystem identity, so replacements never reuse stale bytes.
    stat = path.stat()
    record = ticket.get('record')
    identity = (record['sha256'], record['file_size']) if record and verified else (
        stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    key = (str(path.resolve()), identity, ticket.get('version_id'), size)
    with _guard:
        cached = _cache.get(key)
        if cached is not None:
            _cache.move_to_end(key)
            return cached
        pending = _pending.get(key)
        should_generate = pending is None
        if should_generate:
            pending = _pending[key] = Future()

    # A caller for this exact rendition can join the existing encode. Neither
    # encoding nor waiting holds the cache lock or blocks unrelated keys.
    if not should_generate:
        return pending.result()
    try:
        content = generate()
        global _bytes
        if len(content) <= MAX_CACHE_BYTES:
            with _guard:
                while _cache and _bytes + len(content) > MAX_CACHE_BYTES:
                    _, old = _cache.popitem(last=False)
                    _bytes -= len(old)
                _cache[key] = content
                _bytes += len(content)
        pending.set_result(content)
        return content
    except BaseException as error:
        pending.set_exception(error)
        raise
    finally:
        with _guard:
            del _pending[key]
