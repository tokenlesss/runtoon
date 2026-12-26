"""Records the model calls a program makes, whichever SDK or framework makes them. _hooks.py finds them."""

from __future__ import annotations

import atexit
import contextlib
import json
import signal
import sys
import threading
import time
import traceback
from collections.abc import Iterator
from typing import Any

from . import _usage, _wire
from ._keys import beginning, hide_keys, sent_keys
from ._run import Call, Run


class Watch:
    """One model call that is under way."""

    def __init__(self, run: Run, call: Call, kind: str, streamed: bool) -> None:
        self.run, self.call, self.kind, self.streamed = run, call, kind, streamed  # streamed: the program asked for a stream

    def answered(self, status: int, content_type: str, raw: bytes) -> None:
        now = time.monotonic()
        if status >= 400:
            self.run.fail(self.call, now, f"error {status}: {beginning(raw[:100_000].decode('utf-8', 'replace'), 4000, self.call.secrets)}")
            return
        streamed = "event-stream" in content_type or "eventstream" in content_type or (self.kind == "gemini" and raw.lstrip()[:1] == b"[")
        self.run.answer(self.call, now, _wire.read_reply(self.kind, raw, streamed))

    def failed(self, error: BaseException) -> None:
        self.run.fail(self.call, time.monotonic(), hide_keys(f"{type(error).__name__}: {error}", self.call.secrets))


def open_call(request: Any) -> Watch | None:
    """Called before every HTTP request. Returns None for anything that isn't a model call."""
    run = current
    if run is None or request.method != "POST":
        return None
    try:
        path = request.url.path
        if not _wire.is_model_path(path):
            return None
        body = json.loads(request.content)
        kind = _wire.api_kind(path, body)
        if kind is None:
            return None
        streamed, body = _wire.is_stream(kind, path, body), _wire.from_amazon(path, body)
        asked, results = _wire.read_request(kind, body)
        secrets = sent_keys(request.headers, request.url.params, body)
        call = run.ask(time.monotonic(), asked, results, secrets)
        call.reply.model = _wire.request_model(path, body)
        run.seen_error = _shown_error()
        used(run, kind)
        return Watch(run, call, kind, streamed)
    except Exception:
        return None  # never break the program because a request couldn't be read


def used(run: Run, kind: str) -> None:
    """For the usage counts, which are off unless the person turned them on. Each thing counts once, and at once: a program
    that is stopped by a signal never reaches its end."""
    with run.lock:
        new = {} if run.used else {"runs": 1, **run.options}
        if kind not in run.used:
            new[kind] = 1
        run.used.add(kind)
    if new:
        _usage.count(new)
        on_use()


on_use: Any = lambda: None  # `runtoon run` wants to know when a program asks a model
current: Run | None = None
_finish: Any = None
_old_hook: Any = None


def _broke(run: Run, error: BaseException) -> None:
    run.ending = "cut" if isinstance(error, KeyboardInterrupt) else "crashed"
    with contextlib.suppress(Exception):  # an error that can't be turned into text
        run.why = "".join(traceback.format_exception(error))


def _on_crash(kind: type[BaseException], error: BaseException, trace: Any) -> None:
    if current:
        _broke(current, error)
    _old_hook(kind, error, trace)


def _shown_error() -> BaseException | None:
    """In a notebook or at Python's prompt, an error ends a cell and not the program. Python keeps the last one here."""
    return getattr(sys, "last_value", None)


def begin(finish: Any, options: dict[str, int]) -> None:
    global current, _finish, _old_hook
    if _finish is None:
        atexit.register(lambda: _finish())
        _old_hook, sys.excepthook = sys.excepthook, _on_crash
    run = Run()
    run.options = options
    _finish, current = finish, run


def end() -> Run | None:
    global current
    run, current = current, None
    if run:
        with run.lock:
            run.closed = True
        error = _shown_error()
        if error is not None and error is not run.seen_error and run.calls and not run.ending:
            _broke(run, error)
    return run


@contextlib.contextmanager
def undisturbed() -> Iterator[None]:
    """A signal that comes while the files are written waits until they are whole. Ctrl-C reaches a server and its workers
    at the same moment, and then the server also ends its workers itself."""
    came: list[int] = []
    before = {}
    if threading.current_thread() is threading.main_thread():
        for s in (signal.SIGINT, signal.SIGTERM):
            if signal.getsignal(s) is not None:  # None: it was set by something other than Python, and couldn't be put back
                before[s] = signal.signal(s, lambda number, _: came.append(number))
    try:
        yield
    finally:
        for s, handler in before.items():
            signal.signal(s, handler)
        for number in dict.fromkeys(came):
            signal.raise_signal(number)
