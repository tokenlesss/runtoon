"""runtoon video cartoon.svg: the same cartoon as a video file, for chat and social apps that don't take SVG.

A browser that is already on the computer does the filming: Chrome or one like it out of sight, or else the default
browser in a tab. This serves it one small page with the picture in it, and the page sends the finished film back here.
Only programs on this computer can reach that page, and only with its secret address.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path

from . import _can_show, _usage, _write_bytes

_PATIENCE = 90  # seconds without a sign of life from the browser
_MOST = 500_000_000  # bytes
_NAMES = ("cartoon.svg", "race.svg", "demo.svg")
_LENGTH = re.compile(r"\w+say\{animation:\w+say ([\d.]+)s infinite\}")
_PAGE = """<!doctype html><meta charset="utf-8"><title>runtoon</title>
<body style="font:18px system-ui;margin:3em"><p id="say">Making your video. Keep this tab open.</p>
<script>__FILM__
const job = __JOB__, send = (how, body) => fetch(location.pathname + how, { method: "POST", body });
(async () => {
  let last = 0;
  try {
    const video = await filmCartoon(job.svg, job.total, (part) => {
      if (performance.now() - last < 500) return;
      last = performance.now();
      document.getElementById("say").textContent = `Making your video: ${Math.round(100 * part)}%. Keep this tab open.`;
      send("/at", String(part)).catch(() => {});
    });
    await send("/done?" + video.type, video);
    document.getElementById("say").textContent = "Your video is ready. You can close this tab.";
  } catch (e) {
    await send("/broke", String(e?.message ?? e));
    document.getElementById("say").textContent = "This browser couldn't make the video.";
  }
})();
</script>"""


def find_browser() -> str | None:
    """Chrome, or a browser built from the same parts: only those can film without a window."""
    if sys.platform == "darwin":
        apps = ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium")
        places = [str(root / f"{a}.app/Contents/MacOS/{a}") for a in apps for root in (Path("/Applications"), Path.home() / "Applications")]
    elif sys.platform == "win32":
        apps = (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe", r"BraveSoftware\Brave-Browser\Application\brave.exe")
        places = [str(Path(os.environ[v]) / a) for a in apps for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA") if os.environ.get(v)]
    else:
        places = ["google-chrome", "google-chrome-stable", "microsoft-edge", "brave-browser", "chromium", "chromium-browser"]
    chosen = os.environ.get("RUNTOON_BROWSER")
    return next((found for p in ([chosen] if chosen else places) if (found := shutil.which(p))), None)


class _Studio(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, svg: str, total: float) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.secret = secrets.token_urlsafe(24)
        self.address = f"http://127.0.0.1:{self.server_port}/{self.secret}"
        job = json.dumps({"svg": svg, "total": total}).replace("<", "\\u003c")
        film = resources.files(__package__).joinpath("film.js").read_text("utf-8")
        self.page = _PAGE.replace("__FILM__", film).replace("__JOB__", job).encode()
        self.video, self.kind, self.broke = b"", "", ""
        self.part, self.heard, self.visited = 0.0, time.monotonic(), False
        self.over = threading.Event()


class _Handler(BaseHTTPRequestHandler):
    server: _Studio

    def log_message(self, *_: object) -> None:
        pass

    def _known(self, *what: str) -> str | None:
        path, _, kind = self.path.partition("?")
        secret, _, rest = path.removeprefix("/").partition("/")
        if secrets.compare_digest(secret.encode(), self.server.secret.encode()) and rest in what:
            return rest or kind
        self.send_error(404)
        return None

    def do_GET(self) -> None:
        if self._known("") is not None:
            self.server.visited, self.server.heard = True, time.monotonic()
            self._answer(self.server.page)

    def do_POST(self) -> None:
        studio, what = self.server, self._known("at", "done", "broke")
        if what is None:
            return
        size = int(self.headers.get("Content-Length") or 0)
        if not 0 <= size <= _MOST:
            self.send_error(413)
            return
        body = self.rfile.read(size)
        studio.heard = time.monotonic()
        if what == "at":
            with contextlib.suppress(ValueError):
                studio.part = float(body)
        elif what == "done":
            studio.video, studio.kind = body, self.path.partition("?")[2]
        else:
            studio.broke = body.decode("utf-8", "replace")[:300]
        self._answer(b"")
        if what != "at":
            studio.over.set()

    def _answer(self, body: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def make(svg: str, path: Path) -> Path:
    """Film a cartoon. It takes about as long as the cartoon plays, or less. Returns where the video is."""
    length = _LENGTH.search(svg)
    if not length:
        raise ValueError("that isn't a cartoon from runtoon")
    browser = find_browser()
    if not browser and not _can_show():
        raise OSError("there is no Chrome, Edge, Brave or Chromium here to film it with. If you have one somewhere else, set RUNTOON_BROWSER to where it is")
    with _Studio(svg, min(float(length[1]), 120)) as studio, tempfile.TemporaryDirectory(prefix="runtoon-", ignore_cleanup_errors=True) as profile:
        threading.Thread(target=studio.serve_forever, daemon=True).start()
        child = None
        try:
            if browser:
                quiet = ["--headless=new", f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-sync", "--disable-background-networking", "--disable-component-update", "--mute-audio", "--hide-scrollbars", "--use-mock-keychain", "--password-store=basic"]
                child = subprocess.Popen([browser, *quiet, studio.address], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                import webbrowser

                webbrowser.open(studio.address)
            _wait(studio, child)
        finally:
            if child:
                child.terminate()
                with contextlib.suppress(subprocess.TimeoutExpired):
                    child.wait(10)
                if child.poll() is None:
                    child.kill()
            studio.shutdown()
    if not studio.video:
        raise OSError(f"the browser couldn't make the video ({studio.broke or 'it sent nothing'})")
    path = path.with_suffix(".mp4" if studio.kind == "video/mp4" else ".webm")
    _write_bytes(path, studio.video)
    return path


def _wait(studio: _Studio, child: subprocess.Popen[bytes] | None) -> None:
    shows = sys.stderr is not None and sys.stderr.isatty()
    while not studio.over.wait(0.5):
        if shows:
            print(f"\r  {studio.part:4.0%}", end="", file=sys.stderr, flush=True)
        if child and child.poll() not in (None, 0):  # 0: some only hand the page over to another process of theirs
            root = hasattr(os, "geteuid") and os.geteuid() == 0
            studio.broke = studio.broke or f"it ended with code {child.returncode}" + (". Chrome doesn't start for the root user, so use an ordinary one" if root else "")
            break
        if time.monotonic() - studio.heard > _PATIENCE:
            studio.broke = f"it stopped answering for {_PATIENCE} seconds" if studio.visited else f"it didn't start within {_PATIENCE} seconds. If your computer is very busy, try again"
            break
    if shows:
        print("\r      \r", end="", file=sys.stderr, flush=True)


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="runtoon video", description="Turn a cartoon into a video file, for apps that don't take SVG pictures. It uses Chrome, Edge, Brave or Chromium if you have one, and else your own browser. Nothing leaves your computer.")
    p.add_argument("cartoon", nargs="?", help="the picture (default: the newest of cartoon.svg, race.svg and demo.svg in this folder)")
    p.add_argument("-o", "--output", help="where the video goes (default: beside the picture)")
    a = p.parse_args(argv)
    found = [Path(a.cartoon)] if a.cartoon else sorted((q for n in _NAMES if (q := Path(n)).is_file()), key=lambda q: q.stat().st_mtime)
    if not found:
        print("runtoon: there is no cartoon.svg, race.svg or demo.svg in this folder. Make a cartoon first, or give the picture: runtoon video docs/cartoon.svg", file=sys.stderr)
        return 1
    source = found[-1]
    print(f"runtoon: filming {source}. This takes up to a minute.", file=sys.stderr)
    try:
        path = make(source.read_text(encoding="utf-8"), Path(a.output or source).absolute())
    except (OSError, ValueError) as e:
        print(f"runtoon: {source.name}: {e}.", file=sys.stderr)
        return 1
    _usage.count({"videos": 1})
    print(f"runtoon: your video is ready, and like the picture it's safe to share: {path}")
    return 0
