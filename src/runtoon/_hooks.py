"""Puts the recording into httpx2, httpx, aiohttp, requests and boto3 when the program loads them.

Most AI packages use httpx or httpx2. Google's uses aiohttp for async calls when that is installed, many first programs
use requests, and boto3 is Amazon's. A hook stays in place once it is set, and passes calls on when nothing is recorded.
"""

from __future__ import annotations

import contextlib
import functools
import importlib.util
import io
import json
import sys
import threading
from contextvars import ContextVar
from dataclasses import dataclass, field
from types import ModuleType, SimpleNamespace
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

from . import _record, _wire
from ._record import Watch

_MAX_KEEP = 50_000_000  # bytes of one answer that are kept while it streams in
_inside: ContextVar[bool] = ContextVar("inside", default=False)  # in an httpx call, which can use aiohttp underneath


@dataclass
class Request:
    """What the recorder reads from a request, in the form that httpx has."""

    method: str
    url: Any
    content: bytes
    headers: dict[str, str] = field(default_factory=dict)


class Copy:
    """What has come in of an answer that is streamed. The program gets each piece at once."""

    def __init__(self, watch: Watch, status: int, kind: str) -> None:
        self.watch, self.status, self.kind = watch, status, kind
        self.chunks: list[bytes] = []
        self.size = 0

    def keep(self, chunk: Any) -> Any:
        self.size += len(chunk)
        if self.size <= _MAX_KEEP:
            self.chunks.append(chunk.encode() if isinstance(chunk, str) else chunk)
        return chunk

    def finish(self) -> None:
        if self.watch.call.end is None:
            self.watch.answered(self.status, self.kind, self.whole())

    def whole(self) -> bytes:
        return b"".join(self.chunks)


# httpx and httpx2


class _Packed(Copy):
    """httpx gives the pieces as they were sent, which can be compressed."""

    def __init__(self, watch: Watch, mod: ModuleType, response: Any) -> None:
        super().__init__(watch, response.status_code, response.headers.get("content-type", ""))
        self.unpack = lambda raw: mod.Response(200, headers={k: v for k, v in response.headers.items() if k.lower() == "content-encoding"}, content=raw).content

    def whole(self) -> bytes:
        try:
            return bytes(self.unpack(super().whole()))
        except Exception:
            return b""


def _tee_httpx(mod: ModuleType, response: Any, watch: Watch, is_async: bool) -> None:
    inner, copy = response.stream, _Packed(watch, mod, response)

    if is_async:

        class AsyncTee(mod.AsyncByteStream):  # type: ignore[name-defined, misc]
            async def __aiter__(self) -> Any:
                try:
                    async for chunk in inner:
                        yield copy.keep(chunk)
                except Exception as e:
                    watch.failed(e)
                    raise
                copy.finish()

            async def aclose(self) -> None:
                await inner.aclose()
                copy.finish()

        response.stream = AsyncTee()
    else:

        class Tee(mod.SyncByteStream):  # type: ignore[name-defined, misc]
            def __iter__(self) -> Any:
                try:
                    for chunk in inner:
                        yield copy.keep(chunk)
                except Exception as e:
                    watch.failed(e)
                    raise
                copy.finish()

            def close(self) -> None:
                inner.close()
                copy.finish()

        response.stream = Tee()


def _wrap_sync(mod: ModuleType, original: Any) -> Any:
    @functools.wraps(original)
    def send(self: Any, request: Any, *, stream: bool = False, **kw: Any) -> Any:
        watch = _record.open_call(request)
        if watch is None:
            return original(self, request, stream=stream, **kw)
        try:
            response = original(self, request, stream=stream, **kw)
            if stream and response.status_code < 400:
                _tee_httpx(mod, response, watch, False)
                return response
            response.read()
        except Exception as e:
            watch.failed(e)
            raise
        watch.answered(response.status_code, response.headers.get("content-type", ""), response.content)
        return response

    return send


def _wrap_async(mod: ModuleType, original: Any) -> Any:
    @functools.wraps(original)
    async def send(self: Any, request: Any, *, stream: bool = False, **kw: Any) -> Any:
        watch = _record.open_call(request)
        if watch is None:
            return await original(self, request, stream=stream, **kw)
        token = _inside.set(True)
        try:
            response = await original(self, request, stream=stream, **kw)
            if stream and response.status_code < 400:
                _tee_httpx(mod, response, watch, True)
                return response
            await response.aread()
        except Exception as e:
            watch.failed(e)
            raise
        finally:
            _inside.reset(token)
        watch.answered(response.status_code, response.headers.get("content-type", ""), response.content)
        return response

    return send


# aiohttp


def _aiohttp_request(session: Any, method: str, url: Any, options: dict[str, Any]) -> Request | None:
    data = options.get("data")
    if method.upper() != "POST" or not isinstance(data, (str, bytes, type(None))):
        return None
    full = session._build_url(url)
    if not _wire.is_model_path(full.path):
        return None
    if data is None:
        data = json.dumps(options.get("json"))
    headers = {str(k).lower(): str(v) for k, v in [*session.headers.items(), *dict(options.get("headers") or {}).items()]}
    more = options.get("params")
    params = {**full.query, **(more if isinstance(more, dict) else {})}
    return Request("POST", SimpleNamespace(path=full.path, params=params), data.encode() if isinstance(data, str) else data, headers)


def _tee_aiohttp(mod: ModuleType, response: Any, watch: Watch) -> None:
    inner, copy = response.content, Copy(watch, response.status, response.headers.get("content-type", ""))

    def keep(chunk: bytes) -> bytes:
        copy.keep(chunk)
        if inner.at_eof():
            copy.finish()
        return chunk

    async def watched(read: Any) -> bytes:
        try:
            return keep(await read)
        except Exception as e:
            watch.failed(e)
            raise

    class Tee(mod.StreamReader):  # type: ignore[name-defined, misc]
        """The same reader. What it doesn't have itself is looked up in the real one."""

        def __init__(self) -> None: ...

        def __getattr__(self, name: str) -> Any:
            return getattr(inner, name)

        def at_eof(self) -> bool:
            return bool(inner.at_eof())

        def set_exception(self, *args: Any, **kw: Any) -> None:
            inner.set_exception(*args, **kw)

        async def read(self, n: int = -1) -> bytes:
            return await watched(inner.read(n))

        async def readany(self) -> bytes:
            return await watched(inner.readany())

        async def readline(self, **kw: Any) -> bytes:
            return await watched(inner.readline(**kw))

        async def readuntil(self, separator: bytes = b"\n", **kw: Any) -> bytes:
            return await watched(inner.readuntil(separator, **kw))

        async def readexactly(self, n: int) -> bytes:
            return await watched(inner.readexactly(n))

        async def readchunk(self) -> tuple[bytes, bool]:
            chunk, end = await inner.readchunk()
            return keep(chunk), end

        def read_nowait(self, n: int = -1) -> bytes:
            return keep(inner.read_nowait(n))

    def closing(close: Any) -> Any:
        @functools.wraps(close)
        def closed(*args: Any) -> Any:
            copy.finish()
            return close(*args)

        return closed

    response.content = Tee()
    response.close, response.release = closing(response.close), closing(response.release)


def _wrap_aiohttp(mod: ModuleType, original: Any) -> Any:
    @functools.wraps(original)
    async def request(self: Any, method: str, url: Any, **kw: Any) -> Any:
        watch = None
        if _record.current and not _inside.get():
            with contextlib.suppress(Exception):
                seen = _aiohttp_request(self, method, url, kw)
                watch = _record.open_call(seen) if seen else None
        if watch is None:
            return await original(self, method, url, **kw)
        try:
            response = await original(self, method, url, **kw)
            if response.status < 400 and watch.streamed:
                _tee_aiohttp(mod, response, watch)
                return response
            raw = await response.read()
        except Exception as e:
            watch.failed(e)
            raise
        watch.answered(response.status, response.headers.get("content-type", ""), raw)
        return response

    return request


# requests


def _split(url: str, body: Any, headers: Any) -> Request:
    where = urlsplit(url)
    body = body or b""
    return Request("POST", SimpleNamespace(path=unquote(where.path), params=dict(parse_qsl(where.query))), body.encode() if isinstance(body, str) else body, {str(k).lower(): v.decode() if isinstance(v, bytes) else str(v) for k, v in headers.items()})


def _tee_requests(response: Any, watch: Watch) -> None:
    inner, copy = response.iter_content, Copy(watch, response.status_code, response.headers.get("content-type", ""))

    def iter_content(*args: Any, **kw: Any) -> Any:
        try:
            for chunk in inner(*args, **kw):
                yield copy.keep(chunk)
        except Exception as e:
            watch.failed(e)
            raise
        finally:
            copy.finish()

    response.iter_content = iter_content


def _wrap_requests(mod: ModuleType, original: Any) -> Any:
    @functools.wraps(original)
    def send(self: Any, request: Any, **kw: Any) -> Any:
        watch = None
        if _record.current and request.method == "POST":
            with contextlib.suppress(Exception):
                watch = _record.open_call(_split(request.url, request.body, request.headers))
        if watch is None:
            return original(self, request, **kw)
        try:
            response = original(self, request, **kw)
            if kw.get("stream") and response.status_code < 400:
                _tee_requests(response, watch)
                return response
            raw = response.content
        except Exception as e:
            watch.failed(e)
            raise
        watch.answered(response.status_code, response.headers.get("content-type", ""), raw)
        return response

    return send


# boto3, which makes its calls with botocore


class _Body:
    """The part of Amazon's answer that is read later."""

    def __init__(self, inner: Any, copy: Copy) -> None:
        self._inner, self._copy = inner, copy

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def stream(self, *args: Any, **kw: Any) -> Any:
        try:
            for chunk in self._inner.stream(*args, **kw):
                yield self._copy.keep(chunk)
        except Exception as e:
            self._copy.watch.failed(e)
            raise
        self._copy.finish()

    def read(self, *args: Any, **kw: Any) -> bytes:
        try:
            chunk = self._copy.keep(self._inner.read(*args, **kw))
        except Exception as e:
            self._copy.watch.failed(e)
            raise
        if not chunk or not args or args[0] is None:
            self._copy.finish()
        return bytes(chunk)

    def close(self) -> None:
        self._copy.finish()
        self._inner.close()


def _wrap_botocore(mod: ModuleType, original: Any) -> Any:
    @functools.wraps(original)
    def send(self: Any, request: Any) -> Any:
        watch = None
        if _record.current and request.method == "POST":
            with contextlib.suppress(Exception):
                watch = _record.open_call(_split(request.url, request.body, request.headers))
        if watch is None:
            return original(self, request)
        try:
            response = original(self, request)
            status, kind = response.status_code, response.headers.get("content-type", "")
            if status < 400 and "eventstream" in kind:
                response.raw = _Body(response.raw, Copy(watch, status, kind))
                return response
            raw = response.content
        except Exception as e:
            watch.failed(e)
            raise
        from urllib3 import HTTPResponse

        response.raw = HTTPResponse(io.BytesIO(raw), preload_content=False)  # botocore can read it once more
        watch.answered(status, kind, raw)
        return response

    return send


# Putting the hooks in

_HTTPX = (("Client", "send", _wrap_sync), ("AsyncClient", "send", _wrap_async))
_HOOKS: dict[str, tuple[tuple[str, str, Any], ...]] = {
    "httpx2": _HTTPX,
    "httpx": _HTTPX,
    "aiohttp": (("ClientSession", "_request", _wrap_aiohttp),),
    "requests": (("Session", "send", _wrap_requests),),
    "botocore.httpsession": (("URLLib3Session", "send", _wrap_botocore),),
}
_done: set[str] = set()


def _hook(mod: ModuleType) -> None:
    if mod.__name__ in _done:
        return
    _done.add(mod.__name__)
    for name, method, wrap in _HOOKS[mod.__name__]:
        cls = getattr(mod, name, None)
        if cls is not None and hasattr(cls, method):
            setattr(cls, method, wrap(mod, getattr(cls, method)))


class _Late(threading.local):
    """Waits until the program loads one of them. Loading them here would slow down every program that never does.
    Two threads can each load one at the same moment, so each has its own `busy`."""

    busy = False

    def find_spec(self, name: str, path: Any = None, target: Any = None) -> Any:
        if name not in _HOOKS or name in _done or self.busy:
            return None
        self.busy = True
        try:
            spec = importlib.util.find_spec(name)
        finally:
            self.busy = False
        if spec and spec.loader:
            load = spec.loader.exec_module

            def exec_module(mod: ModuleType) -> None:
                load(mod)
                _hook(mod)

            with contextlib.suppress(AttributeError):  # an unusual loader that takes no changes
                spec.loader.exec_module = exec_module  # type: ignore[method-assign]
        return spec


_late = _Late()


def install() -> bool:
    """Returns False if none of them is installed, so there is nothing to record."""
    for name in _HOOKS:
        if name in sys.modules:
            _hook(sys.modules[name])
    if _late not in sys.meta_path:
        sys.meta_path.insert(0, _late)  # type: ignore[arg-type]
    return can_record()


def can_record() -> bool:
    return any(name in sys.modules or importlib.util.find_spec(name.partition(".")[0]) for name in _HOOKS)
