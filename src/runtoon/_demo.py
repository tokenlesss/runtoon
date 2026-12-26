"""runtoon demo: the example from the README, to see a cartoon before you have an agent. Nothing here asks a model."""

from __future__ import annotations

import argparse
import shlex
from pathlib import Path

from . import _make, _open, _tell, _usage
from ._run import Call, Run
from ._wire import Reply, ToolUse

TITLE = "Plan a weekend in Lisbon"
_ASKED = "Plan a weekend in Lisbon for me and email me the plan."
# Seconds of thinking, what it said, tools (name, input, result, worked), seconds of work, tokens
_STEPS: list[tuple[float, str, list[tuple[str, str, str, bool]], float, int]] = [
    (1.4, "I'll start with the weather.", [("get_weather", '{"city": "Lisbon"}', "Saturday 24 degrees, Sunday 22 degrees, dry", True)], 0.4, 812),
    (1.1, "Good weather. Now a hotel.", [("search_hotels", '{"city": "Lisbon", "stars": 9}', "Error: stars has to be between 1 and 5", False)], 0.9, 1204),
    (1.9, "The number of stars was wrong. I'll try again.", [("search_hotels", '{"city": "Lisbon", "stars": 4}', "Hotel Example, 95 euros a night, 2 rooms left", True)], 1.2, 1530),
    (1.2, "Three things can happen at the same time now.", [("read_calendar", '{"days": ["Saturday", "Sunday"]}', "Nothing planned", True), ("get_weather", '{"city": "Lisbon", "hours": true}', "Best between 10:00 and 18:00", True), ("convert_currency", '{"from": "EUR", "to": "USD", "amount": 190}', "223", True)], 0.6, 2240),
    (0.9, "That's everything. I'll send the plan.", [("send_email", '{"to": "you@example.com", "subject": "Your weekend in Lisbon"}', "Sent", True)], 0.5, 2391),
    (1.6, "Your weekend is planned: Hotel Example for two nights, sights between 10:00 and 18:00, and the plan is in your inbox.", [], 0.0, 2650),
]


def run() -> Run:
    out, now = Run(), 0.0
    for think, said, tools, work, tokens in _STEPS:
        uses = [ToolUse(name, given, str(n), result, ok, work) for n, (name, given, result, ok) in enumerate(tools)]
        out.calls.append(Call(now, _ASKED, now + think, Reply("a-made-up-model", said, uses, tokens)))
        now += think + work
    return out


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="runtoon demo", description="Draw the cartoon of a made-up run and show it in your browser. It doesn't ask an AI model anything, so you need no key and it costs nothing.")
    p.add_argument("-o", "--output", default="demo.svg", help="where the cartoon goes (default: demo.svg)")
    p.add_argument("--no-open", action="store_true", help="don't open the browser")
    a = p.parse_args(argv)
    cartoon = _make(run(), Path(a.output).absolute(), TITLE, True, True)
    _usage.count({"demo": 1})
    print(_tell(cartoon))
    print("Your own agent: uvx runtoon run python my_agent.py")
    print(f"As a video, for apps that don't take SVG pictures: uvx runtoon video {shlex.quote(a.output)}")
    if not a.no_open:
        _open(cartoon)
    return 0
