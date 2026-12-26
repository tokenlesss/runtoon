"""runtoon run: record a program without changing it.

The command starts as it is, only with the folder _first in front of PYTHONPATH. Every Python that starts from there runs
_first/sitecustomize.py before anything else, and that calls begin(). So it works behind `uv run`, pytest or a
framework's own command too. All of them share a folder of notes, and the command says at the end what those add up to.
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from . import BROKE, NO_CALLS, TITLE, _begin, _hooks, _is_off, _record, _Settings, _usage, stop

NAME = "RUNTOON_RUN"


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="runtoon run", usage="runtoon run [options] command ...", description="Run a program and draw a cartoon of what its AI agent did, without changing the program. Put it in front of what you usually type: runtoon run python my_agent.py")
    p.add_argument("-o", "--output", default="cartoon.svg", help="where the cartoon goes (default: cartoon.svg)")
    p.add_argument("-t", "--title", default=TITLE, help="shown in the cartoon")
    p.add_argument("--hide-tool-names", action="store_true", help='put "files" or "web" on the signs instead of the tools\' names')
    p.add_argument("--no-private-page", action="store_true", help="only make the picture")
    p.add_argument("--open", action="store_true", help="show it in your browser when your program ends")
    p.add_argument("command", help="the command that starts your program, with everything that comes after it")
    p.add_argument("rest", nargs=argparse.REMAINDER, help=argparse.SUPPRESS)
    a = p.parse_args(argv)
    env = dict(os.environ)
    turned_on = [Path(env[v]).resolve() for v in ("VIRTUAL_ENV", "CONDA_PREFIX") if env.get(v)]
    if Path(sys.prefix).resolve() not in turned_on and not _hooks.can_record():
        # uvx puts its own Python first, and that one has none of the packages an agent needs. An environment that the
        # person turned on is theirs, whatever is in it.
        own = Path(sys.executable).parent
        env["PATH"] = os.pathsep.join(d for d in env.get("PATH", "").split(os.pathsep) if d and Path(d) != own)
    words = [a.command, *a.rest]
    if a.command.endswith(".py") and (os.name == "nt" or not shutil.which(a.command, path=env.get("PATH"))):  # without python in front
        if not Path(a.command).is_file():
            print(f"runtoon: there is no file {a.command!r} here. Go to the folder that it's in first.", file=sys.stderr)
            return 127
        words.insert(0, next((p for p in ("python", "python3", "py") if shutil.which(p, path=env.get("PATH"))), "python"))
    program = shutil.which(words[0], path=env.get("PATH"))
    if not program:
        print(f"runtoon: there is no command {words[0]!r} here. Use the command that you usually type, such as python3 or uv.", file=sys.stderr)
        return 127
    _usage.send_if_due()
    _usage.count({"run_command": 1})
    with tempfile.TemporaryDirectory(prefix="runtoon-", ignore_cleanup_errors=True) as notes:
        env[NAME] = json.dumps({"notes": notes, "path": str(Path(a.output).absolute()), "title": a.title, "tool_names": not a.hide_tool_names, "private_page": not a.no_private_page, "open": a.open})
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(Path(__file__).with_name("_first")), env.get("PYTHONPATH"))))
        child = subprocess.Popen([program, *words[1:]], env=env)
        signal.signal(signal.SIGTERM, lambda *_: child.terminate())
        while True:
            try:
                code = child.wait()
                break
            except KeyboardInterrupt:  # the program got it too, and ends in its own way
                continue
        seen = {p.name for p in Path(notes).iterdir()}
    if _is_off():
        pass
    elif not seen:
        print("runtoon: that command didn't start a Python program, or it told Python to ignore its settings (-I, -E or -S), so there is no cartoon.", file=sys.stderr)
    elif seen == {"old"}:
        print("runtoon: your program runs on a Python that is older than 3.11, so there is no cartoon.", file=sys.stderr)
    elif seen <= {"old", "python"}:
        print("runtoon: your program was stopped before it asked a model, so there is no cartoon." if code < 0 else BROKE if code else NO_CALLS, file=sys.stderr)
    elif seen <= {"old", "python", "asked"}:
        print("runtoon: your program asked a model, but it was cut off before the cartoon could be drawn. That happens when it is killed, or when it ends with os._exit().", file=sys.stderr)
    return code if code >= 0 else 128 - code


# In the program that was started


def _notes() -> Path | None:
    """The shared folder, as long as the command runs. A program that stays behind after it isn't recorded."""
    if NAME not in os.environ:
        return None
    folder = Path(json.loads(os.environ[NAME])["notes"])
    return folder if folder.is_dir() else None


def begin() -> None:
    notes = _notes()
    if notes and not _is_off():
        (notes / "python").touch()
        _record.on_use = lambda: _touch(notes / "asked")
        o = json.loads(os.environ[NAME])
        _begin(_Settings(Path(o["path"]), o["title"], o["tool_names"], o["private_page"], False, o["open"]))
        # Without this, a program that is ended with `kill` never gets to draw. It still ends in the same way.
        if threading.current_thread() is threading.main_thread() and signal.getsignal(signal.SIGTERM) == signal.SIG_DFL:
            signal.signal(signal.SIGTERM, functools.partial(_on_terminate, os.getpid()))


def _touch(note: Path) -> None:
    with contextlib.suppress(OSError):  # the command has just ended
        note.touch()


def _on_terminate(pid: int, number: int, _: object) -> None:
    if os.getpid() == pid:  # and not a copy that was forked from it
        with contextlib.suppress(Exception):
            stop()
    signal.signal(number, signal.SIG_DFL)
    signal.raise_signal(number)


def is_launched() -> bool:
    return _notes() is not None


def claim(path: Path) -> Path:
    """One command can start several programs with an agent in them. The second one gets cartoon-2.svg."""
    notes = _notes()
    if notes is None:
        return path
    place = hashlib.sha256(str(path).encode()).hexdigest()[:16]
    n = 1
    while True:
        try:
            (notes / f"{place}-{n}").touch(exist_ok=False)
            return path if n == 1 else path.with_stem(f"{path.stem}-{n}")
        except FileExistsError:
            n += 1
        except OSError:  # the command has just ended
            return path.with_stem(f"{path.stem}-{os.getpid()}")
