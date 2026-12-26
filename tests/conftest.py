"""A stand-in model service on this machine. Nothing here talks to a real provider."""

import gzip
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import runtoon


class Service:
    """Answers each request with the next (status, content type, body), or with whatever `answer(request body)` gives."""

    def __init__(self):
        self.replies, self.requests, self.answer, self.delay = [], [], None, 0.0
        service = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)))
                service.requests.append((self.path, body))
                time.sleep(service.delay)
                status, kind, out = service.answer(body) if service.answer else service.replies.pop(0)
                raw = out if isinstance(out, bytes) else json.dumps(out).encode()
                self.send_response(status)
                self.send_header("content-type", kind)
                if "gzip" in self.headers.get("accept-encoding", ""):
                    raw = gzip.compress(raw)
                    self.send_header("content-encoding", "gzip")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *a):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, args=(0.01,), daemon=True).start()


@pytest.fixture
def service():
    s = Service()
    yield s
    s.http.shutdown()
    s.http.server_close()


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name in ("RUNTOON", "CI", "DO_NOT_TRACK"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))  # never the real usage counts
    yield
    runtoon.stop()
