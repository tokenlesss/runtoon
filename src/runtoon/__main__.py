"""runtoon: a cartoon of your latest Claude Code or Codex session in this folder, or of any saved one."""

from __future__ import annotations

import argparse
import difflib
import shlex
import shutil
import sys
from pathlib import Path

from . import RACE_TITLE, TITLE, __version__, _demo, _launch, _open, _tell, _usage, _video, from_session, race
from ._sessions import find


def _meant(words: list[str]) -> str:
    """What to type instead, if this looks like a program or a command, and not like a saved session."""
    first = words[0] if words else "-"
    if first.startswith("-") or (Path(first).exists() and not first.endswith(".py")):
        return ""
    if any(w.endswith(".py") for w in words[:3]) or ("." not in first and shutil.which(first)):
        return f"to draw what a program does, put `run` in front of it: runtoon run {shlex.join(words)}"
    close = difflib.get_close_matches(first, ("run", "demo", "video", "usage"), 1, 0.7)
    return f"there is no {first!r} here. Did you mean this? runtoon {shlex.join([close[0], *words[1:]])}" if close else ""


def main() -> int:
    if sys.argv[1:2] == ["usage"]:
        return _usage.command(sys.argv[2:])
    if sys.argv[1:2] == ["run"]:
        return _launch.main(sys.argv[2:])
    if sys.argv[1:2] == ["demo"]:
        return _demo.main(sys.argv[2:])
    if sys.argv[1:2] == ["video"]:
        return _video.main(sys.argv[2:])
    if meant := _meant(sys.argv[1:]):
        print(f"runtoon: {meant}", file=sys.stderr)
        return 2
    p = argparse.ArgumentParser(prog="runtoon", description="Draw a cartoon of a Claude Code or Codex session. Without a file, it takes the newest session started in this folder. Two or more sessions race each other.", epilog="`runtoon run python my_agent.py` runs a program and draws its agent. `runtoon demo` shows an example. `runtoon video` turns a cartoon into a video file. `runtoon usage` shows or changes whether it counts which features you use. That is off unless you turn it on.")
    p.add_argument("session", nargs="*", help="the session's .jsonl file, or a .lookafter or .runtoon folder for the newest run in it; give several for a race")
    p.add_argument("--last", type=int, metavar="N", help="a race between the N newest sessions started in this folder, or runs in the .lookafter or .runtoon folder you give")
    p.add_argument("-n", "--name", action="append", metavar="NAME", help="in a race: a name for each session, in the same order (with --last: oldest first)")
    p.add_argument("-o", "--output", help="where the cartoon goes (default: cartoon.svg, or race.svg)")
    p.add_argument("-t", "--title", help="shown in the cartoon")
    p.add_argument("--hide-tool-names", action="store_true", help='put "files" or "web" on the signs instead of the tools\' names')
    p.add_argument("--no-private-page", action="store_true", help="only make the picture")
    p.add_argument("--open", action="store_true", help="show it in your browser")
    p.add_argument("--version", action="version", version=__version__)
    a = p.parse_args()
    if a.last is not None and (a.last < 1 or len(a.session) > 1 or (a.session and Path(a.session[0]).is_file())):
        p.error("--last needs a number of 1 or more, and no session files")
    try:
        sessions = [p for s in a.session or [None] for p in find(s, a.last or 1)]
        if len(sessions) < 2:
            cartoon = from_session(sessions[0], a.output or "cartoon.svg", title=a.title or TITLE, tool_names=not a.hide_tool_names, private_page=not a.no_private_page, quiet=True)
        else:
            names = a.name or [f"Run {i}" for i in range(1, len(sessions) + 1)]
            if len(set(names)) != len(sessions):
                p.error(f"{len(sessions)} sessions need {len(sessions)} different names")
            cartoon = race(dict(zip(names, sessions, strict=True)), a.output or "race.svg", title=a.title or RACE_TITLE, quiet=True)
    except (OSError, ValueError) as e:
        print(f"runtoon: {e}", file=sys.stderr)
        return 1
    print(_tell(cartoon))
    if a.open:
        _open(cartoon)
    return 0


if __name__ == "__main__":
    sys.exit(main())
