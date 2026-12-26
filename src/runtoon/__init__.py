"""Turns an AI agent's run into a short cartoon that plays by itself, in one picture file.

import runtoon
runtoon.start()
"""

from __future__ import annotations

import os
import sys
import threading
import traceback
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from html import unescape
from pathlib import Path
from typing import Any

from . import _hooks, _race, _record, _usage
from ._draw import draw as _draw
from ._keys import hide_keys
from ._page import page as _page
from ._page import race_page as _race_page
from ._run import Outline, Run, outline
from ._sessions import find as _find
from ._sessions import keep as _keep
from ._sessions import read_session as _read
from ._sessions import sdk_calls as _sdk_calls

__all__ = ["Cartoon", "from_session", "race", "start", "stop"]
__version__ = "0.1.0"

TITLE = "An AI agent at work"
RACE_TITLE = "Same job, different agents"
AGAIN_TITLE = "Same agent, different runs"  # when all of them are saved runs of your own program
NO_CALLS = "runtoon: no model calls seen, so there is no cartoon. It sees calls made with httpx2, httpx, aiohttp, requests or boto3, which nearly all Python AI libraries use, and agents built on the Claude Agent SDK."

BROKE = "runtoon: your program ended with an error before it asked a model, so there is no cartoon."


@dataclass(frozen=True)
class Cartoon:
    """A finished cartoon. In a notebook it shows itself."""

    path: Path
    private_page: Path | None
    steps: int
    svg: str = field(repr=False)
    outline: Outline | None = field(default=None, repr=False)  # what the picture was drawn from; None for a race
    compared: str = field(default="", repr=False)  # a race between two finished runs: what the second one did better or worse

    @property
    def summary(self) -> str:
        """What the picture shows, in words. Made for the alt text of an image."""
        return " ".join(filter(None, (unescape(self.svg.partition("<title>")[2].partition("</title>")[0]), self.compared)))

    def _repr_svg_(self) -> str:
        return self.svg


def _write(path: Path, content: str, private: bool = False) -> None:
    _write_bytes(path, content.encode("utf-8", "replace"), private)


def _write_bytes(path: Path, content: bytes, private: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.write_bytes(content)
    if private:
        part.chmod(0o600)
    part.replace(path)


def _write_page(path: Path, content: str) -> Path:
    folder = path.parent / ".runtoon"
    _write(folder / ".gitignore", "*\n")
    _write(folder / f"{path.stem}.html", content, private=True)
    return folder / f"{path.stem}.html"


def _make(run: Run, path: Path, title: str, tool_names: bool, private_page: bool) -> Cartoon:
    o = outline(run, title, tool_names)
    svg, marks, total = _draw(o)
    _write(path, svg)
    page = _write_page(path, _page(run, o, svg, marks, total)) if private_page else None
    return Cartoon(path, page, len(o.beats), svg, o)


def _options(title: str, tool_names: bool, private_page: bool) -> dict[str, int]:
    return {"own_title": title != TITLE, "hidden_names": not tool_names, "no_page": not private_page}


def _tell(c: Cartoon) -> str:
    said = c.summary.removeprefix(f"{c.outline.title}. ") if c.outline else c.summary
    said = said.removesuffix(c.compared).rstrip()
    lines = [f"runtoon: {said}", *([f"  {c.compared}"] if c.compared else []), f"  safe to share: {c.path}  (no prompts, answers or results in it)"]
    if c.private_page and c.outline:
        lines.append(f"  only for you: {c.private_page.as_uri()}  (everything that was said, step by step)")
    elif c.private_page:
        lines.append(f"  save it as a video: {c.private_page.as_uri()}")
    return "\n".join(lines)


def _can_show() -> bool:
    """Without a screen, Linux would start a browser inside the terminal."""
    return sys.platform in ("win32", "darwin") or any(os.environ.get(v) for v in ("BROWSER", "DISPLAY", "WAYLAND_DISPLAY"))


def _open(c: Cartoon) -> None:
    """Show it in the browser, if there is a screen."""
    if _can_show():
        import webbrowser

        webbrowser.open((c.private_page or c.path).as_uri())


def start(path: str | Path = "cartoon.svg", *, title: str = TITLE, tool_names: bool = True, private_page: bool = True, quiet: bool = False) -> None:
    """Record every model call from now on, and draw the cartoon when the program ends. Call it once, at the top.

    path: where the cartoon goes.
    title: shown in the cartoon. Your prompt is never used for this.
    tool_names: False puts "files" or "web" on the signs instead of your tools' names.
    private_page: also write .runtoon/<name>.html, with the full text of every step, and keep the numbers of the last 20 runs
    in .runtoon/runs for a race. Git ignores that folder.
    quiet: don't print where the files are.

    Set the environment variable RUNTOON=off to turn it off.
    """
    if _is_off():
        return
    stop()
    _usage.send_if_due()
    if not _begin(_Settings(Path(path).absolute(), title, tool_names, private_page, quiet)) and not quiet:
        print("runtoon: there is nothing here to call an AI service with, so there is nothing to record. The anthropic, openai and google-genai packages bring it along.", file=sys.stderr)


def _is_off() -> bool:
    return os.environ.get("RUNTOON", "").lower() in ("off", "0", "false", "no")


@dataclass(frozen=True)
class _Settings:
    path: Path
    title: str
    tool_names: bool
    private_page: bool
    quiet: bool
    open_it: bool = False  # in the browser, once it is there


_settings: _Settings | None = None


def _begin(settings: _Settings) -> bool:
    global _settings
    _settings = settings
    _record.begin(stop, _options(settings.title, settings.tool_names, settings.private_page))
    return _hooks.install()


def stop() -> Cartoon | None:
    """Stop recording and draw the cartoon. Not needed at the end of a program. Returns None if nothing was recorded."""
    run = _record.end()
    if run is None or _settings is None:
        return None
    s, message, cartoon = _settings, BROKE if run.ending == "crashed" else NO_CALLS, None
    helpers = sys.modules.get("multiprocessing")
    if helpers and helpers.parent_process() and not run.calls:
        return None  # a worker process that ran the same start() and never asked a model
    with _record.undisturbed():
        try:
            _add_sdk_calls(run)
            if not run.used:
                _usage.count({"empty": 1})
            if run.calls:
                cartoon = _make(run, _launch.claim(s.path), s.title, s.tool_names, s.private_page)
                message = _tell(cartoon)
                if s.private_page:
                    _keep(run, s.path.parent / ".runtoon" / "runs", s.tool_names)
            elif _launch.is_launched():
                return None  # the command says it at the end, when no program had anything to draw
        except OSError as e:
            message = f"runtoon: can't write {s.path} ({e.strerror})."
        if not s.quiet:
            print(message, file=sys.stderr)
    if cartoon and s.open_it:
        _open(cartoon)
    return cartoon


def _add_sdk_calls(run: Run) -> None:
    if "claude_agent_sdk" in sys.modules and (seen := _sdk_calls(run)):
        run.calls += seen
        _record.used(run, "agent_sdk")


def _load(session: str | Path) -> Run:
    run = _read(Path(session))
    if not run.calls:
        raise ValueError(f"{Path(session).name} has no answers from a model in it")
    return run


def from_session(session: str | Path | None = None, path: str | Path = "cartoon.svg", *, title: str = TITLE, tool_names: bool = True, private_page: bool = True, quiet: bool = False) -> Cartoon:
    """Draw a cartoon of a saved session: the .jsonl file of a Claude Code or Codex session, or of a run that lookafter
    or runtoon saved. A .lookafter or .runtoon folder stands for the newest run in it. Without a session, it takes the newest
    Claude Code or Codex session started in this folder."""
    found = _find(session)
    _usage.send_if_due()
    run = _load(found[0])
    private_page = private_page and "kept" not in run.used  # the text of those isn't there, and an empty page would replace a full one
    cartoon = _make(run, Path(path).absolute(), title, tool_names, private_page)
    _usage.count({**_options(title, tool_names, private_page), "sessions": 1, **dict.fromkeys(run.used, 1)})
    if not quiet:
        print(_tell(cartoon), file=sys.stderr)
    return cartoon


def _watch(name: str, job: Callable[[], Any]) -> Run:
    """Run one of the racers and record it, without a cartoon of its own."""
    global _settings
    stop()
    _settings = None  # or a job that calls start() itself would draw this run over the picture of an earlier one
    _record.begin(stop, {})
    _hooks.install()
    broke: list[Exception] = []
    try:
        result = job()
        import asyncio  # only here, because it takes a while to load
        import inspect

        if inspect.iscoroutine(result):  # an async function: in a thread, because a notebook already has a loop here
            work = result

            def wait() -> None:
                try:
                    asyncio.run(work)
                except Exception as e:
                    broke.append(e)

            thread = threading.Thread(target=wait)
            thread.start()
            thread.join()
    except Exception as e:
        broke.append(e)
    finally:
        run = _record.end() or Run()
        _settings = None
    _add_sdk_calls(run)
    if broke:
        if not run.calls:
            raise broke[0]
        run.ending, run.why = "crashed", "".join(traceback.format_exception(broke[0]))
        print(f"runtoon: {name!r} broke: {type(broke[0]).__name__}: {hide_keys(str(broke[0]))}", file=sys.stderr)
    return run


def race(runs: Mapping[str, Callable[[], Any] | Cartoon | str | Path | None], path: str | Path = "race.svg", *, title: str = RACE_TITLE, quiet: bool = False) -> Cartoon:
    """Run your agent in several ways and draw the runs side by side, as a race:

    runtoon.race({"Small model": lambda: my_agent("small"), "Big model": lambda: my_agent("big")})

    runs: 2 to 6 of them. Each is a function without arguments, which can be async, and they run one after another. Runs
    that are over can take part too: a cartoon from stop() or from_session(), or the file of a saved session. The names go in the picture.

    It also writes .runtoon/<name>.html, where you can save the race as a video.
    """
    if not 2 <= len(runs) <= _race.MOST:
        raise ValueError(f"A race needs 2 to {_race.MOST} runs, and this is {len(runs)}")
    _usage.send_if_due()
    runners, used, saved = [], set[str](), 0
    for name, r in runs.items():
        if isinstance(r, Cartoon):
            o = r.outline
        elif callable(r):
            run = _watch(name, r)
            o = outline(run, "") if run.calls else None
        else:
            run = _load(_find(r)[0]) if r else None
            o = outline(run, "") if run else None
            used |= run.used if run else set()
            saved += bool(run and run.used & {"kept", "lookafter"})
        if o is None:
            raise ValueError(f"There is no recorded run for {name!r}")
        if o.beats and not o.beats[-1].clock:
            raise ValueError(f"The run for {name!r} has no times in it, so it can't race")
        runners.append((" ".join(name.split())[:40], o))
    own_title = title != RACE_TITLE
    if not own_title and saved == len(runners):
        title = AGAIN_TITLE
    title = " ".join(title.split())[:80]
    svg, total = _race.draw(title, runners)
    where = _launch.claim(Path(path).absolute())
    _write(where, svg)
    _usage.count({"races": 1, "racers": len(runners), "own_title": own_title, **dict.fromkeys(used, 1)})
    cartoon = Cartoon(where, _write_page(where, _race_page(title, svg, total)), sum(len(o.beats) for _, o in runners), svg, compared=_race.compare(runners))
    if not quiet:
        print(_tell(cartoon), file=sys.stderr)
    return cartoon


from . import _launch
